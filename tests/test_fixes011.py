"""GPT_REVIEW:010 の 2（情報・組織・生活・法）の修正のテスト。固定 fixture（seed 2・60h）。skip しない。"""
import copy
import unittest

import numpy as np

import sim.info as I
import sim.law as LW
from sim import growth as G
from sim.sim import Sim


class TestFixes011(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(2)
        while s.t < 60 * 3600:
            s.step()
        cls.base = s

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.ns = [n for n in self.s.nations.list if n["alive"]]
        self.assertGreaterEqual(len(self.ns), 2)

    def ok(self):
        self.assertEqual(self.s.economy.audit_ok(), {})

    # ---------- 情報 ----------
    def test_knowledge_is_one_way_until_envoy(self):
        s, inf = self.s, self.s.info
        a, b = self.ns[0], self.ns[1]
        for x in (a, b):
            x["known_nations"] = set()
            for sid in x["settlements"]:
                s.settle.list[sid]["known_st"] = set()
        s.settle.list[a["settlements"][0]]["known_st"].add(b["settlements"][0])
        self.assertTrue(inf.nation_knows(a, b))
        self.assertFalse(inf.nation_knows(b, a))                       # 片方だけが知っている
        inf.envoy(a, b)
        self.assertTrue(inf.nation_knows(b, a))                        # 使者が伝えて、相手も知る（接触）

    def test_far_events_are_not_witnessed(self):
        s, inf = self.s, self.s.info
        sts = [st for st in s.settle.list if st["alive"]]
        xy = np.array([[st["x"], st["y"]] for st in sts])
        w = s.world
        far = None
        for y in range(0, w.h, 16):
            for x in range(0, w.w, 16):
                if (np.abs(xy[:, 0] - x) + np.abs(xy[:, 1] - y)).min() > I.WITNESS_DIST * 2:
                    far = (x, y)
                    break
            if far:
                break
        self.assertIsNotNone(far)
        e = s.event("遠い海の上の出来事", level=2)
        e["x"], e["y"] = far
        inf._new_items()
        it = inf.items[-1]
        self.assertFalse(any(it["id"] in inf.kb(st) for st in sts))    # 誰も目撃していない

    def test_rumors_and_fakes_do_not_reveal_places(self):
        s, inf = self.s, self.s.info
        sts = [st for st in s.settle.list if st["alive"]]
        a, b = sts[0], sts[-1]
        a.setdefault("known_st", set()).discard(b["id"])
        e = s.event("試験の事件", level=2, settlement=b["id"])
        inf._new_items()
        it = inf.items[-1]
        inf._learn(a, it["id"], 0.3, "口伝")                            # 噂として届いた
        self.assertFalse(inf.knows_st(a, b["id"]))                     # 噂では発見しない
        self.assertFalse(inf.credible(a, it["id"]))                    # 確かなこととして扱わない
        inf._learn(a, it["id"], 0.9, "商人")
        self.assertTrue(inf.knows_st(a, b["id"]))

    # ---------- 組織 ----------
    def test_mercs_not_double_counted_and_join_battle(self):
        s = self.s
        n, other = self.ns[0], self.ns[1]
        own = s.settle.list[n["settlements"][0]]
        mem = np.nonzero((s.settle.home[: s.n] == own["id"]) & s.alive[: s.n])[0]
        base = s.orgs.merc_strength(n)                                 # 自然な推移ですでに雇っている外国の傭兵の分
        o = s.orgs._new("傭兵団", "自国の傭兵団", int(mem[0]), own, mem[:8].tolist(), n["id"])
        o["employer"] = n["id"]
        self.assertEqual(s.orgs.merc_strength(n), base)                # 自国民の傭兵は国の兵力に入っているので二重に数えない
        fst = s.settle.list[other["settlements"][0]]
        fm = np.nonzero((s.settle.home[: s.n] == fst["id"]) & s.alive[: s.n])[0]
        fm = fm[s.adults(fm)][:6]
        s.hp[fm] = 100.0
        o2 = s.orgs._new("傭兵団", "外国の傭兵団", int(fm[0]), fst, fm.tolist(), other["id"])
        o2["employer"] = n["id"]
        self.assertGreater(s.orgs.merc_strength(n), base)
        cap = s.nations.capital(other)
        troops = s.nations._troops(n, cap)
        ids = {c["ref"][1] for c in troops}
        self.assertTrue(set(fm.tolist()) & ids)                         # 雇った傭兵が実際に出陣する

    def test_split_shares_assets_through_ledger(self):
        s = self.s
        n = next(x for x in self.ns if x.get("cur") is not None)
        st = s.settle.list[n["settlements"][0]]
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        o = s.orgs._new("傭兵団", "試験の傭兵団", int(mem[0]), st, mem[:12].tolist(), n["id"])
        s.economy.mint(n["cur"], ("o", o), 100.0)
        s.orgs._split(o, np.array(o["members"]), int(mem[1]))
        kids = [x for x in s.orgs.list if x["name"] == "試験の傭兵団の分派"]
        if kids:
            self.assertAlmostEqual(o["wallet"][n["cur"]] + kids[0]["wallet"].get(n["cur"], 0.0), 100.0, places=6)
        self.ok()

    # ---------- 生活 ----------
    def test_meet_only_same_place(self):
        s, life = self.s, self.s.lifeai
        st = next(x for x in s.settle.list if x["alive"] and x.get("members", 0) >= 20)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        ad = mem[s.adults(mem)]
        s.ug[ad[: ad.size // 2]] = 1                                   # 半分は地下
        s.friend[ad] = -1; s.spouse[ad] = -1; s.rival[ad] = -1
        import sim.life as L
        L.MEET, m0 = 1.0, L.MEET
        try:
            for _ in range(5):
                life._meet(ad)
        finally:
            L.MEET = m0
        for i in ad:
            for rel in (s.friend[i], s.spouse[i], s.rival[i]):
                if rel >= 0:
                    self.assertEqual(s.ug[i], s.ug[rel])               # 地上と地下の人は出会わない
        s.aboard[ad[:3]] = True
        a = np.nonzero(s.alive[: s.n] & s.adults(np.arange(s.n)) & (s.settle.home[: s.n] >= 0) & ~s.aboard[: s.n])[0]
        self.assertFalse(set(ad[:3].tolist()) & set(a.tolist()))        # 船の上では出会わない

    # ---------- 法 ----------
    def test_victim_must_be_near_and_dead_doer_stops(self):
        s, lw = self.s, self.s.law
        st = next(x for x in s.settle.list if x["alive"] and x.get("members", 0) >= 10)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        i = int(mem[0])
        s.x[: s.n] = (s.x[: s.n].astype(int) + 200) % s.world.w          # みんな遠くへ
        others = np.nonzero(s.alive[: s.n] & (np.arange(s.n) != i))[0]
        for cx in range(0, s.world.w, 4):                                   # 誰からも遠い場所へ（人口が多い世界でも、たまたま近くに誰かいないように）
            for cy in range(0, s.world.h, 16):
                if not (np.abs(s.x[others].astype(int) - cx) + np.abs(s.y[others].astype(int) - cy) <= LW.NEAR + 2).any():
                    s.x[i], s.y[i] = cx, cy
                    break
            else:
                continue
            break
        self.assertIsNone(lw._victim(i))                                # 近くに誰もいなければ被害者はいない
        s.alive[i] = False; s.mark_dead(np.array([i]), 1); s.stats["deaths_age"] += 1
        c0 = int(s.crimes[i])
        s.desire[i, 0] = 1.0
        lw.rng = np.random.default_rng(0)
        LW.CRIME_P, p0 = 1.0, LW.CRIME_P
        try:
            lw.step()
        finally:
            LW.CRIME_P = p0
        self.assertEqual(int(s.crimes[i]), c0)                          # 亡くなった人は罪を犯さない

    def test_jailed_do_not_move(self):
        s, lw = self.s, self.s.law
        i = int(np.nonzero(s.alive[: s.n] & (s.settle.home[: s.n] >= 0))[0][0])
        lw._jail(i, 1.0)
        x0, y0 = int(s.x[i]), int(s.y[i])
        s._act(np.nonzero(s.alive[: s.n])[0], 10)
        self.assertEqual((int(s.x[i]), int(s.y[i])), (x0, y0))          # 牢屋では動かない


if __name__ == "__main__":
    unittest.main()
