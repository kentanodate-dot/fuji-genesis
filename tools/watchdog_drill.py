"""録画の監視の障害注入の訓練（隔離。実際の Xvfb・Chromium・観戦画面のサーバー・本体で）。GPT_REVIEW:014-LONGRUN 4。
順に: 正常 → ページの強制終了 → 描画の停止（renderer を一時停止）→ 通信の停止（サーバーを一時停止）→ 正常な静止（本体の一時停止）
→ 復旧の失敗（Chromium が起きない）→ ディスク不足（空きを模擬）。それぞれ検知までと正常な描画に戻るまでの秒数を記録する。
  .venv/bin/python -m tools.watchdog_drill --checkpoint /tmp/fg_mature_80h.pkl.gz --out /tmp/fg_drill
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import time
from pathlib import Path

from tools import longrun as LR
from tools import watchdog as WD


def pids(run, kind):
    out = []
    for pid in WD.pids_matching(str(run.out / "chrome")):
        try:
            if f"--type={kind}" in Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace"):
                out.append(pid)
        except OSError:
            pass
    return out


def phase(run, name, inject, until_s=150, undo=None, undo_after_s=None, expect_problem=True):
    """inject のあと、検知と復帰（正常な描画）までの時間を測る。"""
    ev0 = len(run.rec.events)
    t0 = time.time()
    inject()
    run.note(f"訓練: {name}")
    detect = back = None
    undone = False
    while time.time() - t0 < until_s:
        run.watch()
        if undo and not undone and undo_after_s is not None and time.time() - t0 >= undo_after_s:
            undo(); undone = True
        evs = run.rec.events[ev0:]
        if detect is None and any(e["kind"] == "検知" for e in evs):
            detect = round(time.time() - t0, 1)
        if detect is not None and back is None and any(e["kind"] == "復帰" for e in evs):
            back = round(time.time() - t0, 1)
            break
        if not expect_problem and time.time() - t0 >= until_s - 5:
            break
        time.sleep(LR.WATCH_S)
    if undo and not undone:
        undo()
    acts = [e.get("what") for e in run.rec.events[ev0:] if e["kind"] == "操作"]
    res = {"phase": name, "detect_s": detect, "recover_s": back, "actions": acts, "state": run.last_view["state"] if run.last_view else None,
           "alerts": [e.get("msg") for e in run.rec.events[ev0:] if e["kind"] == "通知"]}
    run.note(f"訓練の結果: {json.dumps(res, ensure_ascii=False)}")
    return res


def settle(run, secs=40):
    t0 = time.time()
    while time.time() - t0 < secs:
        run.watch()
        time.sleep(LR.WATCH_S)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--out", required=True)
    a0 = ap.parse_args()
    shutil.rmtree(a0.out, ignore_errors=True)
    a = argparse.Namespace(checkpoint=a0.checkpoint, out=a0.out, seed=4, hours=1, kill_after_h=99, page_crash_at_h=[], month_cross_h=99,
                           min_free_gb=5, display=":95", port=8835, debug_port=9225, chrome=None, fake_free_gb=None)
    run = LR.Run(a)
    res = []
    try:
        run.start_live()
        time.sleep(20)
        run.start("viewer", [LR.PY, "viewer/serve.py", "--data", str(run.live_dir), "--port", str(run.port)])
        time.sleep(2)
        run.start_xvfb()
        run.start_chrome()
        time.sleep(8)
        run.start_ffmpeg()
        settle(run, 60)
        res.append(phase(run, "正常（何もしない）", lambda: None, until_s=60, expect_problem=False))
        res.append(phase(run, "ページの強制終了", lambda: [os.kill(p, signal.SIGKILL) for p in pids(run, "renderer")]))
        settle(run)
        stopped = []
        res.append(phase(run, "描画の停止（renderer の一時停止）", lambda: stopped.extend(pids(run, "renderer")) or [os.kill(p, signal.SIGSTOP) for p in stopped],
                         undo=lambda: [os.kill(p, signal.SIGCONT) for p in stopped if Path(f"/proc/{p}").exists()]))
        settle(run)
        srv = run.procs["viewer"].pid
        res.append(phase(run, "通信の停止（サーバーの一時停止 90 秒）", lambda: os.kill(srv, signal.SIGSTOP), until_s=240,
                         undo=lambda: os.kill(srv, signal.SIGCONT), undo_after_s=90))
        settle(run)
        ctl = run.live_dir / "control.json"
        res.append(phase(run, "正常な静止（本体の一時停止）", lambda: ctl.write_text(json.dumps({"pause": True})), until_s=90, expect_problem=False,
                         undo=lambda: ctl.write_text(json.dumps({"pause": False}))))
        settle(run)
        run.rec.max_per_hour, run.rec.backoff0, run.rec.backoff = len(run.rec.attempts) + 3, 5.0, 5.0
        real = run.a.chrome
        def fail():
            run.a.chrome = "/bin/false"
            run.stop("chrome")
        def fix():
            run.a.chrome = real
        res.append(phase(run, "復旧の失敗（Chromium が起きない）", fail, until_s=150))
        fix()
        run.rec.gave_up = False
        run.rec.max_per_hour = 99
        run.restart_chrome()
        settle(run, 60)
        a.fake_free_gb = 4.0
        res.append(phase(run, "ディスクの空きが少ない（模擬 4GB）", lambda: None, until_s=20, expect_problem=False))
        a.fake_free_gb = 0.5
        res.append(phase(run, "ディスクの空きが危険（模擬 0.5GB）", lambda: None, until_s=20, expect_problem=False))
        res[-1]["recording_after"] = run.recording
    finally:
        for name in list(run.procs):
            run.stop(name)
        (Path(a.out) / "drill.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
