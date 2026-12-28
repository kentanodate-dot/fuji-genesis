#!/bin/bash
# ひまりの処理（実況）だけを新しい版に入れ替える（配信は止めない）。12/29 自動の作業でも使えるように用意。
# - 動いているひまり（配信の処理が起こしたもの・前に入れ替えたもの）を全部止めてから、1 つだけ起こす（二重に話さない）
# - 鍵は ~/.config/td-stream/secret.env から systemd の EnvironmentFile で渡す（表示しない）
# - 配信の処理（fuji-live）が次に再起動すると、配信の処理が自分でひまりを起こし、ここで起こした単位は止める（tools/golive.py）
set -u
ROOT=/home/ubuntu/services/fuji-genesis
cd "$ROOT" || exit 1
systemctl --user stop 'fuji-himari-*' 2>/dev/null
for p in $(pgrep -f "[t]ools\.himari_loop"); do kill "$p"; done
for i in $(seq 1 20); do pgrep -f "[t]ools\.himari_loop" >/dev/null || break; sleep 0.5; done
if pgrep -f "[t]ools\.himari_loop" >/dev/null; then echo "止まらなかった"; exit 2; fi
U="fuji-himari-$(date +%m%d%H%M%S)"
systemd-run --user -q --unit "$U" --working-directory="$ROOT" -p EnvironmentFile="$HOME/.config/td-stream/secret.env" \
  -E FG_HIMARI_REAL=1 -E PYTHONPATH="$ROOT" -p MemoryMax=1500M \
  "$ROOT/.venv/bin/python" -m tools.himari_loop --live "$ROOT/data/broadcast/live/seed4" --port 8840 --out "$ROOT/data/broadcast/himari" --real || exit 3
sleep 3
echo "入れ替えた: $U（動いているひまり $(pgrep -fc '[t]ools\.himari_loop') つ）"
