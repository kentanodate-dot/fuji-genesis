import unittest

import numpy as np

from sim import giant_sheep as GS
from sim.legend import HERO_SCORE, WEIGHT
from sim.sim import Sim


def small_world():
    s = Sim(3)
    for _ in range(20):
        s.step()
    fx, fy = s.world.fuji
    walk = np.argwhere(s.world.walkable & (s.comp == s.comp[fy, fx]))
    y, x = (int(v) for v in walk[np.argmin(np.abs(walk[:, 0] - fy) + np.abs(walk[:, 1] - fx - 6))])
    sid = max([x_["id"] for x_ in s.settle.list], default=-1) + 1
    s.settle.list.append({"id": sid, "name": "試験の集落", "x": x, "y": y, "alive": True, "nation": 0, "houses": 40, "store": 100.0, "pop": 5})
    if not s.nations.list:
        s.nations.list.append({"id": 0, "name": "試験国"})
    alive = np.nonzero(s.alive[: s.n])[0][:6]
    s.settle.home[alive] = sid
    return s, sid


class GiantSheepTest(unittest.TestCase):
    """1/1 の巨大な羊: 時刻まで出ない・富士山から 1 体だけ出る・人を襲わない・集落を踏むと家が減り、国が討伐を決める・倒すと英雄の重み。"""

    def test_summon_walk_crush_and_hero_weight(self):
        s, sid = small_world()
        GS.step(s, now=GS.SUMMON_AT - 60)
        self.assertFalse(s.giant_sheep["done"])
        GS.step(s, now=GS.SUMMON_AT + 1)
        m = s.monsters.get(s.giant_sheep["id"])
        self.assertEqual((m["kind"], (m["x"], m["y"])), (GS.KIND, tuple(s.world.fuji)))
        GS.step(s, now=GS.SUMMON_AT + 2)
        self.assertEqual(sum(1 for x in s.monsters.alive_list() if x["kind"] == GS.KIND), 1)   # 1 体だけ
        st = next(x for x in s.settle.list if x["id"] == sid)
        for _ in range(60):
            s.t += GS.WALK_S
            GS.step(s)
            if st["houses"] < 40:
                break
        self.assertLess(st["houses"], 40)
        self.assertIn(0, s.giant_sheep["wanted"])
        self.assertTrue(any("討伐を決めた" in e["text"] for e in s.events))
        self.assertGreaterEqual(WEIGHT[GS.KIND], HERO_SCORE)


if __name__ == "__main__":
    unittest.main()
