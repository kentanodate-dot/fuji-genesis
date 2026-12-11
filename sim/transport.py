"""交通（SPEC: 交通・物流。道路・鉄道による移動改善。どれも技術・材料・労働・燃料・容量が要る）。

物流（logistics.py）の「積み出し → 輸送中 → 到着」はそのまま。ここでは、荷を積む時にどの手段で運ぶかを決め、
速さ・途中で失う割合・燃料を変える。燃料や容量が足りなければ、今まで通りの陸路（道路があれば道路）で運ぶ。
- 橋（技術「橋梁」＝石材加工＋車輪）: 川を渡る道路に架ける（川のマス 1 つで木材 2・鉱石 1）。速さ 1.2 倍・失う割合 0.8 倍
- 鉄道（技術「鉄道」＝舗装道路＋冶金）: 往来の多い道路に敷く（1 マスで鉱石 1・木材 0.5、工事は大工の労働で進む）。
  速さ 4 倍・失う割合 0.2 倍。1 本の線で 10 分に 150 まで。燃料は荷 1 につき木材 0.02（積み出す集落が払う）
- 自動車（技術「内燃機関」＝鉄道＋魔導工学）: 集落が車を作る（1 台 鉱石 5・最大 5 台）。道路のある線で速さ 2 倍・失う割合 0.5 倍。
  1 台 10 分に 40 まで。燃料は荷 1 につき鉱石 0.01
- 航空（技術「飛行機」＝内燃機関＋魔法理論）: 空港（木材 40・鉱石 30）のある集落の間（陸続きでなくても）で、遠い（40 マス以上）時に使う。
  1 回で着く。10 分に 30 まで。燃料は荷 1 につき鉱石 0.05
- 転移魔法（技術「転移魔法」＝魔導工学＋翻訳魔法）: 術者の魔力で荷を送る（荷 1 につき魔力 0.2）。1 回で着き、失わない
検算: 使った木材・鉱石・魔力はそれぞれの台帳へ（木材は economy の木材の式、鉱石は use_ore、魔力は magic.spend）
"""
from __future__ import annotations

import numpy as np

from .world import T

T_BRIDGE, T_RAIL, T_ENGINE, T_FLIGHT, T_TELEPORT = 27, 28, 29, 30, 31
BRIDGE_WOOD, BRIDGE_ORE = 2.0, 1.0
RAIL_ORE, RAIL_WOOD = 1.0, 0.5
RAIL_WORK = 2.0             # 1 マスあたりの工事（大工 1 人・10 分で 1）
RAIL_TRAFFIC = 300.0
RAIL_CAP = 150.0
RAIL_FUEL_WOOD = 0.02
CAR_ORE, MAX_CARS, CAR_CAP, CAR_FUEL_ORE = 5.0, 5, 40.0, 0.01
AIRPORT_WOOD, AIRPORT_ORE, AIR_CAP, AIR_FUEL_ORE, AIR_MIN_DIST = 40.0, 30.0, 30.0, 0.05, 40
TELEPORT_MANA = 0.2

MODES = {"陸路": (1.0, 1.0), "橋": (1.2, 0.8), "鉄道": (4.0, 0.2), "自動車": (2.0, 0.5)}


