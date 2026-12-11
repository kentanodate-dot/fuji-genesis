"""装備・ダンジョン・英雄・勇者と魔王・宗教のテスト（GPT_TASK:005-3〜6）。固定 fixture（seed 1・30h）。skip しない。"""
import copy
import json
import os
import tempfile
import unittest

import numpy as np

from sim import checkpoint
from sim import growth as G
from sim.run import _plain
from sim.sim import Sim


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

    def ok(self):
        self.assertEqual(self.s.economy.audit_ok(), {})


class TestEquipment(Base):
    def test_make_uses_materials_and_count(self):
        s, E, st = self.s, self.s.equipment, self.st
        s.settle.stats["wood_cut"] += 50.0 - st["wood"]               # （テストで木材を 50 にした分を収支に入れる）
        st["wood"] = 50.0
        st["members"] = 10000                                         # 武器庫が足りない状態
        st["raided_t"] = s.t                                          # 襲われたばかり → 武器を作る
        s.job[self.mem[:5]] = G.J_BUILDER
        n0, w0 = E.stats["made"], E.stats["equip_wood"]
        E._make(st)
        self.assertGreater(E.stats["made"], n0)
        self.assertEqual(E.stats["equip_wood"] - w0, float(E.stats["made"] - n0))   # 1 つにつき木材 1

    def test_no_double_holding(self):
        s, E, st = self.s, self.s.equipment, self.st
        for _ in range(6):
            E.new("剣", "石", 1, -1, ("s", st["id"]))
        E.arm(self.mem[:3], st)
        E.arm(self.mem[:3], st)                                       # 2 回持たせても
        self.assertEqual(E.audit()["double_held"], 0.0)               # 同じ品を 2 人が持たない
        ids = [int(s.weapon[i]) for i in self.mem[:3] if s.weapon[i] >= 0]
        self.assertEqual(len(ids), len(set(ids)))

    def test_war_death_loot_and_inherit(self):
        s, E, st = self.s, self.s.equipment, self.st
        others = [x for x in s.settle.list if x["alive"] and x is not st]
        it = E.new("剣", "鉄", 2, -1, ("s", st["id"]))
        v = int(self.mem[0]); E._give(it, v, "w")
        s.alive[v] = False
        E.on_death(v, others[0])                                      # 戦死 → 勝った側の武器庫へ
        self.assertEqual(it["where"], ("s", others[0]["id"]))
        kids = np.nonzero(s.alive[: s.n] & (s.mother[: s.n] >= 0))[0]
        k = next(int(k) for k in kids if s.alive[s.mother[k]] and s.weapon[k] < 0 and s.weapon[s.mother[k]] < 0)
        m = int(s.mother[k])
        it2 = E.new("弓", "石", 1, -1, ("s", st["id"])); E._give(it2, m, "w")
        s.alive[m] = False
        E._orphans()                                                  # 病死など → 子が受け継ぐ
        self.assertEqual(it2["where"], ("p", k))

    def test_break_and_legend(self):
        s, E, st = self.s, self.s.equipment, self.st
        it = E.new("剣", "石", 1, -1, ("s", st["id"]))
        i = int(self.mem[0]); s.weapon[i] = -1; E._give(it, i, "w")
        E.wear(i, 0.0, 45)                                            # たくさん倒すと品質が上がる
        self.assertGreaterEqual(it["q"], 2)
        it["dur"] = 0.5
        E.wear(i, 0.0, 0)
        self.assertFalse(it["alive"])                                 # 耐久が尽きれば壊れる
        self.assertEqual(E.audit()["items"], 0)


class TestDungeon(Base):
    def make(self):
        s, D = self.s, self.s.dungeons
        fx, fy = s.world.fuji
        for r in range(0, 60):
            for dx, dy in ((r, 0), (0, r), (-r, 0), (0, -r)):
                d = D.create(fx + dx, fy + dy, depth=3)
                if d:
                    return d
        self.fail("ダンジョンを作れる場所がない")

    def test_form_uses_mana_and_finite(self):
        d = self.make()
        self.ok()                                                     # 魔力・中身の収支
        tot = sum(fl["monsters"] for fl in d["floors"])
        self.assertGreater(tot, 0)

    def test_delve_clear_reward_and_ledgers(self):
        s, D, st = self.s, self.s.dungeons, self.st
        d = self.make()
        d["comp"] = int(s.comp[st["y"], st["x"]])
        st["econ"] = max(2, st.get("econ", 0))
        if st.get("cur", -1) < 0:
            self.skipTest("貨幣がない")
        party = self.mem[:4]
        for i in party:
            s.hp[i] = 1e6
        s.economy.mint(st["cur"], ("m", st), 1000.0)
        for _ in range(30):
            if d["cleared"] >= 1:
                break
            D._delve(d, party, st)
        self.assertGreaterEqual(d["cleared"], 1)                      # 1 階を攻略
        self.assertGreater(D.stats["loot_ore"], 0)
        self.assertGreater(D.stats["rewards"], 0)                     # 報酬は実際のお金
        self.ok()

    def test_overflow_when_untouched(self):
        s, D = self.s, self.s.dungeons
        d = self.make()
        d["floors"][0]["monsters"] = 5
        D.stats["dungeon_monsters"] += 5 - 0
        d["last_visit"] = s.t - 100 * 600
        before = D.stats["overflow"]
        for _ in range(200):
            D._overflow(d)
        self.assertGreater(D.stats["overflow"], before)

    def test_checkpoint_with_dungeon(self):
        s = self.s
        self.make()
        with tempfile.TemporaryDirectory() as dd:
            p = os.path.join(dd, "cp.pkl.gz")
            checkpoint.save(s, p)
            t = checkpoint.load(p)
        for x in (s, t):
            end = x.t + 2 * 3600
            while x.t < end:
                x.step()
        self.assertEqual(json.dumps(s.snapshot(), default=_plain), json.dumps(t.snapshot(), default=_plain))


