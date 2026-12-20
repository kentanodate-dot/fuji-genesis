"""装備（Issue #8、SPEC: 装備・アイテム個体管理）。武器・防具は一つずつ ID と履歴を持つ。

- 製作: 大工（鍛冶）が素材を実際に使って作る。石（木材 1）・青銅/鉄（冶金を知り鉱石 2＋木材 1）。品質は作り手の生産の能力・才能で決まる
- 種類: 剣・槍・弓（射程 4）・杖（魔法の力）・鎧。品質 粗悪/普通/良品/名品/伝説。耐久があり、戦うと減り、0 で壊れる
- 置き場所: 集落の武器庫か、持ち主（1 人が武器 1・鎧 1。同じ品を 2 人が同時に持つことはない）
- 戦いの前に武器庫から持たせ、戦いの後で傷む。修理は木材を使う
- 持ち主の死: 戦死なら勝った側の武器庫へ（戦利品）、それ以外は子へ、子がいなければ集落の武器庫へ。行き先を履歴に残す
- 魔法の付与: 魔法理論を知る術者が自分の魔力 20 を使って、武器に属性を付ける
- 進化: その品で倒した数が増えると品質が上がり、伝説の品には名前が付く
- 能力と装備の効果は分けて計算する（能力・経験・才能は本人、装備は品の値）
検算: 「作った数 = 今ある数 + 壊れた数」、素材（木材・鉱石）は経済・魔法の検算に入る
"""
from __future__ import annotations

import numpy as np

from . import growth as G

KINDS = {"剣": (6.0, 0.0, 1), "槍": (5.0, 1.0, 1), "弓": (4.0, 0.0, 4), "杖": (2.0, 0.0, 1), "鎧": (0.0, 6.0, 0)}  # 攻撃・防御・射程
MATERIAL = {"石": 1.0, "青銅": 1.6, "鉄": 2.2}
QUALITY = ["粗悪", "普通", "良品", "名品", "伝説"]
QMULT = [0.7, 1.0, 1.3, 1.7, 2.5]
DUR = {"石": 20.0, "青銅": 40.0, "鉄": 60.0}
LEGEND_NAMES = list("嵐雷焔蒼月星天龍神光影")


