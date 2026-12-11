"""海洋のテスト（GPT_TASK:008-4 海洋）。固定 fixture（seed 1・30h）。skip しない。"""
import copy
import unittest

import numpy as np

import sim.ocean as O
from sim import growth as G
from sim.sim import Sim
from sim.tech import BIT


def run_hours(seed, h):
    s = Sim(seed)
    while s.t < h * 3600:
        s.step()
    return s


class TestOcean(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        oc = self.s.ocean
        self.coastal = [st for st in self.s.settle.list if st["alive"] and oc.coastal(st) is not None]
        self.assertGreaterEqual(len(self.coastal), 1)
        self.st = self.coastal[0]
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]

    def ok(self):
        self.assertEqual(self.s.economy.audit_ok(), {})

    def wood(self, st, v):
        self.s.settle.stats["wood_cut"] += v - st["wood"]          # （テストで木材を置いた分を収支に入れる）
        st["wood"] = v

    def test_fishing_takes_real_fish(self):
        s, oc, st = self.s, self.s.ocean, self.st
        st["known"] = int(st.get("known", 0)) | int(BIT[23])
        s.job[self.mem[:6]] = G.J_FISHER
        f0, food0 = float(oc.fish.sum()), st["store"]
        oc._fishing(st)
        self.assertLess(float(oc.fish.sum()), f0)                     # 実際に魚が減り
        self.assertGreater(st["store"], food0)                       # 倉の食料が増える
        self.ok()

    def test_overfishing_depletes(self):
        s, oc, st = self.s, self.s.ocean, self.st
        s.job[self.mem] = G.J_FISHER
        cy, cx = oc.coastal(st)
        ry, rx = cy // O.CELL, cx // O.CELL
        before = oc.fish[max(0, ry - 1):ry + 2, max(0, rx - 1):rx + 2].sum()
        for _ in range(300):
            oc._fishing(st)
        self.assertLess(oc.fish[max(0, ry - 1):ry + 2, max(0, rx - 1):rx + 2].sum(), before * 0.3)   # 獲りすぎれば減る
        self.ok()

    def test_port_and_ships_need_tech_and_wood(self):
        s, oc, st = self.s, self.s.ocean, self.st
        self.wood(st, 200.0)
        st["known"] = int(st.get("known", 0)) & ~int(BIT[24])
        oc.step()
        self.assertFalse(st.get("port"))                              # 造船を知らなければ港はできない
        st["known"] = int(st.get("known", 0)) | int(BIT[24]) | int(BIT[23]) | int(BIT[11])
        oc._shipyard(st); oc._shipyard(st)
        self.assertTrue(st.get("port"))
        self.assertGreaterEqual(st.get("ships", 0), 1)
        self.ok()                                                     # 木材の収支・船の数

    def test_storm_sinks_and_records(self):
        s, oc, st = self.s, self.s.ocean, self.st
        st["port"], st["ships"] = True, 1
        oc.ships_built += 1
        st["store"] += 500.0; s.settle.stats["stored"] += 500.0
        crew = list(self.mem[:8]); s.hunger[crew] = 0
        oc._launch(st, {"x": st["x"] + 50, "y": st["y"], "island": True}, {}, crew=crew, kind="移住")
        O.STORM_P, p0 = 1.0, O.STORM_P
        try:
            oc._sail()
        finally:
            O.STORM_P = p0
        self.assertFalse(s.alive[crew].any())                         # 船乗りは海に消える
        self.assertTrue((s.cause[crew] == 9).all())                   # 死因は海難
        self.assertEqual(oc.stats["ships_lost"], 1)
        self.ok()

    def test_colonize_island(self):
        s, oc, st = self.s, self.s.ocean, self.st
        here = s.comp[st["y"], st["x"]]
        coast = oc._coastline()
        pts = np.argwhere(coast & (s.comp != here) & (s.world.owner < 0))
        y, x = (int(v) for v in pts[0])
        st["port"], st["ships"] = True, 1
        oc.ships_built += 1
        st["store"] += 500.0; s.settle.stats["stored"] += 500.0
        adults = self.mem[s.adults(self.mem)][:6]
        s.hunger[adults] = 0
        n0 = len(s.settle.list)
        oc._launch(st, {"x": x, "y": y, "island": True}, {}, crew=list(adults), kind="移住")
        self.assertTrue(s.aboard[adults].all())                       # 船の上
        O.STORM_P, p0 = 0.0, O.STORM_P
        try:
            for _ in range(60):
                oc._sail()
                if len(s.settle.list) > n0:
                    break
        finally:
            O.STORM_P = p0
        new = s.settle.list[-1]
        self.assertGreater(len(s.settle.list), n0)                    # 島に新しい集落
        self.assertNotEqual(s.comp[new["y"], new["x"]], here)         # 別の陸地（海を渡った）
        self.assertFalse(s.aboard[adults].any())
        self.assertTrue((s.settle.home[adults] == new["id"]).all())
        self.ok()

    def test_sea_monster_lives_at_sea(self):
        s, oc = self.s, self.s.ocean
        w = s.world
        sea = np.argwhere(~w.walkable)
        y, x = (int(v) for v in sea[len(sea) // 2])
        m = s.monsters.new("大海蛇", x, y); m["sea"] = True; m["comp"] = -2
        s.monsters.stats["spawned"] += 1
        for _ in range(20):
            oc._sea_monsters()
            self.assertFalse(w.walkable[m["y"], m["x"]])               # 海の上だけを動く
        self.assertGreater(oc.stats["fish_eaten"], 0)                 # 魚を食べる
        self.ok()

    def test_end_times_empty_the_sea(self):
        s, oc = self.s, self.s.ocean
        E = s.endtimes
        E.cap0, E.reg0, E.t0 = s.world.food_cap.copy(), s.world.regen.copy(), s.t
        from sim.config import FIXED
        s.t = FIXED["season_hours"] * 3600                            # 食料生産が 0 になる時点
        K0 = oc.K.copy()
        E._collapse()
        self.assertAlmostEqual(float(oc.fish[~oc.deep].sum()), 0.0, places=6)   # 海岸の近くの魚は尽きる（漁で生き延びない）
        self.assertLessEqual(float(oc.fish[oc.deep].sum()), float(K0[oc.deep].sum()) * 0.02 + 1e-6)   # 深い海にわずかに残るだけ
        self.ok()


if __name__ == "__main__":
    unittest.main()
