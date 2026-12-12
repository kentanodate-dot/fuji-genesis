"""交通のテスト（GPT_TASK:008-4 交通）。固定 fixture（seed 1・30h）。skip しない。"""
import copy
import unittest

import numpy as np

import sim.transport as TR
from sim import growth as G
from sim.sim import Sim
from sim.tech import BIT


def run_hours(seed, h):
    s = Sim(seed)
    while s.t < h * 3600:
        s.step()
    return s


class TestTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        alive = [st for st in self.s.settle.list if st["alive"]]
        self.assertGreaterEqual(len(alive), 2)
        L = self.s.economy.log
        pairs = [(a, b) for i, a in enumerate(alive) for b in alive[i + 1:]
                 if self.s.comp[a["y"], a["x"]] == self.s.comp[b["y"], b["x"]] and L.dist(a, b) >= 10]
        self.assertTrue(pairs)
        self.a, self.b = pairs[0]
        self.key = (min(self.a["id"], self.b["id"]), max(self.a["id"], self.b["id"]))

    def ok(self):
        self.assertEqual(self.s.economy.audit_ok(), {})

    def put(self, st, wood=None, ore=None):
        if wood is not None:
            self.s.settle.stats["wood_cut"] += wood - st["wood"]       # （テストで置いた分を収支に入れる）
            st["wood"] = wood
        if ore is not None:
            d = ore - st.get("ore", 0.0)
            self.s.magic.stats["ore_mined"] += d
            self.s.magic.ore_initial += d
            st["ore"] = ore

    def know(self, st, *ks):
        for k in ks:
            st["known"] = int(st.get("known", 0)) | int(BIT[k])

    def road(self):
        self.s.economy.log.roads[self.key] = self.s.t

    def builders(self, st, n):
        mem = np.nonzero((self.s.settle.home[: self.s.n] == st["id"]) & self.s.alive[: self.s.n])[0]
        self.s.job[mem[:n]] = G.J_BUILDER

    def test_plain_road_is_unchanged(self):
        s, tr = self.s, self.s.transport
        p = tr.plan("food", 10.0, self.a, self.b)
        self.assertEqual(p["mode"], "陸路")                         # 技術がなければ今までと同じ
        self.road()
        sh = s.economy.log.ship("food", 0.0, self.a, self.b, {"kind": "test"})
        self.assertIsNone(sh)
        self.ok()

    def test_rail_needs_tech_materials_labor_and_fuel(self):
        s, tr, a, b = self.s, self.s.transport, self.a, self.b
        self.road()
        s.economy.log.traffic[self.key] = TR.RAIL_TRAFFIC + 1
        for st in (a, b):
            self.know(st, 7, 11, 8, 12, 13, TR.T_RAIL)
            self.put(st, wood=1000.0, ore=1000.0)
            self.builders(st, 3)
        tr.step()
        r = tr.rails[self.key]
        self.assertFalse(r["done"])                                 # 工事には時間（労働）がかかる
        self.assertGreater(tr.stats["rail_ore"], 0.0)
        for _ in range(200):
            tr.step()
            if r["done"]:
                break
        self.assertTrue(r["done"])
        tr.used = {}
        self.put(a, wood=1000.0)
        p = tr.plan("food", 50.0, a, b)
        self.assertEqual(p["mode"], "鉄道")
        self.assertGreater(tr.stats["rail_fuel_wood"], 0.0)
        tr.used = {}
        self.put(a, wood=0.0)
        self.assertNotEqual(tr.plan("food", 50.0, a, b)["mode"], "鉄道")   # 燃料がなければ鉄道は使えない
        tr.used = {}
        self.put(a, wood=1000.0)
        tr.plan("food", TR.RAIL_CAP, a, b)
        self.assertNotEqual(tr.plan("food", 1.0, a, b)["mode"], "鉄道")    # 容量いっぱい
        self.ok()

    def test_rail_is_faster_and_loses_less(self):
        s, tr, a, b = self.s, self.s.transport, self.a, self.b
        L = s.economy.log
        self.road()
        tr.rails[self.key] = {"work": 0, "done": True, "by": a["id"], "t0": 0}
        self.put(a, wood=1000.0)
        a["store"] = a.get("store", 0.0) + 100.0
        s.settle.stats["stored"] += 100.0
        tr.used = {}
        sh_rail = L.ship("food", 40.0, a, b, {"kind": "test"})
        del tr.rails[self.key]
        tr.used = {}
        sh_road = L.ship("food", 40.0, a, b, {"kind": "test"})
        self.assertEqual(sh_rail["mode"], "鉄道")
        self.assertLess(sh_rail["left"], sh_road["left"])
        self.assertLess(sh_rail["loss_mult"], sh_road["loss_mult"])
        for _ in range(sh_road["left"] + 2):
            L.step()
        self.ok()

    def test_teleport_uses_mana(self):
        s, tr, a, b = self.s, self.s.transport, self.a, self.b
        self.know(a, TR.T_TELEPORT)
        mem = np.nonzero((s.settle.home[: s.n] == a["id"]) & s.alive[: s.n])[0]
        s.know[mem[:2]] |= BIT[TR.T_TELEPORT]
        add = 50.0 - s.mana[mem[:2]]
        s.mana[mem[:2]] = 50.0
        s.mana_max[mem[:2]] = np.maximum(s.mana_max[mem[:2]], 50.0)
        s.magic.stats["p_regen"] += float(add.sum())               # （テストで置いた魔力を収支に入れる）
        p = tr.plan("food", 20.0, a, b)
        self.assertEqual(p["mode"], "転移魔法")
        self.assertAlmostEqual(tr.stats["teleport_mana"], 4.0)
        self.ok()

    def test_bridge_and_cars(self):
        s, tr, a, b = self.s, self.s.transport, self.a, self.b
        self.road()
        self.know(a, 7, 11, TR.T_BRIDGE, 8, 12, 13, 14, 16, 18, TR.T_RAIL, TR.T_ENGINE)
        self.know(b, 7, 11, TR.T_BRIDGE)
        for st in (a, b):
            self.put(st, wood=1000.0, ore=1000.0)
            self.builders(st, 3)
        rivers = tr.rivers_on(a, b)
        tr.step()
        self.assertEqual(self.key in tr.bridges, rivers > 0)        # 川があれば橋を架ける
        self.assertGreaterEqual(a.get("cars", 0), 1)
        tr.used = {}
        self.assertEqual(tr.plan("tools", 10.0, a, b)["mode"], "自動車")
        self.assertGreater(tr.stats["car_fuel_ore"], 0.0)
        self.ok()


    # ---------- GPT_TASK:009 ----------
    def test_no_fuel_does_not_use_capacity(self):
        s, tr, a, b = self.s, self.s.transport, self.a, self.b
        self.road()
        tr.rails[self.key] = {"work": 0, "done": True, "by": a["id"], "t0": 0, "id": "X", "a": [0, 0], "b": [0, 0]}
        self.put(a, wood=0.0)
        tr.used = {}
        self.assertNotEqual(tr.plan("food", 50.0, a, b)["mode"], "鉄道")   # 燃料がない
        self.assertEqual(tr.used.get(("rail", self.key), 0.0), 0.0)        # 容量は使っていない
        self.put(a, wood=1000.0)
        self.assertEqual(tr.plan("food", TR.RAIL_CAP, a, b)["mode"], "鉄道")  # 容量いっぱいまで使える
        self.ok()

    def test_facilities_have_ids_and_become_remains(self):
        s, tr, a, b = self.s, self.s.transport, self.a, self.b
        self.road()
        s.economy.log.traffic[self.key] = TR.RAIL_TRAFFIC + 1
        for st in (a, b):
            self.know(st, 7, 11, TR.T_BRIDGE, 8, 12, 13, TR.T_RAIL)
            self.put(st, wood=1000.0, ore=1000.0)
            self.builders(st, 3)
        for _ in range(200):
            tr.step()
            if tr.rails.get(self.key, {}).get("done"):
                break
        r = tr.rails[self.key]
        self.assertTrue(r["id"].startswith(f"S{s.season}-RL"))          # 設備の ID と場所
        self.assertEqual(len(r["a"]), 2)
        ruins = tr.legacy(s.season)
        self.assertTrue(any(x["kind"] == "鉄道跡" and x["id"] == r["id"] for x in ruins))   # 遺構になる
        self.assertTrue(all(x["books"] == 0 for x in ruins))            # 知識は渡さない
        self.ok()

    def test_accident_loses_half_and_is_recorded(self):
        s, tr, a, b = self.s, self.s.transport, self.a, self.b
        L = s.economy.log
        self.road()
        tr.rails[self.key] = {"work": 0, "done": True, "by": a["id"], "t0": 0, "id": "X", "a": [0, 0], "b": [0, 0]}
        self.put(a, wood=1000.0)
        tr.used = {}
        TR.ACCIDENT["鉄道"], p0 = 1.0, TR.ACCIDENT["鉄道"]
        try:
            lost0 = L.stats["lost_wood"]
            sh = L.ship("wood", 40.0, a, b, {"kind": "barter"})
        finally:
            TR.ACCIDENT["鉄道"] = p0
        self.assertEqual(sh["mode"], "鉄道")
        self.assertAlmostEqual(sh["qty"], 20.0)
        self.assertAlmostEqual(L.stats["lost_wood"] - lost0, 20.0)
        self.ok()

    def test_far_trade_by_air_crosses_continents(self):
        s, tr, a = self.s, self.s.transport, self.a
        here = s.comp[a["y"], a["x"]]
        far = next((x for x in s.settle.list if x["alive"] and s.comp[x["y"], x["x"]] != here), None)
        if far is None:
            pts = np.argwhere(s.world.walkable & (s.comp != here) & (s.world.owner < 0))
            y, x = (int(v) for v in pts[len(pts) // 2])
            mem = np.nonzero((s.settle.home[: s.n] == a["id"]) & s.alive[: s.n])[0]
            far = s.settle.found_at(x, y, mem[-4:], why="テスト")
        for st in (a, far):
            st["airport"] = True
            st["airport_id"] = "X"
            self.put(st, wood=500.0, ore=500.0)
        sent0 = s.economy.log.stats["shipped_wood"]
        for _ in range(200):                                            # 10 回に 1 回ほど送る
            tr.used = {}
            tr._far_trade()
            if s.economy.log.stats["shipped_wood"] > sent0:
                break
        self.assertGreater(s.economy.log.stats["shipped_wood"], sent0)  # 別の陸地へ航空で送った
        self.assertTrue(any(x.get("mode") == "航空" for x in s.economy.log.ships))
        self.ok()


if __name__ == "__main__":
    unittest.main()
