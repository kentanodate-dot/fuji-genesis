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

    def test_inheritance_after_withdrawing_other_currency(self):
        """持つ通貨と違う通貨の預金を持つ人が亡くなっても、相続で止まらない（引き出した後の通貨で精算する）。"""
        s = self.c
        e = s.economy
        self.assertGreaterEqual(len(e.cur), 2)
        d = next(int(i) for i in np.nonzero(s.alive[: s.n] & (s.cur[: s.n] >= 0) & (s.deposit[: s.n] <= 1e-9))[0])
        e.burn(int(s.cur[d]), ("p", d), float(s.cash[d]))              # 手持ちを 0 に（回収として記録）。持つ通貨は X のまま
        y = next(c["id"] for c in e.cur if c["id"] != int(s.cur[d]))
        b = {"id": len(e.firms.banks), "name": "試験銀行", "nation": -1, "cur": y, "wallet": {}, "deposits": {d: 5.0},
             "loans": [], "founder": d, "alive": True, "founded_t": s.t, "losses": []}
        e.mint(y, ("b", b), 5.0)
        e.firms.banks.append(b)
        s.deposit[d] += 5.0
        s.alive[d] = False
        e.firms._inherit()                                               # 以前は「別の通貨を持っている人には払えない」で止まった
        self.assertNotIn(d, b["deposits"])
        self.assertAlmostEqual(float(s.cash[d]), 0.0)
        self.assertAlmostEqual(e.cur[y]["minted"] - e.cur[y]["burned"], e.money_total(y), places=6)   # 増えも減りもしない（国庫・市場か回収へ）
        self.assertEqual(e.audit_ok(), {})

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
        vals = {(b["id"], g): -1e6 for b in dsts for g in ("food", "wood", "tools")}   # どの道筋も大きく損をした記憶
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


class TestFiscalAndTrade(unittest.TestCase):
    """GPT_TASK:003-1・2: 国ごとの財政の成績、緊縮の効果、純利益、輸送中の持ち主の死亡・商会の倒産。"""
    @classmethod
    def setUpClass(cls):
        for seed in (4, 3, 2, 5, 1, 6):                                    # 通貨を持つ国が 2 つ以上ある fixture を順に探す（機能の追加で歴史が変わっても）
            cls.s, _ = run_fast(seed, 30)
            if sum(1 for n in cls.s.nations.list if n["alive"] and n.get("cur") is not None) >= 2:
                break

    def setUp(self):
        self.c = copy.deepcopy(self.s)
        self.ns = [n for n in self.c.nations.list if n["alive"] and n.get("cur") is not None]
        self.assertGreaterEqual(len(self.ns), 2)                           # skip しない

    def test_other_nation_boom_not_counted(self):
        e, a, b = self.c.economy, self.ns[0], self.ns[1]
        r1, _ = e._fiscal_reward(a)
        e.fin(b, "turnover", 1e9)                                         # 他国が好況でも
        r2, _ = e._fiscal_reward(a)
        self.assertEqual(r1, r2)                                          # 自国の成績は変わらない

    def test_austerity_cuts_spending(self):
        e, n = self.c.economy, self.ns[0]
        n["wage_mult"] = 1.0                                              # （fixture の国がすでに緊縮していても、元の水準から）
        e.mint(n["cur"], ("t", n), 1e6)                                   # 国庫に十分なお金がある時
        f0 = n.get("fin", {}).get("wages", 0.0)
        e._budget(n)
        full = n["fin"]["wages"] - f0
        for _ in range(3):
            e._apply_fiscal(n, "緊縮")
        f1 = n["fin"]["wages"]
        e._budget(n)
        if full <= 0:
            self.fail("給料を払う人がいない")
        self.assertLess(n["fin"]["wages"] - f1, full)                     # 緊縮で実際の支出が減る

    def test_merchant_dies_in_transit_money_goes_to_heirs(self):
        s, e = self.c, self.c.economy
        st = next(x for x in s.settle.list if x["alive"] and x.get("econ", 0) >= 2 and e.firms._routes(x, True))
        dst = e.firms._routes(st, True)[0]
        kids = np.nonzero(s.alive[: s.n] & (s.mother[: s.n] >= 0))[0]
        k = next(int(k) for k in kids if s.alive[s.mother[k]] and s.cash[k] <= 1e-9)
        m = int(s.mother[k])
        if s.cash[m] > 0:
            e.burn(int(s.cur[m]), ("p", m), float(s.cash[m]))          # 持っていたお金は正式に回収（記録なしに消さない）
        s.cash[m], s.cur[m] = 0.0, -1
        e.mint(st["cur"], ("p", m), 50.0)
        st["store"] += 30.0
        s.settle.stats["stored"] += 30.0                                  # 収穫として記録（検算が合うように）
        e.log.ship("food", 10.0, st, dst, {"kind": "merchant", "id": m, "cost": 10.0, "cur": st["cur"]})
        s.alive[m] = False                                                # 輸送中に持ち主が死ぬ
        e.mint(dst["cur"], ("m", dst), 1000.0)
        for _ in range(30):
            for sh in e.log.step():
                e.firms.arrive(sh)
        e.firms._inherit()
        self.assertGreater(float(s.cash[k]), 0.0)                         # 代金は相続で子へ
        self.assertEqual(e.audit_ok(), {})

    def test_company_closed_in_transit(self):
        s, e = self.c, self.c.economy
        F_ = e.firms
        st = next(x for x in s.settle.list if x["alive"] and x.get("econ", 0) >= 2 and F_._routes(x, True))
        dst = F_._routes(st, True)[0]
        c = {"id": len(F_.companies), "name": "試験商会", "owner": 0, "shares": {}, "home": st["id"], "cur": st["cur"], "wallet": {},
             "routes": {}, "banned": {}, "inflight": 0, "alive": True, "founded_t": s.t, "profit_now": 0.0, "losses": 0, "history": [], "reps": []}
        F_.companies.append(c)
        e.mint(st["cur"], ("c", c), 20.0)
        st["store"] += 30.0
        s.settle.stats["stored"] += 30.0                                  # 収穫として記録（検算が合うように）
        e.log.ship("food", 10.0, st, dst, {"kind": "company", "id": c["id"], "cost": 10.0, "cur": st["cur"]})
        c["inflight"] += 1
        F_._close(c, "試験で")                                            # 輸送中に潰れる
        for _ in range(30):
            for sh in e.log.step():
                F_.arrive(sh)
        self.assertAlmostEqual(sum(c["wallet"].values()), 0.0, places=6)  # 潰れた商会にお金は残らない
        self.assertEqual(e.audit_ok(), {})

    def test_net_profit_includes_tax(self):
        s, e = self.c, self.c.economy
        st = next(x for x in s.settle.list if x["alive"] and x.get("econ", 0) >= 3 and e.firms._routes(x, True))
        dst = e.firms._routes(st, True)[0]
        n = e.nation(dst)
        n["tax"] = 0.4
        i = int(np.nonzero(s.alive[: s.n] & (s.cur[: s.n] == st["cur"]))[0][0])
        e.mint(dst["cur"], ("m", dst), 1e5)
        sh = {"good": "food", "qty": 10.0, "src": st["id"], "dst": dst["id"], "owner": {"kind": "merchant", "id": i, "cost": 0.0, "cur": st["cur"]}}
        before = e.firms.stats["merchant_profit"]
        cash0 = float(s.cash[i])
        e.firms.arrive(sh)
        self.assertAlmostEqual(e.firms.stats["merchant_profit"] - before, float(s.cash[i]) - cash0, places=6)  # 利益 = 実際に残ったお金


