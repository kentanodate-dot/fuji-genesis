"""シーズンの終わりの録画を残す（MUSE_TASK:026-4 の素材）。配信には触らない。

  .venv/bin/python -m tools.season_keep

- 録画（data/broadcast/rec/seg_*.mp4・10 分）は golive が直近の数本だけ残して消すので、消される前にハードリンクで
  data/broadcast/season_rec/S<期>/ へ残す（同じ中身なので、元が消えるまで容量は増えない）
- 残すのは終焉の場面の前後だけ: 予兆の始まり・災害・誕生が止まる時（L）・区切り（L+3h）。それぞれ前後の窓は WINDOWS
- 時刻は state.json の end（世界の時刻）を、今の state の t と wall から現実の時刻に直して決める（世界の時刻は現実と同じ速さ）
- 期が 2 つより古いフォルダは消す（容量の上限）。5 分ごとに fuji-season-keep.timer で動く
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/broadcast"
LIVE = OUT / "live/seed4"
KEEP = OUT / "season_rec"
SEG_S = 600
WINDOWS = {"omen_t": (-600, 1200), "strike_t": (-900, 2700), "end_t": (-1200, 1200), "cut_t": (-1800, 1200)}   # 秒（前, 後）
KEEP_SEASONS = 2


def marks() -> tuple[int, dict]:
    st = json.loads((LIVE / "state.json").read_text(encoding="utf-8"))
    e = st.get("end") or {}
    off = float(st["wall"]) - float(st["t"])                     # 世界の時刻 → 現実の時刻
    m = {k: off + e[k] for k in WINDOWS if e.get(k) is not None}
    if e.get("extinct_t"):
        m["extinct_t"] = off + e["extinct_t"]
    return int(st.get("season", 0)), m


def keep_once() -> list[str]:
    season, m = marks()
    dest = KEEP / f"S{season}"
    files = sorted((OUT / "rec").glob("seg_*.mp4"), key=lambda p: p.stat().st_mtime)
    done = []
    for p in files[:-1]:                                         # 最新の 1 本は書いている途中
        end = p.stat().st_mtime
        start = end - SEG_S
        for k, w in m.items():
            lo, hi = WINDOWS.get(k, (-900, 1800))
            if start < w + hi and end > w + lo:
                dest.mkdir(parents=True, exist_ok=True)
                q = dest / f"{time.strftime('%m%d_%H%M', time.localtime(start))}_{k}_{p.name}"
                if not q.exists():
                    try:
                        os.link(p, q)
                    except OSError:
                        shutil.copy2(p, q)
                    done.append(q.name)
                break
    for d in sorted(KEEP.glob("S*"), key=lambda d: int(d.name[1:]) if d.name[1:].isdigit() else 0)[:-KEEP_SEASONS]:
        shutil.rmtree(d, ignore_errors=True)
    return done


if __name__ == "__main__":
    print(keep_once())
