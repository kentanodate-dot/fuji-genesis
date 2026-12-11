"""魔力と魔法の基礎・有限の鉱物（Issue #3・#7、SPEC: 魔法体系・魔力の発生と循環・資源の有限性）。

魔力:
- 土地（マス）ごとに容量と残量がある。富士山の周りと山は濃い。使うと減り、容量までしか回復しない（無限に湧かない）
- 個体ごとに魔力量（種族と魔法の才能で決まる。1 割は魔力を持たない）と属性（火・水・風・土・光）
- 生活魔法: 知っている集落では、魔力のある人が土地と自分の魔力を使って倉を冷やす（傷みが減る）
- 治癒魔法: 知っている集落では、土地の魔力を使って病気を減らす
鉱物:
- 山のまわりに有限の鉱脈（鉄・銅・金）。採掘を知る集落は、自分の土地の鉱脈から掘る。掘った分だけ鉱脈が減る
検算: 魔力「今の残量 = 最初 + 回復 − 使った」、鉱物「最初の埋蔵量 = 残り + 掘った」「掘った = 集落の在庫 + 使った」
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .world import T

ELEMENTS = ["火", "水", "風", "土", "光"]
SPECIES_MANA = np.array([1.0, 1.2, 0.6, 2.0, 2.5, 3.0], np.float32)   # 人間・獣人・ドワーフ・魔族・エルフ・龍族
MANA_REGEN = 0.02           # 10 分ごとに容量の 2% まで回復（容量を超えない）
ORES = ["鉄", "銅", "金"]


class Magic:
    def __init__(self, sim):
        self.sim = sim
        w = sim.world
        rng = np.random.default_rng(sim.seed + 777)        # 地形とは別の乱数（今の世界の形を変えない）
        ys, xs = np.mgrid[0:w.h, 0:w.w]
        fx, fy = w.fuji
        d = np.hypot(xs - fx, ys - fy)
        base = 2.0 + 18.0 * np.exp(-d / 40) + 6.0 * (w.terrain == T["山岳"]) + rng.random((w.h, w.w)) * 2
        self.cap = np.where(w.walkable, base, 0.0).astype(np.float64)
        self.mana = self.cap * 0.5
        self.initial = float(self.mana.sum())
        self.stats = {"mana_regen": 0.0, "mana_used": 0.0, "cooled_food": 0.0, "heal_checks": 0, "ore_mined": 0.0, "ore_used": 0.0}
        self.deposits = self._deposits(rng)
        self.ore_initial = float(sum(dp["amount"] for dp in self.deposits))

    def _deposits(self, rng):
        w = self.sim.world
        hills = np.argwhere(w.terrain == T["山岳"])
        out = []
        if len(hills) == 0:
            return out
        for i in rng.choice(len(hills), min(40, len(hills)), replace=False):
            y, x = (int(v) for v in hills[i])
            kind = int(rng.choice(3, p=[0.6, 0.3, 0.1]))
            out.append({"id": len(out), "x": x, "y": y, "kind": ORES[kind], "amount": float(rng.integers(200, 800)), "state": "未発見"})
        return out

    # ---------- 個体 ----------
    def born(self, i: int):
        """生まれた時の魔力量と属性（才能と種族で決まる。1 割は魔力を持たない）。"""
        s = self.sim
        if s.rng.random() < 0.1:
            s.mana_max[i] = 0.0
        else:
            s.mana_max[i] = 10.0 * SPECIES_MANA[s.species[i]] * G.RANK_MULT[s.ranks[i, G.F_MAGIC]]
        s.mana[i] = s.mana_max[i]
        s.affinity[i] = int(s.rng.integers(len(ELEMENTS)))

    # ---------- 土地の魔力 ----------
    def area(self, st):
        r = st.get("radius", 6)
        return max(0, st["y"] - r), st["y"] + r + 1, max(0, st["x"] - r), st["x"] + r + 1

    def land_mana(self, st) -> float:
        y0, y1, x0, x1 = self.area(st)
        return float(self.mana[y0:y1, x0:x1].sum())

    def use_land(self, st, amt: float) -> float:
        """集落の土地から魔力を使う（あるだけ）。使った量を返す。"""
        y0, y1, x0, x1 = self.area(st)
        m = self.mana[y0:y1, x0:x1]
        tot = float(m.sum())
        if tot <= 0 or amt <= 0:
            return 0.0
        take = min(amt, tot)
        m *= 1 - take / tot
        self.stats["mana_used"] += take
        return take

    def step(self):
        """10 分ごと: 土地の魔力が容量まで回復、個体の魔力も回復、集落の魔法と採掘。"""
        s = self.sim
        before = float(self.mana.sum())
        self.mana = np.minimum(self.cap, self.mana + self.cap * MANA_REGEN)
        self.stats["mana_regen"] += float(self.mana.sum()) - before
        n = s.n
        s.mana[:n] = np.minimum(s.mana_max[:n], s.mana[:n] + s.mana_max[:n] * 0.1)
        from .tech import has
        for st in s.settle.list:
            if not st["alive"]:
                continue
            st["cooled"] = False
            st["healing"] = False
            if has(st, 15) and st["store"] > 1:
                self._cool(st)
            if has(st, 17):
                st["healing"] = self.use_land(st, 5.0) >= 5.0 - 1e-9
                self.stats["heal_checks"] += int(st["healing"])
            if has(st, 12):
                self._mine(st)

    def _cool(self, st):
        """生活魔法: 魔力のある所属者が、自分の魔力と土地の魔力で倉を冷やす（その回の傷みが 3 割減る）。"""
        s = self.sim
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.mana[: s.n] >= 2.0))[0]
        if mem.size == 0:
            return
        need = 0.01 * st["store"]
        used = self.use_land(st, need)
        if used < need - 1e-9:
            return
        s.mana[mem[: max(1, mem.size // 5)]] -= 2.0
        st["cooled"] = True
        self.stats["cooled_food"] += st["store"]
        s.gain(mem[: max(1, mem.size // 5)], G.F_MAGIC, 1.0)

    # ---------- 鉱物 ----------
    def _mine(self, st):
        s = self.sim
        y0, y1, x0, x1 = self.area(st)
        mine = [dp for dp in self.deposits if dp["amount"] > 0 and y0 <= dp["y"] < y1 and x0 <= dp["x"] < x1]
        if not mine:
            return
        rate = 0.05 * st.get("members", 0)
        for dp in mine:
            take = min(dp["amount"], rate)
            dp["amount"] -= take
            st["ore"] = st.get("ore", 0.0) + take
            self.stats["ore_mined"] += take
            if dp["state"] == "未発見":
                dp["state"] = "採掘中"
                s.event(f"{st['name']}が{dp['kind']}の鉱脈を掘り始めた", settlement=st["id"])
            if dp["amount"] <= 1e-9:
                dp["state"] = "枯渇"
                s.event(f"{st['name']}の{dp['kind']}の鉱脈が掘り尽くされた", settlement=st["id"])

    def use_ore(self, st, amt) -> float:
        amt = min(amt, st.get("ore", 0.0))
        st["ore"] = st.get("ore", 0.0) - amt
        self.stats["ore_used"] += amt
        return amt

    def audit(self) -> dict:
        s = self.sim
        ore_left = sum(dp["amount"] for dp in self.deposits)
        ore_held = sum(st.get("ore", 0.0) for st in s.settle.list)
        return {"mana": float(self.mana.sum()) - (self.initial + self.stats["mana_regen"] - self.stats["mana_used"]),
                "mana_over_cap": float(max(0.0, (self.mana - self.cap).max())),
                "ore_ground": self.ore_initial - (ore_left + self.stats["ore_mined"]),
                "ore_flow": self.stats["ore_mined"] - (ore_held + self.stats["ore_used"])}

    def audit_scale(self) -> dict:
        return {"mana": max(1.0, self.initial + self.stats["mana_regen"]), "mana_over_cap": 1.0,
                "ore_ground": max(1.0, self.ore_initial), "ore_flow": max(1.0, self.stats["ore_mined"])}

    def summary(self) -> dict:
        s = self.sim
        alive = s.alive[: s.n]
        return {"土地の魔力(残/容量)": f"{self.mana.sum():.0f}/{self.cap.sum():.0f}",
                "魔力のない人": int((s.mana_max[: s.n][alive] <= 0).sum()),
                "鉱脈(採掘中/枯渇)": f"{sum(dp['state'] == '採掘中' for dp in self.deposits)}/{sum(dp['state'] == '枯渇' for dp in self.deposits)}",
                "掘った鉱石": round(self.stats["ore_mined"], 1)}
