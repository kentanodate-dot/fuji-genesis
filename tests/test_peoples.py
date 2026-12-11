"""種族（混血・新種族・不死族・富士出生の重み）と言語のテスト（GPT_TASK:007-4）。固定 fixture（seed 1・30h）。skip しない。"""
import copy
import unittest

import numpy as np

from sim.peoples import GEN_NEW, POP_NEW, species_of
from sim.species import N_BASE, PAIR_ID, SPECIES, UNDEAD
from sim.sim import Sim
from sim.tech import BIT


def run_hours(seed, h):
    s = Sim(seed)
    while s.t < h * 3600:
        s.step()
    return s


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.st = max((x for x in self.s.settle.list if x["alive"]), key=lambda x: x["peak"])
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]

    def person(self, sp, mother=-1, father=-1):
        s = self.s
        return s.new_person(self.st["x"], self.st["y"], sp, 0.0 if mother >= 0 else 20.0, mother, father)


class TestSpecies(Base):
    def test_hybrid_and_throwback(self):
        s = self.s
        m, f = self.person(0), self.person(4)                         # 人間の母とエルフの父
        c = self.person(0, m, f)
        self.assertEqual(int(s.species[c]), PAIR_ID[(0, 4)])          # 人間とエルフの混血
        self.assertAlmostEqual(float(s.blood[c, 0]), 0.5)
        self.assertEqual(int(s.gen[c]), 1)
        h = self.person(0)
        c2 = self.person(0, h, c)                                     # 混血 × 人間 → 血 0.75（まだ混血）
        self.assertEqual(int(s.species[c2]), PAIR_ID[(0, 4)])
        c3 = self.person(0, self.person(0), c2)                       # さらに人間と → 0.875 で人間に戻る（先祖返り）
        self.assertEqual(int(s.species[c3]), 0)
        self.assertEqual(species_of(np.array([0.1, 0, 0, 0, 0.9, 0, 0], np.float32)), 4)

    def test_hybrid_not_always_better(self):
        h = SPECIES[PAIR_ID[(0, 4)]]
        self.assertLess(h["fert"], max(SPECIES[0]["fert"], SPECIES[4]["fert"]))   # 繁殖は下がる
        self.assertLess(h["life"], SPECIES[4]["life"])                            # 寿命は平均

    def test_new_species_recognized(self):
        s, P = self.s, self.s.peoples
        sp = PAIR_ID[(1, 2)]
        for _ in range(POP_NEW + 2):
            i = self.person(1)
            s.species[i] = sp; s.gen[i] = GEN_NEW
        P._census()
        self.assertIn(sp, P.recognized)                                # 3 世代以上・50 人以上で新種族
        w = P.next_weights()
        self.assertGreater(w[sp], 0.0)                                 # 次の期の富士出生に加わる
        self.assertAlmostEqual(float(w.sum()), 1.0, places=9)

    def test_weights_floor_and_unrecognized_zero(self):
        P = self.s.peoples
        P.share = {0: 0.9, 1: 0.1}                                     # 人間と獣人しか栄えなかった期
        w = P.next_weights()
        for k in range(N_BASE):
            self.assertGreater(w[k], 0.0)                              # 栄えなかった種族にも最低の確率（再出現の可能性）
        self.assertEqual(float(w[PAIR_ID[(0, 4)]]), 0.0)               # 認められていない混血は富士から生まれない
        self.assertAlmostEqual(float(w.sum()), 1.0, places=9)

    def test_undead_lives_on_mana_and_dies_without(self):
        s, P = self.s, self.s.peoples
        u = self.person(UNDEAD)
        s.hunger[u] = 50.0
        s._act(np.array([u]), 10)
        self.assertEqual(float(s.hunger[u]), 0.0)                      # 食べ物で生きない
        before = s.magic.land_mana({"x": int(s.x[u]), "y": int(s.y[u]), "radius": 2})
        P._undead()
        after = s.magic.land_mana({"x": int(s.x[u]), "y": int(s.y[u]), "radius": 2})
        self.assertAlmostEqual(before - after, 1.0, places=6)          # 土地の魔力を 1 使う
        y0, y1, x0, x1 = s.y[u] - 2, s.y[u] + 3, s.x[u] - 2, s.x[u] + 3
        s.magic.stats["mana_used"] += float(s.magic.mana[y0:y1, x0:x1].sum())
        s.magic.mana[y0:y1, x0:x1] = 0.0
        s.magic.stats["p_used"] += float(s.mana[u]); s.mana[u] = 0.0
        for _ in range(5):
            P._undead()
        self.assertFalse(s.alive[u])                                   # 魔力がなければ弱って死ぬ
        self.assertEqual(int(s.cause[u]), 8)
        self.assertEqual(s.economy.audit_ok(), {})

    def test_undead_no_breed_no_disease(self):
        from sim.sim import FERT
        self.assertEqual(float(FERT[UNDEAD]), 0.0)
        s = self.s
        u = self.person(UNDEAD)
        s.tech.disease()
        self.assertEqual(int(s.sick[u]), 0)