class Transport:
    def __init__(self, sim):
        self.sim = sim
        self.bridges: dict[tuple[int, int], int] = {}            # 道路 → 架けた橋の数（川のマス）
        self.rails: dict[tuple[int, int], dict] = {}             # 道路 → {"work": 残りの工事, "done": bool}
        self.used: dict = {}                                     # この回に使った容量
        self.stats = {"bridge_wood": 0.0, "bridge_ore": 0.0, "rail_wood": 0.0, "rail_ore": 0.0, "rail_fuel_wood": 0.0,
                      "car_ore": 0.0, "car_fuel_ore": 0.0, "airport_wood": 0.0, "airport_ore": 0.0, "air_fuel_ore": 0.0,
                      "teleport_mana": 0.0, "bridges": 0, "rails": 0, "cars": 0, "airports": 0, "no_fuel": 0, "full": 0}
        self.by_mode: dict[str, float] = {}

    # ---------- 道の上の川 ----------
    def rivers_on(self, a, b) -> int:
        """a から b への道（縦・横の直線）が通る川のマスの数。"""
        w = self.sim.world
        xs = np.linspace(a["x"], b["x"], abs(a["x"] - b["x"]) + 1).astype(int)
        ys = np.linspace(a["y"], b["y"], abs(a["y"] - b["y"]) + 1).astype(int)
        n = int((w.terrain[a["y"], xs] == T["河川"]).sum()) + int((w.terrain[ys, b["x"]] == T["河川"]).sum())
        return n

    # ---------- 毎回（作る） ----------
    def step(self):
        from .tech import has
        s = self.sim
        L = s.economy.log
        sl = s.settle.list
        self.used = {}
        for key in list(L.roads):
            a, b = sl[key[0]], sl[key[1]]
            if not (a["alive"] and b["alive"]):
                continue
            builder = a if a["research"] >= b["research"] else b
            self._bridge(key, a, b, builder, has)
            self._rail(key, a, b, builder, has)
        for st in sl:
            if not st["alive"]:
                continue
            if has(st, T_ENGINE) and st.get("cars", 0) < MAX_CARS and st.get("ore", 0.0) >= CAR_ORE * 2:
                self.stats["car_ore"] += s.magic.use_ore(st, CAR_ORE)
                st["cars"] = st.get("cars", 0) + 1
                self.stats["cars"] += 1
                if st["cars"] == 1:
                    s.event(f"{st['name']}で最初の自動車が走った", settlement=st["id"])
            if has(st, T_FLIGHT) and not st.get("airport") and st["wood"] >= AIRPORT_WOOD and st.get("ore", 0.0) >= AIRPORT_ORE \
                    and self._builders(st) >= 3:
                st["wood"] -= AIRPORT_WOOD
                self.stats["airport_wood"] += AIRPORT_WOOD
                self.stats["airport_ore"] += s.magic.use_ore(st, AIRPORT_ORE)
                st["airport"] = True
                self.stats["airports"] += 1
                s.event(f"{st['name']}に空港ができた", settlement=st["id"])

    def _builders(self, st) -> int:
        s = self.sim
        from . import growth as G
        return int(np.count_nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.job[: s.n] == G.J_BUILDER)))

    def _bridge(self, key, a, b, builder, has):
        if key in self.bridges or not has(builder, T_BRIDGE):
            return
        n = self.rivers_on(a, b)
        if n == 0:
            return
        if builder["wood"] < BRIDGE_WOOD * n or builder.get("ore", 0.0) < BRIDGE_ORE * n or self._builders(builder) < 2:
            return
        builder["wood"] -= BRIDGE_WOOD * n
        self.stats["bridge_wood"] += BRIDGE_WOOD * n
        self.stats["bridge_ore"] += self.sim.magic.use_ore(builder, BRIDGE_ORE * n)
        self.bridges[key] = n
        self.stats["bridges"] += 1
        self.sim.event(f"{a['name']}と{b['name']}の間の川に橋が架かった", settlement=builder["id"])

    def _rail(self, key, a, b, builder, has):
        s = self.sim
        L = s.economy.log
        r = self.rails.get(key)
        if r is None:
            if not has(builder, T_RAIL) or L.traffic.get(key, 0.0) < RAIL_TRAFFIC:
                return
            tiles = L.dist(a, b)
            if builder.get("ore", 0.0) < RAIL_ORE * tiles or builder["wood"] < RAIL_WOOD * tiles:
                return
            builder["wood"] -= RAIL_WOOD * tiles
            self.stats["rail_wood"] += RAIL_WOOD * tiles
            self.stats["rail_ore"] += s.magic.use_ore(builder, RAIL_ORE * tiles)
            r = self.rails[key] = {"work": RAIL_WORK * tiles, "done": False, "by": builder["id"], "t0": s.t}
            s.event(f"{a['name']}と{b['name']}の間で鉄道の工事が始まった", settlement=builder["id"])
        if r["done"]:
            return
        r["work"] -= self._builders(sl_get(s, r["by"]))            # 工事は大工の労働で進む
        if r["work"] <= 0:
            r["done"] = True
            self.stats["rails"] += 1
            s.event(f"{a['name']}と{b['name']}の間に鉄道が開通した", settlement=r["by"])

    # ---------- 荷を積む時 ----------
    def plan(self, good, qty, src, dst) -> dict:
        """どの手段で運ぶか（燃料を払い、容量を使う）。返り値: {"mode", "speed", "loss", "instant"}。"""
        from .tech import has
        s = self.sim
        L = s.economy.log
        key = (min(src["id"], dst["id"]), max(src["id"], dst["id"]))
        road = key in L.roads
        dist = L.dist(src, dst)
        if has(src, T_TELEPORT) and self._teleport(src, qty):
            return self._use("転移魔法", qty, 1.0, 0.0, True)
        if src.get("airport") and dst.get("airport") and dist >= AIR_MIN_DIST and self._cap(("air", src["id"]), qty, AIR_CAP):
            if self._ore_fuel(src, qty * AIR_FUEL_ORE, "air_fuel_ore"):
                return self._use("航空", qty, 1.0, 0.1, True)
        r = self.rails.get(key)
        if road and r and r["done"] and self._cap(("rail", key), qty, RAIL_CAP):
            fuel = qty * RAIL_FUEL_WOOD * (0.5 if has(src, 34) else 1.0)   # 蒸気機関で燃料半分
            if src["wood"] >= fuel:
                src["wood"] -= fuel
                self.stats["rail_fuel_wood"] += fuel
                return self._use("鉄道", qty, *MODES["鉄道"], False)
            self.stats["no_fuel"] += 1
        if road and src.get("cars", 0) and self._cap(("car", src["id"]), qty, CAR_CAP * src["cars"]):
            if self._ore_fuel(src, qty * CAR_FUEL_ORE, "car_fuel_ore"):
                return self._use("自動車", qty, *MODES["自動車"], False)
        if road and key in self.bridges:
            return self._use("橋", qty, *MODES["橋"], False)
        return self._use("陸路", qty, *MODES["陸路"], False)

    def _use(self, mode, qty, speed, loss, instant):
        self.by_mode[mode] = self.by_mode.get(mode, 0.0) + qty
        return {"mode": mode, "speed": speed, "loss": loss, "instant": instant}

    def _cap(self, k, qty, cap) -> bool:
        if self.used.get(k, 0.0) + qty > cap:
            self.stats["full"] += 1
            return False
        self.used[k] = self.used.get(k, 0.0) + qty
        return True

    def _ore_fuel(self, st, amt, stat) -> bool:
        if st.get("ore", 0.0) < amt:
            self.stats["no_fuel"] += 1
            return False
        self.stats[stat] += self.sim.magic.use_ore(st, amt)
        return True

    def _teleport(self, st, qty) -> bool:
        s = self.sim
        cost = qty * TELEPORT_MANA
        who = s.magic.casters(st, T_TELEPORT, min(cost, 5.0))
        if who.size == 0 or float(s.mana[who].sum()) < cost:
            return False
        left = cost
        for i in who:
            c = min(left, float(s.mana[i]))
            s.magic.spend(np.array([i]), c)
            left -= c
            if left <= 1e-12:
                break
        self.stats["teleport_mana"] += cost
        return True

    def wood_used(self) -> float:
        st = self.stats
        return st["bridge_wood"] + st["rail_wood"] + st["rail_fuel_wood"] + st["airport_wood"]

    def summary(self) -> dict:
        return {"橋": len(self.bridges), "鉄道（開通/工事中）": f"{sum(r['done'] for r in self.rails.values())}/{sum(not r['done'] for r in self.rails.values())}",
                "自動車": self.stats["cars"], "空港": self.stats["airports"],
                "手段ごとの荷": {k: round(v, 1) for k, v in self.by_mode.items()}, "燃料不足": self.stats["no_fuel"], "容量いっぱい": self.stats["full"]}


def sl_get(s, sid):
    return s.settle.list[sid]
