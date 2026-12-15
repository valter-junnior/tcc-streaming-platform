"""Run one local RTMP/HLS capacity scenario and keep raw evidence private."""

import argparse
import fcntl
import hashlib
import json
import os
import signal
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen
from uuid import uuid4


SCRIPT = Path(__file__).resolve().parent
APP = SCRIPT.parent
PUBLISHER_IMAGE = "jrottenberg/ffmpeg:6.0-alpine"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def timely_read(url):
    with urlopen(url, timeout=3) as response:
        return response.read(256 * 1024).decode()


def wait_for(label, probe, timeout):
    expires = time.monotonic() + timeout
    while time.monotonic() < expires:
        try:
            if probe():
                return
        except (URLError, OSError, HTTPException, ValueError):
            pass
        time.sleep(2)
    raise RuntimeError(f"Timeout aguardando {label}")


def rtmp_accepting_connections(container, port):
    result = subprocess.run(["docker", "exec", container, "nc", "-z", "-w", "2", "127.0.0.1", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    return result.returncode == 0


def ready_variants(master):
    body = timely_read(master)
    variants = [line for line in body.splitlines() if line and not line.startswith("#")]
    if not body.startswith("#EXTM3U") or len(variants) != 4:
        return False
    for variant in variants:
        url = urljoin(master, variant)
        playlist = timely_read(url)
        segments = [line for line in playlist.splitlines() if line and not line.startswith("#")]
        if not playlist.startswith("#EXTM3U") or len(segments) < 2:
            return False
        with urlopen(urljoin(url, segments[-1]), timeout=3) as response:
            if response.status != 200 or not response.read(1):
                return False
    return True


def publisher_ready(master, publishers):
    if any(process.poll() is not None for _, process in publishers):
        raise RuntimeError("Publicador encerrou durante a preparação")
    return ready_variants(master)


def sample_resources(destination, containers, stop):
    with destination.open("w", encoding="utf-8") as output:
        while not stop.is_set():
            try:
                result = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}", *containers],
                                        capture_output=True, text=True, timeout=8, check=True)
                sample = {"timestamp": now(), "containers": [json.loads(line) for line in result.stdout.splitlines()]}
            except (subprocess.SubprocessError, ValueError, OSError) as error:
                sample = {"timestamp": now(), "error": type(error).__name__}
            print(json.dumps(sample), file=output, flush=True)
            stop.wait(2)


def capture_media_environment(container, server):
    server_command = {
        "nginx": ("/usr/local/nginx/sbin/nginx", "-v"),
        "srs": ("/usr/local/srs/objs/srs", "-v"),
    }
    versions = {}
    for name, command in (
        ("server", server_command[server]),
        ("ffmpeg", ("ffmpeg", "-version")),
        ("gstreamer", ("gst-launch-1.0", "--version")),
    ):
        result = subprocess.run(["docker", "exec", container, *command],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=15)
        versions[name] = {"exitCode": result.returncode, "output": result.stdout.strip()}
    image_id = subprocess.check_output(
        ["docker", "inspect", "--format", "{{.Image}}", container], text=True, timeout=15
    ).strip()
    docker_limits = subprocess.check_output(
        ["docker", "info", "--format", "{{.NCPU}} {{.MemTotal}}"], text=True, timeout=15
    ).split()
    return {"imageId": image_id, "versions": versions,
            "dockerLogicalCpus": int(docker_limits[0]), "dockerMemoryBytes": int(docker_limits[1])}


def latest_segments(directory):
    variants = {}
    for playlist in sorted(directory.glob("v*/playlist.m3u8")):
        try:
            lines = playlist.read_text().splitlines()
        except FileNotFoundError:
            continue
        segments = [line for line in lines if line and not line.startswith("#")]
        if lines and lines[0] == "#EXTM3U" and segments:
            variants[playlist.parent.name] = segments[-1]
    return variants


