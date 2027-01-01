"""世界歴史博物館のローカル用サーバー（読み取り専用。127.0.0.1 だけ。公開しない）。
  .venv/bin/python museum/serve.py --cache data/museum/seed1 --port 8840
- /                       … 博物館の画面（museum/index.html）
- /api/index              … 期の一覧と各期の概要
- /api/s/<N>/<名前>       … 期 N のキャッシュ（nations・wars・species・items・titles・info・rankings・roster・gods・map_start/end）
- /api/s/<N>/<一覧>/<頁>   … ページ分けした一覧（people・timeline・events）
- /api/person/<ID>        … 人物の詳細（生涯・家系・事件）。ID は永続 ID（S{N}-P{i}）
- /api/family/<ID>        … 家系図（親・祖父母・子・孫）
- /api/soul/<魂ID>        … 前世・来世のつながり
- /api/arms・/api/arm/<ID> … 武具・銘品と鍛冶師（045。本体の stats.json）
- /api/search?q=          … 人物・国・神器の名前の検索（全期）
- /img/<N>/map_start.png  … 過去の地図
"""
from __future__ import annotations

import argparse
import json
import re
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from urllib.parse import parse_qs, unquote, urlparse

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 1/2: museum/serve.py を直接起動しても sim を読めるように（046 で sim を読むようになった）
from sim.jobcmd import guide_lines  # noqa: E402

HERE = Path(__file__).resolve().parent
NAMES = {"nations", "wars", "species", "items", "titles", "info", "rankings", "roster", "gods", "map_start", "map_end", "meta"}
LISTS = {"people", "timeline", "events"}
CHUNK = 500


