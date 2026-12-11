"""経済・物流のテスト（短時間）。段階の解放条件を下げて、短い時間で貨幣・国家通貨・商会・銀行まで進める。"""
import copy
import unittest

import numpy as np

import sim.economy as E
import sim.firms as F
import sim.logistics as L
from sim.sim import Sim

FAST = dict(BARTER_RESEARCH=20, MONEY_RESEARCH=60, MONEY_BARTERS=3, NATION_CUR_RESEARCH=200)


def run_fast(seed, hours):
    saved = {k: getattr(E, k) for k in FAST}, F.BANK_RESEARCH, L.ROAD_RESEARCH
    try:
        for k, v in FAST.items():
            setattr(E, k, v)
        F.BANK_RESEARCH, L.ROAD_RESEARCH = 300, 100
        s = Sim(seed)
        audits = []
        while s.t < hours * 3600:
            s.step()
            if s.ticks % 600 == 0:
                audits.append(s.economy.audit_ok())
        return s, audits
    finally:
        for k, v in saved[0].items():
            setattr(E, k, v)
        F.BANK_RESEARCH, L.ROAD_RESEARCH = saved[1], saved[2]


class TestStages(unittest.TestCase):
    def test_primitive_has_no_money(self):
        s = Sim(1)
        while s.t < 6 * 3600:
            s.step()
        self.assertEqual(len(s.economy.cur), 0)                          # 原始時代に貨幣・銀行はない
        self.assertEqual(len(s.economy.firms.banks), 0)
        self.assertFalse(any(st.get("econ", 0) >= 2 for st in s.settle.list))
        self.assertEqual(float(s.cash[: s.n].sum()), 0.0)


class TestEconomy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s, cls.audits = run_fast(1, 30)

    def setUp(self):
        self.c = copy.deepcopy(self.s)

    def test_stages_unlock_in_order(self):
        e = self.s.economy
        self.assertGreater(e.stats["barters"], 0)
        self.assertGreater(e.stats["money_born"], 0)
        self.assertGreater(e.stats["nation_currencies"], 0)
        for st in self.s.settle.list:                                    # 貨幣のある集落は物々交換を経ている
            if st.get("econ", 0) >= 2 and st.get("barters", 0) == 0:
                self.assertIsNotNone(st.get("nation"))                   # （国の通貨で入った集落だけは例外）

    def test_audit_balances_all_along(self):
        for a in self.audits:                                            # 途中のどの時点でも、お金・預金・物資の収支が合う
            self.assertEqual(a, {})                                      # （総量の 100 万分の 1 を超えるずれがない）

    def test_money_only_from_mint(self):
        e = self.s.economy
        for c in e.cur:
            self.assertAlmostEqual(c["minted"] - c["burned"], e.money_total(c["id"]), places=3)
        self.assertGreaterEqual(float(self.s.cash[: self.s.n].min()), 0.0)

    def test_inheritance_goes_to_children(self):
        s = self.c
        kids = np.nonzero(s.alive[: s.n] & (s.mother[: s.n] >= 0))[0]
        k = next((int(k) for k in kids if s.cash[k] <= 1e-9 and s.cur[s.mother[k]] >= 0), None)
        if k is None:
            self.skipTest("条件に合う親子がいない")
        m = int(s.mother[k])
        c = int(s.cur[m])
        s.economy.mint(c, ("p", m), 10.0)
        before = s.economy.money_total(c)
        s.alive[m] = False
        s.economy.firms._inherit()
        self.assertGreater(float(s.cash[k]), 0.0)                       # 子が受け継いだ
        self.assertAlmostEqual(s.economy.money_total(c), before, places=6)  # 相続でお金は増えも減りもしない

    def test_price_falls_when_supply_grows(self):
        s = self.c
        st = next((x for x in s.settle.list if x["alive"] and x.get("econ", 0) >= 2), None)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        s.hunger[mem] = 60
        s.economy.mint(st["cur"], ("p", int(mem[0])), 5.0)
        p0 = st["price"]["food"]
        st["store"] = 1e6
        s.economy._consume(st, mem)
        self.assertLess(st["price"]["food"], p0)                         # 食料が余ると値段が下がる

    def test_merchant_avoids_losing_routes(self):
        s = self.c
        st = next((x for x in s.settle.list if x["alive"] and x.get("econ", 0) >= 2), None)
        dsts = s.economy.firms._routes(st, same_cur=False)
        if not dsts:
            self.skipTest("取引相手がいない")
        vals = {(b["id"], g): -5.0 for b in dsts for g in ("food", "wood", "tools")}
        F.EPS, eps = 0.0, F.EPS
        try:
            self.assertIsNone(s.economy.firms._pick(st, dsts, vals))     # 損をした道筋しかなければ商売しない（撤退）
        finally:
            F.EPS = eps

    def test_mint_cap(self):
        s = self.c
        n = next((x for x in s.nations.list if x["alive"] and x.get("cur") is not None), None)
        if n is None:
            self.skipTest("国の通貨がない")
        c = s.economy.cur[n["cur"]]
        before = c["minted"] - c["burned"]
        n["wallet"][n["cur"]] = 0.0
        s.economy.money_total(n["cur"])
        n["fiscal"] = "通貨発行"
        m0 = c["minted"]
        s.economy._budget(n)
        self.assertLessEqual(c["minted"] - m0, 0.005 * before + 1e-6)     # 発行は 1 回あたり流通量の 0.5% まで

    def test_bank_ledgers(self):
        s = self.s
        for b in s.economy.firms.banks:
            for l in b["loans"]:
                self.assertTrue(s.economy.firms.companies[l["company"]]["alive"])  # 潰れた商会への貸出は残らない
        self.assertAlmostEqual(sum(sum(b["deposits"].values()) for b in s.economy.firms.banks),
                               float(s.deposit[: s.n].sum()), places=3)


class TestLogistics(unittest.TestCase):
    def test_preservation_and_warehouse_lower_spoil(self):
        s = Sim(2)
        log = s.economy.log
        st = {"research": 0.0}
        r0 = log.spoil_rate(st)
        st["research"] = 1000.0
        r1 = log.spoil_rate(st)
        st["warehouses"] = 1
        self.assertLess(r1, r0)
        self.assertLess(log.spoil_rate(st), r1)

    def test_store_cap_follows_demand(self):
        s = Sim(2)
        log = s.economy.log
        lo = log.store_cap({"use_ema": 1.0}, 50)
        hi = log.store_cap({"use_ema": 30.0}, 50)
        self.assertLess(lo, hi)                                          # よく食べる集落ほど多く蓄える
        self.assertLessEqual(hi, 10.0 * 50)                              # 倉庫がなければ上限あり

    def test_shipment_conserves_goods(self):
        s, _ = run_fast(3, 20)
        a = s.economy.audit()
        for g in ("food", "wood", "tools"):
            self.assertLess(abs(a[f"ship_{g}"]), 1e-6)


if __name__ == "__main__":
    unittest.main()
