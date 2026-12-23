"""放送（YouTube の 1 枠）ごとの博物館の記録を作る（GPT_TASK:030）。GPT のフロント（museum/index.html）の /api/broadcasts の元。

  .venv/bin/python -m tools.broadcast_archive            # data/broadcast/museum/broadcasts.json を原子的に作り直す

元のデータ（どれも読むだけ）:
- data/broadcast/yt_parts.json … 枠の ID・Part・期・開始と終了の時刻（YouTube の actualStartTime/actualEndTime）・切替の時の統計（snap_start/snap_end）
- data/broadcast/metrics.jsonl … 1 分ごとの現実の時刻と世界の時刻 t・人口（時刻 → 世界の時刻の対応に使う）
- data/broadcast/live/seed4/events.jsonl … 実際の事件（ID と時刻 t の範囲で一意に数える）
決まり: クール＝期、N 日目＝世界の時刻 240 年ごと（0〜240 年が 1 日目）。終わった枠（end_wall あり）だけを completed に入れる。
保存していない値（終了時の国・集落、放送の中の出生・死亡）は null（推定で埋めない）。何度作り直しても同じ記録になる。
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/broadcast"
LIVE = OUT / "live/seed4"
MUSEUM = OUT / "museum"
YEAR = 360
DAY_YEARS = 240
VIEWER_TYPES = {"結婚", "出産", "就職", "転職", "昇進", "参戦", "訃報"}


def _ts(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()


def _metrics() -> list[tuple[float, int, int]]:
    rows = []
    p = OUT / "metrics.jsonl"
    if not p.exists():
        return rows
    jst = dt.timezone(dt.timedelta(hours=9))
    for ln in p.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(ln)
            w = dt.datetime.strptime(r["wall"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=jst).timestamp()
            rows.append((w, int(r["t"]), int(r.get("pop") or 0)))
        except (ValueError, KeyError, TypeError):
            continue
    return sorted(rows)


def t_at(metrics, wall: float | None, limit_s: float = 180):
    """現実の時刻 → 世界の時刻 t と人口（いちばん近い 1 分の記録。limit_s より離れていれば None）。"""
    if wall is None or not metrics:
        return None, None
    best = min(metrics, key=lambda r: abs(r[0] - wall))
    return (best[1], best[2]) if abs(best[0] - wall) <= limit_s else (None, None)


def day_of(t: int) -> int:
    return int(t // (DAY_YEARS * YEAR)) + 1


def _events():
    p = LIVE / "events.jsonl"
    out, seen = [], set()
    if p.exists():
        for ln in p.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            if e.get("id") in seen:
                continue
            seen.add(e.get("id"))
            out.append(e)
    return out


def summary(evs, t0, t1, season) -> str:
    """事実だけの概要（5〜10 行）。事件の記録から数えた数と実際の出来事の文だけを使う。"""
    y0, y1 = int(t0 / YEAR), int(t1 / YEAR)
    lines = [f"第{season}クールの創世{y0}年から{y1}年までを放送した。"]
    fuji = sum(1 for e in evs if e["type"] == "出生" and e.get("name_source") != "コメント")
    com = [e for e in evs if e["type"] == "出生" and e.get("name_source") == "コメント"]
    if fuji:
        lines.append(f"富士山から {fuji} 人が生まれた。")
    if com:
        names = "・".join(dict.fromkeys(e.get("name", "") for e in com))
        lines.append(f"コメントから {len(com)} 人が生まれた（{names}）。")
    for key, label in (("建国された", "建国"), ("滅亡", "滅亡"), ("世界で初めて", "世界初の発明")):
        hits = [e["text"] for e in evs if key in e.get("text", "")]
        if hits:
            lines.append(f"{label}: " + "／".join(hits[:3]) + ("ほか" if len(hits) > 3 else ""))
    wars = [e for e in evs if e["type"] == "戦闘"]
    if wars:
        lines.append(f"戦いが {len(wars)} 回あった。")
    deaths = [e for e in evs if e["type"] == "訃報"]
    if deaths:
        lines.append("コメントした人の訃報: " + "／".join(e["text"] for e in deaths[:4]) + ("ほか" if len(deaths) > 4 else ""))
    marr = [e for e in evs if e["type"] == "結婚"]
    if marr:
        lines.append("結婚: " + "／".join(e["text"] for e in marr[:3]))
    return "\n".join(lines[:10])


def highlights(evs) -> list[dict]:
    hs = [e for e in evs if (e.get("level", 1) >= 2 and e["type"] != "出生") or e["type"] in VIEWER_TYPES
          or (e["type"] == "出生" and e.get("name_source") == "コメント")]
    return [{"t": int(e["t"]), "type": e["type"], "text": e["text"], "id": e.get("id")} for e in hs][:60]


def build() -> dict:
    parts = json.loads((OUT / "yt_parts.json").read_text(encoding="utf-8"))["parts"] if (OUT / "yt_parts.json").exists() else []
    metrics, evs = _metrics(), _events()
    completed = []
    for p in parts:
        sw, ew = _ts(p.get("start_wall")), _ts(p.get("end_wall"))
        if ew is None:
            continue                                   # 終わっていない枠は載せない（配信中は current）
        t0, pop0 = (p["snap_start"]["t"], p["snap_start"].get("pop")) if p.get("snap_start") else t_at(metrics, sw)
        t1, pop1 = (p["snap_end"]["t"], p["snap_end"].get("pop")) if p.get("snap_end") else t_at(metrics, ew)
        if t0 is None or t1 is None:
            continue
        inside = [e for e in evs if t0 <= e["t"] < t1]
        se, ss = p.get("snap_end") or {}, p.get("snap_start") or {}
        births = (se["births"] - ss["births"]) if "births" in se and "births" in ss else None
        deaths = (births - (se["pop"] - ss["pop"])) if births is not None and "pop" in se and "pop" in ss else None
        spans, a = [], t0                              # 日をまたぐ放送は区間ごと
        while a < t1:
            b = min(t1, day_of(a) * DAY_YEARS * YEAR)
            spans.append({"season": p["season"], "day": day_of(a), "start_t": a, "end_t": b})
            a = b
        completed.append({"id": p["id"], "season": p["season"], "day": day_of(t0), "part": p["part"], "start_t": t0, "end_t": t1,
                          "start_wall": sw, "end_wall": ew, "title": p.get("title") or f"Part{p['part']:02d}", "spans": spans,
                          "summary": summary(inside, t0, t1, p["season"]), "highlights": highlights(inside),
                          "stats": {"population": pop1, "nations": se.get("nations"), "settlements": se.get("settlements"),
                                    "births": births, "deaths": deaths, "events": sum(1 for e in inside if e.get("level", 1) >= 2)},
                          "video_url": f"https://www.youtube.com/watch?v={p['id']}",
                          "map_url": f"/img/broadcast/{p['id']}.png" if (MUSEUM / "img" / "broadcast" / f"{p['id']}.png").exists() else None})
    return {"completed": completed, "built_at": round(__import__("time").time(), 3)}


def write():
    MUSEUM.mkdir(parents=True, exist_ok=True)
    d = build()
    tmp = MUSEUM / "broadcasts.json.tmp"
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, MUSEUM / "broadcasts.json")
    return d


if __name__ == "__main__":
    d = write()
    for c in d["completed"]:
        print(c["id"], f"Part{c['part']:02d}", c["day"], "日目", c["start_t"], c["end_t"], c["stats"], len(c["highlights"]))