class TestLanguage(Base):
    def test_child_speaks_mother_language(self):
        s = self.s
        m, f = self.person(0), self.person(4)
        c = self.person(0, m, f)
        self.assertEqual(int(s.lang[c]), int(s.lang[m]))

    def test_nation_language_and_pidgin(self):
        s, L = self.s, self.s.language
        n = next(x for x in s.nations.list if x["alive"])
        n["founded_t"] = s.t - 100 * 600
        n["lang"] = None
        L._settlements(); L._nations()
        self.assertIsNotNone(n.get("lang"))                            # 国の言葉が分かれる
        self.assertEqual(L.langs[n["lang"]]["kind"], "国語")
        a, b = [x for x in s.settle.list if x["alive"]][:2]
        a["lang"], b["lang"] = 0, 4
        i = int(self.mem[0]); s.lang2[i] = -1
        L.trades.pop((0, 4), None); L.pidgin.pop((0, 4), None)
        p0 = L.stats["pidgins"]
        for _ in range(25):
            L.on_trade(a, b, [i])
        self.assertEqual(L.stats["pidgins"], p0 + 1)                   # 交易が重なると共通語
        self.assertGreaterEqual(int(s.lang2[i]), 0)                    # 商人が覚える

    def test_barrier_and_translation(self):
        s, L = self.s, self.s.language
        st = self.st
        mem = self.mem
        s.lang[mem] = 0; s.lang2[mem] = -1
        stranger = self.person(4); s.lang[stranger] = 4; s.lang2[stranger] = -1
        st["known"] = 0
        self.assertEqual(L.factor([stranger], st), 0.3)                # 言葉が通じなければ 3 割
        st["known"] = int(BIT[9] | BIT[10] | BIT[22])                  # 辞書があれば
        self.assertEqual(L.factor([stranger], st), 1.0)

    def test_ancient_script_and_past_life(self):
        s, L = self.s, self.s.language
        st = self.st
        st["known"] = 0
        r = {"lang": 5}
        readers = self.mem[:2]
        s.lang[readers] = 0; s.lang2[readers] = -1
        self.assertEqual(L.read_speed(r, st, readers), 0.2)            # 知らない言葉はゆっくり
        i = int(readers[0])
        s.soul_of[i] = "soul-S1-P9"; s.awakened.add("soul-S1-P9")
        s.legends.souls_perm = {"soul-S1-P9": {"lang": 5}}
        self.assertEqual(L.read_speed(r, st, readers), 1.0)            # 前世の言葉なら読める
        s.legends.souls_perm["soul-S1-P9"]["lang"] = 3
        self.assertEqual(L.read_speed(r, st, readers), 0.2)            # 前世で知らなかった言葉は読めない


if __name__ == "__main__":
    unittest.main()
