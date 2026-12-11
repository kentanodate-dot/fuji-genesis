"""英雄・勇者・魔王・魂の記録・魔物の知性（Issue #7・#8・#10、SPEC: 勇者と魔王・魔物の成長と文明化）。

- 英雄: 討伐の数ではなく「功績の重さ」で認定（強い魔物の討伐・集落の守り・戦争・迷宮の攻略）。勇者の称号とは別
- 勇者・魔王: それぞれ世界に同時に最大 1 人（称号の枠）。いない時代もあってよく、強制的に敵対させない。
  勇者は才能のある若者がまれに目覚める（平和な時代にも生まれる）。魔王は知性を得た強い魔物がまれに名乗る（必須ではない）。
  持ち主が死ねば枠は空く。称号の移り変わりはすべて記録する
- 魂: 今は 1 人 = 1 つの魂（転生の実行は次の段階）。英雄に認定された回数を魂ごとに数える。
  同じ魂が別の生涯で 2 回英雄になれば、信仰に関係なく神格化する（そのためのデータを今から持つ）
- 死んだ英雄: 信仰を持っていれば神格化（宗教）、持っていなければ転生の候補として記録（転生は次の段階）
- 魔物の知性: 人型の魔物（ゴブリン系・オーク）が強くなると知性を得て群れを作る。近くの国と争わない取り決めを結ぶこともある
"""
from __future__ import annotations

import numpy as np

WEIGHT = {"ドラゴン": 60, "オーク": 10, "大魔狼": 10, "ホブゴブリン": 8, "ビッグスライム": 3}
HERO_SCORE = 40.0


