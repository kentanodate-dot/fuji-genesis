"""通貨（GPT_DECISION:013-FINANCE の 1・2C。Finance に混ぜて使う）。値はすべて暫定。

- 通貨の切替: 国の中の古い通貨を新しい通貨に替える（人・市場・国庫・銀行の預金と貸出・商会・未収金・借り）。共通通貨・離脱・破産の C で使う
  国をまたぐ銀行の貸出は、切替で通貨がずれないよう借りの台帳（古い通貨のまま）に移す
- 共通通貨: 交易・同盟の長い国どうしの合意で作る・加わる。発行は加盟国が人口の割合で分担する。戦争・不満で離脱できる
- 独自通貨（銀行券・商会券）: 信用と準備金のある銀行・商会が出す。買った額がそのまま準備金（裏付け）になり、いつでも交換。
  出した側がつぶれる前に準備金から払い戻す（足りない分は持ち主の損）。裏付けの記録 = 流通量（検算）
- 基軸通貨: 他国の国庫・商会に多く持たれている通貨（強制の統一なし）
"""
from __future__ import annotations

import numpy as np

REDENOM_CUT = 0.7         # 破産の C: 通貨の切替で残る価値の割合（3 割の目減り）
UNION_TRUST = 0.6         # 共通通貨を考える信頼
UNION_YEARS = 20          # 条約が続いた年数
UNION_P = 0.1             # 条件を満たした組が 1 回に合意する確率
EXIT_UNREST = 0.7         # 不満がこれを超えると離脱を考える
NOTE_CREDIT = 0.8         # 独自通貨を出せる信用
NOTE_RESERVE = 80.0       # 独自通貨を出せる手元のお金（食料の値段 × 単位）
NOTE_BUY = 0.2            # 物価の上がる国の国庫・商会が、手元の 2 割まで買う
KEY_HOLDERS = 3           # 基軸通貨: 自分以外の 3 か国以上の国庫に持たれている
KEY_SHARE = 0.4           # 他国に持たれている通貨の価値の 4 割以上
YEAR = 360.0


