"""ひまり（モック）を動かし続ける（統合試験・管理画面用。ローカルのみ）。
事件を観戦画面のサーバーから読み、15 秒ごとに 1 文話す。命名の依頼は本体へファイル（name_requests.jsonl）で渡す。
--clock-offset で時計をずらし、月跨ぎを起こせる（予算の月の切替の試験）。30 分ごとに模擬のコメント（命名）を 1 つ送る。"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path

from himari.commentator import Himari, aivis_voice, openai_llm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", required=True)
    ap.add_argument("--port", type=int, default=8830)
    ap.add_argument("--out", required=True)
    ap.add_argument("--clock-offset", type=float, default=0.0)
    ap.add_argument("--real", action="store_true", help="本番: 文章は OpenAI（FG_HIMARI_REAL=1 と鍵が必要）、声は AivisSpeech。模擬のコメントは送らない")
    a = ap.parse_args()
    live = Path(a.live)

    def rosters(season):
        p = live / f"end_roster_S{season}.json"
        return json.loads(p.read_text(encoding="utf-8"))["roster"] if p.exists() else None

    def name_fn(season, soul, name, by):
        rid = f"{season}:{soul}:{name}:{by}"
        with open(live / "name_requests.jsonl", "a", encoding="utf-8") as f:   # 本体が受け取って名簿に反映する（結果は name_results.jsonl）
            f.write(json.dumps({"id": rid, "season": season, "soul": soul, "name": name, "by": by}, ensure_ascii=False) + "\n")
        return True, "本体へ依頼した"

    world = ""
    for _ in range(30):                                # 本体の world.json（世界 ID）を待つ。話した人の永続 ID に使う
        try:
            world = json.loads((live / "world.json").read_text(encoding="utf-8"))["world"]
            break
        except (OSError, ValueError, KeyError):
            time.sleep(2)
    h = Himari(Path(a.out), rosters_fn=rosters, name_fn=name_fn, clock=lambda: time.time() + a.clock_offset, world=world,
               llm=openai_llm() if a.real else None, voice=aivis_voice if a.real else None)
    k = 0
    while True:
        try:
            r = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{a.port}/api/events?after={h.cursor}", timeout=10).read())
            h.feed(r["events"])
        except OSError:
            pass                                       # 画面のサーバーが止まっていても続ける（再接続）
        inbox = Path(a.out) / "himari_inbox.jsonl"      # 配信の案内（振り返り・次の枠）
        if inbox.exists():
            for ln in inbox.read_text(encoding="utf-8").splitlines():
                try:
                    m = json.loads(ln)
                    h.announce(m["text"], m["key"])
                except (ValueError, KeyError):
                    pass
        h.speak()
        k += 1
        if k % 120 == 0 and not a.real:                               # 30 分ごとに模擬のコメント
            st = json.loads((live / "state.json").read_text(encoding="utf-8")) if (live / "state.json").exists() else {}
            prev = st.get("season", 1) - 1
            if prev >= 1:
                h.comment(f"mock-{k}", f"模擬の視聴者{k % 7}", f"!名前 {prev}-{1 + (k // 120) % 3} ミナト{k // 120}")
        time.sleep(15)


if __name__ == "__main__":
    main()
