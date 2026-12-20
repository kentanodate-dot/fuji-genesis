"""商人・商会（企業）・銀行・相続（SPEC: 経済・貨幣、企業・組織、Issue #12）。

商人: 同じ通貨の集落の間で、安く買って高く売る。儲かった道筋を覚え、損した道筋は避ける
商会: 稼いだ商人が作る。出資者（株）・配当・国をまたぐ取引（国庫で両替）・赤字の道筋からの撤退・借入・倒産
銀行: 国の通貨ができ研究が進んだ国で、裕福な人が作る。預金・融資・利息・返済・貸倒れ・取り付け（恐慌）
相続: 亡くなった人のお金と預金は、生きている子に分ける。子がいなければ国庫（または集落の市場）へ
お金は口座の間を移るだけで、ここでは発行しない。
"""
from __future__ import annotations

import numpy as np

from . import growth as G

# 金額の基準は「食料何単位分か」で決める（物価が変わっても意味が同じになる）
COMPANY_CASH = 30.0
COMPANY_SEED = 20.0
BANK_RESEARCH = 3500.0
BANK_FOUNDER_CASH = 40.0
BANK_SEED = 20.0
LOAN_SIZE = 15.0
DEPOSIT_OVER = 12.0
DIVIDEND_OVER = 15.0
INVEST_RICH = 50.0
INVEST_PUT = 10.0
LOAN_RATE = 0.01
DEPOSIT_RATE = 0.002
RESERVE_RATIO = 0.2
MERCHANT_QTY = 20.0
COMPANY_QTY = 40.0
EPS = 0.05
SYLL = list("アカサタナハマヤラワミリクルスト")


