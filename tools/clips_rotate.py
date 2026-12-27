"""clips の古い切り出しを自動で消す（MUSE_TASK:037・プロデューサー承認 12/28）。

  .venv/bin/python -m tools.clips_rotate           # 直近 2 日分（今日と昨日・JST）だけ残して消す
  .venv/bin/python -m tools.clips_rotate --dry-run # 消す対象を数えるだけ

- 対象は data/broadcast/clips の直下の *.mp4 / *.json だけ。season_rec（総集編の素材）・shorts・rec には触らない
- 日付は更新時刻（JST）。KEEP_DAYS=2 は今日と昨日
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIPS = ROOT / "data/broadcast/clips"
JST = dt.timezone(dt.timedelta(hours=9))
KEEP_DAYS = 2
SUFFIXES = {".mp4", ".json"}


def rotate(clips: Path = CLIPS, now: dt.datetime | None = None, dry_run: bool = False) -> tuple[int, int]:
    """(消した件数, 消したバイト数) を返す。"""
    if not clips.is_dir():
        return 0, 0
    today = (now or dt.datetime.now(JST)).astimezone(JST).date()
    cutoff = today - dt.timedelta(days=KEEP_DAYS - 1)
    n = size = 0
    for p in clips.iterdir():
        if not p.is_file() or p.suffix not in SUFFIXES:
            continue
        st = p.stat()
        if dt.datetime.fromtimestamp(st.st_mtime, JST).date() >= cutoff:
            continue
        if not dry_run:
            try:
                p.unlink()
            except OSError as e:
                print(f"消せない: {p.name}: {e}", file=sys.stderr)
                continue
        n += 1
        size += st.st_size
    return n, size


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    n, size = rotate(dry_run=dry)
    print(f"clips ローテーション{'（試走）' if dry else ''}: {n} 件 {size / 1e6:.0f}MB")
