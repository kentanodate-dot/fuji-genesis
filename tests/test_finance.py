"""金融のテスト（GPT_DECISION:013-FINANCE）: 借りの台帳・海の未払い・延滞と交易停止・ギルドの会計・国外支部・国家破産 A/B/C・
共通通貨の加入と離脱・銀行券・基軸通貨・再起動の冪等性。どれも台帳（お金・預金・借り）の検算が崩れないことを確かめる。skip しない。"""
import copy
import pickle
import unittest

from sim import finance as FN
from sim.sim import Sim


class Rng:
    """確率の分岐を決める（fixture 用）。random() だけ差し替え、他は本物。"""
    def __init__(self, rng, v):
        self.rng, self.v = rng, v

    def random(self, *a, **k):
        return self.v if not a else self.rng.random(*a, **k)

    def __getattr__(self, k):
        return getattr(self.rng, k)


class TestFinance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 45 * 3600:                                          # 通貨を持つ国が 3 つ・同盟・銀行・ギルドがある頃
            s.step()
        cls.base = s

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.e, self.f = self.s.economy, self.s.finance

    def ok(self):
        self.assertEqual(self.e.audit_ok(), {})

    def nat(self, nid):
        return self.s.nations.list[nid]

    def market(self, n, other=False):
        sts = [st for st in self.s.nations.sts(n) if st.get("econ", 0) >= 2 and st.get("cur") == n["cur"]]
        return sts[1] if other else sts[0]

    def fixed(self, v):
        self.s.rng = Rng(self.s.rng, v)

    # ---------- 1. 海の交易の未払い ----------
    def test_port_debt_repaid_overdue_blocks_trade_and_lost(self):
        s, e, f, F = self.s, self.e, self.f, self.e.firms
        n = self.nat(0)
        a, b = self.market(n), self.market(n, other=True)
        e.burn(b["cur"], ("m", b), b["mcash"])                          # 着く港の市場にお金がない
        sh = {"owner": {"kind": "port", "id": a["id"], "cost": 1.0, "cur": a["cur"]}, "src": a["id"], "dst": b["id"], "qty": 10.0, "good": "food"}
        F._port_arrive(sh)
        d = f.debts[-1]
        self.assertEqual((d["kind"], d["debtor"], d["creditor"]), ("海の交易", ("m", b["id"]), ("m", a["id"])))
        self.ok()
        s.t = d["due"] + 1
        for _ in range(6):
            f._repay()                                                  # 返せないまま期限を過ぎる → 延滞・信用が下がる
        self.assertGreater(d["missed"], 0)
        self.assertTrue(f.blocked(("m", b["id"])))
        self.assertFalse(s.ocean._launch(a, None, (0, 0), b, [], "交易"))    # 延滞している港とは交易しない
        e.mint(b["cur"], ("m", b), d["amt"] * 10)
        before = e.bal(("m", a), a["cur"])
        f._repay()
        self.assertLess(d["amt"], d["orig"])                            # 後日返す
        self.assertGreater(e.bal(("m", a), a["cur"]), before)
        self.ok()
        d2 = f.owe("海の交易", ("m", b["id"]), ("m", a["id"]), a["cur"], 5.0)
        b["alive"] = False                                              # 借り手がいなくなった → 貸倒れ（お金は作らない）
        f._repay()
        self.assertEqual(d2["amt"], 0.0)
        self.assertGreater(f.stats["debt_lost"], 0)
        self.ok()

    # ---------- 2. 冒険者ギルド ----------
    def test_guild_fee_reserve_halt_and_optional_subsidy(self):
        s, e, f = self.s, self.e, self.f
        g = next(o for o in s.orgs.alive("冒険者ギルド") if s.settle.list[o["base"]].get("econ", 0) >= 2)
        st = s.settle.list[g["base"]]
        c = st["cur"]
        surv = [int(i) for i in range(s.n) if s.alive[i] and (s.cur[i] == c or s.cash[i] <= 1e-9)][:2]
        e.mint(c, ("m", st), 100.0)
        paid = f.guild_reward(st, surv, 10.0)
        self.assertAlmostEqual(paid, 9.0, places=6)                     # 手数料 1 割をギルドが取る
        self.assertAlmostEqual(e.bal(("o", g), c), 1.0, places=6)
        self.ok()
        e.burn(c, ("m", st), e.bal(("m", st), c))
        e.burn(c, ("o", g), e.bal(("o", g), c))
        n = e.nation(st)
        if n is not None:
            n["fiscal"] = "緊縮"                                       # 国は補助しない
        self.assertFalse(f.guild_open(st))                              # 資金が尽きたら依頼を止める
        self.assertTrue(g["halted"])
        if n is not None and n.get("cur") == c:
            n["fiscal"] = "据え置き"
            e.mint(c, ("t", n), FN.SUBSIDY_TREASURY * st["price"]["food"] * 4)
            self.fixed(0.0)
            self.assertTrue(f.guild_open(st))                           # 国の任意の補助で再開
            self.assertGreater(f.stats["subsidy"], 0)
        self.ok()

    # ---------- 3. 国外支部 ----------
    def test_branch_books_pays_local_tax_remits_and_becomes_independent(self):
        s, e, f, F = self.s, self.e, self.f, self.e.firms
        c = next(x for x in F.companies if x["alive"])
        home_n = s.settle.list[c["home"]].get("nation", -1)
        other = next(n for n in s.nations.list if n["alive"] and n.get("cur") is not None and n["id"] != home_n)
        dst = self.market(other)
        c["multinational"], c["branches"] = True, [other["id"]]
        e.mint(dst["cur"], ("c", c), 100.0)
        f.book_branch(c, dst, 50.0)
        br = c["branch_acc"][str(other["id"])]
        self.assertAlmostEqual(e.bal(("x", br), dst["cur"]), 50.0, places=6)   # 独立した会計
        tax0 = e.bal(("t", other), other["cur"])
        f._branch_period()
        self.assertGreater(e.bal(("t", other), other["cur"]), tax0)    # 現地に納税
        self.assertGreater(f.stats["branch_remit"], 0)                  # 本店へ送金
        self.ok()
        F._close(c, "試験で")                                           # 本店が潰れても支部は残る
        self.assertTrue(br["alive"])
        e.mint(other["cur"], ("x", br), FN.BRANCH_INDEP * F.unit(s.settle.list[other["capital"]]) * 2)
        k = len(F.companies)
        f._branch_period()
        self.assertFalse(br["alive"])
        self.assertEqual(F.companies[k]["from_branch"], c["id"])        # 独立した商会になった
        self.ok()

    # ---------- 4. 国家破産 ----------
    def _state_debt(self, n, creditor, amt):
        n.pop("bankrupt_t", None)                                       # 自然な推移での破産の記録を消して試す
        d = self.f.owe("国債", ("t", n["id"]), creditor, n["cur"], amt)
        d["missed"] = FN.BANKRUPT_MISSED
        n.setdefault("fin", {})["need"] = 0.0
        return d

    def test_bankruptcy_A_haircut_hits_creditor_bank(self):
        s, e, f, F = self.s, self.e, self.f, self.e.firms
        b = next(x for x in F.banks if x["alive"])
        n = self.nat(b["nation"])
        d = self._state_debt(n, ("b", b["id"]), 100.0)
        f._rescuer = lambda *a: None
        self.fixed(0.99)
        f._bankruptcy()
        self.assertEqual(f.stats["bankrupt_A"], 1)
        self.assertAlmostEqual(d["amt"], 50.0, places=6)                # 減額
        self.assertTrue(any(v == 50.0 for _, v in b["losses"]))         # 貸し手（銀行）の損 → 取り付けの判定に入る
        self.assertLess(f.score(("t", n["id"])), FN.TRADE_STOP)
        self.ok()

    def test_bankruptcy_B_bailout_cedes_land_or_vassal(self):
        s, e, f, F = self.s, self.e, self.f, self.e.firms
        a, b = self.nat(0), self.nat(1)
        self.assertEqual(a["cur"], b["cur"])
        bank = next(x for x in F.banks if x["alive"] and x["cur"] == b["cur"])
        e.mint(b["cur"], ("b", bank), 500.0)
        b.pop("bankrupt_t", None)                                       # 自然な推移での破産の記録を消して試す
        f.credit.pop(f.key(("t", b["id"])), None)
        lent = f.borrow_state(b, 50.0)
        self.assertGreater(lent, 0)
        for d in f.debts:
            if d["debtor"] == ("t", b["id"]):
                d["missed"] = FN.BANKRUPT_MISSED
        total = f.outstanding(lambda d: d["debtor"] == ("t", b["id"]))
        e.mint(a["cur"], ("t", a), total * 5)
        s.nations.key(0, 1)["treaty"], s.nations.key(0, 1)["war"] = "同盟", False
        n_sts = len(b["settlements"])
        b.setdefault("fin", {})["need"] = 0.0
        f._rescuer = lambda *x: ("t", 0)
        self.fixed(0.0)
        f._bankruptcy()
        self.assertEqual(f.stats["bankrupt_B"], 1)
        owed = [d for d in f.debts if d["debtor"] == ("t", b["id"])]
        self.assertTrue(all(d["creditor"] == ("t", 0) for d in owed))   # 借りの相手が肩代わりした国に替わる
        ceded = len(b["settlements"]) < n_sts
        vassal = s.nations.key(0, 1)["vassal"] == (0, 1)
        self.assertTrue(ceded or vassal)                                # 合意で領土の割譲か属国化
        self.ok()

    def test_bankruptcy_C_redenomination_cuts_cash_and_deposits(self):
        s, e, f = self.s, self.e, self.f
        n = next(x for x in s.nations.list if x["alive"] and x.get("cur") is not None and e.cur[x["cur"]]["issuer"] == ("n", x["id"]))
        st = self.market(n)
        self._state_debt(n, ("m", st["id"]), 100.0)
        old = n["cur"]
        e.cur[old]["hyper"] = True
        mem = [i for i in range(s.n) if s.alive[i] and s.cur[i] == old and s.cash[i] > 1 and s.settle.home[i] in n["settlements"]]
        i = mem[0]
        cash0, unrest0 = float(s.cash[i]), n["unrest"]
        f._rescuer = lambda *a: None
        f._bankruptcy()
        self.assertEqual(f.stats["bankrupt_C"], 1)
        self.assertNotEqual(n["cur"], old)
        self.assertEqual(int(s.cur[i]), n["cur"])
        self.assertAlmostEqual(float(s.cash[i]), cash0 * FN.REDENOM_CUT, places=4)      # 同じ物価の新しい通貨で 3 割の目減り
        self.assertGreater(n["unrest"], unrest0)
        self.ok()

    # ---------- 5. 共通通貨 ----------
    def test_union_join_and_exit_keep_ledgers(self):
        s, e, f, NT = self.s, self.e, self.f, self.s.nations
        u = f.union_of(self.nat(0))
        self.assertIsNotNone(u)                                          # 自然な推移で同盟国どうしが作った
        self.assertEqual(e.cur[u["cur"]]["issuer"], ("u", u["id"]))
        c = self.nat(2)
        r = NT.key(1, 2)
        r.update(treaty="同盟", trust=1.0, war=False, fin_since=-1e9)
        NT.active.add(r["k"])
        self.fixed(0.0)
        f._unions()
        self.assertIn(2, u["members"])                                  # 合意で加わる
        self.assertEqual(c["cur"], u["cur"])
        self.ok()
        k = NT.key(0, 2)
        k["war"] = True                                                  # 加盟国どうしの戦争 → 離脱
        f._exits()
        self.assertNotIn(0, u["members"])
        self.assertNotEqual(self.nat(0)["cur"], u["cur"])
        for b in self.e.firms.banks:
            if b["alive"]:
                self.assertEqual(b["cur"], NT.list[b["nation"]]["cur"])  # 銀行も同じ通貨に替わり、潰れない
        self.ok()

    # ---------- 5. 銀行券・基軸通貨 ----------
    def test_bank_notes_bought_redeemed_on_failure_and_key_currency(self):
        s, e, f, F = self.s, self.e, self.f, self.e.firms
        b = next(x for x in F.banks if x["alive"])
        e.mint(b["cur"], ("b", b), FN.NOTE_RESERVE * F.unit(s.settle.list[self.nat(b["nation"])["capital"]]) * 2)
        f._notes()
        nc = b["note_cur"]
        self.assertIsNotNone(nc)
        buyer = next(n for n in s.nations.list if n["alive"] and n.get("cur") is not None and n["id"] != b["nation"])
        e.cur[buyer["cur"]]["hyper"] = True
        e.mint(buyer["cur"], ("t", buyer), 100.0)
        self.fixed(0.0)
        f._note_buyers(b, nc)
        self.assertGreater(e.bal(("t", buyer), nc), 0)                  # 物価の上がる国が価値の保てる銀行券を買う
        self.ok()
        for n in s.nations.list:
            if n["alive"] and n.get("cur") is not None:
                e.mint(nc, ("t", n), 50.0)
        f._key_currency()
        self.assertEqual(f.key_cur, nc)                                 # 3 か国以上の国庫が持つ → 基軸通貨
        F._fail(b, "試験で")
        self.assertEqual(e.bal(("t", buyer), nc), 0.0)                  # つぶれる前に準備金から払い戻す
        self.assertGreater(f.stats["note_redeemed"], 0)
        self.ok()

    # ---------- 再起動 ----------
    def test_restart_is_idempotent(self):
        a = self.s
        b = pickle.loads(pickle.dumps(a))
        for _ in range(240):
            a.step()
            b.step()
        self.assertEqual(a.finance.stats, b.finance.stats)
        self.assertEqual([(d["id"], d["amt"]) for d in a.finance.debts], [(d["id"], d["amt"]) for d in b.finance.debts])
        self.assertEqual(a.economy.audit_ok(), {})


if __name__ == "__main__":
    unittest.main()
