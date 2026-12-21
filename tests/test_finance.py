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


import contextlib


@contextlib.contextmanager
def legacy_world():
    """12/20 の世界の変更（出生率 0.18・結婚の年齢の条件・最初のダンジョン・ダンジョンの近くのギルド・文明の補正）の前の条件で世界を進める。
    このテストは「国 0・1・2」などの番号と、自然にできた同盟・銀行を前提にしているため（帳簿の検算が目的。新しい機能は別の試験で確かめる）。"""
    import sim.dungeon as D
    import sim.life as LIFE
    import sim.settle as SETTLE
    from sim.config import PARAMS
    saved = (PARAMS["birth_rate"], LIFE.Life.fertile if hasattr(LIFE, "Life") else None, D.Dungeons._form_first, SETTLE.civ_mult, D.st_near,
             PARAMS.get("fed_exp", 1.0), SETTLE.Settlements._fetch_wood, LIFE.Life._romance, LIFE.Life._assign_romance)
    PARAMS["birth_rate"] = 0.06
    PARAMS["fed_exp"] = 1.0                                             # 12/21 の変更（039 の食料のブレーキ・木を運ぶ・040 の恋愛の段階）も止める
    SETTLE.Settlements._fetch_wood = lambda self, st, power: None
    LIFE.Life._assign_romance = lambda self, a: None

    def old_romance(self, i, j, boost, vn):                             # 12/20 の結婚（出会った男女がその場で結婚）
        s = self.sim
        if (s.spouse[i] < 0 and s.spouse[j] < 0 and s.sex[i] != s.sex[j] and self.fertile(i) and self.fertile(j)
                and self.rng.random() < LIFE.MARRY_P * boost * (s.social[i] + s.social[j]) / 2):
            s.marriage.wed(i, j, s.t)
            self.stats["marriages"] += 1
            return True
        return False
    LIFE.Life._romance = old_romance
    if hasattr(LIFE, "Life"):
        LIFE.Life.fertile = lambda self, i: True
    D.Dungeons._form_first = lambda self: None
    SETTLE.civ_mult = lambda st, mem_n=0: 1.0
    D.st_near = lambda s_, st, d: True                                  # 近くのギルドを作る処理を止める（どこかにギルドがあれば作らない）
    try:
        yield
    finally:
        PARAMS["birth_rate"] = saved[0]
        if saved[1] is not None:
            LIFE.Life.fertile = saved[1]
        D.Dungeons._form_first, SETTLE.civ_mult, D.st_near = saved[2], saved[3], saved[4]
        PARAMS["fed_exp"], SETTLE.Settlements._fetch_wood, LIFE.Life._romance, LIFE.Life._assign_romance = saved[5], saved[6], saved[7], saved[8]


