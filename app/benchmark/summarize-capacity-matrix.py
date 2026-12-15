"""Export sanitized experimental rows and descriptive statistics from the final matrix."""

import argparse
import csv
import json
import re
import statistics
from collections import defaultdict
from pathlib import Path


RUNS = Path(__file__).resolve().parent / "results"
GROUP_FIELDS = ("server", "transcoder", "viewers")
MEASURES = ("cpu_percent", "memory_mib", "on_time_percent", "segment_p95_ms",
            "throughput_mbps", "first_frame_ms", "buffering_ms", "variant_720p_kbps")


def memory_mib(value):
    amount, unit = re.fullmatch(r"([0-9.]+)\s*([A-Za-z]+)", value.split("/")[0].strip()).groups()
    return float(amount) * {"B": 2**-20, "KiB": 2**-10, "MiB": 1, "GiB": 2**10}[unit]


def resources(run, server, start, finish):
    cpu, memory = [], []
    with (run / "resources.ndjson").open() as handle:
        for line in handle:
            sample = json.loads(line)
            if not start <= sample["timestamp"] <= finish:
                continue
            for row in sample.get("containers", []):
                if row["Name"] == f"streaming-rtmp-server-{server}":
                    cpu.append(float(row["CPUPerc"].rstrip("%")))
                    memory.append(memory_mib(row["MemUsage"]))
    return {"resource_samples": len(cpu), "cpu_percent": statistics.mean(cpu) if cpu else None,
            "memory_mib": statistics.mean(memory) if memory else None}


def summarize(case, live="live-1"):
    record = json.loads((case / "result.json").read_text())
    run = RUNS / record["runId"]
    metadata = json.loads((run / "scenario.json").read_text())
    output = {key: record[key] for key in ("block", "order", *GROUP_FIELDS, "runId", "outcome", "stage")}
    output["live"] = live
    output["segment_cadence_seconds"] = metadata["segmentSeconds"] if metadata["mode"] == "playback" else None
    output.update({key: None for key in (*MEASURES, "resource_samples", "http_errors", "expected_segments",
                                         "on_time_segments", "restarts", "publishers_active", "criterion")})
    output["criterion"] = "inconclusive"
    if metadata["outcome"] != "collected":
        return output
    versions = metadata["mediaEnvironment"]
    output.update(image_id=versions["imageId"], docker_cpus=versions["dockerLogicalCpus"],
                  docker_memory_bytes=versions["dockerMemoryBytes"])
    for kind, data in versions["versions"].items():
        output[f"{kind}_version"] = data["output"].splitlines()[0] if data["output"] else None
    output["restarts"] = metadata["restartsAfter"] - metadata["restartsBefore"]
    output["publishers_active"] = metadata["publishersActiveAtEnd"]
    output["variant_720p_kbps"] = metadata["finalPlaylistBitrates"].get(live, {}).get("v1", {}).get("aggregateKbps")
    if metadata["mode"] == "baseline":
        start, finish = metadata["measurementStartedAt"], metadata["measurementFinishedAt"]
        passed = metadata["baselineCompleted"] and metadata["baselineVariantsAdvanced"].get(live, False)
    else:
        from datetime import datetime, timedelta
        summary = json.loads((run / "load/summary.json").read_text())
        audit = json.loads((case / "audit.json").read_text())
        if not audit["validEvidence"]:
            raise ValueError(f"Auditoria inválida em {record['runId']}")
        stream = next(item for item in audit["streams"] if item["id"] == live)
        observation = next(item for item in summary["browserObservations"] if item["live"] == live)
        start = summary["plannedWindowStart"]
        finish = (datetime.fromisoformat(start) + timedelta(seconds=summary["durationSeconds"])).isoformat(timespec="milliseconds")
        output.update(on_time_percent=stream["onTimePercent"], segment_p95_ms=stream["successfulRequestP95Ms"]["segment"],
                      throughput_mbps=8 * stream["bytesPerSecond"] / 1e6,
                      first_frame_ms=observation["firstFrameMs"], buffering_ms=observation["bufferingMs"],
                      http_errors=stream["requestErrors"], expected_segments=stream["segmentsExpected"],
                      on_time_segments=stream["segmentsOnTime"])
        passed = stream["onTimePercent"] is not None and stream["onTimePercent"] >= 99
    output.update(resources(run, record["server"], start.replace("Z", "+00:00"), finish.replace("Z", "+00:00")))
    if output["resource_samples"]:
        output["criterion"] = "met" if passed and not output["restarts"] and output["publishers_active"] else "not_met"
    return output


def summarize_complementary(campaign, cases):
    if len(cases) != 30:
        raise ValueError(f"Matriz complementar incompleta: {len(cases)} de 30 rodadas")
    rows = []
    for case in cases:
        record = json.loads((case / "result.json").read_text())
        distribution = record["viewers"].split("+")
        for index, viewers in enumerate(distribution, start=1):
            row = summarize(case, f"live-{index}")
            rows.append({**row, "viewers_on_live": int(viewers), "total_viewers": sum(map(int, distribution))})
    save(campaign / "results-per-live.csv", rows)


