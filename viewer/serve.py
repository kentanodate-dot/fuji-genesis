"""観戦画面のローカル用サーバー（読み取り専用。127.0.0.1 だけで待ち受ける。公開・配信はしない）。
  .venv/bin/python viewer/serve.py --data data/live/seed1 --port 8830
- /            … 観戦画面（viewer/index.html）
- /data/<名前> … runner の出力（state.json・stats.json・terrain.png・territory.png・map_*.json）。書き込みはしない
- /api/events?after=E … 通し番号 eseq が E より大きい事件（期をまたいでも続きから。最大 500 件。書きかけの最後の行は返さない）
  ファイル全体を毎回読み直さない: 読んだ所までの位置と、eseq ごとの行の位置を覚えておき、増えた分だけ読む
"""
from __future__ import annotations

import argparse
import bisect
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
ALLOWED = {"state.json", "stats.json", "terrain.png", "territory.png", "layers.json", "series.json", "commentary.json", "song.json", "camera.json", "participants.json", "vote.json", "spotlight.json"}
TYPES = {".json": "application/json; charset=utf-8", ".png": "image/png", ".html": "text/html; charset=utf-8"}


class EventIndex:
    """events.jsonl の eseq → 行の始まりの位置。増えた分だけ読み足す（期をまたいでもファイルは空にならない）。"""
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.size = 0
        self.broken: str | None = None
        self.eseqs: list[int] = []
        self.offsets: list[int] = []

    def refresh(self):
        if not self.path.exists():
            return self.reset()
        size = self.path.stat().st_size
        if size < self.size:                               # 置き換えられた（別の世界など）: 読み直す
            self.reset()
        if size == self.size:
            return
        with open(self.path, "rb") as f:
            f.seek(self.size)
            chunk = f.read(size - self.size)
        pos = self.size
        for raw in chunk.split(b"\n")[:-1]:               # 最後（改行のない書きかけ）は次回
            if self.broken is None:
                try:
                    e = json.loads(raw)
                    self.eseqs.append(int(e["eseq"]))
                    self.offsets.append(pos)
                except (ValueError, KeyError):
                    self.broken = f"{pos} バイト目の行が壊れている"     # ここから先は返さない（止めて知らせる）
            pos += len(raw) + 1
        self.size = pos

    def after(self, e: int, limit: int = 500) -> list[dict]:
        with self.lock:
            self.refresh()
            k = bisect.bisect_right(self.eseqs, e)
            if k >= len(self.offsets):
                return []
            start = self.offsets[k]
            last = min(len(self.offsets), k + limit)
            end = self.offsets[last] if last < len(self.offsets) else None
        with open(self.path, "rb") as f:
            f.seek(start)
            raw = f.read(end - start) if end is not None else f.read()
        out = []
        for x in raw.split(b"\n")[: last - k]:            # 確かめた行だけ（壊れた行・書きかけは含めない）
            try:
                out.append(json.loads(x))
            except ValueError:
                break
        return out


def make_handler(data: Path, commentary=None):
    index = EventIndex(data / "events.jsonl")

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
            if commentary and re.fullmatch(r"/voice/line[0-9]{6,}\.pcm", u.path):
                base = Path(commentary).parent
                voice = base / "voice"
                pcm = voice / Path(u.path).name
                try:
                    if not voice.is_symlink() and not pcm.is_symlink() and pcm.is_file():
                        return self._send(200, pcm.read_bytes(), "application/octet-stream")
                except FileNotFoundError:
                    pass  # 更新時に古い音声が整理された
                return self._send(404, b'{}')
            if u.path.startswith("/chr/"):                       # ひまりの立ち絵（viewer/chr の png だけ）
                name = u.path[len("/chr/"):]
                f = HERE / "chr" / name
                ok_sub = re.fullmatch(r"rig019(?:_v2)?/[a-z_]+\.png", name) is not None          # 019 のパーツ（1 段の決まったフォルダだけ）
                ok_vid = re.fullmatch(r"talk020w2?/[a-z_]+\.webm", name) is not None                # 020 の喋りパターン（透明つきの動画）
                if ("/" in name and not (ok_sub or ok_vid)) or ".." in name or not (name.endswith(".png") or ok_vid) or not f.is_file():
                    return self._send(404, b"not found", "text/plain")
                return self._send(200, f.read_bytes(), "video/webm" if ok_vid else TYPES[".png"])
            if u.path.startswith("/data/"):
                name = u.path[len("/data/"):]
                if name not in ALLOWED and not (name.startswith("map_S") and name.endswith(".json") and "/" not in name):
                    return self._send(404, b'{"error":"not found"}')
                p = commentary if name == "commentary.json" and commentary else data / name
                if not p.exists():
                    return self._send(404, b'{"error":"not yet"}')
                return self._send(200, p.read_bytes(), TYPES.get(p.suffix, "application/octet-stream"))
            if u.path == "/api/events":
                try:
                    after = max(0, int(parse_qs(u.query).get("after", ["0"])[0]))
                except ValueError:
                    return self._send(400, b'{"error":"after"}')
                out = index.after(after)
                body = json.dumps({"next": out[-1]["eseq"] if out else after, "events": out, "broken": index.broken},
                                  ensure_ascii=False).encode("utf-8")
                return self._send(200, body)
            return self._send(404, b'{"error":"not found"}')

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/live/seed1")
    ap.add_argument("--port", type=int, default=8830)
    ap.add_argument("--commentary", type=Path)
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(Path(a.data).resolve(), a.commentary))
    print(f"http://127.0.0.1:{a.port}/")
    srv.serve_forever()


if __name__ == "__main__":
    main()
