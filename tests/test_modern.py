"""現代相当までの技術と研究の方向のテスト（GPT_TASK:008-4 技術拡張）。固定 fixture（seed 1・30h）。skip しない。"""
import copy
import unittest

import numpy as np

from sim.sim import Sim
from sim.tech import BIT, TECHS


def run_hours(seed, h):
    s = Sim(seed)
    while s.t < h * 3600:
        s.step()
    return s


class TestTechTable(unittest.TestCase):
    def test_table_is_consistent(self):
        for k, (name, field, pre, cost, need) in TECHS.items():
            for q in pre:
                self.assertIn(q, TECHS)                              # 前提は表にある
                self.assertLess(q, k) if k >= 32 else None           # 近代の技術の前提は先にある
                self.assertLessEqual(TECHS[q][3], cost * 2)
        self.assertLess(max(TECHS), 63)                              # 知識のビット列（int64）に収まる

    def test_no_cycles_and_reachable(self):
        done = set()
        changed = True
        while changed:
            changed = False
            for k, v in TECHS.items():
                if k not in done and all(q in done for q in v[2]):
                    done.add(k)
                    changed = True
        self.assertEqual(done, set(TECHS))                          # 全部どこかから発明できる（循環がない）

    def test_modern_cap(self):
        self.assertEqual(TECHS[40][0], "計算機")
        self.assertNotIn("核", "".join(v[0] for v in TECHS.values()))   # 現代相当で止める


class TestModernEffects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.st = next(st for st in self.s.settle.list if st["alive"])
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]

    def know(self, st, *ks):
        for k in ks:
            st["known"] = int(st.get("known", 0)) | int(BIT[k])

    def test_harvest_medicine_research(self):
        t, st = self.s.tech, self.st
        h0, m0, r0 = t.harvest_mult(st), t.medicine(st), t.research_mult(st)
        self.know(st, 36, 37, 38, 35, 40)
        self.assertAlmostEqual(t.harvest_mult(st) - h0, 0.3)
        self.assertAlmostEqual(t.medicine(st), m0 * 0.36)
        self.assertAlmostEqual(t.research_mult(st) / r0, 1.2 * 1.3)

    def test_gunpowder_strength(self):
        s = self.s
        n = next((n for n in s.nations.list if n["alive"]), None)
        self.assertIsNotNone(n)
        v0, _ = s.nations.strength(n)
        self.know(s.nations.capital(n), 33)
        v1, _ = s.nations.strength(n)
        self.assertAlmostEqual(v1, v0 * 1.4)

    def test_magic_comms_language(self):
        s = self.s
        a, b = [st for st in s.settle.list if st["alive"]][:2]
        ma = np.nonzero((s.settle.home[: s.n] == a["id"]) & s.alive[: s.n])[0]
        mb = np.nonzero((s.settle.home[: s.n] == b["id"]) & s.alive[: s.n])[0]
        s.lang[ma], s.lang2[ma] = 0, -1                              # 言葉の違う 2 つの集落
        s.lang[mb], s.lang2[mb] = 6, -1
        b["dicts"] = []
        self.assertLess(s.language.between(a, b), 0.8)
        self.know(b, 41)
        self.assertGreaterEqual(s.language.between(a, b), 0.8)       # 魔導通信

    def test_direction_follows_needs(self):
        t, st = self.s.tech, self.st
        st["hungry_checks"] = 3
        w = t.direction(st, self.mem)
        self.assertEqual(max(w, key=w.get), "農業")                 # 飢えていれば農業
        st["hungry_checks"] = 0
        self.s.sick[self.mem] = 1
        w = t.direction(st, self.mem)
        self.assertEqual(max(w, key=w.get), "医療")                 # 病気が多ければ医療
        self.assertEqual(st["direction"], "医療")

    def test_direction_changes_choice(self):
        t, st = self.s.tech, self.st
        cands = [(36, 6000, False), (37, 6000, False)]               # 同じ手間の農業と医療
        res = self.mem[:3]
        self.s.sick[self.mem] = 0
        st["hungry_checks"] = 5
        picks = [t.choose(st, cands, res, self.mem) for _ in range(20)]
        self.assertGreater(picks.count(36), 15)
        st["hungry_checks"] = 0
        self.s.sick[self.mem] = 1
        picks = [t.choose(st, cands, res, self.mem) for _ in range(20)]
        self.assertGreater(picks.count(37), 15)


if __name__ == "__main__":
    unittest.main()
