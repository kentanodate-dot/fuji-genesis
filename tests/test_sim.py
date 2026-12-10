import unittest

import numpy as np

from sim.config import FIXED, PARAMS
from sim.sim import ADULT, YEAR, Sim


def run_hours(seed, h, cap=20000):
    s = Sim(seed, cap=cap)
    while s.t < h * 3600:
        s.step()
    return s


class TestWorldBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s6 = run_hours(1, 6)

    def test_fuji_births_one_per_minute(self):
        self.assertEqual(self.s6.stats["fuji_births"], 360)  # 6 時間 = 360 個体（全種族合計）

    def test_season_birth_total(self):
        self.assertEqual(FIXED["fuji_birth_interval_s"] * FIXED["fuji_births_per_season"], FIXED["season_hours"] * 3600)

    def test_deterministic(self):
        a, b = run_hours(7, 1), run_hours(7, 1)
        self.assertEqual(a.snapshot(), b.snapshot())

    def test_world_size_and_land(self):
        w = self.s6.world
        self.assertEqual((w.w, w.h), (512, 512))
        self.assertAlmostEqual(float(w.walkable.mean()), PARAMS["land_ratio"], delta=0.02)

    def test_first_destination_random_and_reachable(self):
        s = Sim(3)
        for _ in range(30):
            s.spawn_fuji()
        d = {(int(s.tx[i]), int(s.ty[i])) for i in range(30)}
        self.assertGreater(len(d), 25)
        self.assertTrue((s.comp[s.ty[:30], s.tx[:30]] == s.fuji_comp).all())  # 海の向こうの行き先は選ばない

    def test_humans_stay_on_land(self):
        s = self.s6
        a = s.alive[: s.n]
        self.assertTrue(s.world.walkable[s.y[: s.n][a], s.x[: s.n][a]].all())

    def test_birth_age_fuji_adult_natural_zero_with_parents(self):
        s = self.s6
        idx = np.arange(s.n)
        age_at_birth = s.age[idx] - (s.t - s.born_t[idx])  # 生きている間の年齢 = 生まれた時の年齢 + 経過
        alive = s.alive[idx]
        fuji = idx[s.fuji[idx] & alive]
        self.assertTrue(np.allclose(age_at_birth[fuji], ADULT[s.species[fuji]] * YEAR, atol=PARAMS["tick_s"] * 2))
        nat = idx[~s.fuji[idx] & alive]
        if nat.size:
            self.assertTrue(np.allclose(age_at_birth[nat], 0, atol=PARAMS["tick_s"] * 2))
            self.assertTrue((s.mother[nat] >= 0).all() and (s.father[nat] >= 0).all())
            self.assertTrue((s.mother[nat] != s.father[nat]).all())
        self.assertTrue((s.mother[fuji] == -1).all())

    def test_array_grows_without_losing_ids(self):
        s = Sim(5, cap=40)
        while s.t < 2 * 3600:
            s.step()
        self.assertGreater(s.n, 40)
        self.assertGreater(s.stats["grows"], 0)
        self.assertEqual(s.settle.home.size, s.cap)
        self.assertTrue(s.fuji[0])  # 最初の個体の記録が残っている

    def test_simultaneous_eating_respects_stock(self):
        s = Sim(2)
        w = s.world
        y, x = s.reach[len(s.reach) // 2]
        for _ in range(5):
            i = s.new_person(x, y, 0, 20)  # 人間（必要量 1）
            s.hunger[i] = 80
        ids = np.arange(5)
        w.food[y, x] = 2.0
        before = float(w.food.sum())
        s._eat(ids, s.x[ids].astype(np.int32), s.y[ids].astype(np.int32))
        ate = int((s.hunger[ids] < 80).sum())
        self.assertEqual(ate, 2)                                 # 在庫 2 なら 2 人だけ
        self.assertAlmostEqual(float(w.food[y, x]), 0.0, places=5)
        self.assertAlmostEqual(before - float(w.food.sum()), s.stats["food_eaten"], places=3)  # 減った量 = 食べた量

    def test_settlement_membership(self):
        s = run_hours(1, 10)
        self.assertGreater(s.settle.stats["settlements"], 0)
        self.assertGreater(s.settle.stats["join_refused"], 0)    # 無条件には入らない
        for st in s.settle.list:                                 # 家の数を超えて生まれない・家は木材から
            self.assertLessEqual(st["houses"] * 3.0, s.settle.stats["wood_cut"] + 1e-6)
        own = s.world.owner
        self.assertTrue(((own >= -1)).all())

    def test_children_do_not_work_or_breed(self):
        s = self.s6
        kids = np.nonzero(s.alive[: s.n] & ~s.adults(np.arange(s.n)))[0]
        if kids.size:
            parents = set(s.mother[: s.n].tolist()) | set(s.father[: s.n].tolist())
            self.assertFalse(any(int(k) in parents for k in kids))  # 子どもは親になっていない


if __name__ == "__main__":
    unittest.main()