class Legends:
    def __init__(self, sim):
        self.sim = sim
        self.score: dict[int, float] = {}
        self.heroes: dict[int, dict] = {}
        self.souls: dict[int, dict] = {}
        self.slots = {"勇者": None, "魔王": None}
        self.title_log: list[tuple] = []
        self.reincarnation: list[dict] = []
        self.seen = 0
        self.stats = {"heroes": 0, "brave_awakened": 0, "demon_lords": 0, "intelligent": 0, "monster_pacts": 0,
                      "hero_deaths": 0, "reincarnation_candidates": 0}

    def step(self):
        self._achievements()
        self._recognize()
        self._titles()
        self._intelligence()
        self._fallen()

    # ---------- 英雄 ----------
    def _achievements(self):
        """戦いの記録（永続）から、新しく増えた分の功績を足す。"""
        s = self.sim
        ach = s.combat.achievements
        for a in ach[self.seen:]:
            if a["by"][0] != "p":
                continue
            who = a["by"][1]
            if a["victim"][0] == "m":
                kind = s.monsters.get(a["victim"][1])["kind"]
                pts = WEIGHT.get(kind, 1)
            else:
                pts = 2 if a["cause"] == "war" else 1
            self.score[who] = self.score.get(who, 0.0) + pts
        self.seen = len(ach)
        for i in np.nonzero(s.alive[: s.n] & (s.adv_pts[: s.n] > 0))[0]:   # 迷宮の攻略も功績
            self.score[int(i)] = max(self.score.get(int(i), 0.0), float(s.adv_pts[i]) * 1.5)

    def _recognize(self):
        s = self.sim
        for i, sc in self.score.items():
            if sc >= HERO_SCORE and i not in self.heroes and s.alive[i]:
                self.heroes[i] = {"t": s.t, "score": sc, "faith": int(s.faith[i])}
                soul = self.souls.setdefault(i, {"lives": [i], "hero_count": 0, "deify_next": False})
                soul["hero_count"] += 1
                if soul["hero_count"] >= 2:
                    soul["deify_next"] = True      # 同じ魂が 2 回英雄 → 信仰に関係なく神格化（転生の実装後に使う）
                self.stats["heroes"] += 1
                s.event(f"{i} が英雄と認められた（功績 {sc:.0f}）", person=i)

    def _fallen(self):
        """亡くなった英雄: 信仰があれば神格化、なければ転生の候補として記録。"""
        s = self.sim
        for i, h in self.heroes.items():
            if h.get("dead") or s.alive[i]:
                continue
            h["dead"] = s.t
            self.stats["hero_deaths"] += 1
            if int(s.faith[i]) >= 0:
                s.religion.deify(i, h["score"])
            else:
                self.reincarnation.append({"soul": i, "t": s.t, "score": h["score"]})
                self.stats["reincarnation_candidates"] += 1
                s.event(f"英雄 {i} が亡くなった（信仰を持たず、転生の候補として記録された）", person=i)

    # ---------- 勇者・魔王 ----------
    def _set_slot(self, name, who, why):
        s = self.sim
        self.slots[name] = who
        self.title_log.append((s.t, name, who, why))
        if who is not None:
            s.event(f"{name}が現れた（{who}・{why}）")
        else:
            s.event(f"{name}の称号が空いた（{why}）")

    def _titles(self):
        s = self.sim
        from . import growth as G
        b = self.slots["勇者"]
        if b is not None and not s.alive[b]:
            self._set_slot("勇者", None, f"勇者 {b} の死")
        m = self.slots["魔王"]
        if m is not None and not s.monsters.get(m)["alive"]:
            self._set_slot("魔王", None, f"魔王 #{m} の死")
        if self.slots["勇者"] is None and s.rng.random() < 0.003:     # 平和な時代でも、まれに才能ある若者が目覚める
            young = np.nonzero(s.alive[: s.n] & (s.ranks[: s.n, G.F_COMBAT] >= 6))[0]
            if young.size:
                i = int(young[int(s.rng.integers(young.size))])
                self.stats["brave_awakened"] += 1
                self._set_slot("勇者", i, "才能の目覚め")
        if self.slots["魔王"] is None and s.rng.random() < 0.01:
            cand = [x for x in s.monsters.alive_list() if x.get("intelligent") and x["lv"] >= 9]
            if cand:
                m = max(cand, key=lambda x: x["lv"])
                self.stats["demon_lords"] += 1
                self._set_slot("魔王", ("m", m["id"])[1], f"知性を得た{m['kind']}（Lv{m['lv']}）が名乗った")

    # ---------- 魔物の知性 ----------
    def _intelligence(self):
        s = self.sim
        for m in s.monsters.alive_list():
            if m.get("intelligent") or m["kind"] not in ("ホブゴブリン", "オーク") or m["lv"] < 6:
                continue
            m["intelligent"] = True
            m["group"] = m["id"]
            self.stats["intelligent"] += 1
            m["history"].append((s.t, "知性を得た"))
            s.event(f"{m['kind']}（#{m['id']}）が知性を得て群れを率いるようになった", monster=m["id"])
            for x in s.monsters.alive_list():
                if x["kind"] in ("ゴブリン", "ホブゴブリン", "オーク") and abs(x["x"] - m["x"]) + abs(x["y"] - m["y"]) <= 10:
                    x["group"] = m["id"]
            for n in s.nations.list:                                     # 争わない取り決め（腹が満ちていれば）
                c = s.nations.capital(n) if n["alive"] else None
                if c and not m["hungry"] and abs(c["x"] - m["x"]) + abs(c["y"] - m["y"]) <= 40 and s.nations.aggr(n) < 0.5:
                    m.setdefault("pacts", []).append(n["id"])
                    self.stats["monster_pacts"] += 1
                    s.event(f"{m['kind']}の群れ（#{m['id']}）が{n['name']}と争わない取り決めを結んだ", monster=m["id"], nation=n["id"])

    def summary(self) -> dict:
        s = self.sim
        return {"英雄": len(self.heroes), "勇者": self.slots["勇者"], "魔王": self.slots["魔王"], "称号の記録": len(self.title_log),
                "知性を得た魔物": self.stats["intelligent"], "転生の候補": len(self.reincarnation)}