class TestLogistics(unittest.TestCase):
    def test_preservation_and_warehouse_lower_spoil(self):
        s = Sim(2)
        log = s.economy.log
        from sim.tech import BIT
        st = {"research": 1e6, "known": 0}
        r0 = log.spoil_rate(st)                                          # 研究の量だけでは変わらない
        self.assertEqual(r0, L.BASE_SPOIL)
        st["known"] = int(BIT[3])                                        # 燻製と保存庫を知っていれば
        r1 = log.spoil_rate(st)
        st["warehouses"] = 1
        self.assertLess(r1, r0)
        self.assertLess(log.spoil_rate(st), r1)

    def test_store_cap_follows_demand(self):
        s = Sim(2)
        y, x = s.reach[0]
        mem = np.array([s.new_person(x, y, 0, 20) for _ in range(50)])
        log = s.economy.log
        lo = log.store_cap({"use_ema": 1.0}, mem)
        hi = log.store_cap({"use_ema": 30.0}, mem)
        self.assertLess(lo, hi)                                          # よく食べる集落ほど多く蓄える
        self.assertLessEqual(hi, 10.0 * 50)                              # 倉庫がなければ上限あり
        crisis = log.store_cap({"use_ema": 10.0, "hungry_checks": 2}, mem)
        self.assertGreater(crisis, log.store_cap({"use_ema": 10.0}, mem))  # 食料不足が続くと備えを増やす
        dragons = np.array([s.new_person(x, y, 5, 200) for _ in range(50)])
        self.assertGreater(log.store_cap({"use_ema": 0.0}, dragons), log.store_cap({"use_ema": 0.0}, mem))  # 種族別の需要

    def test_shipment_conserves_goods(self):
        s, _ = run_fast(3, 20)
        a = s.economy.audit()
        for g in ("food", "wood", "tools"):
            self.assertLess(abs(a[f"ship_{g}"]), 1e-6)


if __name__ == "__main__":
    unittest.main()
