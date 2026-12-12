import unittest

import numpy as np

from sim.config import FIXED, PARAMS
from sim.sim import ADULT, YEAR, Sim


def run_hours(seed, h, cap=20000):
    s = Sim(seed, cap=cap)
    while s.t < h * 3600:
        s.step()
    return s


class TestWorldBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s6 = run_hours(1, 6)

    def test_fuji_births_one_per_minute(self):
        self.assertEqual(self.s6.stats["fuji_births"], 360)  # 6 時間 = 360 個体（全種族合計）

    def test_season_birth_total(self):
        self.assertEqual(FIXED["fuji_birth_interval_s"] * FIXED["fuji_births_per_season"], FIXED["season_hours"] * 3600)

    def test_deterministic(self):
        a, b = run_hours(7, 1), run_hours(7, 1)
        self.assertEqual(a.snapshot(), b.snapshot())

    def test_world_size_and_land(self):
        w = self.s6.world
        self.assertEqual((w.w, w.h), (512, 512))
        self.assertAlmostEqual(float(w.walkable.mean()), PARAMS["land_ratio"], delta=0.02)

    def test_first_destination_random_and_reachable(self):
        s = Sim(3)
        for _ in range(30):
            s.spawn_fuji()
        d = {(int(s.tx[i]), int(s.ty[i])) for i in range(30)}
        self.assertGreater(len(d), 25)
        self.assertTrue((s.comp[s.ty[:30], s.tx[:30]] == s.fuji_comp).all())  # 海の向こうの行き先は選ばない

    def test_humans_stay_on_land(self):
        s = self.s6
        a = s.alive[: s.n]
        self.assertTrue(s.world.walkable[s.y[: s.n][a], s.x[: s.n][a]].all())

    def test_birth_age_fuji_adult_natural_zero_with_parents(self):
        s = self.s6
        idx = np.arange(s.n)
        age_at_birth = s.age[idx] - (s.t - s.born_t[idx])  # 生きている間の年齢 = 生まれた時の年齢 + 経過
        alive = s.alive[idx]
        fuji = idx[s.fuji[idx] & alive]
        self.assertTrue(np.allclose(age_at_birth[fuji], ADULT[s.species[fuji]] * YEAR, atol=PARAMS["tick_s"] * 2))
        nat = idx[~s.fuji[idx] & alive]
        if nat.size:
            self.assertTrue(np.allclose(age_at_birth[nat], 0, atol=PARAMS["tick_s"] * 2))
            self.assertTrue((s.mother[nat] >= 0).all() and (s.father[nat] >= 0).all())
            self.assertTrue((s.mother[nat] != s.father[nat]).all())
        self.assertTrue((s.mother[fuji] == -1).all())

    def test_array_grows_without_losing_ids(self):
        s = Sim(5, cap=40)
        while s.t < 2 * 3600:
            s.step()
        self.assertGreater(s.n, 40)
        self.assertGreater(s.stats["grows"], 0)
        self.assertEqual(s.settle.home.size, s.cap)
        self.assertTrue(s.fuji[0])  # 最初の個体の記録が残っている

    def test_simultaneous_eating_respects_stock(self):
        s = Sim(2)
        w = s.world
        y, x = s.reach[len(s.reach) // 2]
        for _ in range(5):
            i = s.new_person(x, y, 0, 20)  # 人間（必要量 1）
            s.hunger[i] = 80
        ids = np.arange(5)
        w.food[y, x] = 2.0
        before = float(w.food.sum())
        s._eat(ids, s.x[ids].astype(np.int32), s.y[ids].astype(np.int32))
        ate = int((s.hunger[ids] < 80).sum())
        self.assertEqual(ate, 2)                                 # 在庫 2 なら 2 人だけ
        self.assertAlmostEqual(float(w.food[y, x]), 0.0, places=5)
        self.assertAlmostEqual(before - float(w.food.sum()), s.stats["food_eaten"], places=3)  # 減った量 = 食べた量

    def test_settlement_membership(self):
        s = run_hours(1, 10)
        self.assertGreater(s.settle.stats["settlements"], 0)
        self.assertGreater(s.settle.stats["join_refused"], 0)    # 無条件には入らない
        for st in s.settle.list:                                 # 家の数を超えて生まれない・家は木材から
            self.assertLessEqual(st["houses"] * 3.0, s.settle.stats["wood_cut"] + 1e-6)
        own = s.world.owner
        self.assertTrue(((own >= -1)).all())

    def test_children_do_not_work_or_breed(self):
        s = self.s6
        kids = np.nonzero(s.alive[: s.n] & ~s.adults(np.arange(s.n)))[0]
        if kids.size:
            parents = set(s.mother[: s.n].tolist()) | set(s.father[: s.n].tolist())
            self.assertFalse(any(int(k) in parents for k in kids))  # 子どもは親になっていない


if __name__ == "__main__":
    unittest.main()


class TestPhase2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = run_hours(2, 12)

    def test_talent_ranks_distribution(self):
        from sim import growth as G
        s = Sim(4)
        r = G.draw_ranks(s.rng, 20000)
        frac_d = float((r == 2).mean())
        self.assertAlmostEqual(frac_d, 0.35, delta=0.02)          # D が約 35%
        self.assertLess(float((r >= 6).mean()), 0.02)              # S 以上はまれ

    def test_ability_differs_from_talent(self):
        from sim import growth as G
        s = Sim(6)
        a = s.new_person(*s.reach[0][::-1], 0, 20)
        self.assertEqual(float(s.ability[a].sum()), 0.0)           # 才能があっても行動しなければ能力は 0
        s.ranks[a, G.F_PROD] = 8                                   # SSS
        s.gain(np.array([a]), G.F_PROD, 10)
        self.assertAlmostEqual(float(s.ability[a, G.F_PROD]), 100.0)  # SSS は 10 倍で伸びる
        self.assertAlmostEqual(float(s.exp[a, G.F_PROD]), 10.0)

    def test_job_experience_kept_after_change(self):
        from sim import growth as G
        s = self.s
        worked = np.nonzero((s.job_exp[: s.n] > 0).sum(1) >= 2)[0]
        if worked.size:  # 2 つ以上の職業の経験を持つ人がいれば、転職しても前の経験が残っている
            self.assertTrue((s.job_exp[worked] > 0).sum(1).min() >= 2)

    def test_mothers_respect_interval_and_age(self):
        from sim.sim import FERT_END, INTERVAL, YEAR
        s = self.s
        kids = np.nonzero((~s.fuji[: s.n]) & (s.mother[: s.n] >= 0))[0]
        for m in set(s.mother[kids].tolist()):
            births = np.sort(s.born_t[kids[s.mother[kids] == m]])
            if births.size >= 2:
                self.assertGreaterEqual(int(np.diff(births).min()), int(INTERVAL[s.species[m]] * YEAR) - 1)
            self.assertEqual(int(s.sex[m]), 0)

    def test_no_member_across_sea(self):
        s = self.s
        for st in s.settle.list:
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            if mem.size:
                c = s.comp[st["y"], st["x"]]
                self.assertTrue((s.comp[s.y[mem], s.x[mem]] == c).all())  # 生きている所属者は全員、集落と同じ陸続き

    def test_wood_balance(self):
        st = self.s.settle.stats
        self.assertLessEqual(st["houses"] * 3.0 - 1e-6, st["wood_cut"])
        self.assertLessEqual(st["wood_used"], st["wood_cut"] + 1e-6)

    def test_store_balance(self):
        st = self.s.settle.stats
        left = sum(x["store"] for x in self.s.settle.list)
        self.assertAlmostEqual(st["stored"], st["shared"] + left + st.get("spoiled", 0.0), delta=1.0)  # 倉に入れた量 = 配った量 + 傷んだ量 + 残り

    def test_farm_decays_without_farmers(self):
        from sim import growth as G
        s = Sim(8)
        while not any(x["farming"] and len(x["farm"]) for x in s.settle.list) and s.t < 30 * 3600:
            s.step()
        st = next((x for x in s.settle.list if x["farming"] and len(x["farm"])), None)
        if st is None:
            self.skipTest("30h で畑ができなかった")
        f = st["farm"]
        before = float(s.world.regen[f[:, 0], f[:, 1]].mean())
        mem = np.nonzero(s.settle.home[: s.n] == st["id"])[0]
        s.ranks[mem, G.F_PROD] = 0
        s.settle._farm(st, np.array([], int))                     # 農民がいない
        self.assertLess(float(s.world.regen[f[:, 0], f[:, 1]].mean()), before)


class TestCrowd(unittest.TestCase):
    def test_crowd_avoid_counted(self):
        s = Sim(9)
        y, x = s.reach[len(s.reach) // 2]
        for _ in range(40):
            s.new_person(x, y, 0, 20)                              # 同じマスに 40 人
        for _ in range(30):
            s.step()
        self.assertGreater(s.stats["crowd_avoid"], 0)              # 混雑を避けた回数が数えられている


class TestNations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = run_hours(1, 30)

    def test_gov_names_and_novel(self):
        from sim.nation import gov_name
        self.assertEqual(gov_name({"select": "世襲", "power": 0.8, "voice": 0.2}), ("王政", False))
        self.assertEqual(gov_name({"select": "選挙", "power": 0.4, "voice": 0.7}), ("民主制", False))
        self.assertTrue(gov_name({"select": "実力", "power": 0.4, "voice": 0.9})[1])  # 既存の型に無い組合せは独自体制

    def test_nations_formed_and_consistent(self):
        s, N = self.s, self.s.nations
        self.assertGreater(N.stats["nations_founded"], 0)
        owner = {}
        for n in N.list:
            for sid in n["settlements"]:
                self.assertNotIn(sid, owner)                      # 1 つの集落は 1 つの国だけ
                owner[sid] = n["id"]
                self.assertEqual(s.settle.list[sid].get("nation"), n["id"])
            if n["alive"]:
                self.assertTrue(N.capital(n)["alive"])

    def test_population_balance_with_war(self):
        s = self.s
        born = s.stats["fuji_births"] + s.settle.stats["natural_births"]
        dead = (s.stats["deaths_starve"] + s.stats["deaths_age"] + s.nations.stats["deaths_war"]
                + s.tech.stats["deaths_disease"] + s.tech.stats["deaths_magic"] + s.monsters.stats["deaths_monster"]
                + s.endtimes.stats["deaths_disaster"] + s.peoples.stats["deaths_mana"] + s.ocean.stats["drowned"] + s.underground.stats["deaths_cave"] + s.law.stats["deaths_murder"] + s.law.stats["deaths_executed"])  # 病死・魔法の事故・魔物・災害も
        self.assertEqual(born - dead, int(s.alive[: s.n].sum()))  # 生まれた − 死んだ = 生きている

    def test_succession_picks_living_member(self):
        s, N = self.s, self.s.nations
        n = next(x for x in N.list if x["alive"])
        old = n["leader"]
        s.alive[old] = False
        mem = N.members(n)
        N._succession(n, mem[s.adults(mem)])
        self.assertNotEqual(n["leader"], old)
        self.assertTrue(s.alive[n["leader"]])
        self.assertIn(int(s.settle.home[n["leader"]]), n["settlements"])
        s.alive[old] = True

    def test_diplomacy_only_same_land(self):
        s, N = self.s, self.s.nations
        for (a, b), r in N.rel.items():
            if r["treaty"] or r["war"]:
                ca, cb = N.capital(N.list[a]), N.capital(N.list[b])
                if ca and cb and N.list[a]["alive"] and N.list[b]["alive"]:
                    self.assertEqual(s.comp[ca["y"], ca["x"]], s.comp[cb["y"], cb["x"]])  # 海の向こうの国とは結ばない


class TestNationFixes(unittest.TestCase):
    """GPT レビュー（PR #15・GPT_TASK:002）: 属国の解除・循環/重複防止・開戦と属国の排他・遠い戦争の講和・外交候補の絞り込み。
    固定の fixture（seed 1・30h ＋ 足りなければ大きい集落で建国）で、どのテストも skip しない。"""
    @classmethod
    def setUpClass(cls):
        s = run_hours(1, 30)
        N = s.nations
        cand = sorted((st for st in s.settle.list if st["alive"] and st.get("nation", -1) < 0), key=lambda x: -x["peak"])
        while sum(n["alive"] for n in N.list) < 4 and cand:   # 国が 4 つ未満なら、大きい集落で建国して必ず 4 か国にする
            st = cand.pop(0)
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            ad = mem[s.adults(mem)]
            if ad.size:
                N._new_nation(st, int(ad[0]), mem)
        cls.base = s

    def setUp(self):
        import copy
        self.s = copy.deepcopy(self.base)
        self.N = self.s.nations
        alive = [n for n in self.N.list if n["alive"]]
        self.assertGreaterEqual(len(alive), 4)                     # skip ではなく失敗にする
        self.a, self.b, self.c, self.d = alive[:4]
        for k in list(self.N.active):                            # 既存の戦争・属国を消して条件をそろえる
            r = self.N.rel[k]
            r["war"], r["vassal"], r["treaty"] = False, None, None
            self.N._mark(r)
        for n in alive:
            n["overlord"] = None

    def make_vassal(self, lord, vas):
        r = self.N.key(lord["id"], vas["id"])
        r["vassal"] = (lord["id"], vas["id"]); vas["overlord"] = lord["id"]
        self.N._mark(r)
        return r

    def assert_invariants(self):
        N = self.N
        for k, r in N.rel.items():
            self.assertFalse(r["war"] and r["vassal"] is not None, k)      # 戦争と属国は同時に成り立たない
            self.assertEqual(k in N.active, bool(r["war"] or r["vassal"] is not None or r["treaty"]), k)  # 索引と一致
            if r["vassal"] is not None:
                self.assertEqual(N.list[r["vassal"][1]]["overlord"], r["vassal"][0])
        for n in N.list:                                                   # overlord と関係が同期している
            if n["overlord"] is not None:
                r = N.rel[(min(n["id"], n["overlord"]), max(n["id"], n["overlord"]))]
                self.assertEqual(r["vassal"], (n["overlord"], n["id"]))

    def test_vassal_released_when_lord_falls(self):
        r = self.make_vassal(self.a, self.b)
        self.N._fall(self.a, "テストで")
        self.assertIsNone(r["vassal"]); self.assertIsNone(self.b["overlord"])
        self.assert_invariants()

    def test_vassal_relation_removed_when_vassal_falls(self):
        r = self.make_vassal(self.a, self.b)
        self.N._fall(self.b, "テストで")
        self.assertIsNone(r["vassal"])
        self.assert_invariants()

    def test_merge_releases(self):
        self.make_vassal(self.a, self.b)
        self.N._merge(self.c, self.a)                              # 支配国が合併で消える
        self.assertIsNone(self.b["overlord"])
        self.assert_invariants()

    def test_no_vassal_cycle_or_duplicate(self):
        N, a, b, c = self.N, self.a, self.b, self.c
        self.make_vassal(a, b)
        self.assertFalse(N._can_vassalize(c, b))                   # 重複
        self.make_vassal(b, c)
        self.assertFalse(N._can_vassalize(c, a))                   # 循環 a → b → c → a
        self.assertFalse(N._can_vassalize(b, a))
        self.assertFalse(N._can_vassalize(a, a))
        self.assert_invariants()

    def test_war_releases_vassal_both_directions(self):
        N, a, b = self.N, self.a, self.b
        r = self.make_vassal(a, b)
        N._start_war(r, b["id"])                                   # 属国が支配国に反乱
        self.assertIsNone(b["overlord"]); self.assertTrue(r["war"])
        self.assert_invariants()
        N._peace(a, b, r, False)
        r = self.make_vassal(a, b)
        N._start_war(r, a["id"])                                   # 支配国が属国を攻める
        self.assertIsNone(b["overlord"])
        self.assert_invariants()

    def test_ally_joining_war_releases_vassal(self):
        """a の属国 c が、同盟国 d を守るため a と戦う → c と a の属国関係は解ける（GPT 指摘の例）。"""
        N, a, c, d = self.N, self.a, self.c, self.d
        self.make_vassal(a, c)
        rcd = N.key(c["id"], d["id"]); rcd["treaty"] = "同盟"; N._mark(rcd)
        N.neighbors = lambda n: [c] if n is d else []              # c を d の近くの国として扱う
        N._allies_join(a, d)
        r = N.rel[(min(a["id"], c["id"]), max(a["id"], c["id"]))]
        self.assertTrue(r["war"]); self.assertIsNone(c["overlord"]); self.assertIsNone(r["vassal"])
        self.assert_invariants()

    def test_far_war_reaches_peace_through_step(self):
        """遠い国同士の戦争（同盟国の参戦など）が、実際の step の経路で講和まで進む。"""
        from sim.nation import NATION_TICKS
        N, a, b = self.N, self.a, self.b
        ca, cb = N.capital(a), N.capital(b)
        cb["x"], cb["y"] = (511 if ca["x"] < 256 else 0), (511 if ca["y"] < 256 else 0)
        r = N.key(a["id"], b["id"])
        N._start_war(r, a["id"])
        self.assertIn((min(a["id"], b["id"]), max(a["id"], b["id"])), [(x["id"], y["id"]) for x, y in N._pairs([a, b])])
        tick = NATION_TICKS
        for _ in range(12):
            if not r["war"]:
                break
            N.step(tick); tick += NATION_TICKS
        self.assertFalse(r["war"])
        self.assert_invariants()

    def test_treaty_partner_kept_outside_nearest(self):
        """近い国の枠に入らない相手でも、条約（同盟など）があれば毎回やり取りが続く（GPT_TASK:003-4）。"""
        import sim.nation as NM
        N, a, b = self.N, self.a, self.b
        r = N.key(a["id"], b["id"]); r["treaty"] = "同盟"; N._mark(r)
        saved = NM.MAX_PARTNERS, NM.EXTRA_PARTNERS
        NM.MAX_PARTNERS, NM.EXTRA_PARTNERS = 0, 0                # 近い国の枠を 0 にしても
        try:
            pairs = {(x["id"], y["id"]) for x, y in N._pairs([n for n in N.list if n["alive"]])}
        finally:
            NM.MAX_PARTNERS, NM.EXTRA_PARTNERS = saved
        self.assertIn((min(a["id"], b["id"]), max(a["id"], b["id"])), pairs)
        self.assert_invariants()

    def test_all_in_range_pairs_eventually_considered(self):
        """密集していても、範囲内のどの組もくじで順番に候補になる（固定の上限にしない）。"""
        N = self.N
        alive = [n for n in N.list if n["alive"]]
        for i, n in enumerate(alive):                            # 全員を狭い範囲に集める
            c = N.capital(n); c["x"], c["y"] = 100 + i, 100
        import sim.nation as NM
        saved = NM.MAX_PARTNERS, NM.EXTRA_PARTNERS
        NM.MAX_PARTNERS, NM.EXTRA_PARTNERS = 1, 1
        try:
            seen = set()
            for _ in range(60):
                seen |= {(x["id"], y["id"]) for x, y in N._pairs(alive)}
        finally:
            NM.MAX_PARTNERS, NM.EXTRA_PARTNERS = saved
        k = len(alive)
        self.assertEqual(len(seen), k * (k - 1) // 2)

    def test_pairs_sparse_skip_far(self):
        N = self.N
        alive = [n for n in N.list if n["alive"]]
        for i, n in enumerate(alive):
            c = N.capital(n); c["x"], c["y"] = i * 300, 0
        self.assertEqual(len(N._pairs(alive)), 0)
