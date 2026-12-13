"""金融（GPT_DECISION:013-FINANCE、2026-12-13 プロデューサー承認）。値はすべて暫定（下の定数）。

1. 債権債務の台帳: 海の交易の未払い・国の借金を「借り」として記録し、後日返す。延滞で信用が下がり、信用が低い港へは交易を止める
   （お金は台帳の口座どうしでしか動かさない。借りはお金ではないので、無からお金を作らない・二重に数えない）
2. 冒険者ギルドの会計: 依頼主（集落の市場）が報酬をギルドに払い、ギルドが手数料を取って冒険者に払う。足りなければギルドの資金から。
   ギルドの資金も尽きれば依頼を止める。国は任意で補助する（国庫に余裕がある時だけ）
3. 国外支部: 多国籍の商会は国ごとの支部に独立した会計を持つ（その国の売上を支部に記帳・現地に納税・本店へ送金）。
   本店が潰れても支部は残り、条件を満たせば独立した商会になる
4. 国家の破産: 借金が返せない国は破産し、状況に応じて次のどれか（全部を強制しない）
   A 債務の減額（貸し手が損をする。銀行なら貸倒れ → 取り付け・恐慌の連鎖があり得る）
   B 他国・組織の肩代わり（合意で属国化か領土の割譲。組織なら貸し手が替わるだけ）
   C 通貨の切替（現金・預金が目減りし、不満が増える）
5. 共通通貨と独自通貨・基軸通貨は sim/currency.py（CurrencyMixin）
借りは通貨ごとにも検算する（発生 + 通貨の替えで入った分 = 返済 + 貸倒れ + 減額 + 替えで出た分 + 残り）。
受け取る側が別の通貨しか持てない時（市場・人）は、受け取る側の国庫で両替して渡す（国庫が足りなければ待つ）。
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .reserve import MIN_RESERVE, ReserveMixin  # noqa: F401
from .currency import CurrencyMixin, KEY_HOLDERS, KEY_SHARE, NOTE_CREDIT, NOTE_RESERVE, REDENOM_CUT, UNION_P, UNION_TRUST, UNION_YEARS  # noqa: F401

# ---- 暫定値（検証で調整する） ----
DUE_CHECKS = 6            # 借りは 6 回の処理（1 時間・ゲームの約 10 年）で返す約束
REPAY_SHARE = 0.3         # 1 回に、持っているお金の 3 割まで返す
CREDIT_DROP = 0.1         # 延滞 1 回ごとに信用が下がる
CREDIT_GAIN = 0.02        # 返すたびに少し戻る
TRADE_STOP = 0.5          # 信用がこれ未満の港へは海の交易をしない
GUILD_FEE = 0.1           # ギルドの手数料（報酬の 1 割）
GUILD_RESERVE = 20.0      # ギルドの資金がこれ（食料の値段 × 単位）未満で、依頼主も払えなければ依頼を止める
SUBSIDY_SHARE = 0.1       # 国の補助は不足分を、国庫の 1 割まで
SUBSIDY_TREASURY = 50.0   # 国庫がこれ（単位）以上ある時だけ補助を考える
REMIT = 0.5               # 支部の利益の半分を本店へ
BRANCH_INDEP = 60.0       # 本店がない支部は、これ（単位）以上の資金で独立した商会になる
STATE_RATE = 0.001        # 国の借金の利息（1 回の処理あたり。1 期 720 回でおよそ 2 倍）
BANKRUPT_MISSED = 3       # 3 回続けて返せないと破産を考える
BANKRUPT_RATIO = 60.0     # 借金が給料の必要額（1 回分）のこの倍を超えると、延滞がなくても破産
BANKRUPT_COOL = 30        # 破産の後、30 回の処理（5 時間）は次の破産にしない（同じ借りで繰り返さない）
BANKRUPT_MIN = 3.0        # 延滞での破産は、借金が給料の 3 回分以上の時だけ（少額では破産しない）
HAIRCUT = 0.5             # A: 減額の割合
EVERY = 6                 # 共通通貨・基軸通貨・支部の送金と交易は 6 回ごと
BRANCH_QTY = 20.0         # 支部の 1 回の仕入れの上限
BRANCH_SPREAD = 1.2       # 支部は値の差が 2 割以上ある時だけ仕入れる


class Finance(CurrencyMixin, ReserveMixin):
    def __init__(self, sim):
        self.sim = sim
        self.debts: list[dict] = []
        self.k = 0
        self.tick = 0
        self.credit: dict[str, float] = {}
        self.unions: list[dict] = []
        self.key_cur = None
        self.stats = {"debt_new": 0.0, "debt_paid": 0.0, "debt_lost": 0.0, "debt_cut": 0.0, "debts": 0, "overdue": 0, "trade_stopped": 0,
                      "guild_fee": 0.0, "guild_paid": 0.0, "guild_halt": 0, "subsidy": 0.0, "branch_booked": 0.0, "branch_tax": 0.0,
                      "branch_remit": 0.0, "branch_indep": 0, "state_borrowed": 0.0, "bankrupt": 0, "bankrupt_A": 0, "bankrupt_B": 0,
                      "bankrupt_C": 0, "unions": 0, "union_exits": 0, "notes": 0, "note_bought": 0.0, "note_redeemed": 0.0,
                      "note_lost": 0.0, "key_changes": 0, "cleared": 0.0, "branch_trips": 0, "branch_sales": 0.0}
        self.cstat: dict[str, dict] = {}                   # 通貨ごとの借りの記録（検算用）

    # ---------- 口座の名前（保存できる形）と実体 ----------
    def acc(self, spec):
        """('m', 集落) ('t', 国) ('c', 商会) ('b', 銀行) ('o', 組織ID) ('x', (商会, 国)) → 経済の口座。無ければ None。"""
        s, k, v = self.sim, spec[0], spec[1]
        if k == "m":
            st = s.settle.list[v]
            return ("m", st) if st["alive"] and st.get("econ", 0) >= 2 else None
        if k == "t":
            n = s.nations.list[v]
            return ("t", n) if n["alive"] and n.get("cur") is not None else None
        F = s.economy.firms
        if k == "c":
            return ("c", F.companies[v]) if F.companies[v]["alive"] else None
        if k == "b":
            return ("b", F.banks[v]) if F.banks[v]["alive"] else None
        if k == "o":
            o = next((x for x in s.orgs.list if x["id"] == v), None)
            return ("o", o) if o and o["alive"] else None
        if k == "x":
            br = F.companies[v[0]].get("branch_acc", {}).get(str(v[1]))
            return ("x", br) if br and br["alive"] else None
        return None

    def key(self, spec) -> str:
        return f"{spec[0]}:{spec[1]}"

    def score(self, spec) -> float:
        return self.credit.get(self.key(spec), 1.0)

    def _credit(self, spec, d):
        k = self.key(spec)
        self.credit[k] = float(np.clip(self.credit.get(k, 1.0) + d, 0.0, 1.0))

    def blocked(self, spec) -> bool:
        """信用の低い相手とは交易しない（延滞が続いている港）。"""
        return self.score(spec) < TRADE_STOP

    # ---------- 債権債務 ----------
    def _cs(self, cur) -> dict:
        if "cstat" not in self.__dict__:                   # 古い保存（通貨ごとの記録がない）: 今ある借りを発生として始める
            self.cstat = {}
            for d in self.debts:
                self.cstat.setdefault(str(d["cur"]), dict.fromkeys(("new", "paid", "lost", "cut", "conv_in", "conv_out"), 0.0))["new"] += d["amt"]
        cs = self.cstat
        return cs.setdefault(str(cur), dict.fromkeys(("new", "paid", "lost", "cut", "conv_in", "conv_out"), 0.0))

    def _book(self, kind, cur, v):
        """借りの記録（全体と通貨ごと）。kind: new・paid・lost・cut。"""
        if abs(v) <= 0:
            return
        self._cs(cur)[kind] += v
        self.stats[f"debt_{kind}"] += v

    def _convert(self, d, new, rate):
        """借りの通貨を替える（替えた分は通貨ごとの記録に出入りとして残す。全体では増減を発生に入れる）。"""
        nv = d["amt"] * rate
        self._cs(d["cur"])["conv_out"] += d["amt"]
        self._cs(new)["conv_in"] += nv
        self.stats["debt_new"] += nv - d["amt"]
        d["amt"], d["orig"], d["cur"] = nv, d["orig"] * rate, int(new)

    def owe(self, kind, debtor, creditor, cur, amt, note=""):
        """借りを記録する（お金は動かさない）。"""
        if amt <= 1e-9:
            return None
        d = {"id": self.k, "kind": kind, "debtor": debtor, "creditor": creditor, "cur": int(cur), "amt": float(amt), "orig": float(amt),
             "t": self.sim.t, "due": self.sim.t + DUE_CHECKS * 600, "missed": 0, "note": note}
        self.k += 1
        self.debts.append(d)
        self._book("new", cur, float(amt))
        self.stats["debts"] += 1
        return d

    def outstanding(self, pred=None) -> float:
        return float(sum(d["amt"] for d in self.debts if pred is None or pred(d)))

    def _close_debt(self, d, why):
        if d["amt"] > 1e-9:
            self._book("lost" if why == "lost" else "cut", d["cur"], d["amt"])
            if why == "lost" and d["creditor"][0] == "b":
                self.sim.economy.firms.banks[d["creditor"][1]]["losses"].append((self.sim.t, d["amt"]))
        d["amt"] = 0.0

    def cut(self, d, share):
        """債務の減額（貸し手の損。銀行なら貸倒れとして記録し、取り付けの判定に入る）。"""
        v = d["amt"] * share
        d["amt"] -= v
        self._book("cut", d["cur"], v)
        if d["creditor"][0] == "b":
            self.sim.economy.firms.banks[d["creditor"][1]]["losses"].append((self.sim.t, v))
        return v

    def single_cur(self, acc):
        """1 つの通貨しか持てない口座（市場・人）の通貨。財布の口座なら None。"""
        s = self.sim
        if acc[0] == "m":
            return acc[1].get("cur", -1)
        if acc[0] == "p":
            return int(s.cur[acc[1]]) if s.cash[acc[1]] > 1e-9 else None
        return None

    def home_cur(self, acc):
        o = acc[1]
        if acc[0] in ("t", "c", "b"):
            return o.get("cur")
        if acc[0] == "x":
            return self.sim.nations.list[o["nation"]].get("cur")
        return None

    def _clearing_house(self, acc):
        """受け取る側の国の国庫（両替の窓口）。"""
        s = self.sim
        st = acc[1] if acc[0] == "m" else (s.settle.list[int(s.settle.home[acc[1]])] if s.settle.home[acc[1]] >= 0 else None)
        n = s.economy.nation(st) if st else None
        return ("t", n) if n is not None and n["alive"] and n.get("cur") is not None else None

    def settle_pay(self, src, dst, cur, amt) -> float:
        """借りを返す。受け取る側が別の通貨しか持てなければ、その国の国庫で両替して渡す（国庫の手元までしか替えない）。"""
        e = self.sim.economy
        want = self.single_cur(dst)
        if want is None or want == cur:
            return e.pay(src, dst, cur, amt)
        ch = self._clearing_house(dst)
        if ch is None or ch[1].get("cur") != want:
            return 0.0
        rate = e.fx(cur, want)
        amt = min(amt, e.bal(src, cur), e.bal(ch, want) / max(1e-9, rate))
        if amt <= 1e-9:
            return 0.0
        e.pay(src, ch, cur, amt)
        e.pay(ch, dst, want, amt * rate)
        self.stats["cleared"] += amt
        return amt

    def _fund(self, src, cur, need):
        """借り手が借りの通貨を持っていなければ、自分の通貨を国庫で両替して用意する（財布の口座だけ）。"""
        e = self.sim.economy
        have = e.bal(src, cur)
        hc = self.home_cur(src)
        if have >= need or hc is None or hc == cur or src[0] in ("m", "p"):
            return
        e.exchange(src, hc, cur, min(e.bal(src, hc) * REPAY_SHARE, (need - have) / max(1e-9, e.fx(hc, cur))))

    def _redenominate_debtor(self, d, src):
        """1 つの通貨しか持てない借り手（市場）の通貨が替わっていたら、借りもその通貨に替える（為替で同じ価値）。"""
        want = self.single_cur(src)
        if want is not None and want >= 0 and want != d["cur"]:
            self._convert(d, want, self.sim.economy.fx(d["cur"], want))

    def _repay(self):
        e, s = self.sim.economy, self.sim
        keep = []
        for d in self.debts:
            src, dst = self.acc(d["debtor"]), self.acc(d["creditor"])
            if src is None or dst is None:                       # 借り手・貸し手がもういない → 貸倒れ
                self._close_debt(d, "lost")
                continue
            self._redenominate_debtor(d, src)
            if d["kind"] == "国債":
                v = d["amt"] * STATE_RATE                          # 利息は借りを増やす（お金は作らない）
                d["amt"] += v
                self._book("new", d["cur"], v)
            self._fund(src, d["cur"], d["amt"])
            budget = e.bal(src, d["cur"]) * REPAY_SHARE
            got = self.settle_pay(src, dst, d["cur"], min(d["amt"], budget))
            d["amt"] -= got
            self._book("paid", d["cur"], got)
            if got > 1e-9:
                self._credit(d["debtor"], CREDIT_GAIN)
            if d["amt"] > 1e-9 and s.t >= d["due"] and got < 0.1 * d["orig"]:
                d["missed"] += 1
                self._credit(d["debtor"], -CREDIT_DROP)
                if d["missed"] == 1:
                    self.stats["overdue"] += 1                     # 延滞した借りの件数（1 件につき 1 回）
                    s.event(f"借りの返済が遅れている（{d['kind']}・残り {d['amt']:.1f}）", **self._where(d["debtor"]))
            if d["amt"] > 1e-9:
                keep.append(d)
            else:
                d["amt"] = 0.0
        self.debts = keep

    def _where(self, spec):
        if spec[0] == "m":
            return {"settlement": spec[1]}
        if spec[0] == "t":
            return {"nation": spec[1]}
        return {}

    # ---------- 1. 海の交易の未払い ----------
    def port_unpaid(self, dst, src, cur, amt):
        """着いた港の市場が払いきれなかった代金は、積んだ港の市場への借りになる。"""
        self.owe("海の交易", ("m", dst["id"]), ("m", src["id"]), cur, amt)

    # ---------- 2. 冒険者ギルド ----------
    def guild_of(self, st):
        return next((o for o in self.sim.orgs.alive("冒険者ギルド") if o["base"] == st["id"]), None)

    def guild_open(self, st) -> bool:
        """依頼を出せるか（ギルドの資金か依頼主の市場に、少なくとも 1 件分のお金がある）。"""
        g = self.guild_of(st)
        if g is None or st.get("econ", 0) < 2:
            return True
        need = GUILD_RESERVE * st["price"]["food"]
        e = self.sim.economy
        if e.bal(("o", g), st["cur"]) + e.bal(("m", st), st["cur"]) >= need:
            g["halted"] = False
            return True
        self._subsidy(g, st, need - e.bal(("o", g), st["cur"]) - e.bal(("m", st), st["cur"]))
        if e.bal(("o", g), st["cur"]) + e.bal(("m", st), st["cur"]) >= need:
            g["halted"] = False
            return True
        if not g.get("halted"):
            g["halted"] = True
            self.stats["guild_halt"] += 1
            self.sim.event(f"{g['name']}が資金不足で依頼を止めた", settlement=st["id"])
        return False

    def _subsidy(self, g, st, short):
        """国の補助（任意: 国庫に余裕があり、国の経済政策が緊縮でない時に、確率で）。"""
        s, e = self.sim, self.sim.economy
        n = e.nation(st)
        if n is None or n.get("cur") != st["cur"] or n.get("fiscal") == "緊縮":
            return
        if e.bal(("t", n), st["cur"]) < SUBSIDY_TREASURY * st["price"]["food"] or s.rng.random() > 0.5:
            return
        v = e.pay(("t", n), ("o", g), st["cur"], min(short, e.bal(("t", n), st["cur"]) * SUBSIDY_SHARE))
        self.stats["subsidy"] += v
        if v > 1e-9:
            s.event(f"{n['name']}が{g['name']}に補助金を出した（{v:.1f}）", nation=n["id"], settlement=st["id"])

    def guild_reward(self, st, surv, total) -> float:
        """依頼主（市場）→ ギルド（手数料を取る）→ 冒険者。足りない分はギルドの資金から。払った額を返す。"""
        s, e, c = self.sim, self.sim.economy, st["cur"]
        g = self.guild_of(st)
        if g is None:                                            # ギルドがまだ組織になっていない: 今までどおり市場が直接払う
            per = total / len(surv)
            return sum(e.pay(("m", st), ("p", i), c, per) for i in surv if s.cur[i] == c or s.cash[i] <= 1e-9)
        got = e.pay(("m", st), ("o", g), c, total)
        fee = got * GUILD_FEE
        self.stats["guild_fee"] += fee
        per = total * (1 - GUILD_FEE) / len(surv)
        paid = 0.0
        for i in surv:
            if s.cur[i] == c or s.cash[i] <= 1e-9:
                paid += e.pay(("o", g), ("p", i), c, per)
        self.stats["guild_paid"] += paid
        return paid

    # ---------- 3. 国外支部 ----------
    def book_branch(self, c, dst, net):
        """多国籍の商会が本店以外の国で得た売上は、その国の支部の会計に入れる。"""
        s, e = self.sim, self.sim.economy
        nid = dst.get("nation", -1)
        home_n = s.settle.list[c["home"]].get("nation", -1)
        if net <= 1e-9 or nid < 0 or nid == home_n or not c.get("multinational") or nid not in c.get("branches", []):
            return
        br = c.setdefault("branch_acc", {}).setdefault(str(nid), {"nation": nid, "company": c["id"], "wallet": {}, "alive": True,
                                                                  "t": s.t, "profit": 0.0, "name": f"{c['name']}の{s.nations.list[nid]['name']}支部"})
        v = e.pay(("c", c), ("x", br), dst["cur"], min(net, self.spendable(("c", c), dst["cur"])))   # 規制: 準備率を保てる額まで
        br["profit"] += v
        self.stats["branch_booked"] += v

    def branches(self):
        for c in self.sim.economy.firms.companies:
            for br in c.get("branch_acc", {}).values():
                if br["alive"]:
                    yield c, br

    def _branch_period(self):
        """現地の納税（利益 × 国の税率）・本店への送金・本店がない支部の独立。"""
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        for c, br in list(self.branches()):
            n = s.nations.list[br["nation"]]
            if br["profit"] > 1e-9 and n["alive"] and n.get("cur") is not None:
                t = e.pay(("x", br), ("t", n), n["cur"], br["profit"] * n.get("tax", 0.1))
                self.stats["branch_tax"] += t
                e.stats["tax"] += t
                e.fin(n, "tax", t)
            if c["alive"]:
                for cur, amt in list(br["wallet"].items()):
                    self.stats["branch_remit"] += e.pay(("x", br), ("c", c), cur, min(amt, br["profit"] * REMIT))
            br["profit"] = 0.0
            if n["alive"] and n.get("cur") is not None:
                self._branch_trade(c, br, n)                     # 支部の自前の交易（現地の市場どうし）
            if not c["alive"] and n["alive"] and n.get("cur") is not None:
                cap = s.settle.list[n["capital"]]
                if e.bal(("x", br), n["cur"]) >= BRANCH_INDEP * F.unit(cap):
                    self._independent(c, br, n, cap)

    def _branch_trade(self, c, br, n):
        """支部が自分のお金で、その国の安い市場から仕入れて高い市場へ送る（値の差が 2 割以上の時だけ・荷は 2 つまで）。"""
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        cur, g = n["cur"], "food"
        if not br["alive"] or br.get("inflight", 0) >= 2 or e.bal(("x", br), cur) <= 1e-9:
            return
        sts = [st for st in s.nations.sts(n) if st.get("econ", 0) >= 2 and st.get("cur") == cur and st.get("price")]
        if len(sts) < 2:
            return
        src = min(sts, key=lambda x: x["price"][g])
        dst = max(sts, key=lambda x: x["price"][g])
        if src is dst or dst["price"][g] < BRANCH_SPREAD * src["price"][g]:
            return
        p = src["price"][g]
        qty = min(BRANCH_QTY, e.bal(("x", br), cur) * 0.5 / p, F._spare(src, g))
        if qty < 1:
            return
        cost = e.pay(("x", br), ("m", src), cur, qty * p)
        if e.log.ship(g, cost / p, src, dst, {"kind": "branch", "company": c["id"], "nation": n["id"], "cost": cost, "cur": cur}) is None:
            e.pay(("m", src), ("x", br), cur, cost)               # 積めなければ返す
            return
        br["inflight"] = br.get("inflight", 0) + 1
        self.stats["branch_trips"] += 1

    def branch_arrive(self, sh):
        """支部の荷が着いた: 着いた市場が支部に払う（払いきれない分は支部への借り）。税は現地へ。損益は支部の利益に。"""
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        o = sh["owner"]
        br = F.companies[o["company"]].get("branch_acc", {}).get(str(o["nation"]))
        if br is None:
            return
        br["inflight"] = max(0, br.get("inflight", 0) - 1)
        dst = s.settle.list[sh["dst"]]
        if sh.get("seized") or dst.get("econ", 0) < 2 or dst.get("cur") != o["cur"] or not br["alive"]:
            br["profit"] -= o["cost"]
            F.stats["lost_cargo"] = F.stats.get("lost_cargo", 0.0) + o["cost"]
            return
        due = sh["qty"] * dst["price"][sh["good"]] * 0.95
        rev = e.pay(("m", dst), ("x", br), o["cur"], due)
        if due - rev > 1e-9:
            self.owe("支部の売掛", ("m", dst["id"]), ("x", (o["company"], o["nation"])), o["cur"], due - rev)
        tax = F._sales_tax(dst, ("x", br), rev)
        br["profit"] += rev - tax - o["cost"]
        self.stats["branch_sales"] += rev

    def _independent(self, c, br, n, cap):
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        mem = s.nations.members(n)
        mer = mem[(s.job[mem] == G.J_MERCHANT) & (s.cur[mem] == n["cur"])] if mem.size else mem
        owner = int(mer[0]) if mer.size else int(c["owner"])
        nc = {"id": len(F.companies), "name": br["name"].replace("支部", "商会"), "owner": owner, "shares": {owner: 1.0}, "home": cap["id"],
              "cur": n["cur"], "wallet": {}, "routes": {}, "banned": {}, "inflight": 0, "alive": True, "founded_t": s.t, "profit_now": 0.0,
              "losses": 0, "history": [], "reps": [(s.t, owner)], "from_branch": c["id"]}
        F.companies.append(nc)
        for cur, amt in list(br["wallet"].items()):
            e.pay(("x", br), ("c", nc), cur, amt)
        br["alive"] = False
        self.stats["branch_indep"] += 1
        s.event(f"{br['name']}が本店を失った後、{nc['name']}として独立した", nation=n["id"], settlement=cap["id"])

    def holdings(self, c) -> float:
        return float(sum(br["wallet"].get(c, 0.0) for _, br in self.branches()) +
                     sum(br["wallet"].get(c, 0.0) for co in self.sim.economy.firms.companies for br in co.get("branch_acc", {}).values()
                         if not br["alive"]))

    # ---------- 4. 国の借金と破産 ----------
    def borrow_state(self, n, short) -> float:
        """国庫が給料に足りない時、同じ通貨の銀行・商会・組織・他国の国庫から借りる（実際のお金。借りを記録）。"""
        if short <= 1e-9 or n.get("bankrupt_t", -1e9) > self.sim.t - 30 * 600:
            return 0.0
        if self.score(("t", n["id"])) < TRADE_STOP:
            return 0.0                                           # 信用がない国には誰も貸さない
        s, e, c = self.sim, self.sim.economy, n["cur"]
        lenders = []
        for b in s.economy.firms.banks:
            if b["alive"] and b["cur"] == c:
                spare = min(e.bal(("b", b), c) - 0.2 * sum(b["deposits"].values()), self.spendable(("b", b), c))   # 規制: 準備率も保つ
                lenders.append((spare, ("b", b["id"])))
        for m in s.nations.list:
            if m["alive"] and m is not n and m.get("cur") == c:
                lenders.append((e.bal(("t", m), c) * 0.3, ("t", m["id"])))
        for o in s.orgs.alive():
            lenders.append((o["wallet"].get(c, 0.0) * 0.3, ("o", o["id"])))
        got = 0.0
        for spare, spec in sorted(lenders, key=lambda x: -x[0]):
            if spare <= 1e-9 or got >= short - 1e-9:
                break
            v = e.pay(self.acc(spec), ("t", n), c, min(spare, short - got))
            if v > 1e-9:
                self.owe("国債", ("t", n["id"]), spec, c, v)
                self.stats["state_borrowed"] += v
                got += v
        return got

    def _bankruptcy(self):
        s, e = self.sim, self.sim.economy
        for n in s.nations.list:
            if not n["alive"] or n.get("cur") is None:
                continue
            mine = [d for d in self.debts if d["debtor"] == ("t", n["id"])]
            if not mine or n.get("bankrupt_t", -1e18) > s.t - BANKRUPT_COOL * 600:
                continue
            total = sum(d["amt"] for d in mine)
            need = max(1e-9, n.get("fin", {}).get("need", 0.0) / max(1.0, s.ticks / 60))   # 1 回の処理あたりの給料の必要額
            missed = max(d["missed"] for d in mine)
            if not ((missed >= BANKRUPT_MISSED and total >= BANKRUPT_MIN * need) or total >= BANKRUPT_RATIO * need):
                continue
            self.stats["bankrupt"] += 1
            n["bankrupt_t"] = s.t
            s.event(f"{n['name']}が借金を返せず破産した（借金 {total:.1f}）", nation=n["id"])
            how = self._resolve(n, mine, total)
            self.stats[f"bankrupt_{how}"] += 1
            for d in mine:
                d["missed"] = 0
                d["due"] = s.t + DUE_CHECKS * 600
            self.credit[self.key(("t", n["id"]))] = 0.3

    def _resolve(self, n, mine, total) -> str:
        """状況に応じて A・B・C のどれか（強制しない）。"""
        s, e = self.sim, self.sim.economy
        r = self._rescuer(n, total)
        if r is not None and s.rng.random() < 0.6:
            self._bailout(n, mine, r)
            return "B"
        own = e.cur[n["cur"]]["issuer"] == ("n", n["id"])
        if own and (e.cur[n["cur"]].get("hyper") or s.rng.random() < 0.4):
            self._redenominate(n, mine)
            return "C"
        for d in mine:
            self.cut(d, HAIRCUT)
        n["unrest"] = min(1.0, n["unrest"] + 0.1)
        s.event(f"{n['name']}の借金が{int(HAIRCUT * 100)}%減らされた（貸し手が損をした）", nation=n["id"])
        return "A"

    def _rescuer(self, n, total):
        """肩代わりできる相手: 条約のある国（同じ通貨・戦争中でない）か、同じ通貨を十分に持つ組織。"""
        s, e, c = self.sim, self.sim.economy, n["cur"]
        best = None
        for m in s.nations.list:
            if not m["alive"] or m is n or m.get("cur") != c:
                continue
            r = s.nations.key(n["id"], m["id"])
            if r["war"] or r["treaty"] not in ("交易", "同盟"):
                continue
            if e.bal(("t", m), c) >= total and (best is None or e.bal(("t", m), c) > best[0]):
                best = (e.bal(("t", m), c), ("t", m["id"]))
        for o in s.orgs.alive():
            if o["wallet"].get(c, 0.0) >= 2 * total and (best is None or o["wallet"][c] > best[0]):
                best = (o["wallet"][c], ("o", o["id"]))
        return best[1] if best else None

    def _bailout(self, n, mine, spec):
        """肩代わり: 新しい貸し手が今の貸し手に払い、借りの相手が替わる。国なら合意で属国化か領土の割譲。"""
        s, e, NT = self.sim, self.sim.economy, self.sim.nations
        acc = self.acc(spec)
        for d in mine:
            dst = self.acc(d["creditor"])
            if dst is None or d["creditor"] == spec:
                continue
            v = self.settle_pay(acc, dst, d["cur"], d["amt"])
            self._book("paid", d["cur"], v)
            rest = d["amt"] - v
            d["amt"] = 0.0
            self.owe("肩代わり", ("t", n["id"]), spec, d["cur"], v)   # 新しい貸し手への借り（同じ額）
            if rest > 1e-9:
                self._book("cut", d["cur"], rest)
        self.debts = [d for d in self.debts if d["amt"] > 1e-9]
        if spec[0] != "t":
            s.event(f"{n['name']}の借金を組織が肩代わりした", nation=n["id"])
            return
        lord = NT.list[spec[1]]
        sts = [st for st in NT.sts(n) if st["id"] != n["capital"]]
        if len(sts) >= 2:
            cap = NT.capital(lord)
            st = min(sts, key=lambda x: (x["x"] - cap["x"]) ** 2 + (x["y"] - cap["y"]) ** 2)
            NT._attach(lord, st)
            s.event(f"{n['name']}が借金の肩代わりの代わりに{st['name']}を{lord['name']}に割譲した", nation=n["id"], other=lord["id"])
        else:
            r = NT.key(lord["id"], n["id"])
            if r["vassal"] is None and not r["war"]:
                r["vassal"] = (lord["id"], n["id"])
                NT._mark(r)
                NT.stats["vassals"] += 1
                s.event(f"{n['name']}が借金の肩代わりの代わりに{lord['name']}の属国になった", nation=n["id"], other=lord["id"])


    # ---------- 毎回の処理 ----------
    def step(self):
        self.tick += 1
        self._repay()
        self._bankruptcy()
        if self.tick % EVERY == 0:
            self._branch_period()
            self._unions()
            self._notes()
            self._key_currency()

    def audit(self) -> dict:
        st = self.stats
        out = {"debts": st["debt_new"] - st["debt_paid"] - st["debt_lost"] - st["debt_cut"] - self.outstanding()}
        for cur, c in self.__dict__.get("cstat", {}).items():     # 通貨ごと
            left = self.outstanding(lambda d: str(d["cur"]) == cur)
            out[f"debts_{cur}"] = c["new"] + c["conv_in"] - c["paid"] - c["lost"] - c["cut"] - c["conv_out"] - left
        out.update(self.notes_audit())
        return out

    def audit_scale(self) -> dict:
        sc = {"debts": max(1.0, self.stats["debt_new"])}
        for cur, c in self.__dict__.get("cstat", {}).items():
            sc[f"debts_{cur}"] = max(1.0, c["new"] + c["conv_in"])
        e = self.sim.economy
        for acc in self.issuers():
            nc = acc[1].get("note_cur")
            if nc is not None:
                sc[f"notes_{nc}"] = max(1.0, e.cur[nc]["minted"])
        return sc

    def report(self) -> dict:
        """通貨ごとの借り・独自通貨の準備金の割合（記録用）。"""
        e = self.sim.economy
        cov = {}
        for acc in self.issuers():
            o = acc[1]
            if o.get("note_cur") is not None and o.get("backing", 0) > 1e-9:
                cov[o["name"]] = round(self.reserve_ratio(acc), 3)     # 準備率（額面の単位）
        return {"by_currency": {k: {kk: round(v, 3) for kk, v in c.items()} for k, c in self.__dict__.get("cstat", {}).items()},
                "note_coverage": cov, "reserve_ratio": {acc[1]["name"]: acc[1].get("reserve_ratio") for acc in self.issuers()
                                                        if acc[1].get("note_cur") is not None},
                "regulated": [n["name"] for n in self.sim.nations.list if n.get("fin_reg")], "unions": [{"name": u["name"], "members": u["members"], "alive": u["alive"],
                                                   "minted_by": {k: round(v, 3) for k, v in u.get("minted_by", {}).items()}} for u in self.unions]}

    def summary(self) -> dict:
        e = self.sim.economy
        return {"借り(残)": round(self.outstanding(), 1), "延滞": self.stats["overdue"], "破産": self.stats["bankrupt"],
                "共通通貨": sum(u["alive"] for u in self.unions), "独自通貨": self.stats["notes"],
                "基軸通貨": e.cur[self.key_cur]["name"] if self.key_cur is not None else None, "独立した支部": self.stats["branch_indep"]}
