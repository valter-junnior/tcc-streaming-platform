"""Reconcile one completed load run with its per-request and per-segment evidence."""

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path


def quantile(values, fraction):
    if not values:
        return None
    return sorted(values)[math.ceil(len(values) * fraction) - 1]


def audit(folder):
    report = json.loads((folder / "summary.json").read_text())
    streams = {entry["id"]: entry for entry in report["streams"]}
    actual = defaultdict(Counter)
    times = defaultdict(list)
    deliveries = defaultdict(list)
    issues = []
    with (folder / "events.csv").open(newline="") as handle:
        for row in csv.DictReader(handle):
            live = row["live"]
            if live not in streams:
                raise ValueError(f"Live desconhecida no CSV: {live}")
            viewer = int(row["viewer"])
            if not 1 <= viewer <= streams[live]["syntheticViewers"]:
                raise ValueError(f"Viewer fora da carga planejada na live {live}: {viewer}")
            resource = row["resource"]
            result = row["result"]
            if resource == "delivery":
                deliveries[live, viewer].append(int(row["sequence"]))
                actual[live]["segmentsExpected"] += 1
                actual[live]["segmentsOnTime"] += result == "ok"
                continue
            if resource not in ("master", "playlist", "segment"):
                raise ValueError(f"Recurso inesperado no CSV: {resource}")
            actual[live]["requests"] += 1
            actual[live]["requestErrors"] += result != "ok"
            actual[live]["bytes"] += int(row["bytes"])
            if result == "ok":
                times[live, resource].append(float(row["duration_ms"]))

    if sum(stream["viewers"] for stream in streams.values()) != report["sessions"]:
        issues.append("O total de espectadores diverge da distribuição por live")
    expected_synthetic = sum(stream["syntheticViewers"] for stream in streams.values())
    if report["syntheticPeakActive"] != expected_synthetic or report["syntheticStartedOnTime"] not in (None, expected_synthetic):
        issues.append("O gerador deixou de manter todas as sessões sintéticas no início da janela")
    browser_lives = Counter(entry["live"] for entry in report["browserObservations"])

    output = []
    for live, summary in streams.items():
        counts = actual[live]
        for field in ("requests", "requestErrors", "bytes", "segmentsExpected", "segmentsOnTime"):
            if counts[field] != summary[field]:
                issues.append(f"{live}: {field} diverge entre CSV e resumo")
        if browser_lives[live] != summary["viewers"] - summary["syntheticViewers"]:
            issues.append(f"{live}: número de players instrumentados diverge do planejado")
        if report["mode"] == "playback":
            expected = report["expectedSegmentsPerViewer"]
            for viewer in range(1, summary["syntheticViewers"] + 1):
                sequences = deliveries[live, viewer]
                if len(sequences) != expected or any(b != a + 1 for a, b in zip(sequences, sequences[1:])):
                    issues.append(f"{live}: série de segmentos esperados incompleta no viewer {viewer}")
        output.append({
            "live": live,
            **summary,
            "requestsPerSecond": counts["requests"] / report["durationSeconds"],
            "bytesPerSecond": counts["bytes"] / report["durationSeconds"],
            "onTimePercent": 100 * counts["segmentsOnTime"] / counts["segmentsExpected"] if counts["segmentsExpected"] else None,
            "successfulRequestP95Ms": {name: quantile(times[live, name], .95) for name in ("master", "playlist", "segment")},
        })
    return {"validEvidence": not issues, "issues": issues, "streams": output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("load_dir", type=Path)
    args = parser.parse_args()
    try:
        result = audit(args.load_dir)
    except (KeyError, ValueError, OSError) as error:
        parser.exit(1, f"Falha ao verificar a rodada: {error}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["validEvidence"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
