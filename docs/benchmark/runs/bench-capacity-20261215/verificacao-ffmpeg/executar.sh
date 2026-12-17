#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
w=$(mktemp -d "$HOME/tcc-cadencia.XXXXXX")
echo "Arquivos de saída em $w"
docker run --rm --network none -v "$w:/data" "${PUBLISHER_IMAGE:-jrottenberg/ffmpeg:6.0-alpine}" \
    -hide_banner -loglevel error -f lavfi -i testsrc=size=1280x720:rate=30 \
    -f lavfi -i sine=frequency=1000:sample_rate=44100 -t 306 -c:v libx264 \
    -preset veryfast -pix_fmt yuv420p -c:a aac -ar 44100 -ac 2 -f flv /data/input.flv
for name in nginx srs; do
    mkdir -p "$w/$name"/v{0,1,2,3}
    cp "$here/$name/comando.sh" "$w/$name/cmd"
    docker run --rm --network none -v "$w:/data" -e OUTPUT_DIR=/data/$name \
        -e SEGMENT_DURATION=6 -e PLAYLIST_LENGTH=0 --entrypoint sh \
        "tcc-capacity-rtmp-server-$name" -e "/data/$name/cmd" >"$w/$name/log" 2>&1
done
