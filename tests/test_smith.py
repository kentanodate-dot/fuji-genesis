import unittest

import numpy as np

from sim import growth as G
from sim.sim import Sim
from tools.yt_chat import job_choice


def world():
    s = Sim(3)
    for _ in range(20):
        s.step()
    alive = np.nonzero(s.alive[: s.n])[0]
    sid = max([x["id"] for x in s.settle.list], default=-1) + 1
    s.settle.list.append({"id": sid, "name": "試験の集落", "x": 100, "y": 100, "alive": True, "nation": -1, "houses": 5, "wood": 50.0,
                          "ore": 50.0, "store": 50.0, "members": 40, "raided_t": s.t, "known": 0})
    s.settle.home[alive[:6]] = sid
    return s, sid, alive


class SmithTest(unittest.TestCase):
    """045 鍛冶師: 「！鍛冶」で選べる・鍛冶師が武具を作る・名品に銘と記録・鍛冶師は英雄にならない・古い保存の配列も広げられる。"""

    def test_job_words(self):
        for t in ("！　鍛冶", "!鍛冶", "！鍛冶師", "! 鍛冶職人", "！職業　鍛冶"):
            self.assertEqual(job_choice(t), "鍛冶師", t)
        self.assertIsNone(job_choice("！剣"))

    def test_named_item_record_and_no_hero(self):
        s, sid, alive = world()
        i = int(alive[0])
        s.job[i] = G.J_SMITH
        E = s.equipment
        it = E.new("剣", "鉄", 3, i, ("s", sid))
        rec = E._rec(it)
        self.assertTrue(it["name"].endswith("剣"))
        self.assertEqual((rec["quality"], rec["maker_pid"], rec["status"]), ("名品", f"S{s.season}-P{i}", "現存"))
        E._give(it, int(alive[1]), "w")
        self.assertEqual(rec["owners"][-1]["pid"], f"S{s.season}-P{int(alive[1])}")
        s.legends.score[i] = 999.0
        s.legends._recognize()
        self.assertNotIn(i, s.legends.heroes)                  # 鍛冶師のあいだは英雄にならない
        s.job[i] = G.J_HUNTER
        s.legends._recognize()
        self.assertIn(i, s.legends.heroes)                     # 別の職の正規の功績なら今まで通り

    def test_grow_keeps_old_narrow_matrix(self):
        s = Sim(3)
        s.job_exp = s.job_exp[:, :11].copy()                   # 古い保存（職業 11 個の時の幅）
        s._grow(s.cap * 2)
        self.assertEqual(s.job_exp.shape[1], len(G.JOBS))


if __name__ == "__main__":
    unittest.main()
