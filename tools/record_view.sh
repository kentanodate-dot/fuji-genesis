#!/usr/bin/env bash
# 観戦画面の録画と負荷の測定（ファイルに保存するだけ。配信はしない）
#   tools/record_view.sh 1280 720 30 60 /tmp/fg_view_720.mp4
# 仮想画面（Xvfb）に Chromium で観戦画面（http://127.0.0.1:8830/）を開き、FFmpeg で録画する。
# 1 秒ごとに Chromium（全プロセス）・FFmpeg の CPU（ps の値。1 コア = 100%）を記録し、最後に平均を出す。
set -u
W=${1:-1280}; H=${2:-720}; FPS=${3:-30}; SECS=${4:-60}; OUT=${5:-/tmp/fg_view.mp4}
DISP=:93
CHROME=$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux64/chrome | head -1)
PROF=$(mktemp -d /tmp/fg_chrome.XXXX)
Xvfb $DISP -screen 0 "${W}x${H}x24" -nolisten tcp >/dev/null 2>&1 &
XPID=$!
sleep 1
DISPLAY=$DISP "$CHROME" --no-sandbox --kiosk --window-size="$W,$H" --window-position=0,0 --user-data-dir="$PROF" \
  --disable-dev-shm-usage --no-first-run --enable-unsafe-swiftshader --test-type --disable-infobars --lang=ja --disable-translate --disable-features=Translate,TranslateUI http://127.0.0.1:8830/ >/dev/null 2>&1 &
CPID=$!
sleep 6
ffmpeg -v error -y -f x11grab -draw_mouse 0 -framerate "$FPS" -video_size "${W}x${H}" -i "$DISP" -t "$SECS" \
  -c:v libx264 -preset veryfast -pix_fmt yuv420p -r "$FPS" "$OUT" &
FPID=$!
LOG=$(mktemp /tmp/fg_cpu.XXXX)
while kill -0 $FPID 2>/dev/null; do
  c=$(ps -eo %cpu=,args= | grep -F -- "$PROF" | grep -v grep | awk '{s+=$1} END {print s+0}')   # Chromium の全プロセス（描画・GPU 代わりも）
  f=$(ps -o %cpu= -p $FPID | awk '{print $1+0}')
  echo "$c $f" >> "$LOG"
  sleep 1
done
wait $FPID
kill $CPID $XPID 2>/dev/null
awk '{c+=$1; f+=$2; n++} END {printf "{\"chrome_cpu_pct\": %.1f, \"ffmpeg_cpu_pct\": %.1f, \"samples\": %d}\n", c/n, f/n, n}' "$LOG"
ffprobe -v error -count_frames -select_streams v:0 -show_entries stream=nb_read_frames,width,height -of json "$OUT" | tr -d '\n '; echo
rm -rf "$PROF" "$LOG"
