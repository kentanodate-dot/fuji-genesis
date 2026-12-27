"""ひまりが話した文の記録（台本の元・MUSE_TASK:027）。実況の処理にも配信にも触らない。

- 実況の commentary.json は最新の 1 言しか持たないので、2 秒ごとに見て、新しい 1 言を data/broadcast/himari/lines_log.jsonl に足す
  {"n", "t"（話し始めのおおよその現実の時刻）, "dur", "text", "face"}
- 3 日より古い行は 1 時間に 1 回まとめて消す。常駐の fuji-line-log.service で動く
- ショート（tools/clips.py）は、切り抜いた場面の時刻の行を台本にして、声を作り直して新しい BGM と混ぜる
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data/broadcast/himari/commentary.json"
LOG = ROOT / "data/broadcast/himari/lines_log.jsonl"
POLL_S, KEEP_S = 2.0, 3 * 86400


def read_lines(since: float = 0) -> list[dict]:
    if not LOG.exists():
        return []
    out = []
    for ln in LOG.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if r.get("t", 0) >= since:
            out.append(r)
    return out


def prune():
    rows = read_lines(time.time() - KEEP_S)
    tmp = LOG.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(LOG)


def main():
    rows = read_lines()
    last = max((r["n"] for r in rows), default=-1)
    pruned = time.time()
    while True:
        try:
            line = json.loads(SRC.read_text(encoding="utf-8")).get("line") or {}
            if line.get("n") is not None and line["n"] > last and line.get("text"):
                last = line["n"]
                with open(LOG, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"n": line["n"], "t": round(float(line.get("t") or time.time()), 2), "dur": line.get("duration_s"),
                                        "text": line["text"], "face": line.get("face")}, ensure_ascii=False) + "\n")
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        if time.time() - pruned > 3600:
            pruned = time.time()
            try:
                prune()
            except OSError:
                pass
        time.sleep(POLL_S)


if __name__ == "__main__":
    main()
