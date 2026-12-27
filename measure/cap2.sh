#!/bin/sh
# cap2.sh <frames> <prefix>: like cap.sh, but keeps 64 column bands per row (<prefix>.wide) so the keyboard can be anywhere in view
ffmpeg -hide_banner -loglevel info -y -f v4l2 -input_format mjpeg -video_size 1280x720 -framerate 30 -i /dev/video4 \
  -frames:v "$1" -fps_mode passthrough -copyts -flush_packets 1 \
  -vf "showinfo,format=gray,scale=64:720:flags=area" -f rawvideo -pix_fmt gray "$2.wide" 2>&1 \
  | sed -n 's/.*pts_time:\([0-9.]*\).*/\1/p' > "$2.pts"
