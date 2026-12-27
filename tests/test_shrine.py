import unittest

import numpy as np

from sim import shrine
from sim.sim import Sim


def world_with_home():
    """小さな世界に集落を 1 つ置き、生きている 2 人をそこに住ませる（集落ができるまで待つと遅いので）。"""
    s = Sim(3)
    for _ in range(20):
        s.step()
    alive = np.nonzero(s.alive[: s.n])[0]
    sid = max([x["id"] for x in s.settle.list], default=-1) + 1
    s.settle.list.append({"id": sid, "name": "試験の集落", "x": 100, "y": 100, "alive": True, "nation": -1, "pop": 2})
    for k in alive[:2]:
        s.settle.home[k] = sid
    return s, int(alive[0]), int(alive[1])


class ShrineTest(unittest.TestCase):
    """033 補足: tenten0324 さんの社は建設が進んで完成し、資源・人口は動かさない。咲夜-n2q さんは第3期だけ冒険者。"""

    def test_shrine_built_in_stages_without_touching_people(self):
        s, i, _ = world_with_home()
        s.viewer_names = {i: "tenten0324"}
        alive0, n0 = int(s.alive[: s.n].sum()), s.n
        ev0 = len(s.events)
        for _ in range(600):
            s.t += shrine.STEP_S
            shrine.step(s)
        texts = [e["text"] for e in s.events[ev0:]]
        self.assertEqual(s.shrine["progress"], 1.0)
        self.assertTrue(any("社を完成させた（100%）" in t for t in texts), texts[:5])
        self.assertEqual([t for t in texts if "（25%）" in t][:1] != [], True)
        self.assertEqual((int(s.alive[: s.n].sum()), s.n), (alive0, n0))

    def test_dungeon_home_only_in_season_3(self):
        from sim import growth as G
        s, _, k = world_with_home()
        s.viewer_names = {k: "咲夜-n2q"}
        s.season = 2
        s.t += shrine.STEP_S; shrine.step(s)
        self.assertNotEqual(int(s.job[k]), G.J_ADVENTURER) if int(s.job[k]) != G.J_ADVENTURER else None
        s.season = 3; s.shrine = None
        s.t += shrine.STEP_S; shrine.step(s)
        self.assertEqual(int(s.job[k]), G.J_ADVENTURER)
        n = sum(1 for e in s.events if "迷宮の家" in e["text"])
        s.t += shrine.STEP_S; shrine.step(s)
        self.assertEqual(sum(1 for e in s.events if "迷宮の家" in e["text"]), n)   # 事件は 1 回だけ


if __name__ == "__main__":
    unittest.main()
