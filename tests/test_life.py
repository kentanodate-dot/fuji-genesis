"""性格・欲望・人間関係のテスト（GPT_TASK:010-2、SPEC 採用方針。値は暫定）。固定 fixture（seed 1・30h）。skip しない。"""
import copy
import unittest

import numpy as np

import sim.life as L
from sim import growth as G
from sim.sim import Sim


class TestLife(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 30 * 3600:
            s.step()
        cls.base = s

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.a = np.nonzero(self.s.alive[: self.s.n] & self.s.adults(np.arange(self.s.n)) & (self.s.settle.home[: self.s.n] >= 0))[0]

    def test_desires_and_relations_form(self):
        s = self.s
        d = s.desire[: s.n]
        self.assertTrue(((d >= 0) & (d <= 1)).all())
        self.assertGreater(s.lifeai.stats["friends"], 0)
        self.assertGreater(s.lifeai.stats["marriages"], 0)
        sp = self.a[s.spouse[self.a] >= 0]
        for i in sp[:50]:
            j = s.spouse[i]
            if s.alive[j]:
                self.assertIn(int(i), s.marriage.spouses(int(j)))         # 夫婦は互いに（複数の配偶者もある・040-C）
                self.assertIn(int(j), s.marriage.spouses(int(i)))
                if s.sex[i] == s.sex[j]:                                  # 同性の夫婦は 2 人とも同性を恋愛の対象に含む（040-B）
                    self.assertIn(int(s.orient[i]), (1, 2, 3)); self.assertIn(int(s.orient[j]), (1, 2, 3))

    def test_loss_brings_trauma_and_healing_brings_growth(self):
        s, life = self.s, self.s.lifeai
        i = int(next(x for x in self.a if s.spouse[x] >= 0 and s.alive[s.spouse[x]]))
        j = int(s.spouse[i])
        s.alive[j] = False; s.mark_dead(np.array([j]), 1); s.stats["deaths_age"] += 1
        s.bravery[i] = 0.5                                                # （上限に当たらないように）
        b0 = float(s.bravery[i])
        life._losses(self.a)
        self.assertEqual(int(s.spouse[i]), -1)
        self.assertGreater(float(s.trauma[i]), 0.0)                       # トラウマ
        self.assertLess(float(s.bravery[i]), b0)                          # 恐怖で勇敢さが下がる
        for _ in range(200):
            life._heal(np.array([i]))
        self.assertEqual(float(s.trauma[i]), 0.0)
        self.assertGreaterEqual(float(s.bravery[i]), b0 - 0.1 + 0.15 - 1e-6)   # 乗り越えて成長

    def test_jealousy_toward_rival_above(self):
        s, life = self.s, self.s.lifeai
        i, j = int(self.a[0]), int(self.a[1])
        s.rival[i] = j
        s.ability[j] = s.ability[i] + 10
        for _ in range(30):
            life._jealousy(np.array([i]))
        self.assertGreater(float(s.jealousy[i]), 0.5)

    def test_knowledge_desire_affects_job_choice(self):
        s = self.s
        st = next(x for x in s.settle.list if x["alive"] and x.get("members", 0) >= 24)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        workers = mem[s.adults(mem)]
        s.ability[workers, G.F_RESEARCH] = 10.0
        s.ranks[workers, G.F_RESEARCH] = 0
        s.desire[workers, 3] = 0.0
        s.job[workers] = G.J_GATHER
        keen = workers[:1]
        s.desire[keen, 3] = 1.0                                           # 知識欲の強い人
        s.ability[keen, G.F_PROD] = 0.0; s.ranks[keen, G.F_PROD] = 0       # （大工・農夫に先に取られないように）
        s.settle._assign_jobs(st, workers, mem)
        self.assertTrue((s.job[keen] == G.J_RESEARCH).all())              # 研究者に選ばれる

    def test_goals_are_recorded_once(self):
        s, life = self.s, self.s.lifeai
        n0 = life.stats["goals_met"]
        life.check_goals()
        n1 = life.stats["goals_met"]
        life.check_goals()
        self.assertEqual(life.stats["goals_met"], n1)                     # 一度だけ
        self.assertGreaterEqual(n1, n0)
        self.assertIn(life.goal(int(self.a[0])), L.GOALS)


if __name__ == "__main__":
    unittest.main()