def make_handler(root: Path, live: Path | None = None, parts: Path | None = None):
    def gen_dir() -> Path:
        """今公開している世代（current.json）。世代が替わると読み直す（古いページを混ぜない）。"""
        try:
            return root / json.loads((root / "current.json").read_text(encoding="utf-8"))["gen"]
        except (OSError, json.JSONDecodeError, KeyError):
            return root

    @lru_cache(maxsize=512)
    def _load(gen: str, rel: str):
        base = (root / gen).resolve() if gen else root.resolve()
        p = (base / rel).resolve()
        if not p.is_relative_to(base) or not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    def load(rel: str):
        g = gen_dir()
        return _load(g.name if g != root else "", rel)

    def person(pid: str):
        m = re.fullmatch(r"S(\d+)-P(\d+)", pid or "")
        if not m:
            return None
        rows = load(f"S{int(m.group(1))}/person/c{int(m.group(2)) // CHUNK}.json")
        return rows.get(pid) if rows else None

    def broadcasts() -> dict:
        """放送ごとの記録（GPT_TASK:030）: 終わった枠は broadcasts.json（tools/broadcast_archive.py が作る）、配信中の枠は本体の今の状態から。"""
        try:
            d = json.loads((root / "broadcasts.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            d = {"completed": []}
        current = None
        try:
            ps = json.loads(parts.read_text(encoding="utf-8"))["parts"] if parts else []
            st = json.loads((live / "state.json").read_text(encoding="utf-8")) if live else None
            stats = json.loads((live / "stats.json").read_text(encoding="utf-8")) if live else {}
            if ps and st and not ps[-1].get("end_wall"):
                cp = ps[-1]
                current = {"season": int(st["season"]), "day": int(st["t"] // (240 * 360)) + 1, "part": int(cp["part"]), "year": st["year"],
                           "id": cp["id"], "start_wall": cp.get("start_wall"), "video_url": f"https://www.youtube.com/watch?v={cp['id']}",
                           "stats": {"population": st.get("pop"), "nations": len(stats.get("nations") or []),
                                     "settlements": len(st.get("settlements") or [])}}
        except (OSError, json.JSONDecodeError, KeyError, TypeError):
            current = None
        return {"current": current, "completed": d.get("completed", [])}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def _send(self, code, obj=None, body=None, ctype="application/json; charset=utf-8"):
            b = body if body is not None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "max-age=60")      # 読み取り専用のキャッシュ（更新は作り直しで）
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            u = urlparse(self.path)
            parts = [unquote(x) for x in u.path.strip("/").split("/") if x]
            if not parts or parts == ["index.html"]:
                return self._send(200, body=(HERE / "index.html").read_bytes(), ctype="text/html; charset=utf-8")
            if parts[0] == "img" and len(parts) == 3 and parts[1] == "broadcast" and re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.png", parts[2]):
                p = root / "img" / "broadcast" / parts[2]
                return self._send(200, body=p.read_bytes(), ctype="image/png") if p.exists() else self._send(404, {"error": "地図がない"})
            if parts[0] == "img" and len(parts) == 3 and parts[1].isdigit() and parts[2] in ("map_start.png", "map_end.png"):
                p = gen_dir() / f"S{int(parts[1])}" / parts[2]
                return self._send(200, body=p.read_bytes(), ctype="image/png") if p.exists() else self._send(404, {"error": "地図がない"})
            if parts[0] != "api":
                return self._send(404, {"error": "見つからない"})
            if parts[1:] == ["broadcasts"]:
                return self._send(200, broadcasts())
            if parts[1:] == ["arms"] or (len(parts) == 3 and parts[1] == "arm"):                # 武具・銘品（045）: 本体の stats.json の銘品と鍛冶師の記録
                try:
                    st = json.loads((live / "stats.json").read_text(encoding="utf-8")) if live else {}
                except (OSError, json.JSONDecodeError):
                    st = {}
                arms, smiths = st.get("meibutsu") or [], st.get("smiths") or []
                if len(parts) == 2:
                    return self._send(200, {"season": st.get("season"), "arms": arms, "smiths": smiths})
                r = next((x for x in arms if x.get("pid") == parts[2]), None)
                return self._send(200, r) if r else self._send(404, {"error": "銘品がない"})
            if parts[1:] == ["hall"]:                                                           # 偉人・職業・師弟・名家・遺物・世界遺産・作品（049）: 本体の stats.json の実記録（全期）
                try:
                    st = json.loads((live / "stats.json").read_text(encoding="utf-8")) if live else {}
                except (OSError, json.JSONDecodeError):
                    st = {}
                return self._send(200, {"season": st.get("season"), "hall": st.get("hall") or {}})
            if parts[1:] == ["dungeons"] or (len(parts) == 3 and parts[1] == "dungeon"):        # ダンジョン（038-C）
                try:
                    d = json.loads((live / "dungeons.json").read_text(encoding="utf-8")) if live else None
                except (OSError, json.JSONDecodeError):
                    d = None
                if len(parts) == 2:
                    return self._send(200, d or {"dungeons": []})
                r = next((x for x in (d or {}).get("dungeons", []) if x["id"] == parts[2]), None)
                return self._send(200, r) if r else self._send(404, {"error": "ダンジョンがない"})
            if parts[1:] == ["participants"] or (len(parts) == 3 and parts[1] == "participant"):   # コメント参加者の名鑑（GPT_TASK:031-B）
                try:
                    d = json.loads((live / "participants.json").read_text(encoding="utf-8")) if live else None
                except (OSError, json.JSONDecodeError):
                    d = None
                if d is None:
                    return self._send(200 if len(parts) == 2 else 404, {"people": [], "rank": {}, "job_guide": guide_lines()} if len(parts) == 2 else {"error": "まだない"})
                if len(parts) == 2:
                    keep = ("id", "name", "gen", "alive", "species", "age", "born_y", "died_y", "cause", "settlement", "nation", "job", "kills", "prev", "next")
                    return self._send(200, {"season": d.get("season"), "year": d.get("year"), "rank": d.get("rank", {}), "job_guide": guide_lines(),
                                            "people": [{k: r.get(k) for k in keep} | {"kids": len(r.get("children") or [])} for r in d["people"]]})
                r = next((x for x in d["people"] if x["id"] == parts[2]), None)
                return self._send(200, r) if r else self._send(404, {"error": "参加者がいない"})
            if parts[1:] == ["index"]:
                return self._send(200, load("index.json") or {"seasons": []})
            if len(parts) >= 4 and parts[1] == "s" and parts[2].isdigit():
                n = int(parts[2])
                if len(parts) == 4 and parts[3] in NAMES:
                    d = load(f"S{n}/{parts[3]}.json")
                    return self._send(200, d) if d is not None else self._send(404, {"error": "データがない"})
                if len(parts) == 5 and parts[3] in LISTS and parts[4].isdigit():
                    d = load(f"S{n}/{parts[3]}_p{int(parts[4])}.json")
                    return self._send(200, d) if d is not None else self._send(404, {"error": "ページがない"})
            if len(parts) == 3 and parts[1] == "person":
                d = person(parts[2])
                return self._send(200, d) if d else self._send(404, {"error": "人物がいない"})
            if len(parts) == 3 and parts[1] == "family":
                me = person(parts[2])
                if not me:
                    return self._send(404, {"error": "人物がいない"})
                brief = lambda p: {"id": p["id"], "name": p.get("name"), "species": p.get("species")} if p else None
                par = [person(me.get(k)) for k in ("mother", "father")]
                grand = [person(p.get(k)) for p in par if p for k in ("mother", "father")]
                kids = [person(k) for k in me.get("children", [])]
                gkids = [person(g) for c in kids if c for g in c.get("children", [])]
                return self._send(200, {"me": brief(me), "parents": [brief(p) for p in par if p], "grandparents": [brief(p) for p in grand if p],
                                        "children": [brief(p) for p in kids if p], "grandchildren": [brief(p) for p in gkids if p][:100]})
            if len(parts) == 3 and parts[1] == "soul":
                souls = load("souls.json") or {}
                return self._send(200, {"soul": parts[2], "lives": souls.get(parts[2], [])})
            if parts[1:] == ["search"]:
                q = (parse_qs(u.query).get("q", [""])[0]).strip()
                if not q:
                    return self._send(200, {"q": q, "hits": []})
                hits = []
                for m in (load("index.json") or {}).get("seasons", []):
                    for h in load(f"S{m['season']}/search.json") or []:
                        if h.get("k") and q in h["k"]:
                            hits.append({**h, "season": m["season"]})
                            if len(hits) >= 100:
                                break
                return self._send(200, {"q": q, "hits": hits})
            return self._send(404, {"error": "見つからない"})

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default="data/museum/seed1")
    ap.add_argument("--port", type=int, default=8840)
    ap.add_argument("--live", default=None, help="本番の本体の出力（配信中の放送の情報。読むだけ）")
    ap.add_argument("--parts", default=None, help="配信枠の記録 yt_parts.json（読むだけ）")
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(Path(a.cache).resolve(), Path(a.live) if a.live else None, Path(a.parts) if a.parts else None))
    print(f"http://127.0.0.1:{a.port}/")
    srv.serve_forever()


if __name__ == "__main__":
    main()