def measure_variant_bitrates(directory):
    variants = {}
    for playlist in sorted(directory.glob("v*/playlist.m3u8")):
        try:
            lines = playlist.read_text().splitlines()
            samples = []
            for index, line in enumerate(lines[:-1]):
                if not line.startswith("#EXTINF:"):
                    continue
                duration = float(line.removeprefix("#EXTINF:").split(",", 1)[0])
                filename = Path(lines[index + 1].strip())
                if duration <= 0 or len(filename.parts) != 1 or filename.suffix != ".ts":
                    continue
                samples.append((duration, (playlist.parent / filename).stat().st_size))
        except (FileNotFoundError, ValueError):
            continue
        seconds = sum(duration for duration, _ in samples)
        if seconds:
            size = sum(size for _, size in samples)
            variants[playlist.parent.name] = {"segments": len(samples), "durationSeconds": seconds,
                                               "minSegmentSeconds": min(duration for duration, _ in samples),
                                               "maxSegmentSeconds": max(duration for duration, _ in samples),
                                               "bytes": size, "aggregateKbps": size * 8 / seconds / 1000}
    return variants


def observe_baseline(args, out, directories, publishers):
    started = time.monotonic()
    deadline = started + args.duration
    first = None
    with (out / "progress.ndjson").open("w") as progress:
        while True:
            snapshots = {live: latest_segments(path) for live, path in directories.items()}
            if first is None:
                first = snapshots
            alive = all(process.poll() is None for _, process in publishers)
            elapsed = time.monotonic() - started
            print(json.dumps({"phase": "baseline", "timestamp": now(), "elapsedSeconds": elapsed,
                              "viewers": 0, "publishersActive": alive, "variants": snapshots}),
                  file=progress, flush=True)
            if not alive or elapsed >= args.duration:
                break
            time.sleep(max(0, min(args.progress, deadline - time.monotonic())))

    variants_advanced = {
        live: len(first[live]) == len(last) == 4
        and first[live].keys() == last.keys()
        and all(first[live][variant] != segment for variant, segment in last.items())
        for live, last in snapshots.items()
    }
    return {"measurementSeconds": elapsed, "baselineVariantsAdvanced": variants_advanced,
            "baselineCompleted": alive and elapsed >= args.duration}


