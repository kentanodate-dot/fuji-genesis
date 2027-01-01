"""英雄・勇者・魔王・魂の記録・魔物の知性（Issue #7・#8・#10、SPEC: 勇者と魔王・魔物の成長と文明化）。

- 英雄: 討伐の数ではなく「功績の重さ」で認定（強い魔物の討伐・集落の守り・戦争・迷宮の攻略）。勇者の称号とは別
- 勇者・魔王: それぞれ世界に同時に最大 1 人（称号の枠）。いない時代もあってよく、強制的に敵対させない。
  勇者は才能のある若者がまれに目覚める（平和な時代にも生まれる）。魔王は知性を得た強い魔物がまれに名乗る（必須ではない）。
  持ち主が死ねば枠は空く。称号の移り変わりはすべて記録する
- 魂: 今は 1 人 = 1 つの魂（転生の実行は次の段階）。英雄に認定された回数を魂ごとに数える。
  同じ魂が別の生涯で 2 回英雄になれば、信仰に関係なく神格化する（そのためのデータを今から持つ）
- 崇敬: 英雄に守られ・救われた人々が、その英雄（人物 ID・魂 ID）を崇敬し、祈りを英雄の「崇敬の量」として貯める（神の信仰とは別の帳簿）
- 死んだ英雄: 人々からの崇敬が十分なら神格化（英雄本人がどの神を信じているか・無宗教かは関係ない）。崇敬が足りなければ転生の候補。
  同じ魂が別の生涯で 2 回英雄に認定されていれば、崇敬に関係なく神格化
- 功績: 強い魔物の討伐・戦争に加え、集落の防衛・迷宮の攻略・世界初の発明も数える。死ぬ直前の功績は死後にも評価する
- 魔物の知性: 人型の魔物（ゴブリン系・オーク）が強くなると知性を得て群れを作る。近くの国と争わない取り決めを結ぶこともある
"""
from __future__ import annotations

import numpy as np

from . import growth as G

