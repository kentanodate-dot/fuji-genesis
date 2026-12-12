"""観戦画面のローカル用サーバー（読み取り専用。127.0.0.1 だけで待ち受ける。公開・配信はしない）。
  .venv/bin/python viewer/serve.py --data data/live/seed1 --port 8830
- /            … 観戦画面（viewer/index.html）
- /data/<名前> … runner の出力（state.json・stats.json・terrain.png・territory.png・map_*.json）。書き込みはしない
- /api/events?after=N … events.jsonl の N 行目より後（画面は事件の ID で重複を除く。書きかけの最後の行は返さない）
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
ALLOWED = {"state.json", "stats.json", "terrain.png", "territory.png"}
TYPES = {".json": "application/json; charset=utf-8", ".png": "image/png", ".html": "text/html; charset=utf-8"}


def make_handler(data: Path):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._send(200, (HERE / "index.html").read_bytes(), TYPES[".html"])
            if u.path.startswith("/data/"):
                name = u.path[len("/data/"):]
                if name not in ALLOWED and not (name.startswith("map_S") and name.endswith(".json") and "/" not in name):
                    return self._send(404, b'{"error":"not found"}')
                p = data / name
                if not p.exists():
                    return self._send(404, b'{"error":"not yet"}')
                return self._send(200, p.read_bytes(), TYPES.get(p.suffix, "application/octet-stream"))
            if u.path == "/api/events":
                try:
                    after = max(0, int(parse_qs(u.query).get("after", ["0"])[0]))
                except ValueError:
                    return self._send(400, b'{"error":"after"}')
                p = data / "events.jsonl"
                lines = p.read_text(encoding="utf-8").split("\n") if p.exists() else []
                done = lines[:-1]                                  # 最後の行は書きかけかもしれないので返さない
                out = []
                for ln in done[after:]:
                    try:
                        out.append(json.loads(ln))
                    except json.JSONDecodeError:
                        break
                body = json.dumps({"next": after + len(out), "events": out}, ensure_ascii=False).encode("utf-8")
                return self._send(200, body)
            return self._send(404, b'{"error":"not found"}')

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/live/seed1")
    ap.add_argument("--port", type=int, default=8830)
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(Path(a.data).resolve()))
    print(f"http://127.0.0.1:{a.port}/")
    srv.serve_forever()


if __name__ == "__main__":
    main()
