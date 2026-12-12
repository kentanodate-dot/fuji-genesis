"""全テストの一括実行（モジュールごとに別のプロセスで順に回し、件数と結果を合計する）。
1 つのプロセスで全部回すと、各テストのクラスの準備（大きな世界）が最後まで解放されずメモリが足りなくなるため。
  .venv/bin/python -m tools.run_all_tests [--out 結果.json]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    mods = sorted(p.stem for p in (ROOT / "tests").glob("test_*.py"))
    t0, rows = time.time(), []
    for m in mods:
        t = time.time()
        r = subprocess.run([sys.executable, "-m", "unittest", f"tests.{m}"], cwd=ROOT, capture_output=True, text=True)
        err = r.stderr
        ran = int((re.search(r"^Ran (\d+) test", err, re.M) or [0, 0])[1])
        skipped = int((re.search(r"skipped=(\d+)", err) or [0, 0])[1])
        fails = re.findall(r"^(?:FAIL|ERROR): (\S+)", err, re.M)
        ok = r.returncode == 0
        rows.append({"module": m, "ran": ran, "ok": ok, "skipped": skipped, "failed": fails, "sec": round(time.time() - t)})
        print(f"{m}: {ran} 件 {'OK' if ok else 'NG ' + ', '.join(fails) or 'NG（終了コード ' + str(r.returncode) + '）'} {rows[-1]['sec']} 秒", flush=True)
        if not ok:
            print(err[-3000:], flush=True)
    total = sum(x["ran"] for x in rows)
    bad = [x for x in rows if not x["ok"]]
    res = {"modules": len(rows), "ran": total, "skipped": sum(x["skipped"] for x in rows), "failed_modules": [x["module"] for x in bad],
           "sec": round(time.time() - t0), "rows": rows}
    print(f"合計 {total} 件・{len(rows)} モジュール・失敗 {len(bad)} モジュール・skip {res['skipped']}・{res['sec']} 秒", flush=True)
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
