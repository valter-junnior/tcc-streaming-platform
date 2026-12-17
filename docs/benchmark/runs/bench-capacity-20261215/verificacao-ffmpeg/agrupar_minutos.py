"""Recalcula a Tabela 12 com as contagens públicas ou com os eventos locais."""
import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent


def read(path):
    with path.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def extract(events, runs):
    for run_id, run in runs.items():
        total, ok = Counter(), Counter()
        with (events / run_id / "load/events.csv").open(encoding="utf-8") as source:
            for line in source:
                if ",delivery," in line:
                    fields = line.split(",")
                    sequence = int(fields[4])
                    total[sequence] += 1
                    ok[sequence] += fields[6] == "ok"
        assert len(total) == 49
        for cycle, seq in enumerate(sorted(total), 1):
            yield run_id, cycle, total[seq], ok[seq]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, help="Diretório com os registros brutos")
    args = parser.parse_args()
    runs = {r["runId"]: r for r in read(HERE.parent / "results.csv")
            if r["transcoder"] == "ffmpeg" and int(r["viewers"]) > 0}
    assert len(runs) == 18
    path = HERE / "entrega-por-ciclo.csv"
    if args.events:
        cycles = list(extract(args.events, runs))
        with path.open("w", newline="", encoding="utf-8") as dest:
            writer = csv.writer(dest, lineterminator="\n")
            writer.writerow(["runId", "cycle", "expected", "on_time"])
            writer.writerows(cycles)

    minutes = defaultdict(Counter)
    seen = set()
    for row in read(path):
        run_id, cycle = row["runId"], int(row["cycle"])
        run = runs[run_id]
        assert 1 <= cycle <= 49 and (run_id, cycle) not in seen
        seen.add((run_id, cycle))
        assert float(run["segment_cadence_seconds"]) == 6.08
        minute = 1 + (cycle * 6080 - 1) // 60000
        expected, ok = int(row["expected"]), int(row["on_time"])
        assert 0 <= ok <= expected == int(run["viewers"]) - 1
        minutes[run_id, minute].update(expected=expected, on_time=ok)
    assert len(seen) == 18 * 49
    reference = read(HERE / "entrega-ffmpeg-por-minuto.csv")
    assert len(minutes) == len(reference) == 90
    groups = defaultdict(list)
    for row in reference:
        key = row["runId"], int(row["minute_by_deadline"])
        run, counts = runs[key[0]], minutes.pop(key)
        assert all(row[k] == run[k] for k in ("server", "viewers", "block"))
        assert all(int(row[k]) == counts[k] for k in ("expected", "on_time"))
        rate = 100 * counts["on_time"] / counts["expected"]
        assert abs(rate - float(row["percent"])) < 1e-9
        groups[run["server"], int(run["viewers"]), key[1]].append(rate)
    for run_id, run in runs.items():
        for field in ("expected", "on_time"):
            assert sum(int(r[field]) for r in reference if r["runId"] == run_id) == int(run[field + "_segments"])
    print("Servidor Público Minuto1 Minuto2 Minuto3 Minuto4 Minuto5 (%)")
    for server in ("nginx", "srs"):
        for viewers in (300, 750, 1000):
            print(server, viewers, *(f"{mean(groups[server, viewers, m]):.2f}" for m in range(1, 6)))


if __name__ == "__main__":
    main()
