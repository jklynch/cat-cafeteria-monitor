#!/usr/bin/env bash
set -euo pipefail

spool_dir=/run/media/jlynch/extradrive1/cat-cam/raw-${1:-frames}
mkdir -p -- "$spool_dir"
cd -- "$spool_dir"

# A timestamp identifies the run. Sequence numbers preserve frames delivered in bursts.
started_at=$(date -u +%Y-%m-%dT%H-%M-%S.%NZ)

# -hide_banner suppresses startup information
# -loglevel error shows errors and more severe messages
# -nostdin disables keyboard interaction
# -rtsp_transport tcp carries the camera stream over TCP
# -timeout 10000000 sets a 10-second TCP socket I/O timeout
# -i reads from CAT_CAM_URL
# -map 0:v:0 selects the first video stream from the first input
# -vf fps=1 produces one frame per second
# -c:v mjpeg encodes frames as JPEGs
# -q:v 2 sets a high quality level (lower values mean higher quality)
# -f image2 writes one file per frame
# -atomic_writing 1 writes each JPEG to a temporary file and renames it when complete
#  %09d pads the sequence number to nine digits after the run timestamp
exec ffmpeg -hide_banner -loglevel error -nostdin \
    -rtsp_transport tcp -timeout 10000000 -i "$CAT_CAM_URL" \
    -map 0:v:0 -vf fps=1 -c:v mjpeg -q:v 2 \
    -f image2 -atomic_writing 1 "${started_at}_%09d.jpg"
