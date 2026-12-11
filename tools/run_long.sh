#!/usr/bin/env bash
# 長期試験の実行（標準出力・標準エラー・終了コードを docs/runs/logs に残す）
#   tools/run_long.sh 120 1 2 3
set -u
cd "$(dirname "$0")/.."
mkdir -p docs/runs/logs
h=$1; shift
stamp=$(date +%Y%m%d-%H%M%S)
log=docs/runs/logs/run-$stamp-s$(echo "$@" | tr " " "_")
nice -n 10 .venv/bin/python -m sim.run --hours "$h" --seeds "$@" --out "docs/runs/sim-$stamp-s$(echo "$@" | tr " " "_").json" > "$log.out" 2> "$log.err"
code=$?
echo "$code" > "$log.code"
echo "終了コード $code（$log.out / $log.err）"
exit $code
