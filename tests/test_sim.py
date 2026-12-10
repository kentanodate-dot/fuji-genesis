import unittest

from sim.config import FIXED
from sim.sim import Sim


class TestSim(unittest.TestCase):
    def run_hours(self, seed, h):
        s = Sim(seed)
        while s.t < h * 3600:
            s.step()
        return s

    def test_fuji_births_one_per_minute(self):
        s = self.run_hours(1, 2)
        self.assertEqual(s.stats["fuji_births"], 120)  # 2 時間 = 120 人

    def test_deterministic(self):
        a, b = self.run_hours(7, 1), self.run_hours(7, 1)
        self.assertEqual(a.snapshot(), b.snapshot())

    def test_first_destination_random(self):
        s = self.run_hours(3, 0.5)
        dests = {(int(s.tx[i]), int(s.ty[i])) for i in range(min(s.n, 20))}
        self.assertGreater(len(dests), 10)

    def test_humans_stay_on_land(self):
        s = self.run_hours(2, 3)
        a = s.alive[: s.n]
        self.assertTrue(s.world.walkable[s.y[: s.n][a], s.x[: s.n][a]].all())

    def test_season_birth_total(self):
        self.assertEqual(FIXED["fuji_birth_interval_s"] * FIXED["fuji_births_per_season"], FIXED["season_hours"] * 3600)


if __name__ == "__main__":
    unittest.main()
