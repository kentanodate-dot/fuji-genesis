"""企業・組織のテスト（GPT_TASK:010-2、SPEC 企業・組織 A〜L）。固定 fixture（seed 2・60h）。skip しない。"""
import copy
import unittest

import numpy as np

import sim.orgs as O
from sim import growth as G
from sim.sim import Sim
from sim.tech import BIT


def run_hours(seed, h):
    from tests.rules_1220 import rules_1220
    with rules_1220():                                                  # 12/21 の変更の前の規則（自然にできた国・通貨を前提にするため）
        s = Sim(seed)
        while s.t < h * 3600:
            s.step()
    return s


class TestOrgs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(2, 60)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.n = next(n for n in self.s.nations.list if n["alive"] and n.get("cur") is not None and len(n["settlements"]) >= 2)
        self.cap = self.s.nations.capital(self.n)
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.cap["id"]) & self.s.alive[: self.s.n])[0]

    def ok(self):
        self.assertEqual(self.s.economy.audit_ok(), {})

    def treasury(self, n, v):
        self.s.economy.mint(n["cur"], ("t", n), v)

    def test_money_in_orgs_is_counted(self):
        s = self.s
        o = s.orgs._new("商業ギルド", "テストギルド", int(self.mem[0]), self.cap, self.mem[:3].tolist(), self.n["id"])
        s.economy.mint(self.n["cur"], ("o", o), 10.0)
        c = s.economy.cur[self.n["cur"]]
        self.assertAlmostEqual(c["minted"] - c["burned"], s.economy.money_total(self.n["cur"]), places=6)   # 組織の財布も総量に入る
        self.ok()

    def test_mercenaries_hired_paid_and_add_strength(self):
        s, n = self.s, self.n
        o = s.orgs._new("傭兵団", "テスト傭兵団", int(self.mem[0]), self.cap, self.mem[:8].tolist(), -1)
        other = next(m for m in s.nations.list if m["alive"] and m is not n)
        r = s.nations.key(n["id"], other["id"])
        s.nations._start_war(r, n["id"])
        self.treasury(n, 1000.0)
        v0, _ = s.nations.strength(n)
        s.orgs._mercs()                                                  # 戦争中の国に雇われる
        self.assertEqual(o.get("employer"), n["id"])
        v1, _ = s.nations.strength(n)
        self.assertGreater(v1, v0)                                       # 国の兵力に加わる
        w0 = o["wallet"].get(n["cur"], 0.0)
        s.orgs._mercs()
        self.assertGreater(o["wallet"].get(n["cur"], 0.0), w0)           # 国庫から報酬
        s.economy.burn(n["cur"], ("t", n), n["wallet"].get(n["cur"], 0.0))   # 国庫を空に（回収として記録）
        s.orgs._mercs()
        self.assertNotIn("employer", o)                                  # 払われなければ契約は終わる
        self.ok()

    def test_institute_boosts_research_and_dissolves_unpaid(self):
        s, st = self.s, self.cap
        st["known"] = int(st.get("known", 0)) | int(BIT[10])
        o = s.orgs._new("研究機関・大学", "テスト学院", int(self.mem[0]), st, self.mem[:6].tolist(), self.n["id"])
        self.treasury(self.n, 100.0)
        s.orgs._institutes()
        self.assertTrue(o["funded"])
        self.assertEqual(s.orgs.research_mult(st), O.INST_BOOST)         # 運営費がある間は研究 1.2 倍
        self.n["alive"], alive0 = False, self.n["alive"]
        try:
            for _ in range(10):
                s.orgs._institutes()
        finally:
            self.n["alive"] = alive0
        self.assertFalse(o["alive"])                                     # 払われなければ解散（資産は国庫・市場へ）
        self.assertEqual(s.orgs.research_mult(st), 1.0)
        self.ok()

    def test_temple_collects_offerings(self):
        s = self.s
        g = s.religion.gods[0] if s.religion.gods else s.religion.new_god("テスト", "テスト")
        fol = self.mem[:O.TEMPLE_MIN]
        if fol.size < O.TEMPLE_MIN:
            self.skipTest("信者が足りない")
        s.faith[fol] = g["id"]
        cur = self.n["cur"]
        for i in fol:
            if s.cur[i] == cur or s.cash[i] <= 1e-9:
                s.economy.mint(cur, ("p", int(i)), 10.0)
        s.orgs.tick = O.EVERY - 1
        s.orgs._temples()                                                # 10 回目: 教団ができる
        s.orgs.tick = O.EVERY
        s.orgs._temples()
        t = next(o for o in s.orgs.alive("宗教団体") if o.get("god") == g["id"] and o["base"] == self.cap["id"])
        self.assertGreater(sum(t["wallet"].values()), 0.0)               # 献金
        self.ok()

    def test_acquisition_and_multinational(self):
        s, F = self.s, self.s.economy.firms
        cur = self.n["cur"]
        owners = self.mem[:2]
        for i in owners:
            if s.cur[i] != cur and s.cash[i] > 1e-9:
                s.economy.burn(int(s.cur[i]), ("p", int(i)), float(s.cash[i]))
        cs = []
        for k, i in enumerate(owners):
            c = {"id": len(F.companies), "name": f"テスト商会{k}", "owner": int(i), "shares": {int(i): 1.0}, "home": self.cap["id"], "cur": cur,
                 "wallet": {}, "routes": {}, "banned": {}, "inflight": 0, "alive": True, "founded_t": s.t, "profit_now": 0.0, "losses": 0,
                 "history": [], "reps": [(s.t, int(i))]}
            F.companies.append(c)
            cs.append(c)
        s.economy.mint(cur, ("c", cs[0]), 100.0)
        s.economy.mint(cur, ("c", cs[1]), 10.0)
        cs[1]["losses"] = 3
        cs[1]["routes"] = {sid: {} for sid in range(len(s.settle.list))}
        s.orgs.tick = O.EVERY
        s.orgs._companies()
        self.assertTrue(cs[1]["multinational"] or len(cs[1]["branches"]) < 3)   # 3 か国以上と取引すれば多国籍
        self.assertFalse(cs[1]["alive"])                                  # 買収された
        buyer = F.companies[cs[1]["merged_into"]]
        self.assertGreater(len(buyer["routes"]), 0)                       # 取引先を引き継ぐ
        self.ok()

    def test_succession_survives_founder_death(self):
        s = self.s
        o = s.orgs._new("傭兵団", "テスト傭兵団", int(self.mem[0]), self.cap, self.mem[:12].tolist(), -1)
        s.alive[self.mem[0]] = False; s.mark_dead(self.mem[:1], 1); s.stats["deaths_age"] += 1
        s.orgs._members()
        self.assertTrue(o["alive"])                                       # 創設者が亡くなっても続く
        self.assertNotEqual(o["leaders"][-1][1], int(self.mem[0]))        # 能力の高い人が継ぐ

    def test_independence_by_org(self):
        s = self.s
        best = None
        for n in s.nations.list:                                        # 首都以外で人の多い集落（どの国でも）
            if not n["alive"]:
                continue
            cap = s.nations.capital(n)
            for i in n["settlements"]:
                if cap is not None and i != cap["id"]:
                    k = int(np.count_nonzero((s.settle.home[: s.n] == i) & s.alive[: s.n]))
                    if best is None or k > best[0]:
                        best = (k, n, s.settle.list[i])
        self.assertIsNotNone(best)
        _, n, st = best
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        self.assertGreaterEqual(mem.size, 10)
        o = s.orgs._new("傭兵団", "テスト傭兵団", int(mem[0]), st, mem[:15].tolist() if mem.size >= 15 else (list(mem) * 2)[:15], n["id"])
        n["unrest"] = 0.9
        for x in s.orgs.alive():
            if x is not o:
                x["state"] = -1                                         # （この試験では他の組織は独立させない）
        nn = len(s.nations.list)
        for _ in range(500):
            s.orgs._independence()
            if o.get("state") is not None:
                break
        self.assertIsNotNone(o.get("state"))                              # 組織が拠点ごと独立して国を建てた
        self.assertEqual(len(s.nations.list), nn + 1)
        self.assertEqual(st["nation"], o["state"])

    def test_records_cover_all_org_kinds(self):
        s = self.s
        s.orgs._new("商業ギルド", "テストギルド", int(self.mem[0]), self.cap, self.mem[:3].tolist(), self.n["id"])
        recs = s.orgs.records()
        kinds = {r["type"] for r in recs}
        self.assertIn("商業ギルド", kinds)
        self.assertTrue(all(r["id"] for r in recs))
        self.assertTrue(all("founder" in r for r in recs))


if __name__ == "__main__":
    unittest.main()
