"""部分準備金制度のテスト（GPT_DECISION:013-RESERVE）: 準備資産と流通債務・最低準備率での発行停止・信用と価値の下落・
取り付けと破綻と連鎖（持ち主の銀行の貸倒れ）・国の規制と任意の救済・保存と復元。どれも台帳の検算が崩れないこと。skip しない。"""
import copy
import pickle
import unittest

from sim import reserve as RS
from sim.sim import Sim


class Rng:
    def __init__(self, rng, v):
        self.rng, self.v = rng, v

    def random(self, *a, **k):
        return self.v if not a else self.rng.random(*a, **k)

    def __getattr__(self, k):
        return getattr(self.rng, k)


class TestReserve(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 45 * 3600:
            s.step()
        cls.base = s

    @classmethod
    def tearDownClass(cls):
        del cls.base

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.e, self.f, self.F = self.s.economy, self.s.finance, self.s.economy.firms
        c = next(x for x in self.F.companies if x["alive"])
        c["history"] = [1.0, 1.0, 1.0]
        self.e.mint(c["cur"], ("c", c), 200.0)
        self.f._notes()
        self.c, self.nc = c, c["note_cur"]
        self.acc = ("c", c)
        home_n = self.s.settle.list[c["home"]].get("nation", -1)
        self.buyer = next(n for n in self.s.nations.list if n["alive"] and n.get("cur") is not None and n["id"] != home_n)
        self.e.cur[self.buyer["cur"]]["hyper"] = True
        self.e.mint(self.buyer["cur"], ("t", self.buyer), 500.0)
        self.s.rng = Rng(self.s.rng, 0.0)
        self.f._note_buyers(self.acc, self.nc)                         # 外国の国庫が券を買う（準備資産と流通債務が同じだけ増える）
        self.s.rng = self.s.rng.rng

    def tearDown(self):
        del self.s, self.e, self.f, self.F

    def ok(self):
        self.assertEqual(self.e.audit_ok(), {})

    def drain(self, keep_ratio):
        """発行者が準備資産を使ってしまった状態を作る（手元のお金を国庫へ払う。お金は消さない）。"""
        e, c = self.e, self.c
        n = self.f.issuer_nation(self.acc) or self.buyer
        target = keep_ratio * c["backing"]
        for cur in sorted(c["wallet"], key=lambda x: x == c["cur"]):    # 外国のお金から先に使う（自国のお金は最後）
            if cur == self.nc or not self.f.convertible(cur):
                continue
            have = self.f.reserve_assets(self.acc)
            if have <= target:
                break
            amt = min(e.bal(self.acc, cur), (have - target) * e.fx(self.nc, cur))
            e.pay(self.acc, ("t", n) if n.get("wallet") is not None else ("t", self.buyer), cur, amt)

    def test_assets_and_liabilities_are_separate(self):
        c, e = self.c, self.e
        self.assertGreater(c["backing"], 0)
        self.assertAlmostEqual(c["backing"], e.cur[self.nc]["minted"] - e.cur[self.nc]["burned"], places=9)   # 流通債務 = 流通量
        own = e.bal(self.acc, c["cur"]) * e.fx(c["cur"], self.nc)
        self.assertGreaterEqual(self.f.reserve_assets(self.acc), own - 1e-6)   # 準備資産は換金できるお金だけ
        self.assertGreater(self.f.reserve_ratio(self.acc), RS.MIN_RESERVE)
        self.ok()

    def test_below_minimum_halts_issuance_lowers_credit_and_value(self):
        f, e, c = self.f, self.e, self.c
        self.drain(0.1)
        self.assertLess(f.reserve_ratio(self.acc), RS.MIN_RESERVE)
        minted0 = e.cur[self.nc]["minted"]
        c0 = f.score(("c", c["id"]))
        f.reserve_step(self.acc)
        self.assertTrue(c["note_halt"])                                 # 新しい発行を止める
        self.assertLess(f.score(("c", c["id"])), c0)                    # 信用が下がる
        self.assertLess(e.cur[self.nc]["index"], e.cur[c["cur"]]["index"])   # 券の価値が下がる
        self.s.rng = Rng(self.s.rng, 0.0)
        f._notes()
        self.assertEqual(e.cur[self.nc]["minted"], minted0)             # 止めている間は誰も買えない
        self.ok()

    def test_run_failure_and_chain_to_holding_bank(self):
        f, e, c, F = self.f, self.e, self.c, self.F
        bank = next(b for b in F.banks if b["alive"])
        e.mint(self.nc, ("b", bank), 20.0)                              # 銀行も券を持っている（買った分として裏付けも増やす）
        c["backing"] += 20.0
        self.drain(0.0)
        f.credit[f.key(("c", c["id"]))] = 0.2                           # 信用が低い
        losses0 = len(bank["losses"])
        self.s.rng = Rng(self.s.rng, 0.99)                              # 救済はない
        f.reserve_step(self.acc)
        self.assertGreaterEqual(f.stats["note_runs"], 1)                # 取り付け
        self.assertFalse(c["alive"])                                    # 払い戻せず倒産
        self.assertEqual(e.bal(("b", bank), self.nc), 0.0)
        self.assertGreater(len(bank["losses"]), losses0)                # 持っていた銀行の損 → 連鎖の判定に入る
        self.assertGreater(f.stats["note_lost"], 0)
        n = f.issuer_nation(self.acc)
        if n is not None:
            self.assertTrue(n.get("fin_reg"))                           # 破綻を見た国が規制を入れる
        self.ok()

    def test_optional_rescue_from_treasury_is_a_recorded_loan(self):
        f, e, c = self.f, self.e, self.c
        n = f.issuer_nation(self.acc)
        self.assertIsNotNone(n)                                         # fixture の世界の発行者は国の中にいる
        self.assertIsNotNone(n.get("cur"))
        n["fiscal"] = "据え置き"
        n.pop("bankrupt_t", None)
        e.mint(n["cur"], ("t", n), 1000.0)
        self.drain(0.05)
        f.credit[f.key(("c", c["id"]))] = 0.2
        self.s.rng = Rng(self.s.rng, 0.0)
        t0 = e.bal(("t", n), n["cur"])
        f.reserve_step(self.acc)
        self.assertEqual(f.stats.get("rescues"), 1)
        self.assertLess(e.bal(("t", n), n["cur"]), t0)                  # 財源は国庫の実際のお金
        self.assertTrue(any(d["kind"] == "救済融資" and d["creditor"] == ("t", n["id"]) for d in f.debts))
        self.assertGreaterEqual(f.reserve_ratio(self.acc), RS.MIN_RESERVE - 1e-9)
        self.assertTrue(c["alive"])
        self.ok()

    def test_regulation_limits_spending_to_keep_the_ratio(self):
        f, e, c = self.f, self.e, self.c
        n = f.issuer_nation(self.acc)
        self.assertIsNotNone(n)
        self.drain(0.3)                                                 # 準備率に余裕が少ない
        have = e.bal(self.acc, c["cur"])
        self.assertAlmostEqual(f.spendable(self.acc, c["cur"]), have)   # 規制がなければ全部使える
        n["fin_reg"] = True
        sp = f.spendable(self.acc, c["cur"])
        self.assertLess(sp, have)
        e.pay(self.acc, ("t", n), c["cur"], sp)
        self.assertGreaterEqual(f.reserve_ratio(self.acc), RS.MIN_RESERVE - 1e-9)   # 使っても最低の準備率は保つ
        self.ok()

    def test_save_restore_same_result_with_active_notes(self):
        a = self.s
        b = pickle.loads(pickle.dumps(a))
        for _ in range(360):
            a.step()
            b.step()
        self.assertEqual(a.finance.stats, b.finance.stats)
        self.assertEqual(self.c.get("reserve_ratio"), b.economy.firms.companies[self.c["id"]].get("reserve_ratio"))
        self.assertEqual(a.economy.audit_ok(), {})


if __name__ == "__main__":
    unittest.main()