class Firms:
    def __init__(self, econ):
        self.e = econ
        self.sim = econ.sim
        self.companies: list[dict] = []
        self.banks: list[dict] = []
        self.busy: set[int] = set()
        self.recent_fail: list[tuple[float, int]] = []
        self.stats = {"merchant_trips": 0, "merchant_profit": 0.0, "companies": 0, "bankruptcies": 0, "closures": 0,
                      "company_trips": 0, "routes_dropped": 0, "dividends": 0.0, "investments": 0.0, "banks": 0,
                      "deposits_in": 0.0, "withdrawals": 0.0, "loans": 0, "loan_out": 0.0, "repaid": 0.0, "interest": 0.0,
                      "defaults": 0.0, "bank_runs": 0, "bank_failures": 0, "deposit_loss": 0.0, "panics": 0,
                      "inherited": 0.0, "estate_to_state": 0.0, "estate_burned": 0.0}

    def unit(self, st) -> float:
        """金額の基準: その集落の食料 1 単位の値段。"""
        return float(st.get("price", {}).get("food", 1.0)) if st else 1.0

    def holdings(self, c) -> float:
        return (sum(x["wallet"].get(c, 0.0) for x in self.companies) + sum(b["wallet"].get(c, 0.0) for b in self.banks))

    def step(self):
        self._collect()
        self._inherit()
        self._merchants()
        self._companies()
        self._banks()

    # ---------- 道筋の選び方（学習） ----------
    def _routes(self, src, same_cur: bool):
        s, sl, out = self.sim, self.sim.settle.list, []
        for b in sl:
            if b is src or not b["alive"] or b.get("econ", 0) < 2 or self.e.log.dist(src, b) > 80:
                continue
            if s.comp[b["y"], b["x"]] != s.comp[src["y"], src["x"]] or (same_cur and b["cur"] != src["cur"]):
                continue
            out.append(b)
        return out

    def _pick(self, src, dsts, values, banned=None):
        """見込み利益（値段の差 − 輸送の損失）＋ 経験（学習した値）。たまに試したことのない道筋も試す。"""
        s, cands = self.sim, []
        for b in dsts:
            for g in ("food", "wood", "tools"):
                if banned and banned.get((b["id"], g), -1) > s.t:
                    continue
                p0 = src["price"][g]
                p1 = b["price"][g] * self.e.fx(b["cur"], src["cur"])
                loss = 0.02 * self.e.log.travel_checks(src, b) + (0.03 if g == "food" else 0.0)
                n = self.e.nation(b)
                tax = n["tax"] * 0.5 if n and n.get("cur") == b.get("cur") else 0.0
                owed = sum(p["amt"] for p in b.get("payables", []))
                can = max(0.0, b.get("mcash", 0.0) - owed) / max(1e-9, MERCHANT_QTY * b["price"][g])  # 買い手の市場が払えるか
                est = p1 * (1 - loss) * 0.95 * (1 - tax) * min(1.0, can) / max(1e-9, p0) - 1   # 手数料・税・支払能力を見込む
                cands.append((est + values.get((b["id"], g), 0.0), b, g))
        if not cands:
            return None
        if s.rng.random() < EPS:  # たまに、まだ試していない損の小さそうな道筋も試す
            near = [x for x in cands if x[0] > -0.05]
            if near:
                return near[int(s.rng.integers(len(near)))]
        best = max(cands, key=lambda x: x[0])
        return best if best[0] > 0.02 else None

    def _spare(self, st, g):
        if g == "food":
            return max(0.0, st["store"] - st.get("target", 2.0 * st.get("members", 0)))  # 必要な備蓄を超えた分だけ売る
        if g == "wood":
            return max(0.0, st["wood"] - 8.0)
        return max(0.0, st.get("tools", 0.0) - 2.0)

    # ---------- 商人 ----------
    def _merchants(self):
        s = self.sim
        for st in s.settle.list:
            if not st["alive"] or st.get("econ", 0) < 2:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            mer = mem[(s.job[mem] == G.J_MERCHANT) & (s.cur[mem] == st["cur"])]
            if mer.size == 0:
                continue
            dsts = self._routes(st, same_cur=True)
            if not dsts:
                continue
            vals = st.setdefault("mroutes", {})
            for i in mer:
                i = int(i)
                if i in self.busy:
                    continue
                pick = self._pick(st, dsts, vals)
                if pick is None:
                    continue
                _, b, g = pick
                p = st["price"][g]
                qty = min(MERCHANT_QTY * (1 + s.ability[i, G.F_TRADE] / 100), float(s.cash[i]) / p, self._spare(st, g))
                if qty < 1:
                    continue
                cost = self.e.pay(("p", i), ("m", st), st["cur"], qty * p)
                sh = self.e.log.ship(g, cost / p, st, b, {"kind": "merchant", "id": i, "cost": cost, "cur": st["cur"]})
                if sh:
                    self.busy.add(i)
                    self.stats["merchant_trips"] += 1
                    s.gain(np.array([i]), G.F_TRADE, 2.0)

    def arrive(self, sh):
        """着いた荷の精算。代金は着いた集落の市場が払う。払いきれない分は未収金（市場の借り）として残し、後で払う。
        利益は 税・手数料・両替・輸送の損失を引いた純利益を、元の通貨に直して計算する（見込みと学習の基準をそろえる）。"""
        o = sh["owner"]
        if o["kind"] == "barter":
            return
        if o["kind"] == "port":
            return self._port_arrive(sh)
        if o["kind"] == "branch":
            return self.sim.finance.branch_arrive(sh)         # 国外支部の自前の交易
        sl, s = self.sim.settle.list, self.sim
        dst, src = sl[sh["dst"]], sl[sh["src"]]
        if o["kind"] == "merchant":
            self.busy.discard(o["id"])
            if not sh.get("seized"):
                s.tech.spread(o["id"], dst)   # 商人が技術を伝える
                s.language.on_trade(src, dst, [o["id"]])
        acc = ("p", o["id"]) if o["kind"] == "merchant" else ("c", self.companies[o["id"]])
        net = 0.0
        if sh.get("seized") or dst.get("econ", 0) < 2:
            self.stats["lost_cargo"] = self.stats.get("lost_cargo", 0.0) + o["cost"]   # 押収・お金のない所に着いた荷は損失
        else:
            due = sh["qty"] * dst["price"][sh["good"]] * 0.95          # 手数料 5%
            ok = not (acc[0] == "p" and s.cur[o["id"]] != dst["cur"] and s.cash[o["id"]] > 1e-9)
            rev = self.e.pay(("m", dst), acc, dst["cur"], due) if ok else 0.0
            if due - rev > 1e-9:
                dst.setdefault("payables", []).append({"acc": acc[0], "id": o["id"], "cur": dst["cur"], "amt": due - rev})
                self.stats["receivable_new"] = self.stats.get("receivable_new", 0.0) + due - rev
            net = rev - self._sales_tax(dst, acc, rev)
            if acc[0] == "c":
                s.finance.book_branch(acc[1], dst, net)          # 本店以外の国の売上は、その国の支部の会計へ
        net_home = net * self.e.fx(dst["cur"], o["cur"]) if dst.get("cur", -1) >= 0 else 0.0
        profit = (net_home - o["cost"]) / max(1e-9, o["cost"])
        if o["kind"] == "merchant":
            v = src.setdefault("mroutes", {})
            self.stats["merchant_profit"] += net_home - o["cost"]
        else:
            c = self.companies[o["id"]]
            c["inflight"] -= 1
            c["profit_now"] += net_home - o["cost"]
            v = c["routes"].setdefault(src["id"], {})
            if not c["alive"]:   # 輸送中に潰れた商会: 届いた代金は持ち主のいないお金として国庫・市場へ
                for cur, amt in list(c["wallet"].items()):
                    if amt > 1e-9:
                        self._to_state(("c", c), cur, amt, src)
        key = (sh["dst"], sh["good"])
        v[key] = v.get(key, 0.0) + 0.3 * (profit - v.get(key, 0.0))

    def _collect(self):
        """市場の未収金（払いきれなかった代金）を、市場のお金の 3 割までで少しずつ払う。潰れた商会の分は貸倒れとして記録。"""
        s = self.sim
        for st in s.settle.list:
            pend = st.get("payables")
            if not pend or not st["alive"] or st.get("econ", 0) < 2:
                continue
            budget = st["mcash"] * 0.3
            keep = []
            for p in pend:
                if p["cur"] != st["cur"]:
                    keep.append(p); continue
                if p["acc"] == "c" and not self.companies[p["id"]]["alive"]:
                    self.stats["receivable_lost"] = self.stats.get("receivable_lost", 0.0) + p["amt"]
                    continue
                acc = ("p", p["id"]) if p["acc"] == "p" else ("c", self.companies[p["id"]])
                if acc[0] == "p" and s.cur[p["id"]] != st["cur"] and s.cash[p["id"]] > 1e-9:
                    keep.append(p); continue
                got = self.e.pay(("m", st), acc, st["cur"], min(p["amt"], budget))
                budget -= got
                p["amt"] -= got
                self.stats["receivable_paid"] = self.stats.get("receivable_paid", 0.0) + got
                if p["amt"] > 1e-9:
                    keep.append(p)
            st["payables"] = keep

    def receivables(self) -> float:
        return float(sum(p["amt"] for st in self.sim.settle.list for p in st.get("payables", [])))

    def _port_arrive(self, sh):
        """海の交易の荷: 着いた港の市場が、積んだ港の市場に代金を払う（同じ通貨の時だけ。税も）。押収・沈没なら払わない。"""
        s, sl = self.sim, self.sim.settle.list
        o = sh["owner"]
        src, dst = sl[sh["src"]], sl[sh["dst"]]
        if sh.get("seized") or dst.get("econ", 0) < 2 or dst.get("cur") != o["cur"] or src.get("cur") != o["cur"]:
            self.stats["port_unpaid"] = self.stats.get("port_unpaid", 0.0) + o["cost"]
            return
        due = sh["qty"] * dst["price"][sh["good"]] * 0.95
        rev = self.e.pay(("m", dst), ("m", src), o["cur"], due)
        if due - rev > 1e-9:                                       # 払いきれなかった分は積んだ港への借り（後日返す・延滞で信用が下がる）
            self.stats["port_debt"] = self.stats.get("port_debt", 0.0) + due - rev
            s.finance.port_unpaid(dst, src, o["cur"], due - rev)
        tax = self._sales_tax(dst, ("m", src), rev)
        s.ocean.stats["trade_paid"] += rev - tax
        self.stats["port_trade"] = self.stats.get("port_trade", 0.0) + rev

    def _sales_tax(self, st, acc, rev):
        n = self.e.nation(st)
        if n and n.get("cur") == st["cur"] and rev > 0:
            t = self.e.pay(acc, ("t", n), st["cur"], rev * n["tax"] * 0.5)
            self.e.stats["tax"] += t
            self.e.fin(n, "tax", t)
            return t
        return 0.0

    # ---------- 商会（企業） ----------
    def _companies(self):
        s = self.sim
        self._found_companies()
        for c in self.companies:
            if not c["alive"]:
                continue
            home = s.settle.list[c["home"]]
            if not home["alive"] or home.get("econ", 0) < 2:
                self._close(c, "拠点の集落を失って")
                continue
            self._trade(c, home)
            self._settle_period(c, home)

    def _found_companies(self):
        s = self.sim
        owners = {c["owner"] for c in self.companies if c["alive"]}
        mer = np.nonzero(s.alive[: s.n] & (s.job[: s.n] == G.J_MERCHANT) & (s.cash[: s.n] > 0))[0]
        for i in mer:
            i = int(i)
            st = s.settle.list[int(s.settle.home[i])] if s.settle.home[i] >= 0 else None
            if i in owners or st is None or st.get("econ", 0) < 2 or s.cur[i] != st["cur"]:
                continue
            if s.cash[i] < COMPANY_CASH * self.unit(st):
                continue
            cid = len(self.companies)
            name = "".join(s.rng.choice(SYLL, 2)) + "商会"
            c = {"id": cid, "name": name, "owner": i, "shares": {i: 1.0}, "home": st["id"], "cur": st["cur"], "wallet": {},
                 "routes": {}, "banned": {}, "inflight": 0, "alive": True, "founded_t": s.t, "profit_now": 0.0,
                 "losses": 0, "history": [], "reps": [(s.t, i)]}
            self.e.pay(("p", i), ("c", c), st["cur"], COMPANY_SEED * self.unit(st))
            self.companies.append(c)
            self.stats["companies"] += 1
            s.event(f"{name}が{st['name']}で作られた（創業者 {s.nm(i)}）", settlement=st["id"], person=i)

    def _trade(self, c, home):
        s = self.sim
        dsts = self._routes(home, same_cur=False)  # 商会は国をまたいで売れる（両替は国庫で）
        vals = c["routes"].setdefault(home["id"], {})
        while c["inflight"] < 3 and dsts:
            pick = self._pick(home, dsts, vals, c["banned"])
            if pick is None:
                return
            _, b, g = pick
            p = home["price"][g]
            qty = min(COMPANY_QTY, self.sim.finance.spendable(("c", c), home["cur"]) * 0.5 / p, self._spare(home, g))   # 規制: 商会券の準備率を保つ
            if qty < 1:
                return
            cost = self.e.pay(("c", c), ("m", home), home["cur"], qty * p)
            if not self.e.log.ship(g, cost / p, home, b, {"kind": "company", "id": c["id"], "cost": cost, "cur": c["cur"]}):
                return
            c["inflight"] += 1
            self.stats["company_trips"] += 1
            dsts = [x for x in dsts if x is not b]

    def _settle_period(self, c, home):
        """1 回ごとの締め: 外国のお金を国庫で両替・赤字の道筋から撤退・配当・倒産の判断。"""
        s, hc = self.sim, c["cur"]
        for cur, amt in list(c["wallet"].items()):
            if cur != hc and amt > 1e-6:
                self.e.exchange(("c", c), cur, hc, amt)
        for key, v in list(c["routes"].get(home["id"], {}).items()):
            if v < -0.1 and c["banned"].get(key, -1) <= s.t:
                c["banned"][key] = s.t + 10 * 600  # しばらくその道筋をやめる
                self.stats["routes_dropped"] += 1
        c["losses"] = c["losses"] + 1 if c["profit_now"] < 0 else 0
        c["history"] = (c["history"] + [round(c["profit_now"], 2)])[-20:]
        c["profit_now"] = 0.0
        cash = c["wallet"].get(hc, 0.0)
        u = self.unit(home)
        if cash > DIVIDEND_OVER * u:
            self._dividend(c, (cash - DIVIDEND_OVER * u) * 0.1)
        debt = sum(l["principal"] for b in self.banks for l in b["loans"] if l["company"] == c["id"])
        if c["inflight"] == 0 and cash < 1.0 * u and (debt > 0 or c["losses"] >= 6):
            self._close(c, "赤字が続き" if debt == 0 else "借金が返せず", bankrupt=debt > 0)
        self._invest(c, home)

    def _dividend(self, c, amt):
        amt = min(amt, self.sim.finance.spendable(("c", c), c["cur"]))   # 金融規制: 商会券の準備率を保てる額まで
        for pid, f in c["shares"].items():
            if self.sim.cur[pid] == c["cur"] or self.sim.cash[pid] <= 1e-9:
                self.stats["dividends"] += self.e.pay(("c", c), ("p", pid), c["cur"], amt * f)

    def _invest(self, c, home):
        """儲かっている商会に、裕福な人が出資する（株を持つ）。資産を増やすための投資。"""
        s = self.sim
        if len(c["history"]) < 3 or sum(c["history"][-3:]) <= 0 or s.rng.random() > 0.2:
            return
        u = self.unit(home)
        mem = np.nonzero((s.settle.home[: s.n] == home["id"]) & s.alive[: s.n] & (s.cur[: s.n] == c["cur"]) & (s.cash[: s.n] >= INVEST_RICH * u))[0]
        mem = [int(i) for i in mem if int(i) not in c["shares"]]
        if not mem:
            return
        i = mem[int(s.rng.integers(len(mem)))]
        equity = max(1.0, c["wallet"].get(c["cur"], 0.0))
        put = self.e.pay(("p", i), ("c", c), c["cur"], INVEST_PUT * u)
        f = put / (equity + put)
        c["shares"] = {k: v * (1 - f) for k, v in c["shares"].items()}
        c["shares"][i] = f
        self.stats["investments"] += put

    def _close(self, c, why, bankrupt=False):
        s = self.sim
        s.finance.redeem_all(("c", c))                           # 商会券は手元のお金から先に払い戻す
        c["alive"] = False
        c["closed_t"] = s.t
        for b in self.banks:  # 残ったお金は貸した銀行へ。返せなかった分は貸倒れ
            for l in [l for l in b["loans"] if l["company"] == c["id"]]:
                got = self.e.pay(("c", c), ("b", b), b["cur"], l["principal"])
                self.stats["repaid"] += got
                self._write_off(b, l, l["principal"] - got)
        for cur, amt in list(c["wallet"].items()):  # 残りは株主へ
            for pid, f in c["shares"].items():
                if self.sim.cur[pid] == cur or self.sim.cash[pid] <= 1e-9:
                    self.e.pay(("c", c), ("p", pid), cur, amt * f)
        for cur, amt in list(c["wallet"].items()):  # 渡せなかった分は国庫・市場へ（消さない）
            if amt > 1e-9:
                self._to_state(("c", c), cur, amt, s.settle.list[c["home"]])
        if bankrupt:
            self.stats["bankruptcies"] += 1
            self.recent_fail.append((s.t, s.settle.list[c["home"]].get("nation", -1)))
        else:
            self.stats["closures"] += 1
        s.event(f"{c['name']}が{why}{'倒産' if bankrupt else '廃業'}した", settlement=c["home"])
        self._panic_check()

    # ---------- 銀行 ----------
    def _banks(self):
        s = self.sim
        for n in s.nations.list:
            if n["alive"] and n.get("cur") is not None and not any(b["nation"] == n["id"] and b["alive"] for b in self.banks):
                self._found_bank(n)
        for b in self.banks:
            if b["alive"]:
                self._bank_step(b)

    def _found_bank(self, n):
        s = self.sim
        cap = s.settle.list[n["capital"]]
        from .tech import has
        if cap["research"] < BANK_RESEARCH or not has(cap, 9):   # 銀行には帳簿（文字）が要る
            return
        mem = s.nations.members(n)
        rich = mem[(s.cur[mem] == n["cur"]) & (s.cash[mem] >= BANK_FOUNDER_CASH * self.unit(cap))]
        if rich.size == 0:
            return
        i = int(rich[np.argmax(s.cash[rich])])
        b = {"id": len(self.banks), "name": f"{n['name']}銀行", "nation": n["id"], "cur": n["cur"], "wallet": {}, "deposits": {},
             "loans": [], "founder": i, "alive": True, "founded_t": s.t, "losses": []}
        self.e.pay(("p", i), ("b", b), n["cur"], BANK_SEED * self.unit(cap))
        self.banks.append(b)
        self.stats["banks"] += 1
        s.event(f"{b['name']}ができた（創業者 {s.nm(i)}）", nation=n["id"], person=i)

    def reserves(self, b):
        return b["wallet"].get(b["cur"], 0.0)

    def _bank_step(self, b):
        s, c = self.sim, b["cur"]
        n = s.nations.list[b["nation"]]
        if not n["alive"] or n.get("cur") != c:
            return self._fail(b, "国がなくなり")
        mem = s.nations.members(n)
        mine = mem[s.cur[mem] == c]
        u = self.unit(s.settle.list[n["capital"]])
        rich = mine[s.cash[mine] > DEPOSIT_OVER * u]
        for i in rich:  # 預金
            i = int(i)
            v = self.e.pay(("p", i), ("b", b), c, (float(s.cash[i]) - DEPOSIT_OVER * u) * 0.5)
            b["deposits"][i] = b["deposits"].get(i, 0.0) + v
            s.deposit[i] += v
            self.stats["deposits_in"] += v
        poor = [int(i) for i in mine[s.cash[mine] < 1.0 * u] if b["deposits"].get(int(i), 0) > 0]
        for i in poor:  # 引き出し
            self._withdraw(b, i, 4.0 * u)
        self._repay(b)
        if self.reserves(b) + sum(l["principal"] for l in b["loans"]) > sum(b["deposits"].values()) and \
                self.sim.finance.spendable(("b", b), c) >= self.reserves(b) - 1e-9:   # 規制で準備率が足りなければ利息を払わない
            for i, d in list(b["deposits"].items())[:200]:  # 預金の利息（銀行に余裕がある時だけ）
                v = self.e.pay(("b", b), ("p", i), c, d * DEPOSIT_RATE) if (s.cur[i] == c or s.cash[i] <= 1e-9) else 0.0
                self.stats["interest"] -= v
        self._lend(b)
        self._run_check(b)

    def _withdraw(self, b, i, amt):
        s = self.sim
        if s.cur[i] != b["cur"] and s.cash[i] > 1e-9:
            return 0.0
        v = self.e.pay(("b", b), ("p", i), b["cur"], min(amt, b["deposits"].get(i, 0.0)))
        b["deposits"][i] -= v
        s.deposit[i] -= v
        if b["deposits"][i] <= 1e-9:
            b["deposits"].pop(i)
        self.stats["withdrawals"] += v
        return v

    def _lend(self, b):
        """儲かっている商会で手元のお金が少ない所に貸す。準備金（預金の 2 割）は残す。"""
        deps = sum(b["deposits"].values())
        u = self.unit(self.sim.settle.list[self.sim.nations.list[b["nation"]]["capital"]])
        for c in self.companies:
            if not c["alive"] or c["cur"] != b["cur"] or c["wallet"].get(c["cur"], 0.0) > DIVIDEND_OVER * u:
                continue
            if len(c["history"]) < 3 or sum(c["history"][-3:]) <= 0:
                continue
            if any(l["company"] == c["id"] for l in b["loans"]) or self.reserves(b) - LOAN_SIZE * u < RESERVE_RATIO * deps:
                continue
            if self.sim.finance.spendable(("b", b), b["cur"]) < LOAN_SIZE * u:
                continue                                          # 金融規制: 銀行券の準備率を保てない貸出はしない
            v = self.e.pay(("b", b), ("c", c), b["cur"], LOAN_SIZE * u)
            b["loans"].append({"company": c["id"], "principal": v, "size": v, "rate": LOAN_RATE, "missed": 0, "t": self.sim.t})
            self.stats["loans"] += 1
            self.stats["loan_out"] += v

    def _repay(self, b):
        for l in list(b["loans"]):
            c = self.companies[l["company"]]
            due_i = l["principal"] * l["rate"]
            due_p = min(l["principal"], l.get("size", l["principal"]) * 0.1)
            got_i = self.e.pay(("c", c), ("b", b), b["cur"], due_i)
            got_p = self.e.pay(("c", c), ("b", b), b["cur"], due_p) if got_i >= due_i - 1e-9 else 0.0
            self.stats["interest"] += got_i
            self.stats["repaid"] += got_p
            l["principal"] -= got_p
            l["missed"] = 0 if got_i >= due_i - 1e-9 else l["missed"] + 1
            if l["principal"] <= 1e-6:
                b["loans"].remove(l)
            elif l["missed"] >= 3:
                self._close(c, "借金が返せず", bankrupt=True) if c["alive"] else self._write_off(b, l, l["principal"])

    def _write_off(self, b, l, amt):
        if l in b["loans"]:
            b["loans"].remove(l)
        if amt > 1e-9:
            self.stats["defaults"] += amt
            b["losses"].append((self.sim.t, amt))

    def _run_check(self, b):
        """貸倒れが預金の 3 割を超えると取り付け騒ぎ。準備金が足りなければ銀行がつぶれる（恐慌）。"""
        s = self.sim
        recent = sum(a for t, a in b["losses"] if t > s.t - 10 * 600)
        deps = sum(b["deposits"].values())
        if deps <= 0 or recent < 0.3 * deps:
            return
        self.stats["bank_runs"] += 1
        s.event(f"{b['name']}で取り付け騒ぎが起きた", nation=b["nation"])
        for i in list(b["deposits"]):
            self._withdraw(b, i, b["deposits"][i])
        if b["deposits"]:
            self._fail(b, "預金を払いきれず")
        b["losses"] = []

    def _fail(self, b, why):
        s = self.sim
        s.finance.redeem_all(("b", b))                           # 銀行券は準備金から先に払い戻す
        b["alive"] = False
        lost = sum(b["deposits"].values())
        for i, d in b["deposits"].items():
            s.deposit[i] -= d
        b["deposits"] = {}
        self.stats["deposit_loss"] += lost
        self.stats["bank_failures"] += 1
        for l in list(b["loans"]):
            self._write_off(b, l, 0.0)
        for cur, amt in list(b["wallet"].items()):
            if amt > 1e-9:
                n = s.nations.list[b["nation"]]
                cap = s.settle.list[n["capital"]]
                self._to_state(("b", b), cur, amt, cap)
        self.recent_fail.append((s.t, b["nation"]))
        s.event(f"{b['name']}が{why}つぶれた（預金 {lost:.0f} が失われた）", nation=b["nation"])
        self._panic_check()

    def _panic_check(self):
        """5 回の処理の間に、同じ国で倒産・銀行破綻が 3 つ以上 → 恐慌。"""
        s = self.sim
        self.recent_fail = [x for x in self.recent_fail if x[0] > s.t - 5 * 600]
        by: dict[int, int] = {}
        for _, nid in self.recent_fail:
            by[nid] = by.get(nid, 0) + 1
        for nid, k in by.items():
            if k >= 3 and nid >= 0:
                n = s.nations.list[nid]
                if n.get("panic_t", -1e9) < s.t - 30 * 600:
                    n["panic_t"] = s.t
                    n["unrest"] = min(1.0, n["unrest"] + 0.2)
                    self.stats["panics"] += 1
                    s.event(f"{n['name']}で恐慌が起きた（倒産・破綻が相次いだ）", nation=nid)

    # ---------- 相続 ----------
    def _inherit(self):
        s = self.sim
        dead = np.nonzero(~s.alive[: s.n] & ((s.cash[: s.n] > 1e-9) | (s.deposit[: s.n] > 1e-9)))[0]
        if dead.size == 0:
            return
        alive = np.nonzero(s.alive[: s.n])[0]
        for d in dead:
            d = int(d)
            kids = alive[(s.mother[alive] == d) | (s.father[alive] == d)]
            for b in self.banks:  # 預金は銀行から引き出して遺産に入れる
                if d in b["deposits"]:
                    self._withdraw(b, d, b["deposits"][d])
            c = int(s.cur[d])     # 通貨は引き出しの後で読む（別の通貨の預金を引き出すと、持つ通貨が変わることがある）
            heirs = [int(k) for k in kids if s.cur[k] == c or s.cash[k] <= 1e-9]
            amt = float(s.cash[d])
            if heirs and amt > 1e-9:
                for k in heirs:
                    self.stats["inherited"] += self.e.pay(("p", d), ("p", k), c, amt / len(heirs))
            if s.cash[d] > 1e-9:
                home = s.settle.home[d]
                st = s.settle.list[int(home)] if home >= 0 else None
                self._to_state(("p", d), c, float(s.cash[d]), st)
            for comp in self.companies:  # 株も子へ（いなければ他の株主に分ける）
                if d in comp["shares"]:
                    f = comp["shares"].pop(d)
                    if heirs:
                        for k in heirs:
                            comp["shares"][k] = comp["shares"].get(k, 0.0) + f / len(heirs)
                    elif comp["shares"]:
                        tot = sum(comp["shares"].values())
                        comp["shares"] = {k: v / tot for k, v in comp["shares"].items()}

    def _to_state(self, acc, c, amt, st):
        """持ち主のいなくなったお金: 通貨を出した国の国庫か、その通貨の集落の市場へ。どこにも無ければ回収（記録する）。"""
        s = self.sim
        iss = self.e.cur[c]["issuer"]
        if iss[0] == "n" and s.nations.list[iss[1]]["alive"]:
            self.stats["estate_to_state"] += self.e.pay(acc, ("t", s.nations.list[iss[1]]), c, amt)
            return
        for x in ([st] if st else []) + s.settle.list:
            if x and x["alive"] and x.get("cur") == c:
                self.stats["estate_to_state"] += self.e.pay(acc, ("m", x), c, amt)
                return
        self.stats["estate_burned"] += self.e.burn(c, acc, amt)

    def summary(self) -> dict:
        alive = [c for c in self.companies if c["alive"]]
        banks = [b for b in self.banks if b["alive"]]
        return {"未収金": round(self.receivables(), 1), "商会": len(alive), "倒産": self.stats["bankruptcies"], "廃業": self.stats["closures"], "銀行": len(banks),
                "預金": round(sum(sum(b["deposits"].values()) for b in banks), 1),
                "貸出": round(sum(l["principal"] for b in banks for l in b["loans"]), 1)}
