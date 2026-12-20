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
            st["school_built"] = school                                  # 学校の建物もある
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
        s.job[self.mem] = G.J_MINER                                  # 鉱夫が働く
        s.magic._mine(st)
        self.assertLess(dp["amount"], before)                                   # 掘ると減る
        for _ in range(5000):                                       # 掘り続けると
            s.magic._mine(st)
            if dp["state"] == "枯渇":
                break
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


class TestScienceFixes(unittest.TestCase):
    """GPT_TASK:004-1〜4: 発明の材料の実消費・事故後の発明者・個体魔力の収支・術者の要件・病気の広がり・伝播と実用状態。"""
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.T = self.s.tech
        self.st = max((x for x in self.s.settle.list if x["alive"]), key=lambda x: x["peak"])
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]
        self.res = self.mem[:3]
        self.s.job[self.res] = G.J_RESEARCH

    def ready(self, k, ore=0.0):
        st = self.st
        st["known"] = int(BIT[11] | BIT[12] | BIT[14] | BIT[9] | BIT[16] | BIT[13]) & ~int(BIT[k])
        st["books"], st["ore"], st["target_tech"] = 0, ore, k
        st["rp"] = {k: 1e9}
        st["research_now"] = 1.0

    def test_invention_consumes_ore(self):
        from sim.tech import RES_COST
        self.ready(13, ore=12.0)
        used0 = self.s.magic.stats["ore_used"]
        self.T._invent(self.st, self.mem)
        self.assertTrue(has(self.st, 13))
        self.assertAlmostEqual(self.st["ore"], 12.0 - RES_COST["ore"])                    # 実際に鉱石を使った
        self.assertAlmostEqual(self.s.magic.stats["ore_used"] - used0, RES_COST["ore"])

    def test_invention_waits_without_ore_and_consumes_nothing(self):
        self.ready(13, ore=3.0)
        self.T._invent(self.st, self.mem)
        self.assertFalse(has(self.st, 13))
        self.assertAlmostEqual(self.st["ore"], 3.0)                                         # 一部だけ使って失敗、はしない

    def test_mana_and_ore_together_atomic(self):
        from sim.tech import RES_COST
        self.ready(18, ore=10.0)                                                            # 魔導工学: 鉱石と魔力の両方
        y0, y1, x0, x1 = self.s.magic.area(self.st)
        self.s.magic.mana[y0:y1, x0:x1] = 0.0                                              # 魔力が足りない
        self.T._accident = lambda st, res: None
        self.T._invent(self.st, self.mem)
        self.assertFalse(has(self.st, 18)); self.assertAlmostEqual(self.st["ore"], 10.0)  # 鉱石も使わない
        self.s.magic.mana[y0:y1, x0:x1] = self.s.magic.cap[y0:y1, x0:x1]
        before = self.s.magic.land_mana(self.st)
        self.st["research_now"] = 1.0
        self.T._invent(self.st, self.mem)
        self.assertTrue(has(self.st, 18))
        self.assertAlmostEqual(before - self.s.magic.land_mana(self.st), RES_COST["mana"], places=6)
        self.assertAlmostEqual(self.st["ore"], 10.0 - RES_COST["ore"])

    def test_dead_researcher_not_inventor(self):
        self.ready(15)
        victim = int(self.res[0])
        def kill(st, res):
            self.s.alive[victim] = False
        self.T._accident = kill
        self.s.ability[victim, G.F_RESEARCH] = 1e6                                         # 一番の研究者が事故で亡くなる
        self.T.first.pop(15, None)                                      # 前提: まだ誰も発明していない（準備の世界で別の人が発明していることがある）
        n0 = len(self.s.events)
        self.T._invent(self.st, self.mem)
        who = self.T.first.get(15, {}).get("person")
        if who is None:
            who = next(e["person"] for e in reversed(self.s.events[n0:]) if "生活魔法" in e["text"])
        self.assertNotEqual(who, victim)
        self.assertTrue(self.s.alive[who])

    def test_personal_mana_ledger(self):
        for _ in range(5):
            self.s.magic.step()
        a, sc = self.s.magic.audit(), self.s.magic.audit_scale()
        self.assertLess(abs(a["person_mana"]), 1e-6 * sc["person_mana"])                    # 生まれた時＋回復−使用＝持っている量

    def test_healing_needs_caster_and_is_atomic(self):
        s, st, mag = self.s, self.st, self.s.magic
        st["known"] = int(st.get("known", 0)) | int(BIT[17])
        s.know[self.mem] &= ~BIT[17]                                                        # 術者がいない
        before = mag.land_mana(st)
        mag._heal(st)
        self.assertEqual(st["healing"], 0.0); self.assertAlmostEqual(mag.land_mana(st), before)  # 土地の魔力だけでは発動しない
        c = int(self.mem[0]); s.know[c] |= BIT[17]; s.mana_max[c] = s.mana[c] = 50.0
        y0, y1, x0, x1 = mag.area(st)
        mag.mana[y0:y1, x0:x1] = 0.0                                                        # 術者はいるが土地の魔力がない
        mag._heal(st)
        self.assertEqual(st["healing"], 0.0); self.assertAlmostEqual(float(s.mana[c]), 50.0)    # 術者の魔力も使わない
        s.mana_max[c] = s.mana[c] = 0.0                                                     # 魔力を持たない人は術者になれない
        mag.mana[y0:y1, x0:x1] = mag.cap[y0:y1, x0:x1]
        mag._heal(st)
        self.assertEqual(st["healing"], 0.0)

    def test_infection_spreads_less_with_hygiene(self):
        def spread(hyg):
            s = copy.deepcopy(self.base)
            st = max((x for x in s.settle.list if x["alive"]), key=lambda x: x["peak"])
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            st["known"] = int(BIT[4] | BIT[9] | BIT[5] | BIT[6]) if hyg else 0
            s.sick[: s.n] = 0
            s.sick[mem[:10]] = 2
            idx = np.nonzero(s.alive[: s.n])[0]
            k0 = s.tech.stats.get("infections", 0)
            for _ in range(3):
                s.tech._infect(idx, s.settle.home[idx], None)
            return s.tech.stats.get("infections", 0) - k0
        self.assertGreater(spread(False), spread(True))                                    # 衛生があると広がりにくい

    def test_school_needs_building_and_books_need_literacy(self):
        st = self.st
        st["known"] = int(BIT[9] | BIT[10])
        st["school_built"] = False
        self.assertTrue(has(st, 10)); self.assertFalse(self.T.usable(st, 10))             # 知っていても建物がなければ使えない
        others = [x for x in self.s.settle.list if x["alive"] and x is not st]
        b = others[0]
        b["known"], b["books"] = 0, 0
        n = {"alive": True}
        self.s.nations.sts = lambda nn: [st, b]
        self.s.nations.list = [dict(n, id=0)]
        st["books"] = int(BIT[0])
        for _ in range(200):
            self.T.nation_spread()
        self.assertEqual(int(b.get("books", 0)), 0)                                         # 文字を知らない集落には写せない


if __name__ == "__main__":
    unittest.main()
