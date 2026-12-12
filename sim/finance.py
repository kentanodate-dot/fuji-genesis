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
5. 共通通貨と私的通貨: 同盟・交易の長い国どうしが合意で共通通貨を作る（離脱できる）。銀行は準備金の裏付けのある銀行券を出せる。
   他国の国庫・商会に多く持たれ、交換できる通貨が基軸通貨になり得る（強制の統一はしない）
"""
from __future__ import annotations

import numpy as np

from . import growth as G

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
BANKRUPT_RATIO = 6.0      # 借金が給料の必要額（1 回分）の 60 倍を超えると破産
BANKRUPT_COOL = 30        # 破産の後、30 回の処理（5 時間）は次の破産にしない（同じ借りで繰り返さない）
BANKRUPT_MIN = 3.0        # 延滞での破産は、借金が給料の 3 回分以上の時だけ（少額では破産しない）
HAIRCUT = 0.5             # A: 減額の割合
REDENOM_CUT = 0.7         # C: 通貨の切替で残る価値の割合（3 割の目減り）
UNION_TRUST = 0.6         # 共通通貨を考える信頼
UNION_YEARS = 20          # 条約が続いた年数
UNION_P = 0.1             # 条件を満たした組が 1 回に合意する確率
EXIT_UNREST = 0.7         # 不満がこれを超えると離脱を考える
NOTE_CREDIT = 0.8         # 銀行券を出せる信用
NOTE_RESERVE = 80.0       # 銀行券を出せる準備金（単位）
KEY_HOLDERS = 3           # 基軸通貨: 自分以外の 3 か国以上の国庫に持たれている
KEY_SHARE = 0.4           # 他国に持たれている通貨の価値の 4 割以上
EVERY = 6                 # 共通通貨・基軸通貨・支部の送金は 6 回ごと
YEAR = 360.0


class Finance:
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
                      "note_lost": 0.0, "key_changes": 0}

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
    def owe(self, kind, debtor, creditor, cur, amt, note=""):
        """借りを記録する（お金は動かさない）。"""
        if amt <= 1e-9:
            return None
        d = {"id": self.k, "kind": kind, "debtor": debtor, "creditor": creditor, "cur": int(cur), "amt": float(amt), "orig": float(amt),
             "t": self.sim.t, "due": self.sim.t + DUE_CHECKS * 600, "missed": 0, "note": note}
        self.k += 1
        self.debts.append(d)
        self.stats["debt_new"] += amt
        self.stats["debts"] += 1
        return d

    def outstanding(self, pred=None) -> float:
        return float(sum(d["amt"] for d in self.debts if pred is None or pred(d)))

    def _close_debt(self, d, why):
        if d["amt"] > 1e-9:
            self.stats["debt_lost" if why == "lost" else "debt_cut"] += d["amt"]
        d["amt"] = 0.0

    def cut(self, d, share):
        """債務の減額（貸し手の損。銀行なら貸倒れとして記録し、取り付けの判定に入る）。"""
        v = d["amt"] * share
        d["amt"] -= v
        self.stats["debt_cut"] += v
        if d["creditor"][0] == "b":
            self.sim.economy.firms.banks[d["creditor"][1]]["losses"].append((self.sim.t, v))
        return v

    def _repay(self):
        e, s = self.sim.economy, self.sim
        keep = []
        for d in self.debts:
            src, dst = self.acc(d["debtor"]), self.acc(d["creditor"])
            if src is None or dst is None:                       # 借り手・貸し手がもういない → 貸倒れ
                self._close_debt(d, "lost")
                continue
            if d["kind"] == "国債":
                d["amt"] += d["amt"] * STATE_RATE                   # 利息は借りを増やす（お金は作らない）
                self.stats["debt_new"] += d["amt"] * STATE_RATE / (1 + STATE_RATE)
            budget = e.bal(src, d["cur"]) * REPAY_SHARE
            ok = not (dst[0] == "p" and s.cur[dst[1]] != d["cur"] and s.cash[dst[1]] > 1e-9)
            got = e.pay(src, dst, d["cur"], min(d["amt"], budget)) if ok else 0.0
            d["amt"] -= got
            self.stats["debt_paid"] += got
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
        v = e.pay(("c", c), ("x", br), dst["cur"], net)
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
            if not c["alive"] and n["alive"] and n.get("cur") is not None:
                cap = s.settle.list[n["capital"]]
                if e.bal(("x", br), n["cur"]) >= BRANCH_INDEP * F.unit(cap):
                    self._independent(c, br, n, cap)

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
                spare = e.bal(("b", b), c) - 0.2 * sum(b["deposits"].values())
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
            if not ((missed >= BANKRUPT_MISSED and total >= BANKRUPT_MIN * need) or total >= BANKRUPT_RATIO * need * 10):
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
            v = e.pay(acc, dst, d["cur"], d["amt"])
            self.stats["debt_paid"] += v
            rest = d["amt"] - v
            d["amt"] = 0.0
            self.owe("肩代わり", ("t", n["id"]), spec, d["cur"], v)   # 新しい貸し手への借り（同じ額）
            if rest > 1e-9:
                self.stats["debt_cut"] += rest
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

    # ---------- 通貨の切替（共通通貨・離脱・破産の C で使う） ----------
    def new_currency(self, name, issuer, index) -> int:
        e = self.sim.economy
        cid = len(e.cur)
        e.cur.append({"id": cid, "name": name, "issuer": issuer, "minted": 0.0, "burned": 0.0, "index": float(index), "hist": [float(index)]})
        return cid

    def switch(self, n, new, cut=1.0):
        """国 n の中にある古い通貨を新しい通貨に替える（回収して同じ価値 × cut を発行）。人・市場・国庫・銀行（預金・貸出）・商会・
        市場の未収金・借り。cut < 1 は通貨の切替での目減り（預金も）。"""
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        old = n["cur"]
        rate = e.fx(old, new) * cut
        sts = s.nations.sts(n)
        sids = {st["id"] for st in sts}
        mem = np.nonzero(np.isin(s.settle.home[: s.n], list(sids)) & (s.cur[: s.n] == old))[0] if sids else np.array([], int)
        for i in mem:
            v = e.burn(old, ("p", int(i)), float(s.cash[i]))
            e.mint(new, ("p", int(i)), v * rate)
        for st in sts:
            if st.get("cur") == old:
                v = e.burn(old, ("m", st), st["mcash"])
                st["cur"] = new
                e.mint(new, ("m", st), v * rate)
                for g in st.get("price", {}):
                    st["price"][g] *= e.fx(old, new)
                for p in st.get("payables", []):
                    if p["cur"] == old:
                        p["cur"], p["amt"] = new, p["amt"] * rate
                        F.stats["receivable_new"] = F.stats.get("receivable_new", 0.0) - p["amt"] / max(1e-9, rate) + p["amt"]
        holders = [("t", n)] + [("b", b) for b in F.banks if b["alive"] and b["nation"] == n["id"] and b["cur"] == old]
        holders += [("c", c) for c in F.companies if c["alive"] and c["home"] in sids and c["cur"] == old]
        for acc in holders:
            v = e.burn(old, acc, e.bal(acc, old))
            e.mint(new, acc, v * rate)
            o = acc[1]
            if acc[0] in ("b", "c"):
                o["cur"] = new
            if acc[0] == "b":
                for i in list(o["deposits"]):
                    nd = o["deposits"][i] * rate
                    s.deposit[i] += nd - o["deposits"][i]
                    o["deposits"][i] = nd
                for l in o["loans"]:
                    l["principal"] *= rate
                    l["size"] = l.get("size", l["principal"]) * rate
        for d in self.debts:
            if d["cur"] == old and (d["debtor"] == ("t", n["id"]) or (d["debtor"][0] == "m" and d["debtor"][1] in sids)):
                nv = d["amt"] * rate
                self.stats["debt_new"] += nv - d["amt"]           # 借りの単位の替え（増減は切替の分として記録）
                d["amt"], d["orig"], d["cur"] = nv, d["orig"] * rate, new
        n["cur"] = new

    def _redenominate(self, n, mine):
        s, e = self.sim, self.sim.economy
        old = e.cur[n["cur"]]
        new = self.new_currency(f"{n['name']}の新しい通貨", ("n", n["id"]), old["index"])
        self.switch(n, new, cut=REDENOM_CUT)
        n["unrest"] = min(1.0, n["unrest"] + 0.2)               # 預金の目減りで不満と治安の悪化
        s.event(f"{n['name']}が通貨を切り替えた（現金と預金が{int((1 - REDENOM_CUT) * 100)}%目減りし、不満が高まった）", nation=n["id"])

    # ---------- 5. 共通通貨 ----------
    def union_of(self, n):
        return next((u for u in self.unions if u["alive"] and n["id"] in u["members"]), None)

    def _unions(self):
        s, e, NT = self.sim, self.sim.economy, self.sim.nations
        for k in list(NT.active):
            r = NT.rel.get(k)
            if r is None:
                continue
            a, b = NT.list[k[0]], NT.list[k[1]]
            good = r["treaty"] in ("交易", "同盟") and not r["war"] and r["trust"] >= UNION_TRUST and a["alive"] and b["alive"]
            if not good:
                r.pop("fin_since", None)
                continue
            r.setdefault("fin_since", s.t)
            if s.t - r["fin_since"] < UNION_YEARS * YEAR or a.get("cur") is None or b.get("cur") is None or a["cur"] == b["cur"]:
                continue
            if s.rng.random() > UNION_P:
                continue
            ua, ub = self.union_of(a), self.union_of(b)
            if ua and ub:
                continue
            if ua or ub:
                self._join(ua or ub, b if ua else a)
            else:
                self._form(a, b)
        self._exits()

    def _form(self, a, b):
        s, e = self.sim, self.sim.economy
        uid = len(self.unions)
        cid = self.new_currency(f"{a['name']}・{b['name']}共通通貨", ("u", uid), e.cur[a["cur"]]["index"])
        u = {"id": uid, "cur": cid, "members": [], "alive": True, "t": s.t, "name": e.cur[cid]["name"]}
        self.unions.append(u)
        self.stats["unions"] += 1
        for n in (a, b):
            self._join(u, n, quiet=True)
        s.event(f"{a['name']}と{b['name']}が合意して共通通貨「{u['name']}」を作った", nation=a["id"], other=b["id"])

    def _join(self, u, n, quiet=False):
        self.switch(n, u["cur"])
        u["members"].append(n["id"])
        if not quiet:
            self.sim.event(f"{n['name']}が共通通貨「{u['name']}」に加わった", nation=n["id"])

    def _exits(self):
        s, e, NT = self.sim, self.sim.economy, self.sim.nations
        for u in self.unions:
            if not u["alive"]:
                continue
            u["members"] = [m for m in u["members"] if NT.list[m]["alive"]]
            for m in list(u["members"]):
                n = NT.list[m]
                war = any(NT.key(m, o)["war"] for o in u["members"] if o != m)
                if war or (n["unrest"] > EXIT_UNREST and s.rng.random() < 0.2):
                    self._leave(u, n, "戦争のため" if war else "不満の高まりで")
            if len(u["members"]) <= 1:
                for m in list(u["members"]):
                    self._leave(u, NT.list[m], "最後の加盟国として", quiet=True)
                u["alive"] = False

    def _leave(self, u, n, why, quiet=False):
        e = self.sim.economy
        cid = self.new_currency(f"{n['name']}の通貨", ("n", n["id"]), e.cur[u["cur"]]["index"])
        self.switch(n, cid)
        u["members"].remove(n["id"])
        self.stats["union_exits"] += 1
        if not quiet:
            self.sim.event(f"{n['name']}が{why}共通通貨「{u['name']}」から離脱した", nation=n["id"])

    def union_treasury(self, uid, cur, need):
        """共通通貨の両替: 加盟国のうち、その通貨をいちばん多く持つ国庫が応じる。"""
        e, NT = self.sim.economy, self.sim.nations
        ms = [NT.list[m] for m in self.unions[uid]["members"] if NT.list[m]["alive"]]
        return max(ms, key=lambda n: e.bal(("t", n), cur), default=None)

    # ---------- 5. 銀行券と基軸通貨 ----------
    def _notes(self):
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        for b in F.banks:
            if not b["alive"] or b.get("note_cur") is not None:
                continue
            n = s.nations.list[b["nation"]]
            u = F.unit(s.settle.list[n["capital"]])
            recent = sum(a for t, a in b["losses"] if t > s.t - 10 * 600)
            if self.score(("b", b["id"])) - (0.3 if recent > 0 else 0) < NOTE_CREDIT or F.reserves(b) < NOTE_RESERVE * u:
                continue
            b["note_cur"] = self.new_currency(f"{b['name']}券", ("b", b["id"]), e.cur[b["cur"]]["index"])
            b["backing"] = 0.0
            self.stats["notes"] += 1
            s.event(f"{b['name']}が銀行券を出し始めた（準備金の裏付けあり・いつでも交換）", nation=b["nation"])
        for b in F.banks:
            nc = b.get("note_cur")
            if nc is None or not b["alive"]:
                continue
            e.cur[nc]["index"] = e.cur[b["cur"]]["index"]          # 銀行の通貨と同じ価値（交換できる限り）
            self._note_buyers(b, nc)

    def _note_buyers(self, b, nc):
        """物価が上がっている国の国庫・商会は、価値の保てる銀行券を買う（自分の通貨で払い、銀行の準備金になる）。"""
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        buyers = [("t", n) for n in s.nations.list if n["alive"] and n.get("cur") is not None and n["id"] != b["nation"]]
        buyers += [("c", c) for c in F.companies if c["alive"] and c["cur"] != b["cur"]]
        for acc in buyers:
            mine = acc[1]["cur"]
            c = e.cur[mine]
            if not (c.get("hyper") or (len(c["hist"]) >= 4 and c["index"] > 1.2 * c["hist"][-4])) or s.rng.random() > 0.3:
                continue
            amt = e.bal(acc, mine) * 0.2
            v = e.pay(acc, ("b", b), mine, amt)
            if v <= 1e-9:
                continue
            notes = v * e.fx(mine, nc)
            e.mint(nc, acc, notes)
            b["backing"] = b.get("backing", 0.0) + notes
            self.stats["note_bought"] += notes

    def redeem_all(self, b):
        """銀行がつぶれる前に、銀行券を準備金から払い戻す（足りない分は持ち主の損）。"""
        nc = b.get("note_cur")
        if nc is None:
            return
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        holders = [("t", n) for n in s.nations.list if n.get("wallet")] + [("c", c) for c in F.companies] + [("b", x) for x in F.banks]
        holders += [("o", o) for o in s.orgs.list] + [("x", br) for _, br in self.branches()]
        for acc in holders:
            h = e.bal(acc, nc)
            if h <= 1e-9:
                continue
            e.burn(nc, acc, h)
            got = 0.0
            for cur in list(b["wallet"]):
                if got >= h - 1e-9:
                    break
                got += e.pay(("b", b), acc, cur, min(e.bal(("b", b), cur), (h - got) * e.fx(nc, cur))) * e.fx(cur, nc)
            self.stats["note_redeemed"] += got
            self.stats["note_lost"] += max(0.0, h - got)
        b["backing"] = 0.0

    def _key_currency(self):
        """他国の国庫・商会に持たれている価値で基軸通貨を決める（3 か国以上・4 割以上）。強制はしない。"""
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        val, holders = {}, {}
        for n in s.nations.list:
            if not n["alive"] or not n.get("wallet"):
                continue
            for c, amt in n["wallet"].items():
                if c != n.get("cur") and amt > 1e-9:
                    val[c] = val.get(c, 0.0) + amt / max(1e-9, e.cur[c]["index"])
                    holders.setdefault(c, set()).add(n["id"])
        for co in F.companies:
            if co["alive"]:
                for c, amt in co["wallet"].items():
                    if c != co["cur"] and amt > 1e-9:
                        val[c] = val.get(c, 0.0) + amt / max(1e-9, e.cur[c]["index"])
        tot = sum(val.values())
        best = max(val, key=val.get, default=None)
        ok = best is not None and len(holders.get(best, ())) >= KEY_HOLDERS and val[best] >= KEY_SHARE * tot
        new = best if ok else None
        if new != self.key_cur:
            self.key_cur = new
            self.stats["key_changes"] += 1
            if new is not None:
                s.event(f"「{e.cur[new]['name']}」が基軸通貨になった（{len(holders[new])} か国の国庫が持つ）")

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
        return {"debts": st["debt_new"] - st["debt_paid"] - st["debt_lost"] - st["debt_cut"] - self.outstanding()}

    def audit_scale(self) -> dict:
        return {"debts": max(1.0, self.stats["debt_new"])}

    def summary(self) -> dict:
        e = self.sim.economy
        return {"借り(残)": round(self.outstanding(), 1), "延滞": self.stats["overdue"], "破産": self.stats["bankrupt"],
                "共通通貨": sum(u["alive"] for u in self.unions), "銀行券": self.stats["notes"],
                "基軸通貨": e.cur[self.key_cur]["name"] if self.key_cur is not None else None, "独立した支部": self.stats["branch_indep"]}
