"""科学・魔法・教育の基礎のテスト（GPT_TASK:003-5）。固定 fixture（seed 1・30h）を使い、skip しない。"""
import copy
import unittest

import numpy as np

from sim import growth as G
from sim.sim import Sim
from sim.tech import BIT, TECHS, has


def run_hours(seed, h):
    s = Sim(seed)
    while s.t < h * 3600:
        s.step()
    return s


class TestScience(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.T = self.s.tech
        self.st = max((x for x in self.s.settle.list if x["alive"]), key=lambda x: x["peak"])
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]
        self.assertGreater(self.mem.size, 5)

    def test_no_invention_without_researchers(self):
        s, st, mem = self.s, self.st, self.mem
        s.job[mem] = G.J_GATHER                                     # 研究者がいなければ
        before = int(st.get("known", 0))
        for _ in range(50):
            st["research_now"] = 1e6                                # 研究の量だけ（時間だけ）では
            self.T._invent(st, mem)
        self.assertEqual(int(st.get("known", 0)), before)           # 発明は起きない

    def test_prerequisites_and_resources(self):
        st = self.st
        st["known"] = 0
        st["books"] = 0
        av = {k for k, _, _ in self.T.available(st)}
        for k in av:
            self.assertEqual(TECHS[k][2], ())                       # 前提のない技術だけが研究できる
        st["known"] = int(BIT[11] | BIT[12])                        # 採掘まで知っていても
        st["ore"] = 0.0
        self.assertFalse(self.T._resources_ok(st, TECHS[13][4]))    # 鉱石がなければ冶金は研究できない
        st["ore"] = 5.0
        self.assertTrue(self.T._resources_ok(st, TECHS[13][4]))

    def test_genius_can_skip_one_prerequisite_only(self):
        st = self.st
        st["known"], st["books"] = int(BIT[4]), 0                   # 薬草学だけ（医術には文字も必要）
        normal = {k for k, _, leap in self.T.available(st, genius=False)}
        genius = {k: leap for k, _, leap in self.T.available(st, genius=True)}
        self.assertNotIn(5, normal)
        self.assertTrue(genius.get(5))                              # 天才は前提が 1 つ欠けていても挑める（3 倍の手間）
        self.assertNotIn(8, genius)                                 # 前提が 2 つ以上欠けていれば無理（舗装道路: 車輪・石材加工）

    def test_knowledge_lost_without_holders_and_books(self):
        s, st, mem = self.s, self.st, self.mem
        s.know[mem] = 0
        s.know[mem[0]] = BIT[0]
        st["books"] = 0
        self.T.step(st, mem)
        self.assertTrue(has(st, 0))
        s.know[mem] = 0                                             # 知る人がいなくなり（伝わった人も含めて）、文献もない
        lost0 = self.T.stats["lost"]
        self.T.step(st, mem)
        self.assertFalse(has(st, 0))
        self.assertEqual(self.T.stats["lost"], lost0 + 1)

    def test_books_keep_knowledge(self):
        s, st, mem = self.s, self.st, self.mem
        s.know[mem] = 0
        s.know[mem[0]] = BIT[9] | BIT[0]                            # 文字を知っていれば文献に残る
        self.T.step(st, mem)
        s.know[mem] = 0
        self.T.step(st, mem)
        self.assertTrue(has(st, 0))                                 # 知る人がいなくても文献で残る

    def test_school_speeds_teaching(self):
        def learned(school):
            s = copy.deepcopy(self.base)
            st = max((x for x in s.settle.list if x["alive"]), key=lambda x: x["peak"])
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            s.know[mem] = 0
            s.know[mem[:2]] = BIT[0] | (BIT[9] | BIT[10] if school else 0)
            st["books"] = 0
            st["known"] = int(np.bitwise_or.reduce(s.know[mem]))
            for _ in range(5):
                s.tech._teach(st, mem)
            return int(((s.know[mem] & BIT[0]) != 0).sum())
        self.assertGreater(learned(True), learned(False))           # 学校があると伝わりやすい

    def test_mana_and_ore_balance(self):
        s = self.s
        for _ in range(3):
            s.magic.step()
        a = s.magic.audit()
        self.assertLess(abs(a["mana"]), 1e-6 * s.magic.audit_scale()["mana"])   # 魔力は湧かない・消えない
        self.assertLessEqual(a["mana_over_cap"], 1e-9)                          # 容量を超えない
        st = self.st
        dp = s.magic.deposits[0]
        st["known"] = int(st.get("known", 0)) | int(BIT[12])
        st["x"], st["y"] = dp["x"], dp["y"]
        before = dp["amount"]
        s.magic._mine(st)
        self.assertLess(dp["amount"], before)                                   # 掘ると減る
        st["members"] = 10 ** 6                                     # 大勢で掘り続けると
        for _ in range(5):
            s.magic._mine(st)
        self.assertEqual(dp["state"], "枯渇")                                    # 掘り尽くせば終わり
        a = s.magic.audit()
        self.assertLess(abs(a["ore_ground"]), 1e-6 * s.magic.audit_scale()["ore_ground"])
        self.assertLess(abs(a["ore_flow"]), 1e-6)

    def test_use_land_never_exceeds(self):
        s, st = self.s, self.st
        have = s.magic.land_mana(st)
        got = s.magic.use_land(st, have * 10)
        self.assertAlmostEqual(got, have, places=6)                 # あるだけしか使えない
        self.assertAlmostEqual(s.magic.land_mana(st), 0.0, places=6)

    def test_medicine_lowers_disease(self):
        st = dict(self.st)
        st["known"] = 0
        m0 = self.T.medicine(st)
        st["known"] = int(BIT[4])
        m1 = self.T.medicine(st)
        st["known"] = int(BIT[4] | BIT[9] | BIT[5])
        m2 = self.T.medicine(st)
        self.assertGreater(m0, m1)
        self.assertGreater(m1, m2)

    def test_secret_nation_spreads_less(self):
        s = self.s
        ns = [n for n in s.nations.list if n["alive"]]
        self.assertGreaterEqual(len(ns), 2)
        src_st = s.nations.capital(ns[0]); dst = s.nations.capital(ns[1])
        i = int(np.nonzero((s.settle.home[: s.n] == src_st["id"]) & s.alive[: s.n])[0][0])
        def tries(secret):
            ns[0]["secret"] = secret
            hits = 0
            for _ in range(400):
                dst["known"] = 0
                s.know[i] = BIT[0]
                k0 = self.T.stats["spread_trade"]
                self.T.spread(i, dst)
                hits += self.T.stats["spread_trade"] - k0
            return hits
        self.assertGreater(tries(False), tries(True))               # 秘匿の国からは伝わりにくい


if __name__ == "__main__":
    unittest.main()