class Equipment:
    def __init__(self, sim):
        self.sim = sim
        self.items: list[dict] = []
        self.stats = {"made": 0, "broken": 0, "repaired": 0, "looted": 0, "inherited": 0, "enchanted": 0, "evolved": 0, "legends": 0,
                      "equip_wood": 0.0, "equip_ore": 0.0, "repair_wood": 0.0}

    # ---------- 製作 ----------
    def step(self):
        s = self.sim
        self._orphans()
        for st in s.settle.list:
            if st["alive"]:
                self._make(st)
                self._repair(st)
                self._enchant(st)

    def armory(self, st):
        return [it for it in self.items if it["alive"] and it["where"] == ("s", st["id"])]

    def _make(self, st):
        """必要な時（戦争中・魔物に襲われた・国がある）に、武器庫が足りなければ作る。"""
        s = self.sim
        from .tech import has
        nid = st.get("nation", -1)
        war = nid >= 0 and any(s.nations.rel[k]["war"] for k in s.nations.active if nid in k)
        threat = war or st.get("raided_t", -1e9) > s.t - 30 * 600 or nid >= 0
        if not threat:
            return
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        smiths = mem[s.job[mem] == G.J_BUILDER]
        stock = len(self.armory(st))
        want = int(0.3 * st.get("members", 0)) - stock
        for i in smiths[: max(0, min(3, want))]:
            metal = has(st, 13) and st.get("ore", 0.0) >= 2
            mat = ("鉄" if has(st, 18) or st.get("ore", 0) > 20 else "青銅") if metal else "石"
            if st["wood"] < 1:
                return
            st["wood"] -= 1.0
            self.stats["equip_wood"] += 1.0
            if metal:
                s.magic.use_ore(st, 2.0)
                self.stats["equip_ore"] += 2.0
            kind = str(s.rng.choice(list(KINDS), p=[0.3, 0.25, 0.2, 0.05, 0.2]))
            lv = float(G.level_of(s.exp[i, G.F_PROD]))
            q = int(np.clip(np.floor(0.8 + lv / 15 + (s.ranks[i, G.F_PROD] - 2) * 0.25 + s.rng.normal(0, 0.6)), 0, 3))  # 腕（レベル）と才能
            self.new(kind, mat, q, int(i), ("s", st["id"]))
            s.gain(np.array([int(i)]), G.F_PROD, 3.0)

    def new(self, kind, mat, q, maker, where):
        it = {"id": len(self.items), "kind": kind, "mat": mat, "q": q, "dur": DUR[mat], "dur_max": DUR[mat], "maker": maker,
              "where": where, "t": self.sim.t, "alive": True, "kills": 0, "enchant": None, "name": None,
              "history": [(self.sim.t, f"{QUALITY[q]}の{mat}の{kind}を {maker} が作った")]}
        self.items.append(it)
        self.stats["made"] += 1
        return it

    def _repair(self, st):
        for it in self.armory(st):
            if it["dur"] < 0.5 * it["dur_max"] and st["wood"] >= 0.5:
                st["wood"] -= 0.5
                self.stats["repair_wood"] += 0.5
                it["dur"] = it["dur_max"]
                it["history"].append((self.sim.t, "修理された"))
                self.stats["repaired"] += 1
                return

    def _enchant(self, st):
        s = self.sim
        from .tech import BIT
        mages = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & ((s.know[: s.n] & BIT[16]) != 0) & (s.mana[: s.n] >= 20))[0]
        plain = [it for it in self.armory(st) if it["enchant"] is None]          # 武器にも鎧にも付与する（GPT_TASK:011）
        if mages.size == 0 or not plain or s.rng.random() > 0.2:
            return
        from . import growth as G
        m = int(mages[np.argmax(s.ability[mages, G.F_MAGIC])])                  # 魔法の能力の高い術者が付与する
        s.magic.spend(np.array([m]), 20.0)
        it = plain[0]
        it["enchant"] = int(s.affinity[m])
        ab = float(s.ability[m, G.F_MAGIC])
        it["enchant_lv"] = 1 + int(ab >= 40) + int(ab >= 70)                    # 付与の段階（術者の腕で決まる。値は暫定）
        it["enchanter"] = m
        it["history"].append((s.t, f"{m} が魔法を付与した（段階 {it['enchant_lv']}）"))
        s.gain(np.array([m]), G.F_MAGIC, 2.0)
        self.stats["enchanted"] += 1
        fan = getattr(s, "fantasy", None)
        if fan is not None:
            fan.on_enchant(m)

    # ---------- 持たせる・戦いの後 ----------
    def held(self, i, slot):
        k = int(self.sim.weapon[i] if slot == "w" else self.sim.armor[i])
        return self.items[k] if k >= 0 and self.items[k]["alive"] else None

    def arm(self, ids, st):
        """戦いの前に、武器庫から武器と鎧を持たせる（すでに持っている人はそのまま）。"""
        s = self.sim
        if st is None:
            return
        stock = self.armory(st)
        ws = [it for it in stock if it["kind"] != "鎧"]
        ar = [it for it in stock if it["kind"] == "鎧"]
        for i in ids:
            i = int(i)
            if self.held(i, "w") is None and ws:
                self._give(ws.pop(), i, "w")
            if self.held(i, "a") is None and ar:
                self._give(ar.pop(), i, "a")

    def _give(self, it, i, slot):
        s = self.sim
        it["where"] = ("p", i)
        if slot == "w":
            s.weapon[i] = it["id"]
        else:
            s.armor[i] = it["id"]
        it["history"].append((s.t, f"{i} が持った"))

    def bonus(self, i):
        """装備の効果（本人の能力とは別）: 攻撃・防御・射程・付与の属性。"""
        w, a = self.held(i, "w"), self.held(i, "a")
        atk = dfn = 0.0
        rng = None
        elem = None
        if w:
            base = KINDS[w["kind"]]
            atk = base[0] * MATERIAL[w["mat"]] * QMULT[w["q"]] * (1 + 0.1 * w.get("enchant_lv", 0)) * (1.2 if w.get("sacred") else 1.0)
            rng = base[2]
            elem = w["enchant"]
        if a:
            dfn = KINDS["鎧"][1] * MATERIAL[a["mat"]] * QMULT[a["q"]] * (1 + 0.1 * a.get("enchant_lv", 0)) * (1.2 if a.get("sacred") else 1.0)
        return atk, dfn, rng, elem, (w["kind"] if w else None)

    def wear(self, i, hits_taken, killed):
        """戦いの後: 武器は使った分、鎧は受けた分だけ傷む。0 になれば壊れる。"""
        w, a = self.held(i, "w"), self.held(i, "a")
        if w:
            w["dur"] -= 1.0 + killed
            w["kills"] += killed
            self._evolve(w, i)
            if w["dur"] <= 0:
                self._break(w, i, "w")
        if a and hits_taken > 0:
            a["dur"] -= hits_taken / 20
            if a["dur"] <= 0:
                self._break(a, i, "a")

    def _break(self, it, i, slot):
        s = self.sim
        it["alive"] = False
        it["where"] = ("壊れた", i)
        it["history"].append((s.t, f"{i} が使っていて壊れた"))
        if slot == "w":
            s.weapon[i] = -1
        else:
            s.armor[i] = -1
        self.stats["broken"] += 1

    def _evolve(self, it, i):
        s = self.sim
        need = {1: 5, 2: 15, 3: 40}.get(it["q"])
        if need and it["kills"] >= need:
            it["q"] += 1
            it["history"].append((s.t, f"功績で{QUALITY[it['q']]}になった（倒した数 {it['kills']}）"))
            self.stats["evolved"] += 1
            if it["q"] == 4:
                it["name"] = "".join(s.rng.choice(LEGEND_NAMES, 2)) + it["kind"]
                self.stats["legends"] += 1
                s.event(f"伝説の{it['kind']}「{it['name']}」が生まれた（持ち主 {s.nm(i)}・倒した数 {it['kills']}）", person=i, item=it["id"])

    # ---------- 持ち主の死 ----------
    def on_death(self, i, loot_to=None):
        """戦死: 勝った側の集落（loot_to）へ。それ以外は後で _orphans が子か武器庫へ運ぶ。"""
        s = self.sim
        for slot in ("w", "a"):
            it = self.held(i, slot)
            if it is None or loot_to is None:
                continue
            it["where"] = ("s", loot_to["id"])
            it["history"].append((s.t, f"{i} の戦死で {loot_to['name']} の戦利品になった"))
            self.stats["looted"] += 1
            if slot == "w":
                s.weapon[i] = -1
            else:
                s.armor[i] = -1

    def _orphans(self):
        """亡くなった人が持っていた品: 子へ（持っていなければ）、いなければ集落の武器庫へ、集落もなければその場に残る。"""
        s = self.sim
        for it in self.items:
            if not it["alive"] or it["where"][0] != "p":
                continue
            i = it["where"][1]
            if s.alive[i]:
                continue
            slot = "w" if it["kind"] != "鎧" else "a"
            if slot == "w":
                s.weapon[i] = -1
            else:
                s.armor[i] = -1
            kids = np.nonzero(s.alive[: s.n] & ((s.mother[: s.n] == i) | (s.father[: s.n] == i)))[0]
            kids = [int(k) for k in kids if self.held(int(k), slot) is None]
            if kids:
                self._give(it, kids[0], slot)
                it["history"].append((s.t, f"{i} から子の {kids[0]} が受け継いだ"))
                self.stats["inherited"] += 1
                continue
            h = int(s.settle.home[i])
            if h >= 0 and s.settle.list[h]["alive"]:
                it["where"] = ("s", h)
                it["history"].append((s.t, f"{i} の死で {s.settle.list[h]['name']} の武器庫へ"))
            else:
                it["where"] = ("地面", int(s.x[i]), int(s.y[i]))
                it["history"].append((s.t, f"{i} の死でその場に残された"))

    def audit(self) -> dict:
        s = self.sim
        alive = sum(1 for it in self.items if it["alive"])
        two = 0
        owners = {}
        for it in self.items:
            if it["alive"] and it["where"][0] == "p":
                owners.setdefault((it["where"][1], it["kind"] == "鎧"), []).append(it["id"])
        two = sum(len(v) - 1 for v in owners.values() if len(v) > 1)
        return {"items": alive - (self.stats["made"] - self.stats["broken"]), "double_held": float(two)}

    def summary(self) -> dict:
        al = [it for it in self.items if it["alive"]]
        q = {}
        for it in al:
            q[QUALITY[it["q"]]] = q.get(QUALITY[it["q"]], 0) + 1
        return {"装備": len(al), "品質": q, "壊れた": self.stats["broken"], "伝説": [it["name"] for it in al if it["name"]],
                "戦利品": self.stats["looted"], "受け継ぎ": self.stats["inherited"], "付与": self.stats["enchanted"]}
