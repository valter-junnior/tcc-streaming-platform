"""Execute and audit the predeclared capacity matrix, retaining each attempt."""

import argparse
import csv
import json
import random
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def plan_complementary(main_campaign, target, seed):
    with (main_campaign / "results-aggregated.csv").open(newline="") as handle:
        main = list(csv.DictReader(handle))
    valid = [row for row in main if row["viewers"] != "0" and row["on_time_percent_mean"]]
    if not valid:
        raise ValueError("A matriz principal não forneceu resultados de entrega para selecionar um perfil")
    passed = [row for row in valid if row["met"] == "3"]
    if passed:
        selected = min(passed, key=lambda row: (-int(row["viewers"]), float(row["segment_p95_ms_mean"] or "inf"),
                                                row["server"], row["transcoder"]))
    else:
        selected = min(valid, key=lambda row: (int(row["viewers"]), -float(row["on_time_percent_mean"]),
                                               row["server"], row["transcoder"]))
    distributions = [
        (0, 0), (0, 0, 0, 0),
        (150, 150), (75, 75, 75, 75),
        (375, 375), (188, 188, 187, 187),
        (500, 500), (250, 250, 250, 250),
        (300, 300), (750, 250),
    ]
    rng = random.Random(seed)
    with target.open("x", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("block", "order", "server", "transcoder", "viewers", "lives"))
        for block in range(1, 4):
            order = distributions.copy()
            rng.shuffle(order)
            for index, audience in enumerate(order, start=1):
                writer.writerow((block, index, selected["server"], selected["transcoder"],
                                 "+".join(map(str, audience)), len(audience)))


def run_matrix(args):
    matrix = args.output / "matrix.csv"
    if not matrix.exists():
        args.output.mkdir(parents=True, exist_ok=True)
        if args.complementary_of:
            plan_complementary(args.complementary_of, matrix, args.seed)
        else:
            with matrix.open("x") as handle:
                subprocess.run([sys.executable, ROOT / "prepare-capacity.py", "--matrix", "--seed", str(args.seed)],
                               stdout=handle, check=True)
    with matrix.open(newline="") as handle:
        cases = list(csv.DictReader(handle))

    cadences = load_pilot_cadences(args.complementary_of or args.output, args.output, cases)
    cases_per_block = sum(case["block"] == "1" for case in cases)
    for case in cases:
        block, order = case["block"], case["order"]
        case_dir = args.output / f"block-{block}-{order.zfill(2)}"
        if (case_dir / "result.json").is_file():
            continue
        case_dir.mkdir(exist_ok=True)
        distribution = case["viewers"].split("+")
        print(f"Bloco {block}, rodada {order}/{cases_per_block}: {case['server']} + {case['transcoder']}, "
              f"{case['viewers']} espectadores", flush=True)
        command = [
            sys.executable, ROOT / "run-capacity.py", "--server", case["server"],
            "--transcoder", case["transcoder"], "--viewers", *distribution,
            "--block", block, "--no-build", "--duration", "300",
            "--segment-seconds", str(cadences[case["server"], case["transcoder"]]),
        ]
        if any(int(viewers) for viewers in distribution):
            command.extend(["--playwright", args.playwright])
        attempt_number = 1 + len(list(case_dir.glob("attempt-*.log")))
        run_log = case_dir / f"attempt-{attempt_number}.log"
        with run_log.open("x") as handle:
            completed = subprocess.run(command, stdout=handle, stderr=subprocess.STDOUT)
        run_id = next((line.split(" | ")[0] for line in run_log.read_text().splitlines()
                       if line.startswith("bench-capacity-") and " | " in line), None)
        if run_id is None:
            raise RuntimeError(f"Falha antes de criar a rodada. Consulte {run_log}")
        evidence = ROOT / "results" / run_id
        metadata = json.loads((evidence / "scenario.json").read_text())
        result = {**case, "runId": run_id, "outcome": metadata.get("outcome"), "stage": metadata.get("lastStage")}
        if metadata.get("cleanupErrors"):
            raise RuntimeError(f"Limpeza incompleta depois de {run_id}. Consulte os registros locais.")
        if completed.returncode and metadata.get("lastStage") not in ("hls-readiness", "measurement"):
            raise RuntimeError(f"Falha de infraestrutura em {run_id}. Consulte os registros locais.")
        if (evidence / "load/summary.json").exists():
            audit = subprocess.run([sys.executable, ROOT / "audit-capacity.py", evidence / "load"],
                                   capture_output=True, text=True)
            (case_dir / "audit.json").write_text(audit.stdout)
            if audit.returncode:
                raise RuntimeError(f"Falha de auditoria em {run_id}. Consulte {case_dir}")
        (case_dir / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print(f"{run_id} | {result['outcome']} | {result['stage']}", flush=True)


def load_pilot_cadences(directory, output, cases):
    cadences = {}
    for server, transcoder in sorted({(case["server"], case["transcoder"]) for case in cases}):
        pilot_id = (directory / f"piloto-{server}-{transcoder}.run").read_text().strip()
        metadata = json.loads((ROOT / "results" / pilot_id / "scenario.json").read_text())
        variant = metadata["finalPlaylistBitrates"]["live-1"]["v1"]
        cadence = round(variant["durationSeconds"] / variant["segments"], 2)
        if metadata["outcome"] != "collected" or variant["segments"] < 5 or not 4 <= cadence <= 8:
            raise ValueError(f"Cadência da variante de 720p ainda precisa de validação: {server} + {transcoder}")
        cadences[server, transcoder] = cadence
    with (output / "cadences.csv").open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("server", "transcoder", "segment_seconds"))
        writer.writerows((*key, value) for key, value in cadences.items())
    return cadences


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Diretório local da campanha")
    parser.add_argument("--playwright", required=True)
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument("--complementary-of", type=Path, help="Usa pilotos e resultados da matriz principal")
    args = parser.parse_args()
    try:
        run_matrix(args)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
