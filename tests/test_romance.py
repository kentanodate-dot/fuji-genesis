"""恋愛（040-B）: 好みの割り当て・家族とは恋愛しない・合意で恋人→結婚・同性の夫婦から自然には生まれない・参加者の人物は「異性」のまま。"""
import unittest

import numpy as np

from sim.sim import Sim


class TestRomance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = Sim(seed=7)
        for _ in range(4000):
            cls.s.step()

    def test_traits_assigned_to_adults(self):
        s = self.s
        a = np.nonzero(s.alive[: s.n] & s.adults(np.arange(s.n)) & (s.settle.home[: s.n] >= 0))[0]
        self.assertTrue((s.rom_init[a] == 1).mean() > 0.95)
        self.assertTrue(((s.charm[a] >= 0) & (s.charm[a] <= 1)).all())
        self.assertGreater(len(set(s.orient[a].tolist())), 1)              # 個人差がある

    def test_lovers_and_spouses_are_mutual(self):
        s = self.s
        for i in np.nonzero(s.alive[: s.n] & (s.lover[: s.n] >= 0))[0][:100]:
            j = int(s.lover[i])
            if s.alive[j]:
                self.assertEqual(int(s.lover[j]), int(i))
        self.assertGreater(s.lifeai.stats.get("proposals", 0), 0)

    def test_no_romance_with_family(self):
        s, life = self.s, self.s.lifeai
        kid = int(next(i for i in range(s.n) if s.mother[i] >= 0 and s.alive[i] and s.alive[s.mother[i]]))
        m = int(s.mother[kid])
        self.assertTrue(life._kin(kid, m))
        self.assertFalse(life._romance(kid, m, 1.0, {}))

    def test_viewer_character_orientation_is_not_guessed(self):
        s, life = self.s, self.s.lifeai
        i = int(next(i for i in range(s.n) if s.alive[i] and s.rom_init[i] == 1))
        s.rom_init[i] = 0
        s.viewer_names = {i: "テスト"}
        try:
            life._assign_romance(np.array([i]))
            self.assertEqual(int(s.orient[i]), 0)
        finally:
            s.viewer_names = {}

    def test_same_sex_couple_has_no_natural_birth(self):
        s = self.s
        women = [int(i) for i in np.nonzero(s.alive[: s.n] & (s.sex[: s.n] == 0) & s.adults(np.arange(s.n)))[0]]
        a, b = women[0], women[1]
        sa, sb = int(s.spouse[a]), int(s.spouse[b])
        s.spouse[a], s.spouse[b] = b, a
        try:
            st = s.settle.list[int(s.settle.home[a])] if s.settle.home[a] >= 0 else None
            if st is None:
                self.skipTest("集落に住んでいない")
            mem = np.nonzero(s.alive[: s.n] & (s.settle.home[: s.n] == st["id"]))[0]
            adult = mem[s.adults(mem)]
            last = int(s.last_birth[a])
            for _ in range(30):
                s.settle._breed(st, mem, adult, 1.0)
            self.assertEqual(int(s.last_birth[a]), last)
        finally:
            s.spouse[a], s.spouse[b] = sa, sb


if __name__ == "__main__":
    unittest.main()
