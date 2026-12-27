"""コメントの記録を始める前（12/27 18:44 より前）の参加の痕跡を、シーズン別のコメント記録に復元する（MUSE_TASK:029）。

- YouTube の公式 API では、終わった配信のチャットは取れない（liveChatMessages は 403 liveChatEnded）。規約に反する取り方はしない
- 代わりに、本体の事件台帳（events.jsonl）に残っている「コメントから生まれた」出生と「生きている人のコメント」の事件を、
  1 件 = 少なくとも 1 回のコメントとして記録に足す。本文は残っていないので空、分類は「不明」、kind は「復元」
- 時刻は metrics.jsonl（現実の時刻と世界の時刻の対応・1 分ごと）から求める。Part は yt_parts.json の開始時刻から
- 既に記録がある時刻（18:44 以降）は足さない。2 回目は何もしない（index.json の restored）

  .venv/bin/python -m tools.comment_restore
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
from pathlib import Path

from tools.comment_log import JST, CommentLog

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/broadcast"
LIVE = OUT / "live/seed4"
LOG_START = dt.datetime(2026, 12, 27, 18, 44, tzinfo=JST).timestamp()
S2_START = dt.datetime(2026, 12, 23, 14, 34, tzinfo=JST).timestamp()
MAX_GAP_S = 900


def time_rows() -> dict[int, list[tuple[int, float]]]:
    """期ごとの (世界の時刻, 現実の時刻)。壊れた行は飛ばす。"""
    rows: dict[int, list[tuple[int, float]]] = {1: [], 2: []}
    for ln in (OUT / "metrics.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(ln)
            w = dt.datetime.strptime(r["wall"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=JST).timestamp()
            t = int(r["t"])
        except (ValueError, KeyError, TypeError):
            continue
        s = int(r.get("season") or (2 if w >= S2_START else 1))
        rows.setdefault(s, []).append((t, w))
    for s in rows:
        rows[s].sort()
    return rows


def wall_at(rows: list[tuple[int, float]], t: int) -> float | None:
    i = bisect.bisect_right(rows, (t, float("inf"))) - 1
    if i < 0:
        return None
    t0, w0 = rows[i]
    return w0 + (t - t0) if t - t0 <= MAX_GAP_S else None


def parts() -> list[tuple[float, int, str]]:
    out = []
    for p in json.loads((OUT / "yt_parts.json").read_text(encoding="utf-8"))["parts"]:
        if p.get("start_wall"):
            out.append((dt.datetime.fromisoformat(p["start_wall"].replace("Z", "+00:00")).timestamp(), p.get("part"), p.get("id")))
    return sorted(out)


def restore() -> dict:
    log = CommentLog(OUT)
    if log.index.get("restored"):
        return {"skip": "復元は済んでいる"}
    rows, ps = time_rows(), parts()
    found = []
    for ln in (LIVE / "events.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        birth = e.get("type") == "出生" and e.get("name_source") == "コメント"
        if not (birth or e.get("type") == "コメント"):
            continue
        season = int(e.get("season") or str(e.get("id", "S0")).split("-")[0][1:] or 0)
        w = wall_at(rows.get(season, []), int(e.get("t", 0)))
        if w is None or w >= LOG_START:
            continue
        part = video = None
        for t0, pn, vid in ps:
            if t0 <= w:
                part, video = pn, vid
        found.append((w, season, part, video, e.get("name", ""), birth, (e.get("gen") or 1) >= 2))
    for w, season, part, video, name, birth, reborn in sorted(found):
        kind = ("復元（生まれ変わりの記録から）" if reborn else "復元（誕生の記録から）") if birth else "復元（生きている人のコメントの記録から）"
        log.record(name, "", "", "不明", kind=kind, wall=w, season=season, part=part, video=video)
    for f in sorted(log.dir.glob("season*.jsonl")):                # 時刻の順に並べ直し、最初・最後を直す
        recs = sorted((json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()), key=lambda r: r["wall"])
        f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
        s_ = log.index["seasons"].get(f.stem[6:])
        if s_ and recs:
            s_["first"], s_["last"] = recs[0]["time"], recs[-1]["time"]
    log.index["restored"] = dt.datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    log._save_index()
    by = {}
    for w, season, *_rest in found:
        by[season] = by.get(season, 0) + 1
    return {"restored": len(found), "by_season": by}


if __name__ == "__main__":
    print(restore())