class TestFinance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with legacy_world():                                            # 帳簿の検算のための準備の世界は 12/20 の変更の前の条件で作る（国の番号に依存するため）
            s = Sim(1)
            while s.t < 45 * 3600:                                      # 通貨を持つ国が 3 つ・同盟・銀行・ギルドがある頃
                s.step()
        cls.base = s

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.e, self.f = self.s.economy, self.s.finance

    def tearDown(self):
        del self.s, self.e, self.f                                      # 複製を残さない（テストを全部回す時のメモリ）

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
        before = e.bal(("o", g), c)                                     # 準備の世界でダンジョンの報酬から受け取った手数料がある（038 以降）
        paid = f.guild_reward(st, surv, 10.0)
        self.assertAlmostEqual(paid, 9.0, places=6)                     # 手数料 1 割をギルドが取る
        self.assertAlmostEqual(e.bal(("o", g), c) - before, 1.0, places=6)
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
        f._note_buyers(("b", b), nc)
        self.assertGreater(e.bal(("t", buyer), nc), 0)                  # 物価の上がる国が価値の保てる銀行券を買う
        self.ok()
        for n in s.nations.list:
            if n["alive"] and n.get("cur") is not None:
                e.mint(nc, ("t", n), 50.0)                              # 各国が買った分（裏付けは mint で同じだけ増える）
        f._key_currency()
        self.assertEqual(f.key_cur, nc)                                 # 3 か国以上の国庫が持つ → 基軸通貨
        F._fail(b, "試験で")
        self.assertEqual(e.bal(("t", buyer), nc), 0.0)                  # つぶれる前に準備金から払い戻す
        self.assertGreater(f.stats["note_redeemed"], 0)
        self.ok()

    # ---------- GPT_REVIEW:013-FINANCE の補足 ----------
    def test_company_currency_issued_backed_and_redeemed_on_close(self):
        s, e, f, F = self.s, self.e, self.f, self.e.firms
        c = next(x for x in F.companies if x["alive"])
        c["history"] = [1.0, 1.0, 1.0]                                 # 黒字が続いている商会
        e.mint(c["cur"], ("c", c), FN.NOTE_RESERVE * F.unit(s.settle.list[c["home"]]) * 2)
        f._notes()
        nc = c.get("note_cur")
        self.assertIsNotNone(nc)                                        # 商会の独自通貨（商会券）
        self.assertEqual(e.cur[nc]["issuer"], ("c", c["id"]))
        home_n = s.settle.list[c["home"]].get("nation", -1)
        buyer = next(n for n in s.nations.list if n["alive"] and n.get("cur") is not None and n["id"] != home_n)
        e.cur[buyer["cur"]]["hyper"] = True
        e.mint(buyer["cur"], ("t", buyer), 100.0)
        self.fixed(0.0)
        f._note_buyers(("c", c), nc)
        held = e.bal(("t", buyer), nc)
        self.assertGreater(held, 0)
        self.assertAlmostEqual(c["backing"], e.cur[nc]["minted"] - e.cur[nc]["burned"], places=9)   # 裏付けの記録 = 流通量
        self.ok()
        F._close(c, "試験で")
        self.assertEqual(e.bal(("t", buyer), nc), 0.0)                  # 閉じる前に払い戻す
        self.assertAlmostEqual(c["backing"], 0.0, places=9)
        self.ok()

    def test_union_mint_share_and_exit_keeps_cash_deposits_loans_debts(self):
        s, e, f, F, NT = self.s, self.e, self.f, self.e.firms, self.s.nations
        a, b = self.nat(0), self.nat(1)
        u = f.union_of(a)
        sa, sb = f.mint_share(a), f.mint_share(b)
        self.assertAlmostEqual(sa + sb, 1.0, places=9)                  # 発行は人口の割合で分担
        self.assertGreater(sa, 0)
        bank = next(x for x in F.banks if x["alive"] and x["nation"] == 0)
        other_c = next((c for c in F.companies if c["alive"] and s.settle.list[c["home"]].get("nation") == 1), None)
        if other_c is not None:                                         # 国をまたぐ貸出（加盟国 0 の銀行 → 加盟国 1 の商会）
            bank["loans"].append({"company": other_c["id"], "principal": 5.0, "size": 5.0, "rate": 0.01, "missed": 0, "t": s.t})
            e.pay(("b", bank), ("c", other_c), u["cur"], 0.0)
        st1 = self.market(b)
        d = f.owe("海の交易", ("m", st1["id"]), ("m", self.market(a)["id"]), u["cur"], 3.0)
        dep0 = float(s.deposit[: s.n].sum())
        NT.key(0, 1)["war"] = True
        f._exits()
        self.assertFalse(u["alive"])
        self.assertNotEqual(a["cur"], b["cur"])
        self.assertTrue(all(int(s.cur[i]) in (a["cur"], b["cur"]) or s.cash[i] <= 1e-9 or s.settle.home[i] not in a["settlements"] + b["settlements"]
                            for i in range(s.n) if s.alive[i]))       # 現金は新しい通貨へ
        self.assertAlmostEqual(float(s.deposit[: s.n].sum()), sum(sum(x["deposits"].values()) for x in F.banks), places=6)   # 預金の台帳
        self.assertEqual(d["cur"], b["cur"])                            # 借り手の国の通貨に替わる
        if other_c is not None:
            self.assertFalse(any(l["company"] == other_c["id"] for l in bank["loans"]))
            self.assertTrue(any(x["kind"] == "銀行の貸出" and x["debtor"] == ("c", other_c["id"]) for x in f.debts))
        self.assertTrue(all(abs(v) < 1e-6 for k, v in f.audit().items()))   # 通貨ごとの借り・独自通貨の検算
        self.assertGreaterEqual(dep0, 0)
        self.ok()

    def test_cross_currency_repayment_clears_through_treasury(self):
        s, e, f = self.s, self.e, self.f
        a = self.nat(0)
        c = next(n for n in s.nations.list if n["alive"] and n.get("cur") is not None and n["cur"] != a["cur"])
        creditor, debtor = self.market(c), self.market(a)
        d = f.owe("海の交易", ("m", debtor["id"]), ("m", creditor["id"]), a["cur"], 4.0)   # 受け取る市場は別の通貨しか持てない
        e.mint(a["cur"], ("m", debtor), 100.0)
        e.mint(c["cur"], ("t", c), 100.0)
        m0 = e.bal(("m", creditor), c["cur"])
        f._repay()
        self.assertGreater(e.bal(("m", creditor), c["cur"]), m0)       # 国庫で両替して渡した
        self.assertGreater(f.stats["cleared"], 0)
        self.assertGreater(e.bal(("t", c), a["cur"]), 0)                # 国庫は借りの通貨を受け取った
        self.assertLess(d["amt"], 4.0)
        self.ok()

    def test_branch_trades_on_its_own_and_books_profit(self):
        s, e, f, F = self.s, self.e, self.f, self.e.firms
        c = next(x for x in F.companies if x["alive"])
        home_n = s.settle.list[c["home"]].get("nation", -1)
        other = next(n for n in s.nations.list if n["alive"] and n.get("cur") is not None and n["id"] != home_n
                     and sum(1 for st in s.nations.sts(n) if st.get("econ", 0) >= 2 and st.get("cur") == n["cur"]) >= 2)
        cheap, dear = self.market(other), self.market(other, other=True)
        cheap["price"]["food"], dear["price"]["food"] = 1.0, 2.0
        add = max(0.0, 500.0 - cheap["store"])
        cheap["store"] += add
        s.settle.stats["stored"] += add                                 # 倉に入った量として記録（食料の台帳を合わせる）
        c["multinational"], c["branches"] = True, [other["id"]]
        e.mint(other["cur"], ("c", c), 200.0)
        f.book_branch(c, dear, 100.0)
        br = c["branch_acc"][str(other["id"])]
        f._branch_trade(c, br, other)
        self.assertEqual(f.stats["branch_trips"], 1)                    # 支部が自分のお金で仕入れて送る
        sh = next(x for x in e.log.ships if x["owner"].get("kind") == "branch")
        e.mint(other["cur"], ("m", dear), 500.0)
        e.log.ships.remove(sh)
        e.log.stats["arrived_food"] += sh["qty"]
        dear["store"] += sh["qty"]
        F.arrive(sh)
        self.assertGreater(f.stats["branch_sales"], 0)
        self.assertGreater(br["profit"], 0)                             # 値の差の分の利益
        self.ok()

    def test_credit_overdue_bankruptcy_and_writeoff_are_consistent(self):
        s, e, f, F = self.s, self.e, self.f, self.e.firms
        b = next(x for x in F.banks if x["alive"])
        n = self.nat(b["nation"])
        d = self._state_debt(n, ("b", b["id"]), 30.0)
        d["missed"] = 0
        s.t = d["due"] + 1
        c0 = f.score(("t", n["id"]))
        for _ in range(3):
            f._repay()
        self.assertLess(f.score(("t", n["id"])), c0)                    # 延滞で信用が下がる
        self.assertEqual(f.stats["overdue"], 1)                         # 延滞は借り 1 件につき 1 回
        n0 = len(b["losses"])
        f._close_debt(d, "lost")
        self.assertEqual(len(b["losses"]), n0 + 1)                      # 貸倒れは銀行の損として取り付けの判定に入る
        f.debts = [x for x in f.debts if x["amt"] > 0]
        self.assertTrue(all(abs(v) < 1e-6 for k, v in f.audit().items()))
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


class TestFinanceCurrentWorld(unittest.TestCase):
    """現行の設定（12/20 以降の出生率・結婚の年齢・ダンジョン）の世界で、共通通貨を作る処理が台帳を壊さないこと（GPT_FOLLOWUP:TEST-REGRESSION）。"""

    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 45 * 3600:
            s.step()
        cls.base = s

    def test_union_form_directly_keeps_ledgers(self):
        s = copy.deepcopy(self.base)
        e, f = s.economy, s.finance
        cur_nats = [n for n in s.nations.list if n["alive"] and n.get("cur") is not None and f.union_of(n) is None]
        pair = next(((a, b) for a in cur_nats for b in cur_nats if a["id"] < b["id"] and a["cur"] != b["cur"]), None)
        if pair is None:
            self.skipTest("通貨の違う 2 国が無い")
        a, b = pair
        n0 = len(f.unions)
        f._form(a, b)
        u = f.unions[n0]
        self.assertTrue(u["alive"])
        self.assertEqual(f.union_of(a), u)
        self.assertEqual(f.union_of(b), u)
        self.assertEqual(e.cur[u["cur"]]["issuer"], ("u", u["id"]))
        self.assertEqual(e.audit_ok(), {})
