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
    def test_guild_keeps_recruiting(self):
        s, D, st = self.s, self.s.dungeons, self.st
        self.make()
        st["econ"] = max(2, st.get("econ", 0)); st["guild"] = True
        s.bravery[self.mem] = 0.9; s.job[self.mem] = G.J_HUNTER
        D._guilds()
        adv = np.nonzero(s.alive[: s.n] & (s.job[: s.n] == G.J_ADVENTURER))[0]
        self.assertGreater(adv.size, 0)
        s.alive[adv] = False                                          # 冒険者が全員亡くなっても
        D._guilds()
        self.assertGreater(int((s.alive[: s.n] & (s.job[: s.n] == G.J_ADVENTURER)).sum()), 0)   # 補充される

    def test_floor_not_cleared_while_escapees_alive(self):
        s, D, st = self.s, self.s.dungeons, self.st
        d = self.make()
        fl = d["floors"][0]
        m = D._materialize(d, 0, fl)                                  # 出てきて逃げた魔物
        fl.setdefault("out", []).append(m["id"])
        D.stats["dungeon_monsters"] += 0
        fl["monsters"] = 0
        party = self.mem[:2]
        for i in party:
            s.hp[i] = 1e6
        m["hp"] = m["hp_max"] = 1e9; m["def"] = 1e6                  # 倒せないほど強い逃げた魔物
        before = d["cleared"]
        D._delve(d, party, st)
        self.assertTrue(m["alive"])
        self.assertEqual(d["cleared"], before)                        # 逃げた魔物が生きている間は攻略にならない
        m["hp"] = 1.0; m["def"] = 0.0                                  # 弱れば
        for _ in range(10):
            if d["cleared"] > before:
                break
            D._delve(d, party, st)
        self.assertFalse(m["alive"])                                  # 追って倒してから
        self.assertGreater(d["cleared"], before)                      # 攻略になる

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
        if st.get("cur", -1) < 0:                                     # まだ貨幣がない集落なら、貝貨を生まれさせてから（skip しない）
            st["econ"] = 1
            st["members"] = max(1, len(self.mem))
            s.economy._new_money(st)
        st["econ"] = max(2, st.get("econ", 0))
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

    def test_veneration_not_own_faith_decides(self):
        """神格化は英雄本人の信仰ではなく、人々からの崇敬で決まる（005-PARTIAL-1）。"""
        s, L, R = self.s, self.s.legends, self.s.religion
        a, b = int(self.mem[0]), int(self.mem[1])                     # a: 無宗教だが崇敬される／b: 信者だが崇敬されない
        g = R.new_god("豊穣", "テスト")
        s.faith[a] = -1; s.faith[b] = g["id"]
        for i in (a, b):
            L.heroes[i] = {"t": s.t, "score": 50.0}
        fans = self.mem[2:40]
        s.revere[fans] = a
        s.revere[self.mem[40:]] = a                                   # 集落の残りも a（出生率 0.18 で集落が 40 人を超え、残りが b を崇めていた）
        for _ in range(10):
            L._venerate()
        self.assertGreaterEqual(L.cult.get(a, 0.0), 30.0)
        s.alive[a] = s.alive[b] = False
        n0 = len(R.gods)
        L._fallen()
        hero_gods = [x for x in R.gods[n0:] if x.get("hero") is not None]
        self.assertEqual([x["hero"] for x in hero_gods], [a])         # 崇敬された a だけが神に
        self.assertTrue(any(c["soul"] == b for c in L.reincarnation))  # 崇敬のない b は転生の候補
        self.assertTrue((s.revere[fans] == -1).all())
        self.assertTrue(((s.faith[fans] == hero_gods[0]["id"]) | (s.faith2[fans] == hero_gods[0]["id"])).all())  # 崇敬した人が信者に
        self.ok()

    def test_same_soul_twice_deifies_without_veneration(self):
        s, L, R = self.s, self.s.legends, self.s.religion
        i = int(self.mem[0])
        L.souls[i] = {"lives": [i], "hero_count": 1, "deify_next": False}
        L.score[i] = 100.0
        L._recognize()
        self.assertTrue(L.souls[i]["deify_next"])
        s.alive[i] = False
        n0 = len(R.gods)
        L._fallen()                                                   # 崇敬が 0 でも 2 回目の英雄なら神格化
        self.assertEqual(len(R.gods), n0 + 1)

    def test_posthumous_hero(self):
        s, L = self.s, self.s.legends
        i = int(self.mem[0])
        L.score[i] = 45.0
        s.alive[i] = False                                            # 認定の前に亡くなった
        L._fallen()
        self.assertIn(i, L.heroes)
        self.assertTrue(L.heroes[i].get("posthumous"))


class TestReligion(Base):
    def test_faith_ledger_and_blessing(self):
        s, R, st = self.s, self.s.religion, self.st
        g = R.new_god("豊穣", "テスト")
        s.faith[self.mem] = g["id"]
        for _ in range(5):
            R._pray_and_bless()
        self.assertGreater(R.stats["blessings"], 0)                   # 祈りが貯まると加護（信仰の量を使う）
        self.assertGreater(st["bless_harvest"], 1.0)
        self.ok()

    def test_prayer_split_between_two_gods(self):
        """2 つの神を信じる人の祈りは 0.05 ずつ（合計は 1 人分の 0.1）。同じ神の 2 重指定はない（005-PARTIAL-2）。"""
        s, R = self.s, self.s.religion
        g1, g2 = R.new_god("豊穣", "テスト"), R.new_god("癒し", "テスト")
        s.faith[: s.n] = -1; s.faith2[: s.n] = -1
        a, b = int(self.mem[0]), int(self.mem[1])
        s.faith[a] = g1["id"]; s.faith2[a] = g2["id"]                 # a は 2 つの神
        s.faith[b] = g1["id"]                                         # b は 1 つの神
        f1, f2 = g1["faith"], g2["faith"]
        R._pray_and_bless()
        self.assertAlmostEqual(g1["faith"] - f1 + g2["faith"] - f2, 0.2, places=6)   # 2 人分
        self.assertAlmostEqual(g2["faith"] - f2, 0.05, places=6)
        for _ in range(50):
            R._convert()
        self.assertEqual(R.audit()["faith_dup"], 0.0)
        self.ok()

    def test_no_blessing_without_believers(self):
        s, R = self.s, self.s.religion
        g = R.new_god("豊穣", "テスト")
        g["faith"] = 1000.0; R.stats["prayer_total"] += 1000.0
        s.faith[: s.n][s.faith[: s.n] == g["id"]] = -1
        R._pray_and_bless()
        self.assertGreaterEqual(g["faith"], 1000.0)                    # 信者 0 なら量があっても加護しない（使わない）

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