WEIGHT = {"巨大な羊": 60, "ドラゴン": 60, "オーク": 10, "大魔狼": 10, "ホブゴブリン": 8, "ビッグスライム": 3}
HERO_SCORE = 40.0
DEIFY_CULT = 30.0          # 神格化に必要な崇敬の量
VENERATE = 0.1             # 崇敬する人 1 人が 10 分ごとに英雄へ向ける祈り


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
        self.seen_def = 0
        self.cult: dict[int, float] = {}      # 英雄（人物 ID）への崇敬の量
        self.stats = {"heroes": 0, "brave_awakened": 0, "demon_lords": 0, "intelligent": 0, "monster_pacts": 0,
                      "hero_deaths": 0, "reincarnation_candidates": 0, "posthumous": 0, "cult_total": 0.0, "cult_to_god": 0.0,
                      "dragon_rolls": 0, "dragon_possible": 0, "demon_candidates": 0, "brave_candidates": 0}
        self.seen_inv = 0

    def step(self):
        self._achievements()
        self._deeds()
        self._recognize()
        self._venerate()
        self._titles()
        self._intelligence()
        self._fallen()

    def _deeds(self):
        """討伐以外の功績: 集落の防衛（襲撃を退けた守り手）・世界初の発明。"""
        s = self.sim
        for rec in s.combat.history[self.seen_def:]:
            if rec["cause"] == "monster" and rec["winner"] == rec["sides"][1]:   # 守る側が勝った襲撃
                for i in rec.get("defenders", []):
                    if s.alive[i] and int(s.job[i]) != G.J_SMITH:         # 045: 鍛冶師の防衛も英雄の功績にしない
                        self.score[i] = self.score.get(i, 0.0) + 5.0
        self.seen_def = len(s.combat.history)
        firsts = sorted(s.tech.first.values(), key=lambda x: x["t"])
        for f in firsts[self.seen_inv:]:
            if int(s.job[f["person"]]) != G.J_SMITH:
                self.score[f["person"]] = self.score.get(f["person"], 0.0) + 15.0
        self.seen_inv = len(firsts)

    # ---------- 英雄 ----------
    def _achievements(self):
        """戦いの記録（永続）から、新しく増えた分の功績を足す。"""
        s = self.sim
        ach = s.combat.achievements
        for a in ach[self.seen:]:
            if a["by"][0] != "p":
                continue
            who = a["by"][1]
            if int(s.job[who]) == G.J_SMITH:                     # 045: 鍛冶師は英雄にならない（鍛冶師の間の功績は数えない・持ち越さない）
                continue
            if a["victim"][0] == "m":
                kind = s.monsters.get(a["victim"][1])["kind"]
                pts = WEIGHT.get(kind, 1)
            else:
                pts = 2 if a["cause"] == "war" else 1
            self.score[who] = self.score.get(who, 0.0) + pts
        self.seen = len(ach)
        for i in np.nonzero(s.alive[: s.n] & (s.adv_pts[: s.n] > 0) & (s.job[: s.n] != G.J_SMITH))[0]:   # 迷宮の攻略も功績（鍛冶師は除く）
            self.score[int(i)] = max(self.score.get(int(i), 0.0), float(s.adv_pts[i]) * 1.5)

    def _recognize(self):
        s = self.sim
        for i, sc in self.score.items():
            if sc >= HERO_SCORE and i not in self.heroes and s.alive[i] and int(s.job[i]) != G.J_SMITH:   # 045: 鍛冶師の間は英雄に認めない
                self.heroes[i] = {"t": s.t, "score": sc, "faith": int(s.faith[i])}   # この生涯での認定は 1 回だけ
                soul = self.soul(i)
                soul["hero_count"] += 1
                if soul["hero_count"] >= 2:
                    soul["deify_next"] = True      # 同じ魂が 2 回英雄 → 信仰に関係なく神格化（転生の実装後に使う）
                self.stats["heroes"] += 1
                s.event(f"{self.sim.nm(i)} が英雄と認められた（功績 {sc:.0f}）", person=i)

    def _venerate(self):
        """生きている英雄: 同じ集落の人々・一緒に戦った人々が少しずつ崇敬するようになり、崇敬の量が貯まる。"""
        s = self.sim
        for i in self.heroes:
            h = int(s.settle.home[i])
            if s.alive[i] and h >= 0:
                mem = np.nonzero((s.settle.home[: s.n] == h) & s.alive[: s.n] & (s.revere[: s.n] < 0))[0]
                mem = mem[mem != i]
                s.revere[mem[s.rng.random(mem.size) < 0.02]] = i
        ids = np.nonzero(s.alive[: s.n] & (s.revere[: s.n] >= 0))[0]
        if ids.size:
            for hero, cnt in zip(*np.unique(s.revere[ids], return_counts=True)):
                v = float(cnt) * VENERATE
                self.cult[int(hero)] = self.cult.get(int(hero), 0.0) + v
                self.stats["cult_total"] += v

    def soul(self, i):
        """その人の魂の記録。転生した人は前の生涯から続く魂（英雄の回数を引き継ぐ）、そうでなければこの生涯の新しい魂。"""
        k = self.sim.soul_of.get(i)
        perm = getattr(self, "souls_perm", {})
        if k is not None and k in perm:
            return perm[k]
        return self.souls.setdefault(i, {"lives": [i], "hero_count": 0, "deify_next": False})

    def venerators(self, hero):
        s = self.sim
        return int((s.alive[: s.n] & (s.revere[: s.n] == hero)).sum())

    def _fallen(self):
        """亡くなった人: 英雄なら、人々の崇敬（または同じ魂の 2 回目の英雄）で神格化。崇敬が足りなければ転生の候補。
        英雄に認定される前に亡くなった人も、死ぬまでの功績が基準を超えていれば死後に英雄と認める。"""
        s = self.sim
        for i, sc in list(self.score.items()):
            if i not in self.heroes and not s.alive[i] and sc >= HERO_SCORE and int(s.job[i]) != G.J_SMITH:   # 死後も（鍛冶師のまま亡くなった人は除く）
                self.heroes[i] = {"t": s.t, "score": sc, "posthumous": True}
                soul = self.soul(i)
                soul["hero_count"] += 1
                if soul["hero_count"] >= 2:
                    soul["deify_next"] = True          # 死後の認定で 2 回目になった場合も神格化
                self.stats["heroes"] += 1
                self.stats["posthumous"] += 1
                s.event(f"{self.sim.nm(i)} が死後に英雄と認められた（功績 {sc:.0f}）", person=i)
        for i, h in self.heroes.items():
            if h.get("dead") or s.alive[i]:
                continue
            h["dead"] = s.t
            self.stats["hero_deaths"] += 1
            soul = self.soul(i)
            cult = self.cult.get(i, 0.0)
            if cult >= DEIFY_CULT or soul.get("deify_next"):
                why = "同じ魂の 2 回目の英雄" if soul.get("deify_next") else f"人々の崇敬 {cult:.0f}"
                s.religion.deify(i, cult, why)
                self.stats["cult_to_god"] += cult
                self.cult[i] = 0.0
            else:
                self.reincarnation.append({"soul": i, "t": s.t, "score": h["score"], "cult": cult})
                self.stats["reincarnation_candidates"] += 1
                s.event(f"英雄{self.sim.nm(i)}が亡くなった（崇敬 {cult:.0f} で神格化には届かず、転生の候補として記録）", person=i)

    # ---------- 勇者・魔王 ----------
    def _set_slot(self, name, who, why):
        s = self.sim
        self.slots[name] = who
        self.title_log.append((s.t, name, who, why))
        if who is not None:
            s.event(f"{name}{s.nm(who)}が現れた（{why}）", person=int(who))
        else:
            s.event(f"{name}の称号が空いた（{why}）")

    def _titles(self):
        s = self.sim
        from . import growth as G
        b = self.slots["勇者"]
        if b is not None and not s.alive[b]:
            self._set_slot("勇者", None, f"勇者{self.sim.nm(b)}の死")
        m = self.slots["魔王"]
        if m is not None and not s.monsters.get(m)["alive"]:
            self._set_slot("魔王", None, f"魔王 #{m} の死")
        if self.slots["勇者"] is None and s.rng.random() < 0.003:     # 平和な時代でも、まれに才能ある若者が目覚める
            young = np.nonzero(s.alive[: s.n] & (s.ranks[: s.n, G.F_COMBAT] >= 6))[0]
            self.stats["brave_candidates"] = int(young.size)
            if young.size:
                i = int(young[int(s.rng.integers(young.size))])
                self.stats["brave_awakened"] += 1
                self._set_slot("勇者", i, "才能の目覚め")
        if self.slots["魔王"] is None and s.rng.random() < 0.01:
            cand = [x for x in s.monsters.alive_list() if x.get("intelligent") and x["lv"] >= 9]
            self.stats["demon_candidates"] = len(cand)               # 魔王になれる候補の数（出現しない理由の記録）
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
        return {"英雄": len(self.heroes), "死後の認定": self.stats["posthumous"], "崇敬されている英雄": sum(1 for v in self.cult.values() if v > 0),
                "勇者": self.slots["勇者"], "魔王": self.slots["魔王"], "称号の記録": len(self.title_log),
                "功績の上位": sorted((round(v) for v in self.score.values()), reverse=True)[:5],
                "知性を得た魔物": self.stats["intelligent"], "転生の候補": len(self.reincarnation)}
