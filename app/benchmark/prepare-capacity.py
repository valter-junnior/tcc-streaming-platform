"""Print the capacity matrix or check the host without starting containers."""

import argparse
import csv
import json
import random
import re
import shutil
import subprocess
import sys
from itertools import product
from pathlib import Path


APP = Path(__file__).resolve().parents[1]
SERVERS = ("nginx", "srs")
TRANSCODERS = ("ffmpeg", "gstreamer")
AUDIENCES = (0, 300, 750, 1000)


def matrix(seed, repeats):
    treatments = list(product(SERVERS, TRANSCODERS, AUDIENCES))
    rng = random.Random(seed)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("block", "order", "server", "transcoder", "viewers", "lives"))
    for block in range(1, repeats + 1):
        order = treatments.copy()
        rng.shuffle(order)
        for index, (server, transcoder, viewers) in enumerate(order, start=1):
            writer.writerow((block, index, server, transcoder, viewers, 1))


def command(*args):
    return subprocess.run(args, cwd=APP, capture_output=True, text=True, check=True, timeout=20).stdout


def preflight():
    missing = [name for name in ("docker", "node", "ss") if shutil.which(name) is None]
    if missing:
        print("Comandos ausentes: " + ", ".join(missing))
        return 1

    version = command("node", "--version").strip()
    if int(version.removeprefix("v").split(".")[0]) < 20:
        print(f"Node 20 ou posterior é necessário. Versão atual: {version}.")
        return 1

    docker_info = json.loads(command("docker", "info", "--format", "{{json .}}"))
    print(f"Docker: {docker_info['NCPU']} CPUs lógicas, {docker_info['MemTotal'] / 2**30:.2f} GiB")
    print(f"Node: {version}")
    compose = json.loads(command("docker", "compose", "--profile", "nginx", "--profile", "srs",
                                 "config", "--format", "json"))
    specs = {
        (port["published"], name)
        for name, service in compose["services"].items()
        for port in service.get("ports", [])
        if "published" in port
    }
    listening = {
        line.split()[3].rsplit(":", 1)[-1]
        for line in command("ss", "-H", "-ltn").splitlines()
        if len(line.split()) >= 4
    }
    conflicts = sorted((port, name) for port, name in specs if str(port) in listening)
    for port, name in conflicts:
        print(f"Porta em uso: {port} ({name})")

    running = command("docker", "ps", "--filter", "status=running", "--format", "{{.Names}}").splitlines()
    if running:
        print(f"Contêineres ativos no Docker: {len(running)}. O ensaio requer um host dedicado.")
    limits = Path("/proc/self/limits")
    if limits.exists():
        match = re.search(r"^Max open files\s+(\S+)", limits.read_text(), re.MULTILINE)
        if match and match[1] != "unlimited" and int(match[1]) < 2048:
            print(f"Limite de descritores insuficiente para este gerador: {match[1]}")
            return 1
    if not conflicts and not running:
        print("Portas e isolamento dos contêineres verificados.")
    return 1 if conflicts or running else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", action="store_true", help="Imprime a ordem sorteada em CSV")
    parser.add_argument("--seed", type=int, default=20261209)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats deve ser positivo")
    if args.matrix:
        matrix(args.seed, args.repeats)
        return 0
    try:
        return preflight()
    except (KeyError, ValueError, OSError, subprocess.SubprocessError):
        print("Falha ao consultar Docker, Compose, Node ou portas locais.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