class CurrencyMixin:
    # ---------- 通貨の切替 ----------
    def new_currency(self, name, issuer, index) -> int:
        e = self.sim.economy
        cid = len(e.cur)
        e.cur.append({"id": cid, "name": name, "issuer": issuer, "minted": 0.0, "burned": 0.0, "index": float(index), "hist": [float(index)]})
        return cid

    def _reissue(self, acc, old, new, rate):
        e = self.sim.economy
        v = e.burn(old, acc, e.bal(acc, old))
        e.mint(new, acc, v * rate)

    def switch(self, n, new, cut=1.0):
        """国 n の中にある古い通貨を新しい通貨に替える（回収して同じ価値 × cut を発行）。cut < 1 は通貨の切替での目減り（預金も）。"""
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        old = n["cur"]
        rate = e.fx(old, new) * cut
        sts = s.nations.sts(n)
        sids = {st["id"] for st in sts}
        mem = np.nonzero(np.isin(s.settle.home[: s.n], list(sids)) & (s.cur[: s.n] == old))[0] if sids else np.array([], int)
        for i in mem:
            self._reissue(("p", int(i)), old, new, rate)
        for st in sts:
            if st.get("cur") == old:
                v = e.burn(old, ("m", st), st["mcash"])
                st["cur"] = new
                e.mint(new, ("m", st), v * rate)
                for g in st.get("price", {}):
                    st["price"][g] *= e.fx(old, new)
                for p in st.get("payables", []):
                    if p["cur"] == old:
                        nv = p["amt"] * rate
                        F.stats["receivable_new"] = F.stats.get("receivable_new", 0.0) + nv - p["amt"]
                        p["cur"], p["amt"] = new, nv
        banks = [b for b in F.banks if b["alive"] and b["nation"] == n["id"] and b["cur"] == old]
        comps = [c for c in F.companies if c["alive"] and c["home"] in sids and c["cur"] == old]
        self._split_loans(banks, comps, old)
        for acc in [("t", n)] + [("b", b) for b in banks] + [("c", c) for c in comps]:
            self._reissue(acc, old, new, rate)
        for c in comps:
            c["cur"] = new
        for b in banks:
            b["cur"] = new
            for i in list(b["deposits"]):
                nd = b["deposits"][i] * rate
                s.deposit[i] += nd - b["deposits"][i]
                b["deposits"][i] = nd
            for l in b["loans"]:
                l["principal"] *= rate
                l["size"] = l.get("size", l["principal"]) * rate
        for d in self.debts:
            mine = d["debtor"] == ("t", n["id"]) or (d["debtor"][0] == "m" and d["debtor"][1] in sids)
            if d["cur"] == old and mine:
                self._convert(d, new, rate)
        n["cur"] = new

    def _split_loans(self, banks, comps, old):
        """国をまたぐ銀行の貸出（切り替わる銀行 → 外の商会、外の銀行 → 切り替わる商会）は、古い通貨のままの借りとして台帳に移す。"""
        F = self.sim.economy.firms
        bids, cids = {b["id"] for b in banks}, {c["id"] for c in comps}
        for b in F.banks:
            if not b["alive"] or b["cur"] != old:
                continue
            for l in list(b["loans"]):
                if (b["id"] in bids) != (l["company"] in cids):
                    b["loans"].remove(l)
                    self.owe("銀行の貸出", ("c", l["company"]), ("b", b["id"]), old, l["principal"])
                    F.stats["loan_moved"] = F.stats.get("loan_moved", 0.0) + l["principal"]

    def _redenominate(self, n, mine):
        s, e = self.sim, self.sim.economy
        old = e.cur[n["cur"]]
        new = self.new_currency(f"{n['name']}の新しい通貨", ("n", n["id"]), old["index"])
        self.switch(n, new, cut=REDENOM_CUT)
        n["unrest"] = min(1.0, n["unrest"] + 0.2)               # 預金の目減りで不満と治安の悪化
        s.event(f"{n['name']}が通貨を切り替えた（現金と預金が{int((1 - REDENOM_CUT) * 100)}%目減りし、不満が高まった）", nation=n["id"])

    # ---------- 共通通貨 ----------
    def union_of(self, n):
        return next((u for u in self.unions if u["alive"] and n["id"] in u["members"]), None)

    def mint_share(self, n) -> float:
        """共通通貨の発行の分担: 加盟国の人口の割合（自国通貨なら 1）。"""
        u = self.union_of(n)
        if u is None:
            return 1.0
        NT = self.sim.nations
        pops = {m: max(1, NT.members(NT.list[m]).size) for m in u["members"]}
        return pops.get(n["id"], 0) / max(1, sum(pops.values()))

    def minted_by(self, n, v):
        u = self.union_of(n)
        if u is not None and v > 0:
            u.setdefault("minted_by", {})
            u["minted_by"][str(n["id"])] = u["minted_by"].get(str(n["id"]), 0.0) + float(v)

    def _unions(self):
        s, NT = self.sim, self.sim.nations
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
        u = {"id": uid, "cur": cid, "members": [], "alive": True, "t": s.t, "name": e.cur[cid]["name"], "minted_by": {}}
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
        s, NT = self.sim, self.sim.nations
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

    # ---------- 独自通貨（銀行券・商会券） ----------
    def issuers(self):
        F = self.sim.economy.firms
        return [("b", b) for b in F.banks] + [("c", c) for c in F.companies]

    def _home_unit(self, acc):
        s, F = self.sim, self.sim.economy.firms
        o = acc[1]
        st = s.settle.list[o["home"]] if acc[0] == "c" else s.settle.list[s.nations.list[o["nation"]]["capital"]]
        return F.unit(st)

    def _can_issue(self, acc) -> bool:
        s, e = self.sim, self.sim.economy
        o = acc[1]
        if not o["alive"] or o.get("note_cur") is not None:
            return False
        if acc[0] == "b":
            recent = sum(a for t, a in o["losses"] if t > s.t - 10 * 600)
            credit = self.score(("b", o["id"])) - (0.3 if recent > 0 else 0)
        else:
            if len(o["history"]) < 3 or sum(o["history"][-3:]) <= 0:
                return False                                     # 商会は黒字が続いている時だけ
            credit = self.score(("c", o["id"]))
        return credit >= NOTE_CREDIT and e.bal(acc, o["cur"]) >= NOTE_RESERVE * self._home_unit(acc)

    def _notes(self):
        s, e = self.sim, self.sim.economy
        for acc in self.issuers():
            if not self._can_issue(acc):
                continue
            o = acc[1]
            kind = "銀行券" if acc[0] == "b" else "商会券"
            o["note_cur"] = self.new_currency(f"{o['name']}{kind[-1]}", (acc[0], o["id"]), e.cur[o["cur"]]["index"])
            o["backing"] = 0.0
            self.stats["notes"] += 1
            self.stats["notes_company" if acc[0] == "c" else "notes_bank"] = self.stats.get("notes_company" if acc[0] == "c" else "notes_bank", 0) + 1
            s.event(f"{o['name']}が{kind}を出し始めた（買った額が準備金になり、いつでも交換）",
                    **({"nation": o["nation"]} if acc[0] == "b" else {"settlement": o["home"]}))
        for acc in self.issuers():
            o = acc[1]
            if o.get("note_cur") is None or not o["alive"]:
                continue
            e.cur[o["note_cur"]]["index"] = e.cur[o["cur"]]["index"]   # 出した側の通貨と同じ価値（交換できる限り）
            self._note_buyers(acc, o["note_cur"])

    def _note_buyers(self, issuer, nc):
        """物価が上がっている国の国庫・商会は、価値の保てる独自通貨を買う（自分の通貨で払い、出した側の準備金になる）。"""
        s, e, F = self.sim, self.sim.economy, self.sim.economy.firms
        o = issuer[1]
        home_n = o["nation"] if issuer[0] == "b" else s.settle.list[o["home"]].get("nation", -1)
        buyers = [("t", n) for n in s.nations.list if n["alive"] and n.get("cur") is not None and n["id"] != home_n]
        buyers += [("c", c) for c in F.companies if c["alive"] and c["cur"] != o["cur"] and c is not o]
        for acc in buyers:
            mine = acc[1]["cur"]
            c = e.cur[mine]
            if not (c.get("hyper") or (len(c["hist"]) >= 4 and c["index"] > 1.2 * c["hist"][-4])) or s.rng.random() > 0.3:
                continue
            v = e.pay(acc, issuer, mine, e.bal(acc, mine) * NOTE_BUY)
            if v <= 1e-9:
                continue
            notes = v * e.fx(mine, nc)
            e.mint(nc, acc, notes)
            o["backing"] = o.get("backing", 0.0) + notes
            self.stats["note_bought"] += notes

    def note_holders(self):
        s, F = self.sim, self.sim.economy.firms
        out = [("t", n) for n in s.nations.list if n.get("wallet") is not None] + [("c", c) for c in F.companies] + [("b", x) for x in F.banks]
        return out + [("o", o) for o in s.orgs.list] + [("x", br) for c in F.companies for br in c.get("branch_acc", {}).values()]

    def redeem_all(self, issuer):
        """出した側がつぶれる・消える前に、独自通貨を準備金から払い戻す（足りない分は持ち主の損）。"""
        o = issuer[1]
        nc = o.get("note_cur")
        if nc is None or o.get("redeemed"):
            return
        e = self.sim.economy
        for acc in self.note_holders():
            h = e.bal(acc, nc)
            if h <= 1e-9 or acc[1] is o:
                continue
            e.burn(nc, acc, h)
            o["backing"] -= h
            got = 0.0
            for cur in list(o["wallet"]):
                if got >= h - 1e-9 or cur == nc:
                    continue
                got += e.pay(issuer, acc, cur, min(e.bal(issuer, cur), (h - got) * e.fx(nc, cur))) * e.fx(cur, nc)
            self.stats["note_redeemed"] += got
            self.stats["note_lost"] += max(0.0, h - got)
        o["redeemed"] = True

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

    def notes_audit(self) -> dict:
        """独自通貨: 裏付けの記録 = 流通量（発行 − 回収）。準備金の手元の割合は記録だけ（貸し出しで下がり得る）。"""
        e = self.sim.economy
        out = {}
        for acc in self.issuers():
            o = acc[1]
            nc = o.get("note_cur")
            if nc is not None:
                c = e.cur[nc]
                out[f"notes_{nc}"] = o.get("backing", 0.0) - (c["minted"] - c["burned"])
        return out
