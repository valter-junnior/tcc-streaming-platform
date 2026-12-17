ffmpeg -nostdin -hide_banner -loglevel info -i /data/input.flv \
        -filter_complex \
        "[v:0]split=4[v0][v1][v2][v3]; \
         [v0]scale=w=1920:h=1080[v0out]; \
         [v1]scale=w=1280:h=720[v1out]; \
         [v2]scale=w=854:h=480[v2out]; \
         [v3]scale=w=640:h=360[v3out]" \
        -map "[v0out]" -c:v:0 libx264 -b:v:0 5000k -maxrate:v:0 5350k -bufsize:v:0 7500k -preset fast -map a:0? -c:a:0 aac -b:a:0 128k \
        -map "[v1out]" -c:v:1 libx264 -b:v:1 2800k -maxrate:v:1 2996k -bufsize:v:1 4200k -preset fast -map a:0? -c:a:1 aac -b:a:1 128k \
        -map "[v2out]" -c:v:2 libx264 -b:v:2 1400k -maxrate:v:2 1498k -bufsize:v:2 2100k -preset fast -map a:0? -c:a:2 aac -b:a:2 96k \
        -map "[v3out]" -c:v:3 libx264 -b:v:3 800k  -maxrate:v:3 856k  -bufsize:v:3 1200k -preset fast -map a:0? -c:a:3 aac -b:a:3 96k \
        -g 48 -keyint_min 48 -sc_threshold 0 \
        -f hls \
        -hls_time ${SEGMENT_DURATION} \
        -hls_list_size ${PLAYLIST_LENGTH} \
        -hls_flags independent_segments \
        -master_pl_name master.m3u8 \
        -var_stream_map "v:0,a:0 v:1,a:1 v:2,a:2 v:3,a:3" \
        -hls_segment_filename "${OUTPUT_DIR}/v%v/segment_%03d.ts" \
        "${OUTPUT_DIR}/v%v/playlist.m3u8"
