#!/bin/sh
# cap.sh <frames> <prefix>: writes <prefix>.raw (720 row-brightness bytes per frame) and <prefix>.pts (kernel timestamp per frame)
ffmpeg -hide_banner -loglevel info -y -f v4l2 -input_format mjpeg -video_size 1280x720 -framerate 30 -i /dev/video4 \
  -frames:v "$1" -fps_mode passthrough -copyts -flush_packets 1 \
  -vf "showinfo,crop=180:720:840:0,format=gray,scale=1:720:flags=area" -f rawvideo -pix_fmt gray "$2.raw" 2>&1 \
  | sed -n 's/.*pts_time:\([0-9.]*\).*/\1/p' > "$2.pts"