def grouped(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[key] for key in GROUP_FIELDS)].append(row)
    for group, members in groups.items():
        aggregate = dict(zip(GROUP_FIELDS, group, strict=True))
        aggregate.update(runs=len(members), met=sum(row["criterion"] == "met" for row in members),
                         inconclusive=sum(row["criterion"] == "inconclusive" for row in members))
        for metric in MEASURES:
            values = [row[metric] for row in members if row[metric] is not None]
            aggregate[metric + "_n"] = len(values)
            aggregate[metric + "_mean"] = statistics.mean(values) if values else None
            aggregate[metric + "_sd"] = statistics.stdev(values) if len(values) >= 2 else None
        yield aggregate


def paired_comparisons(rows):
    by_case = {(row["server"], row["transcoder"], row["block"], row["viewers"]): row for row in rows}
    pipelines = sorted({(row["server"], row["transcoder"]) for row in rows})
    comparisons = [
        ("0", target, metric)
        for target in ("300", "750", "1000")
        for metric in ("cpu_percent", "memory_mib")
    ] + [("300", "1000", metric) for metric in ("on_time_percent", "segment_p95_ms")]
    for server, transcoder in pipelines:
        for baseline, target, metric in comparisons:
            differences = []
            for block in ("1", "2", "3"):
                before = by_case[server, transcoder, block, baseline][metric]
                after = by_case[server, transcoder, block, target][metric]
                if before is not None and after is not None:
                    differences.append(after - before)
            mean = statistics.mean(differences) if differences else None
            deviation = statistics.stdev(differences) if len(differences) >= 2 else None
            yield {"server": server, "transcoder": transcoder, "baseline_viewers": baseline,
                   "target_viewers": target, "metric": metric, "matched_blocks": len(differences),
                   "mean_paired_difference": mean, "sd_paired_difference": deviation}


def save(path, rows):
    fields = list(dict.fromkeys(field for row in rows for field in row))
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_overview(path, aggregate):
    def number(value):
        return f"{value:.2f}".replace(".", ",") if value is not None else "—"

    lines = [
        "# Resultados da campanha de capacidade",
        "",
        "Os resultados correspondem aos patamares ensaiados no host local. CPU e memória cobrem o contêiner de mídia.",
        "As médias de entrega usam os espectadores sintéticos. Os dados de reprodução no navegador constam no CSV por rodada.",
        "",
        "| Servidor | Transcodificador | Espectadores | Rodadas que cumpriram o critério | Inconclusivas | CPU média (%) | Memória média (MiB) | Segmentos no prazo (%) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in sorted(aggregate, key=lambda item: (item["server"], item["transcoder"], int(item["viewers"]))):
        lines.append(f'| {row["server"]} | {row["transcoder"]} | {row["viewers"]} | {row["met"]}/{row["runs"]} '
                     f'| {row["inconclusive"]} | {number(row["cpu_percent_mean"])} '
                     f'| {number(row["memory_mib_mean"])} | {number(row["on_time_percent_mean"])} |')
    lines.extend([
        "",
        "A linha sem espectadores mede a produção HLS, com todas as publicações ativas e avanço das playlists.",
        "O percentual de entrega no prazo se aplica às rodadas com audiência.",
        "",
        "As comparações pareadas por bloco estão em [results-paired.csv](results-paired.csv).",
        "As médias e os desvios padrão por tratamento estão em [results-aggregated.csv](results-aggregated.csv).",
        "",
    ])
    path.write_text("\n".join(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--complementary", action="store_true")
    args = parser.parse_args()
    cases = [path.parent for path in sorted(args.campaign.glob("block-*/result.json"))]
    if args.complementary:
        try:
            summarize_complementary(args.campaign, cases)
        except ValueError as error:
            parser.exit(1, f"{error}\n")
        return
    rows = [summarize(case) for case in cases]
    if len(rows) != 48:
        parser.exit(1, f"Matriz incompleta: {len(rows)} de 48 rodadas.\n")
    for block in ("1", "2", "3"):
        cases = [tuple(row[key] for key in GROUP_FIELDS) for row in rows if row["block"] == block]
        if len(cases) != 16 or len(set(cases)) != 16:
            parser.exit(1, f"Bloco {block} incompleto ou duplicado.\n")
    aggregate = list(grouped(rows))
    save(args.campaign / "results.csv", rows)
    save(args.campaign / "results-aggregated.csv", aggregate)
    save(args.campaign / "results-paired.csv", list(paired_comparisons(rows)))
    write_overview(args.campaign / "summary.md", aggregate)


if __name__ == "__main__":
    main()
