"""注目人物スポットライト（MUSE_TASK:016）: 参加者（コメントした視聴者の人物）から 1 人を選び、live/spotlight.json に書く。

- 数分（SPOT_S）ごとに次の人へ。参加者に大きな変化（結婚・英雄・死・生まれ変わり）があれば、その人にすぐ切り替える
- 切り替えた時は、ひまりの紹介の一言（定型・実際のデータだけ）を返す（呼ぶ側が実況の先頭に入れる）
- 配信画面（viewer）はこのファイルで人生密着の相手・カード・中央帯の 1 行を決める
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

SPOT_S = 240                                  # 何秒ごとに次の人へ（大きな変化があればすぐ）
BIG = re.compile(r"結婚|英雄|亡くな|生まれ変わ|転生|子ども.*生まれ")


class Spotlight:
    def __init__(self, live: Path):
        self.live = Path(live)
        self.path = self.live / "spotlight.json"
        try:
            self.cur = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.cur = {}
        self.k = int(self.cur.get("k", 0))
        self.seen_eseq = int(self.cur.get("seen_eseq", 0))
        if not self.seen_eseq:                        # 初めての起動: 過去の事件では切り替えない
            try:
                with open(self.live / "events.jsonl", "rb") as f:
                    f.seek(max(0, (self.live / "events.jsonl").stat().st_size - 4000))
                    last = f.read().decode("utf-8", "ignore").strip().splitlines()[-1]
                self.seen_eseq = int(json.loads(last).get("eseq", 0))
            except (OSError, ValueError, IndexError):
                pass

    def _people(self) -> list[dict]:
        try:
            return json.loads((self.live / "participants.json").read_text(encoding="utf-8")).get("people", [])
        except (OSError, ValueError):
            return []

    def _big_change(self, people: list[dict]) -> tuple[dict, str] | None:
        """参加者の実際の大きな出来事（新しい事件だけ）。"""
        names = {r["name"]: r for r in people}
        p = self.live / "events.jsonl"
        try:
            with open(p, "rb") as f:
                f.seek(max(0, p.stat().st_size - 60000))
                lines = f.read().decode("utf-8", "ignore").splitlines()[1:]
        except OSError:
            return None
        hit = None
        for ln in lines:
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            if e.get("eseq", 0) <= self.seen_eseq:
                continue
            self.seen_eseq = max(self.seen_eseq, e.get("eseq", 0))
            for q in re.findall(r"「(.+?)」さん", e.get("text", "")):
                if q in names and BIG.search(e.get("text", "")):
                    hit = (names[q], e["text"])
        return hit

    def step(self, now: float | None = None) -> str | None:
        """注目人物を更新し、切り替えた時はひまりの紹介の一言を返す。"""
        now = time.time() if now is None else now
        people = self._people()
        alive = [r for r in people if r.get("alive")]
        big = self._big_change(people)
        pick, why = None, None
        if big:
            pick, why = big
            if not pick.get("alive"):                 # 亡くなった: その人の生涯を紹介してから次へ
                why = why
        elif alive and (not self.cur.get("id") or now - self.cur.get("since", 0) >= SPOT_S
                        or not any(r["id"] == self.cur.get("id") and r.get("alive") for r in people)):
            self.k += 1
            pick = alive[self.k % len(alive)]
        if not pick:
            self._write()
            return None
        if pick["id"] == self.cur.get("id") and not big:
            self.cur["since"] = now
            self._write()
            return None
        self.cur = {"id": pick["id"], "name": pick["name"], "gen": pick.get("gen", 1), "alive": pick.get("alive"),
                    "age": pick.get("age"), "job": pick.get("job"), "settlement": pick.get("settlement"), "nation": pick.get("nation"),
                    "goal": pick.get("goal"), "goal_met": pick.get("goal_met"), "spouse": (pick.get("spouse") or {}).get("name"),
                    "children": len(pick.get("children") or []), "why": why, "since": now}
        self._write()
        return self.intro()

    def intro(self) -> str:
        c = self.cur
        if not c.get("alive"):
            return f"「{c['name']}」さん、{int(c.get('age') or 0)}歳で旅を終えたよ。ずっと見てたよ、ありがとう"
        head = ("大きな出来事があったから、" if c.get("why") else "") + f"今は「{c['name']}」さんに注目するよ！"
        body = f"{c.get('gen', 1)}代目の{c.get('job') or '見習い'}で、{c.get('settlement') or '旅の途中'}にいるよ"
        goal = f"。目標は{c['goal']}" if c.get("goal") else ""
        return head + body + goal

    def _write(self):
        self.cur["k"], self.cur["seen_eseq"] = self.k, self.seen_eseq
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.cur, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
