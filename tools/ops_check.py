"""1 時間ごとの点検（Rule 5・12/25）: 枠の切替の予約・送出・ディスクを確かめ、切替の予約が抜けていれば入れ直す。

  .venv/bin/python -m tools.ops_check

- 予約（fuji-yt-rotate* のタイマー）が無い・今の枠の 12 時間の上限より後にしか無い → 上限の 30 分前（過ぎていれば 5 分後）に予約し直す
- 送出（RTMP 1935 番）がつながっていない・fuji-live が止まっている・ディスクの空きが 8GB 未満 → 記録して Issue #16 に知らせる
- 記録は data/broadcast/ops_check.log。何か直した・おかしい時だけ Issue に書く（同じ知らせは 6 時間に 1 回）
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/broadcast"
LOG = OUT / "ops_check.log"
STATE = OUT / "ops_check_state.json"
LIMIT_H, MARGIN_H = 12.0, 0.5


def log(msg: str):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    print(msg)


def rotate_timers() -> list[dt.datetime]:
    """これから動く切替のタイマーの時刻。"""
    out = subprocess.run(["systemctl", "--user", "list-timers", "--all", "--plain", "--no-legend"], capture_output=True, text=True).stdout
    times = []
    for ln in out.splitlines():
        if "fuji-yt-rotate" not in ln:
            continue
        parts = ln.split()
        if len(parts) >= 3 and parts[0] not in ("-", "n/a"):
            try:
                times.append(dt.datetime.strptime(f"{parts[1]} {parts[2]}", "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                pass
    return times


def part_start() -> dt.datetime | None:
    try:
        cur = json.loads((OUT / "yt_parts.json").read_text(encoding="utf-8"))["parts"][-1]
        sw = cur.get("start_wall")
        return dt.datetime.fromisoformat(sw.replace("Z", "+00:00")).astimezone().replace(tzinfo=None) if sw else None
    except (OSError, ValueError, KeyError, IndexError):
        return None


def notify(key: str, text: str, st: dict):
    now = dt.datetime.now().timestamp()
    if now - st.get(key, 0) < 6 * 3600:
        return
    st[key] = now
    subprocess.run(["gh", "issue", "comment", "16", "--repo", "kentanodate-dot/fuji-genesis", "--body", f"## 自動点検（tools/ops_check.py）\n{text}"],
                   capture_output=True, text=True, cwd=ROOT)


def main():
    st = json.loads(STATE.read_text()) if STATE.exists() else {}
    now = dt.datetime.now()
    problems = []
    start = part_start()
    timers = rotate_timers()
    if start:
        deadline = start + dt.timedelta(hours=LIMIT_H)
        good = [t for t in timers if t <= deadline]
        if not good:
            want = max(now + dt.timedelta(minutes=5), deadline - dt.timedelta(hours=MARGIN_H))
            from tools.yt_rotate import schedule_next
            schedule_next((want - now).total_seconds() / 3600)
            msg = f"切替の予約が無かった（今の枠は {start:%m/%d %H:%M} 開始・上限 {deadline:%m/%d %H:%M}）→ {want:%m/%d %H:%M} に予約した"
            log(msg)
            notify("rotate", msg, st)
        else:
            log(f"切替の予約 OK: {min(good):%m/%d %H:%M}（上限 {deadline:%m/%d %H:%M}）")
    else:
        problems.append("今の枠の開始時刻が分からない（yt_parts.json）")
    if subprocess.run(["systemctl", "--user", "is-active", "-q", "fuji-live"]).returncode != 0:
        problems.append("fuji-live が動いていない")
    ss = subprocess.run(["ss", "-tn", "state", "established", "( dport = :1935 )"], capture_output=True, text=True).stdout
    if len(ss.strip().splitlines()) < 2:
        problems.append("YouTube への送出（1935 番）がつながっていない")
    free = shutil.disk_usage(ROOT).free / 1e9
    if free < 8:
        problems.append(f"ディスクの空きが {free:.1f}GB（8GB 未満）")
    for p in problems:
        log("問題: " + p)
    if problems:
        notify("problems", "\n".join("- " + p for p in problems), st)
    else:
        log(f"点検 OK（送出・fuji-live・ディスク {free:.0f}GB）")
    STATE.write_text(json.dumps(st))


if __name__ == "__main__":
    main()
