"""毎週の点検（Rule 5・12/25）: テスト一式と配信画面の確かめを回し、結果を Issue #16 に報告する。本番の配信には触らない。

  .venv/bin/python -m tools.weekly_check

- テストは 2 組に分けて、優先度を下げ（Nice=19・CPU は 1 コア分まで）メモリ上限つきで実行（配信の fps を落とさない。12/28 nice が効いていなかったのを直した）
- 配信画面は tools/verify_viewer.py（試験用サーバー 8838）
- 結果は data/broadcast/weekly/<日付>.md と Issue #16
"""
from __future__ import annotations

import datetime as dt
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = sorted(p.stem for p in (ROOT / "tests").glob("test_*.py"))


def run_tests(mods: list[str]) -> tuple[str, list[str]]:
    r = subprocess.run(["systemd-run", "--user", "--wait", "--pipe", "-q", "-p", "MemoryMax=2500M", "-p", "Nice=19", "-p", "CPUQuota=100%", f"--working-directory={ROOT}",
                        "-E", f"PYTHONPATH={ROOT}", str(ROOT / ".venv/bin/python"), "-m", "unittest", *[f"tests.{m}" for m in mods]],
                       capture_output=True, text=True, timeout=6 * 3600)
    out = r.stdout + r.stderr
    ran = re.findall(r"^Ran \d+ tests.*$", out, re.M)
    fails = re.findall(r"^(?:FAIL|ERROR): (\S+) \((\S+)\)", out, re.M)
    return (ran[-1] if ran else "実行できなかった") + ("・OK" if re.search(r"^OK", out, re.M) else ""), [f"{b}.{a}" for a, b in fails]


def main():
    day = dt.datetime.now().strftime("%Y-%m-%d")
    half = len(TESTS) // 2
    a = run_tests(TESTS[:half])
    b = run_tests(TESTS[half:])
    v = subprocess.run(["nice", "-n", "19", str(Path.home() / "services/td-stream/.venv/bin/python"), "-I", str(ROOT / "tools/verify_viewer.py")],
                       capture_output=True, text=True, cwd=ROOT, timeout=600)
    vfail = [ln for ln in v.stdout.splitlines() if ln.startswith("FAIL")]
    vres = next((ln for ln in v.stdout.splitlines() if ln.startswith("結果")), "結果: 実行できなかった")
    fails = a[1] + b[1]
    body = (f"## 毎週の点検（{day}・tools/weekly_check.py）\n- テスト: {a[0]} ／ {b[0]}\n"
            + ("".join(f"  - 失敗: {f}\n" for f in fails[:20]) if fails else "  - 失敗なし\n")
            + f"- 配信画面の確かめ（tools/verify_viewer.py）: {vres}\n" + "".join(f"  - {x}\n" for x in vfail[:10]))
    rep = ROOT / "data/broadcast/weekly"
    rep.mkdir(parents=True, exist_ok=True)
    (rep / f"{day}.md").write_text(body, encoding="utf-8")
    subprocess.run(["gh", "issue", "comment", "16", "--repo", "kentanodate-dot/fuji-genesis", "--body", body], capture_output=True, cwd=ROOT)
    print(body)


if __name__ == "__main__":
    main()