def run(args):
    subprocess.run(["python3", str(SCRIPT / "prepare-capacity.py")], check=True)
    run_id = datetime.now().strftime("bench-capacity-%Y%m%d-%H%M%S-") + uuid4().hex[:6]
    out = SCRIPT / "results" / run_id
    out.mkdir(mode=0o700, parents=True)
    print(f"{run_id} | {out}", flush=True)
    service = f"rtmp-server-{args.server}"
    env = dict(os.environ, COMPOSE_PROFILES=args.server, TRANSCODER=args.transcoder)
    compose = ["docker", "compose", "-p", "tcc-capacity"]
    settings = json.loads(subprocess.check_output([*compose, "config", "--format", "json"], cwd=APP, env=env))
    backend = settings["services"]["streaming-platform"]
    rtmp = settings["services"][service]
    baseline = sum(args.viewers) == 0
    hls_root = Path(rtmp["environment"]["HLS_PATH"])
    volume = next((volume for volume in rtmp["volumes"]
                   if volume["type"] == "bind" and hls_root.is_relative_to(volume["target"])), None)
    if volume is None:
        raise RuntimeError("A coleta de segmentos exige um diretório HLS montado no host")
    hls_directory = Path(volume["source"]) / hls_root.relative_to(volume["target"])
    base = f"http://127.0.0.1:{backend['ports'][0]['published']}"
    ports = {int(port["target"]): port["published"] for port in rtmp["ports"]}
    internal_rtmp = int(rtmp["environment"]["RTMP_PORT"])
    external_hls = ports[int(rtmp["environment"]["HLS_HTTP_PORT"])]
    net = settings["networks"]["streaming-network"]["name"]
    metadata = {
        "runId": run_id, "startedAt": now(), "server": args.server, "transcoder": args.transcoder,
        "mode": "baseline" if baseline else args.mode, "viewersPerLive": args.viewers, "durationSeconds": args.duration,
        "rampSeconds": args.ramp, "segmentSeconds": args.segment_seconds, "block": args.block,
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=APP, text=True).strip(),
        "sha256": {name: hashlib.sha256((SCRIPT / name).read_bytes()).hexdigest()
                   for name in ("run-capacity.py", "hls-load.mjs", "hls-player.mjs")},
    }
    (out / "scenario.json").write_text(json.dumps(metadata, indent=2) + "\n")
    publishers = []
    generator = None
    stop = threading.Event()
    sampler = None
    stage = "compose"
    outcome = "failed"
    try:
        with (out / "compose.log").open("w") as log:
            print(f"{run_id} | preparando o Compose", flush=True)
            build_option = "--no-build" if args.no_build else "--build"
            subprocess.run([*compose, "up", "-d", build_option, "postgres", "rabbitmq", "streaming-platform", service],
                           cwd=APP, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        stage = "media-environment"
        container = rtmp["container_name"]
        metadata["mediaEnvironment"] = capture_media_environment(container, args.server)
        stage = "backend"
        wait_for("backend UP", lambda: json.loads(timely_read(f"{base}/actuator/health")).get("status") == "UP", 240)
        stage = "rtmp-readiness"
        wait_for("porta RTMP no contêiner", lambda: rtmp_accepting_connections(container, internal_rtmp), 150)
        streams = []
        directories = {}
        with (out / "publishers.log").open("w") as log:
            for index, viewers in enumerate(args.viewers, start=1):
                live = f"live-{index}"
                stage = f"publication-{live}"
                payload = {"title": f"{run_id} {live}", "description": "Benchmark HLS",
                           "ownerId": str(uuid4())}
                request = Request(f"{base}/api/streams", json.dumps(payload).encode(),
                                  {"Content-Type": "application/json"})
                with urlopen(request, timeout=10) as response:
                    key = json.load(response)["streamKey"]
                if not isinstance(key, str) or not key or any(char not in "-_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" for char in key):
                    raise RuntimeError("Chave RTMP inesperada")
                name = f"{run_id}-pub-{index}"
                process = subprocess.Popen([
                    "docker", "run", "--rm", "--name", name, "--network", net, PUBLISHER_IMAGE,
                    "-hide_banner", "-loglevel", "error", "-re", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30",
                    "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=44100",
                    "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "44100", "-ac", "2", "-f", "flv",
                    f"rtmp://{service}:{internal_rtmp}/live/{key}",
                ], stdout=log, stderr=subprocess.STDOUT)
                publishers.append((name, process))
                streams.append({"id": live, "viewers": viewers,
                                "master": f"http://127.0.0.1:{external_hls}/hls/{key}/master.m3u8"})
                directories[live] = hls_directory / key

            stage = "hls-readiness"
            for stream in streams:
                wait_for(stream["id"], lambda: publisher_ready(stream["master"], publishers), 150)
            if any(process.poll() is not None for _, process in publishers):
                raise RuntimeError("Publicador encerrou durante a preparação")

            stage = "measurement"
            print(f"{run_id} | resultados em {out / 'progress.ndjson'}", flush=True)
            restart_before = subprocess.check_output(["docker", "inspect", "-f", "{{.RestartCount}}", container], text=True).strip()
            sampler = threading.Thread(target=sample_resources,
                                       args=(out / "resources.ndjson", [container, *(name for name, _ in publishers)], stop))
            sampler.start()
            if baseline:
                time.sleep(args.ramp)
                metadata["measurementStartedAt"] = now()
                metadata.update(observe_baseline(args, out, directories, publishers))
                metadata["measurementFinishedAt"] = now()
            else:
                config = {"mode": args.mode, "durationSeconds": args.duration, "rampSeconds": args.ramp,
                          "progressSeconds": args.progress, "height": 720, "segmentSeconds": args.segment_seconds,
                          "streams": streams}
                if args.playwright:
                    config["player"] = {"playwright": args.playwright, "chrome": str(args.chrome.resolve()),
                                        "hlsScript": str(args.hls_script.resolve())}
                    if args.capture_player:
                        config["player"]["captureDirectory"] = str(out)
                with tempfile.NamedTemporaryFile(mode="w", suffix=".json", dir=out) as private:
                    json.dump(config, private)
                    private.flush()
                    with (out / "progress.ndjson").open("w") as progress:
                        generator = subprocess.Popen(["node", str(SCRIPT / "hls-load.mjs"), private.name, str(out / "load")],
                                                     stdout=progress, stderr=subprocess.STDOUT)
                        if generator.wait(timeout=args.ramp + args.duration + 120) != 0:
                            raise RuntimeError("Gerador falhou. Consulte progress.ndjson")
            restart_after = subprocess.check_output(["docker", "inspect", "-f", "{{.RestartCount}}", container], text=True).strip()
            metadata.update(restartsBefore=int(restart_before), restartsAfter=int(restart_after),
                            publishersActiveAtEnd=all(process.poll() is None for _, process in publishers),
                            finalPlaylistBitrates={live: measure_variant_bitrates(path)
                                                   for live, path in directories.items()})
            outcome = "collected"
    finally:
        stop.set()
        if sampler:
            sampler.join()
        cleanup_errors = []
        if generator and generator.poll() is None:
            generator.terminate()
            try:
                generator.wait(timeout=10)
            except subprocess.TimeoutExpired:
                generator.kill()
                generator.wait()
        for name, process in publishers:
            try:
                if process.poll() is None:
                    subprocess.run(["docker", "stop", "-t", "4", name], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, check=True, timeout=10)
                    process.wait(timeout=10)
            except (subprocess.SubprocessError, OSError):
                cleanup_errors.append(name)
        with (out / "compose.log").open("a") as log:
            try:
                subprocess.run([*compose, "logs", "--no-color", "--tail", "150"], cwd=APP, env=env,
                               stdout=log, stderr=subprocess.STDOUT, check=False, timeout=20)
            except (subprocess.SubprocessError, OSError):
                pass
            try:
                subprocess.run([*compose, "down"], cwd=APP, env=env, stdout=log, stderr=subprocess.STDOUT,
                               check=True, timeout=60)
            except (subprocess.SubprocessError, OSError):
                cleanup_errors.append("compose")
        metadata.update(outcome=outcome, lastStage=stage, finishedAt=now(), cleanupErrors=cleanup_errors)
        (out / "scenario.json").write_text(json.dumps(metadata, indent=2) + "\n")
        if cleanup_errors:
            print(f"{run_id} | limpeza requer verificação: {', '.join(cleanup_errors)}", flush=True)


def interrupt_run(signum, frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, choices=("nginx", "srs"))
    parser.add_argument("--transcoder", required=True, choices=("ffmpeg", "gstreamer"))
    parser.add_argument("--viewers", required=True, type=int, nargs="+", help="Número de viewers por live")
    parser.add_argument("--block", type=int)
    parser.add_argument("--duration", type=int, default=300)
    parser.add_argument("--ramp", type=int, default=15)
    parser.add_argument("--progress", type=int, default=30)
    parser.add_argument("--mode", default="playback", choices=("calibration", "playback"))
    parser.add_argument("--segment-seconds", type=float, default=6)
    parser.add_argument("--no-build", action="store_true", help="Reuse a imagem de mídia já validada")
    parser.add_argument("--playwright", help="Módulo Playwright, pelo nome ou pelo caminho absoluto")
    parser.add_argument("--capture-player", action="store_true", help="Captura o quadro do player ao fim do piloto")
    parser.add_argument("--chrome", type=Path, default=Path("/usr/bin/google-chrome"))
    parser.add_argument("--hls-script", type=Path, default=APP / "frontend/node_modules/hls.js/dist/hls.min.js")
    args = parser.parse_args()
    audience = sum(args.viewers)
    if (len(args.viewers) not in (1, 2, 4) or min(args.viewers) < 0 or audience > 1000
            or (audience > 0 and min(args.viewers) == 0)):
        parser.error("Use 1, 2 ou 4 lives com zero em todas ou pelo menos um espectador por live, até 1.000 no total")
    if audience == 0 and args.mode == "calibration":
        parser.error("A calibração exige espectadores")
    if not (1 <= args.duration <= 3600 and 1 <= args.ramp <= 600 and 1 <= args.progress <= 300
            and 0.1 <= args.segment_seconds <= 30):
        parser.error("Duração, rampa, intervalo de progresso ou cadência inválidos")
    if args.playwright and (args.mode != "playback" or min(args.viewers) < 2
                            or not args.chrome.is_file() or not args.hls_script.is_file()):
        parser.error("O player exige modo playback, dois espectadores por live, Chrome e hls.js instalados")
    if args.capture_player and not args.playwright:
        parser.error("--capture-player exige --playwright")
    signal.signal(signal.SIGTERM, interrupt_run)
    try:
        with (APP / ".env").open() as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError("Outra rodada usa este checkout") from error
            run(args)
    except (subprocess.SubprocessError, OSError, KeyError, ValueError, RuntimeError, KeyboardInterrupt) as error:
        print(f"Rodada interrompida: {error if isinstance(error, RuntimeError) else type(error).__name__}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