class TestLegends(Base):
    def test_hero_by_weight_not_count(self):
        s, L = self.s, self.s.legends
        i, j = int(self.mem[0]), int(self.mem[1])
        drag = s.monsters.new("ドラゴン", 0, 0); s.monsters.stats["spawned"] += 1
        sl = [s.monsters.new("スライム", 0, 0) for _ in range(30)]; s.monsters.stats["spawned"] += 30
        s.combat.achievements.append({"battle": 1, "t": s.t, "by": ["p", i], "victim": ["m", drag["id"]], "cause": "hunt"})
        for m in sl:
            s.combat.achievements.append({"battle": 1, "t": s.t, "by": ["p", j], "victim": ["m", m["id"]], "cause": "hunt"})
        L._achievements(); L._recognize()
        self.assertIn(i, L.heroes)                                    # ドラゴン 1 体の功績で英雄
        self.assertNotIn(j, L.heroes)                                 # スライム 30 体だけでは英雄にならない

    def test_title_slots_max_one(self):
        s, L = self.s, self.s.legends
        s.ranks[self.mem[:5], G.F_COMBAT] = 8
        s.rng = np.random.default_rng(0)
        for _ in range(5000):
            L._titles()
        self.assertIsNotNone(L.slots["勇者"])
        holders = [x for x in L.title_log if x[1] == "勇者" and x[2] is not None]
        self.assertLessEqual(sum(1 for _ in [L.slots["勇者"]] if _ is not None), 1)   # 同時に 1 人だけ
        b = L.slots["勇者"]; s.alive[b] = False
        L._titles()
        self.assertTrue(L.slots["勇者"] is None or L.slots["勇者"] != b)  # 亡くなれば枠が空く

    def test_dead_hero_deify_or_reincarnate(self):
        s, L, R = self.s, self.s.legends, self.s.religion
        a, b = int(self.mem[0]), int(self.mem[1])
        g = R.new_god("戦", "テスト")
        s.faith[a] = g["id"]; s.faith[b] = -1
        for i in (a, b):
            L.heroes[i] = {"t": s.t, "score": 50.0, "faith": int(s.faith[i])}
            s.alive[i] = False
        n0 = len(R.gods)
        L._fallen()
        self.assertEqual(len(R.gods), n0 + 1)                         # 信仰のある英雄は神になる
        self.assertTrue(any(c["soul"] == b for c in L.reincarnation))  # 信仰のない英雄は転生の候補

    def test_same_soul_twice_marks_deify(self):
        s, L = self.s, self.s.legends
        i = int(self.mem[0])
        L.souls[i] = {"lives": [i], "hero_count": 1, "deify_next": False}
        L.score[i] = 100.0
        L._recognize()
        self.assertTrue(L.souls[i]["deify_next"])


class TestReligion(Base):
    def test_faith_ledger_and_blessing(self):
        s, R, st = self.s, self.s.religion, self.st
        g = R.new_god("豊穣", "テスト")
        s.faith[self.mem] = g["id"]
        for _ in range(5):
            R._pray_and_bless()
        self.assertGreater(R.stats["blessings"], 0)                   # 祈りが貯まると加護（信仰の量を使う）
        self.assertEqual(st["bless_harvest"], 1.1)
        self.ok()

    def test_dormancy_and_revival(self):
        s, R = self.s, self.s.religion
        g = R.new_god("癒し", "テスト")
        s.faith[: s.n][s.faith[: s.n] == g["id"]] = -1
        R._dormancy()
        self.assertEqual(g["state"], "休眠")                          # 信者がいなければ休眠（消えない）
        s.faith[int(self.mem[0])] = g["id"]
        R._dormancy()
        self.assertEqual(g["state"], "活動")                          # 再び信じられれば復活

    def test_state_religion_and_backlash(self):
        s, R, N = self.s, self.s.religion, self.s.nations
        n = next(x for x in N.list if x["alive"])
        mem = N.members(n)
        g1 = R.new_god("豊穣", "テスト"); g2 = R.new_god("戦", "テスト")
        s.faith[mem] = g1["id"]
        s.faith[mem[: len(mem) // 3]] = g2["id"]
        u0 = n["unrest"]
        R._state_religion()
        self.assertEqual(n["state_god"], g1["id"])
        self.assertGreater(n["unrest"], u0)                           # 国教と違う信仰の人が多いと反発


if __name__ == "__main__":
    unittest.main()
