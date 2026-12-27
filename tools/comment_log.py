"""全コメントのシーズン別記録（MUSE_TASK:022・12/27 プロデューサー承認）。

- 保存先: data/broadcast/comments/season<N>.jsonl（1 行 1 件）と index.json（シーズン別・分類別の件数）
- 1 件: {"wall", "time"（JST）, "season", "part", "video", "name", "author"（HMAC の鍵・チャンネル ID は残さない）, "text", "cls", "kind"}
  - cls: himari/guard.py の分類（雑談・質問・応援・命令・注入・荒らし）
  - kind: 参加（そのシーズンで初めて）／再転生の依頼（2 回目から）／観戦／投票／除外（注入・荒らし）／引き継ぎ（12/21〜の chat_inbox.jsonl から）
- 注入・荒らしは件数と分類だけ残し、本文は残さない（011 の方針）
- 肥大しない: 本文は 200 字まで・1 シーズン 50,000 件まで（超えたら書かずに index の dropped を数える）
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

TEXT_MAX = 200
SEASON_MAX = 50000
JST = dt.timezone(dt.timedelta(hours=9))
S2_START = dt.datetime(2026, 12, 23, 14, 34, tzinfo=JST).timestamp()   # 既存の記録の推定用（第2期の開始）


def current_part(out: Path) -> tuple[int | None, int | None, str | None]:
    """(シーズン, Part, 動画 ID)。yt_parts.json の最後の枠から。"""
    try:
        p = json.loads((Path(out) / "yt_parts.json").read_text(encoding="utf-8"))["parts"][-1]
        return p.get("season"), p.get("part"), p.get("id")
    except (OSError, ValueError, KeyError, IndexError):
        return None, None, None


class CommentLog:
    def __init__(self, out: Path):
        self.dir = Path(out) / "comments"
        self.out = Path(out)
        self.dir.mkdir(parents=True, exist_ok=True)
        ip = self.dir / "index.json"
        self.index = json.loads(ip.read_text(encoding="utf-8")) if ip.exists() else {"seasons": {}}
        self.authors: dict[str, set[str]] = {}

    def _authors(self, season: int) -> set[str]:
        if season not in self.authors:
            seen = set()
            p = self.dir / f"season{season}.jsonl"
            if p.exists():
                for ln in p.read_text(encoding="utf-8").splitlines():
                    try:
                        r = json.loads(ln)
                    except ValueError:
                        continue
                    if r.get("kind") in ("参加", "再転生の依頼"):
                        seen.add(r.get("author"))
            self.authors[season] = seen
        return self.authors[season]

    def record(self, name: str, author: str, text: str, cls: str, kind: str | None = None, wall: float | None = None,
               season: int | None = None, part: int | None = None, video: str | None = None) -> dict | None:
        """1 件を記録して返す。kind が None なら参加／再転生の依頼を自動で決める。"""
        if season is None:
            season, part, video = current_part(self.out)
        season = int(season or 0)
        wall = round(wall if wall is not None else dt.datetime.now().timestamp(), 1)
        if cls in ("注入", "荒らし"):
            kind, text = "除外", ""
        elif kind is None:
            known = self._authors(season)
            kind = "再転生の依頼" if author in known else "参加"
            known.add(author)
        s = self.index["seasons"].setdefault(str(season), {"count": 0, "dropped": 0, "first": None, "last": None, "cls": {}, "kind": {}})
        if s["count"] >= SEASON_MAX:
            s["dropped"] += 1
            self._save_index()
            return None
        rec = {"wall": wall, "time": dt.datetime.fromtimestamp(wall, JST).strftime("%Y-%m-%d %H:%M:%S"), "season": season, "part": part,
               "video": video, "name": name, "author": author, "text": (text or "")[:TEXT_MAX], "cls": cls, "kind": kind}
        with open(self.dir / f"season{season}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        s["count"] += 1
        s["first"] = s["first"] or rec["time"]
        s["last"] = rec["time"]
        s["cls"][cls] = s["cls"].get(cls, 0) + 1
        s["kind"][kind] = s["kind"].get(kind, 0) + 1
        self._save_index()
        return rec

    def _save_index(self):
        tmp = self.dir / "index.json.tmp"
        tmp.write_text(json.dumps(self.index, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.dir / "index.json")


def backfill(out: Path) -> int:
    """既存の chat_inbox.jsonl を引き継ぐ（消さない）。シーズンは日時から推定、Part は yt_parts.json の開始時刻から。2 回目は何もしない。"""
    out = Path(out)
    log = CommentLog(out)
    if log.index.get("backfilled"):
        return 0
    try:
        parts = json.loads((out / "yt_parts.json").read_text(encoding="utf-8"))["parts"]
    except (OSError, ValueError, KeyError):
        parts = []
    starts = []
    for p in parts:
        sw = p.get("start_wall")
        if sw:
            starts.append((dt.datetime.fromisoformat(sw.replace("Z", "+00:00")).timestamp(), p.get("part"), p.get("id")))
    starts.sort()
    n = 0
    src = out / "himari" / "chat_inbox.jsonl"
    rows = src.read_text(encoding="utf-8").splitlines() if src.exists() else []
    for ln in rows:
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        w = r.get("wall") or 0
        part = video = None
        for t0, pn, vid in starts:
            if t0 <= w:
                part, video = pn, vid
        log.record(r.get("name", ""), r.get("author", ""), r.get("text", ""), r.get("cls", "雑談"), kind="引き継ぎ",
                   wall=w, season=2 if w >= S2_START else 1, part=part, video=video)
        n += 1
    log.index["backfilled"] = dt.datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    log._save_index()
    return n


if __name__ == "__main__":
    import sys
    print(backfill(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "data/broadcast"))
