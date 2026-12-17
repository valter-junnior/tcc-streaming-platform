"""Confere a seção 4.6. Com --media, lê também os segmentos de uma execução local."""
import argparse
import csv
import json
import subprocess
from decimal import Decimal
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent


def probe(root, name, segments, image):
    paths = "".join(f"/data/{name}/v1/{s}\n" for s in segments)
    command = """while read -r f; do
        echo NEXT
        ffprobe -v error -select_streams v:0 -show_packets -show_entries packet=size -of json "$f"
    done"""
    result = subprocess.run(
        ["docker", "run", "--network", "none", "--rm", "-i", "-v", f"{root}:/data:ro",
         "--entrypoint", "sh", image, "-ec", command],
        input=paths, text=True, check=True, stdout=subprocess.PIPE)
    blocks = result.stdout.split("NEXT\n")[1:]
    assert len(blocks) == len(segments)
    return [sum(int(pkt["size"]) for pkt in json.loads(b)["packets"]) for b in blocks]


def read(filename):
    with (HERE / filename).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", type=Path, help="Saída de executar.sh")
    parser.add_argument("--image", default="tcc-capacity-rtmp-server-nginx", help="Imagem com ffprobe")
    args = parser.parse_args()
    data = read("verificacao-cadencia-imagens.csv")
    samples = read("bitrate-ffprobe.csv")
    assert len(data) == 100
    for name in ("nginx", "srs"):
        rows = [r for r in data if r["image"] == name]
        assert [int(r["cycle"]) for r in rows] == list(range(1, 51))
        directory = args.media.resolve() / name / "v1" if args.media else HERE / name
        lines = (directory / "playlist.m3u8").read_text().splitlines()
        durations = [Decimal(line.split(":")[1].split(",")[0]) for line in lines if line.startswith("#EXTINF:")][:50]
        assert len(durations) == 50
        if args.media:
            segments = [s for s in lines if s.endswith(".ts")][:50]
            assert len(segments) == 50
            sizes = probe(args.media.resolve(), name, segments, args.image)
        else:
            sizes = [int(r["video_bytes"]) for r in rows]
            for i, (r, duration) in enumerate(zip(rows, durations), 1):
                assert duration == Decimal(r["extinf_s"])
                assert sum(durations[:i]) == Decimal(r["cumulative_s"])
                assert 0 < sizes[i-1] <= int(r["ts_bytes"])
                if i <= 49:
                    deadline = Decimal("6.08") * i
                    assert deadline == Decimal(r["scheduled_deadline_s"])
                    assert deadline - sum(durations[:i]) == Decimal(r["deadline_minus_media_s"])
        print(name, "duração acumulada (s) nos ciclos 48, 49 e 50:", *(sum(durations[:i]) for i in (48, 49, 50)))
        for start in (0, 40):
            rate = sum(sizes[start:]) * 8 / sum(durations[start:]) / 1000
            print(f"  Arquivo, segmentos {start+1} a 50: {rate:.1f} kbps de vídeo")
        live = [float(r["video_kbps"]) for r in samples if r["server"] == name and r["transcoder"] == "ffmpeg"]
        print(f"  Ao vivo, {len(live)} amostras originais: {mean(live):.1f} kbps de vídeo")


if __name__ == "__main__":
    main()
