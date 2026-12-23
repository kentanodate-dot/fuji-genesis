"""企業・組織の自律的発展（SPEC 確定 A〜L）。

組織は国・個人と別の意思決定の主体。固有 ID（S{N}-O{k}）・名前・種類・創設者・歴代の代表・資産（通貨ごとの財布）・所属・拠点・方針・歴史を持つ。
既存の商会（firms の companies）・銀行（banks）に加えて、次の組織を作る。創設者が亡くなっても、所属する国が滅んでも、条件しだいで続く。
- 商業ギルド: 商会が 3 つ以上ある国でできる。加盟する商会から会費（財布の 2%、10 回ごと）を集め、苦しい加盟商会を助ける
- 傭兵団: 戦いの能力の高い大人が 10 人以上いる集落で、まれにできる。戦争中の国に雇われ、国庫から報酬を受け取り、その国の兵力に加わる。
  払われなければ契約は終わる
- 研究機関・大学: 学校と研究者 6 人以上の集落でできる。国庫から運営費を受け取る間、その集落の研究が 1.2 倍。10 回払われなければ解散
- 宗教団体: ある神の信者が 30 人以上いる集落でできる。信者から献金（手持ちの 1%、10 回ごと）を集める
- 競争・買収・合併: 同じ国・同じ通貨で、財布が 3 倍以上ある商会が、赤字の続く商会を買い取る（株主に代金を払い、資産を引き継ぐ）
- 多国籍企業: 3 つ以上の国と取引する商会は多国籍になり、国ごとの支店を記録する
- 国を上回る経済力: 組織・商会の財布が、拠点の国の国庫を上回ったら記録する
- 出世・派閥・権力争い: 代表が亡くなれば能力の高い人が継ぐ。候補が 2 人拮抗し所属が 10 人以上なら、派閥に分かれて新しい組織ができることがある
- 組織による独立建国: 不満の大きい国の中で、所属 15 人以上の傭兵団か、国庫を上回る財力の商業ギルドが、拠点の集落ごと独立する
- シーズンの終焉で活動を終える（記録は歴史ファイルの kind: org に残す）
値（人数・割合・確率）は暫定（SPEC で「調整項目」）。お金はすべて既存の台帳（economy の pay）で動き、総量の検算に入る。
"""
from __future__ import annotations

import numpy as np

from . import growth as G

GUILD_MIN = 3
DUES = 0.02
MERC_MIN = 10
MERC_FEE = 0.3                   # 1 人・1 回の報酬（食料の値段 × この値）
INST_MIN = 6
INST_FEE = 2.0
INST_BOOST = 1.2
TEMPLE_MIN = 30
OFFERING = 0.01
EVERY = 10                       # 会費・献金は 10 回ごと


class Orgs:
    def __init__(self, sim):
        self.sim = sim
        self.list: list[dict] = []
        self.k = 0
        self.stats = {"founded": 0, "dissolved": 0, "dues": 0.0, "aid": 0.0, "merc_paid": 0.0, "inst_paid": 0.0, "offerings": 0.0,
                      "acquisitions": 0, "multinational": 0, "richer_than_state": 0, "successions": 0, "splits": 0, "independence": 0,
                      "contracts": 0}

    # ---------- お金（総量の検算に入れる） ----------
    def holdings(self, c) -> float:
        return sum(o["wallet"].get(c, 0.0) for o in self.list)

    def alive(self, kind=None):
        return [o for o in self.list if o["alive"] and (kind is None or o["type"] == kind)]

    def _new(self, kind, name, founder, base, members, nation):
        s = self.sim
        o = {"id": f"S{s.season}-O{self.k}", "type": kind, "name": name, "founder": int(founder), "leaders": [(s.t, int(founder))],
             "members": [int(i) for i in members], "base": base["id"], "nation": nation, "wallet": {}, "alive": True,
             "founded_t": s.t, "history": [(s.t, f"{base['name']}で作られた")], "unpaid": 0}
        self.k += 1
        self.list.append(o)
        self.stats["founded"] += 1
        s.event(f"{kind}「{name}」が{base['name']}で作られた（創設者 {s.nm(founder)}）", settlement=base["id"], person=int(founder), org=o["id"])
        return o

    def _dissolve(self, o, why):
        s = self.sim
        o["alive"] = False
        o["history"].append((s.t, why))
        self.stats["dissolved"] += 1
        base = s.settle.list[o["base"]]
        for c, amt in list(o["wallet"].items()):                 # 残った資産は拠点の市場か国庫へ（持ち主のいないお金）
            if amt > 1e-12:
                s.economy.firms._to_state(("o", o), c, amt, base)
        s.event(f"{o['type']}「{o['name']}」が解散した（{why}）", settlement=o["base"], org=o["id"])

    # ---------- 毎回 ----------
    def step(self):
        s = self.sim
        self.tick = getattr(self, "tick", 0) + 1
        self._adventurer_guilds()
        self._members()
        self._guilds()
        self._mercs()
        self._institutes()
        self._temples()
        self._companies()
        self._rich()
        self._independence()

    def _members(self):
        """所属の整理（亡くなった人を外す）・代表の交代と派閥の分裂。"""
        s = self.sim
        for o in self.alive():
            m = np.array(o["members"], int)
            if m.size:
                m = m[s.alive[m]]
            o["members"] = m.tolist()
            if o["type"] in ("傭兵団", "研究機関・大学", "宗教団体") and m.size == 0:
                self._dissolve(o, "所属する人がいなくなった")
                continue
            lead = o["leaders"][-1][1]
            if (lead >= s.n or not s.alive[lead]) and m.size:
                skill = s.ability[m, G.F_LEAD] + s.ability[m, G.F_TRADE] * 0.5
                order = np.argsort(-skill)
                new = int(m[order[0]])
                o["leaders"].append((s.t, new))
                self.stats["successions"] += 1
                o["history"].append((s.t, f"代表が {new} に代わった"))
                if m.size >= 10 and len(order) > 1 and skill[order[1]] >= skill[order[0]] * 0.95 and s.rng.random() < 0.1:
                    self._split(o, m, int(m[order[1]]))

    def _split(self, o, m, rival):
        """派閥の分裂: 拮抗した候補が仲間の半分を連れて新しい組織を作る。"""
        s = self.sim
        half = m[s.rng.random(m.size) < 0.5]
        half = half[half != o["leaders"][-1][1]]
        if half.size < 3:
            return
        o["members"] = [int(i) for i in m if i not in set(half.tolist())]
        base = s.settle.list[o["base"]]
        n = self._new(o["type"], f"{o['name']}の分派", rival if rival in half else int(half[0]), base, half.tolist(), o["nation"])
        for c, amt in list(o["wallet"].items()):                   # 資産も人数の割合で分ける（台帳を通す）
            share = amt * len(half) / max(1, len(m))
            if share > 1e-12:
                s.economy.pay(("o", o), ("o", n), c, share)
        if o["type"] == "宗教団体":
            n["god"] = o.get("god")
        self.stats["splits"] += 1
        s.event(f"{o['name']}で権力争いが起き、{n['name']}が分かれた", settlement=o["base"], org=n["id"])

    # ---------- 冒険者ギルド（dungeon のギルドを組織の一覧に統合） ----------
    def _adventurer_guilds(self):
        s = self.sim
        have = {o["base"] for o in self.list if o["type"] == "冒険者ギルド"}
        for st in s.settle.list:
            if st.get("guild") and st["id"] not in have and st["alive"]:
                adv = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.job[: s.n] == G.J_ADVENTURER))[0]
                head = int(adv[np.argmax(s.ability[adv, G.F_COMBAT])]) if adv.size else int(st.get("leader", -1)) if st.get("leader") is not None else -1
                if head < 0:
                    continue
                self._new("冒険者ギルド", f"{st['name']}冒険者ギルド", head, st, adv.tolist(), st.get("nation", -1))
        for o in self.alive("冒険者ギルド"):
            st = s.settle.list[o["base"]]
            o["members"] = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.job[: s.n] == G.J_ADVENTURER))[0].tolist()

    # ---------- 商業ギルド ----------
    def _guilds(self):
        s, F = self.sim, self.sim.economy.firms
        for n in s.nations.list:
            if not n["alive"] or n.get("cur") is None:
                continue
            sts = set(n["settlements"])
            cs = [c for c in F.companies if c["alive"] and c["home"] in sts and c["cur"] == n["cur"]]
            g = next((o for o in self.alive("商業ギルド") if o["nation"] == n["id"]), None)
            if g is None and len(cs) >= GUILD_MIN:
                rich = max(cs, key=lambda c: c["wallet"].get(c["cur"], 0.0))
                base = s.settle.list[rich["home"]]
                g = self._new("商業ギルド", f"{n['name']}商業ギルド", rich["owner"], base, [c["owner"] for c in cs], n["id"])
                g["companies"] = [c["id"] for c in cs]
            if g is None:
                continue
            g["companies"] = [c["id"] for c in cs]                  # 加盟（国の通貨の商会）
            if self.tick % EVERY == 0:
                for c in cs:
                    self.stats["dues"] += s.economy.pay(("c", c), ("o", g), n["cur"], c["wallet"].get(n["cur"], 0.0) * DUES)
                for c in cs:                                      # 苦しい加盟商会を助ける
                    if c["wallet"].get(n["cur"], 0.0) < 1.0 and c.get("losses", 0) >= 2:
                        self.stats["aid"] += s.economy.pay(("o", g), ("c", c), n["cur"], min(5.0, g["wallet"].get(n["cur"], 0.0) * 0.2))

    # ---------- 傭兵団 ----------
    def _mercs(self):
        s = self.sim
        based = {o["base"] for o in self.alive("傭兵団")}
        for st in s.settle.list:
            if not st["alive"] or st["id"] in based or s.rng.random() > 0.005:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            ad = mem[s.adults(mem)]
            taken = {i for x in self.alive("傭兵団") for i in x["members"]}
            strong = ad[(G.level_of(s.exp[ad, G.F_COMBAT]) >= 2) & ~np.isin(ad, list(taken))] if ad.size else ad   # 2 つの傭兵団に同時に入らない
            if strong.size >= MERC_MIN:
                top = strong[np.argsort(-s.ability[strong, G.F_COMBAT])][:20]
                self._new("傭兵団", f"{st['name']}の傭兵団", int(top[0]), st, top.tolist(), st.get("nation", -1))
        for o in self.alive("傭兵団"):
            emp = o.get("employer")
            if emp is None:
                wars = [n for n in s.nations.list if n["alive"] and n.get("cur") is not None and n.get("wallet")
                        and any(s.nations.rel[k]["war"] for k in s.nations.active if n["id"] in k)]
                if wars:
                    n = max(wars, key=lambda n: n["wallet"].get(n["cur"], 0.0))
                    o["employer"] = n["id"]
                    self.stats["contracts"] += 1
                    s.event(f"{o['name']}が{n['name']}に雇われた", org=o["id"], nation=n["id"])
                continue
            n = s.nations.list[emp]
            at_war = n["alive"] and any(s.nations.rel[k]["war"] for k in s.nations.active if n["id"] in k)
            cap = s.nations.capital(n) if n["alive"] else None
            fee = MERC_FEE * len(o["members"]) * s.economy.firms.unit(cap)
            paid = s.economy.pay(("t", n), ("o", o), n["cur"], fee) if at_war and n.get("cur") is not None else 0.0
            self.stats["merc_paid"] += paid
            if not at_war or paid < fee * 0.5:
                o.pop("employer", None)                           # 戦争が終わった・払われない: 契約は終わる
                o["history"].append((s.t, f"{n['name']}との契約が終わった"))

    def mercs_of(self, n):
        """国 n に雇われた傭兵（生きていて、陸にいて、その国の国民ではない人。国民は国の兵力に入っているので二重に数えない）。"""
        s = self.sim
        out = []
        for o in self.alive("傭兵団"):
            if o.get("employer") != n["id"] or not o["members"]:
                continue
            m = np.array(o["members"], int)
            m = m[s.alive[m] & ~s.aboard[m] & (s.settle.home[m] >= 0)]
            nat = np.array([s.settle.list[int(h)].get("nation", -1) for h in s.settle.home[m]]) if m.size else np.zeros(0, int)
            out.extend(m[nat != n["id"]].tolist())
        return np.array(sorted(set(out)), int)

    def merc_strength(self, n) -> float:
        """雇った傭兵の兵力（国の兵力に加える。二重には数えない）。"""
        s = self.sim
        m = self.mercs_of(n)
        if m.size == 0:
            return 0.0
        return float((1 + s.ability[m, G.F_COMBAT] / 50 + G.level_of(s.exp[m, G.F_COMBAT]) * 0.2).sum())

    # ---------- 研究機関・大学 ----------
    def _institutes(self):
        from .tech import has
        s = self.sim
        based = {o["base"] for o in self.alive("研究機関・大学")}
        for st in s.settle.list:
            if not st["alive"] or st["id"] in based or not has(st, 10):
                continue
            res = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.job[: s.n] == G.J_RESEARCH))[0]
            if res.size >= INST_MIN and s.rng.random() < 0.05:
                top = res[np.argsort(-s.ability[res, G.F_RESEARCH])]
                self._new("研究機関・大学", f"{st['name']}学院", int(top[0]), st, top.tolist(), st.get("nation", -1))
        for o in self.alive("研究機関・大学"):
            st = s.settle.list[o["base"]]
            nid = st.get("nation", -1)
            n = s.nations.list[nid] if nid >= 0 else None
            fee = INST_FEE * s.economy.firms.unit(st)
            paid = s.economy.pay(("t", n), ("o", o), n["cur"], fee) if n and n["alive"] and n.get("cur") is not None else 0.0
            self.stats["inst_paid"] += paid
            o["funded"] = paid >= fee * 0.5
            o["unpaid"] = 0 if o["funded"] else o["unpaid"] + 1
            if o["unpaid"] >= 10:
                self._dissolve(o, "運営費が払われなかった")

    def research_mult(self, st) -> float:
        return INST_BOOST if any(o["base"] == st["id"] and o.get("funded") for o in self.alive("研究機関・大学")) else 1.0

    # ---------- 宗教団体 ----------
    def _temples(self):
        s = self.sim
        have = {(o["base"], o.get("god")) for o in self.alive("宗教団体")}
        if self.tick % EVERY:
            return
        for st in s.settle.list:
            if not st["alive"]:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            if mem.size < TEMPLE_MIN:
                continue
            f = s.faith[mem]
            for g in np.unique(f[f >= 0]):
                fol = mem[f == g]
                if fol.size >= TEMPLE_MIN and (st["id"], int(g)) not in have:
                    god = s.religion.gods[int(g)]
                    o = self._new("宗教団体", f"{god['name']}の教団（{st['name']}）", int(fol[0]), st, fol.tolist(), st.get("nation", -1))
                    o["god"] = int(g)
        for o in self.alive("宗教団体"):
            m = np.array(o["members"], int)
            m = m[s.alive[m] & (s.faith[m] == o["god"])] if m.size else m
            o["members"] = m.tolist()
            for i in m:
                if s.cash[i] > 1e-6 and s.cur[i] >= 0:
                    self.stats["offerings"] += s.economy.pay(("p", int(i)), ("o", o), int(s.cur[i]), float(s.cash[i]) * OFFERING)

    # ---------- 商会: 買収・合併・多国籍 ----------
    def _companies(self):
        s, F = self.sim, self.sim.economy.firms
        cs = [c for c in F.companies if c["alive"]]
        for c in cs:
            nats = set()
            for sid in c["routes"]:
                if 0 <= sid < len(s.settle.list) and s.settle.list[sid].get("nation", -1) >= 0:
                    nats.add(s.settle.list[sid]["nation"])
            c["branches"] = sorted(nats)
            if len(nats) >= 3 and not c.get("multinational"):
                c["multinational"] = True
                self.stats["multinational"] += 1
                s.event(f"{c['name']}が{len(nats)}か国に支店を持つ多国籍企業になった", settlement=c["home"])
        if self.tick % EVERY:
            return
        for a in cs:
            if not a["alive"]:
                continue
            cur = a["cur"]
            wa = a["wallet"].get(cur, 0.0)
            ha = s.settle.list[a["home"]].get("nation", -1)
            for b in cs:
                if b is a or not b["alive"] or b["cur"] != cur or b.get("losses", 0) < 2:
                    continue
                if s.settle.list[b["home"]].get("nation", -1) != ha or ha < 0 or wa < 3 * max(1e-9, b["wallet"].get(cur, 0.0)):
                    continue
                self._acquire(a, b)
                break

    def _acquire(self, a, b):
        """買収: a が b の株主に代金（b の財布の半分）を払い、b の資産と取引先を引き継ぐ。"""
        s, e = self.sim, self.sim.economy
        cur = a["cur"]
        s.finance.redeem_all(("c", b))                           # 買われる商会の商会券は先に払い戻す
        price = min(0.5 * b["wallet"].get(cur, 0.0), s.finance.spendable(("c", a), cur))   # 規制: 買い手の商会券の準備率を保てる額まで
        for holder, frac in list(b["shares"].items()):
            if holder < s.n and (s.cur[holder] == cur or s.cash[holder] <= 1e-9):
                e.pay(("c", a), ("p", int(holder)), cur, price * frac)
        for c, amt in list(b["wallet"].items()):
            if amt > 1e-12:
                e.pay(("c", b), ("c", a), c, amt)
        for sid, v in b["routes"].items():
            a["routes"].setdefault(sid, v)
        for bank in s.economy.firms.banks:                         # 借金も引き継ぐ（潰れた商会への貸出を残さない）
            for l in bank["loans"]:
                if l["company"] == b["id"]:
                    l["company"] = a["id"]
        for nid, br in b.get("branch_acc", {}).items():            # 国外支部も引き継ぐ（同じ国の支部があれば資金をまとめる）
            if not br["alive"]:
                continue
            mine = a.setdefault("branch_acc", {}).get(nid)
            if mine is None or not mine["alive"]:
                a["branch_acc"][nid] = {**br, "company": a["id"]}
                br["alive"] = False
                br["wallet"] = {}
            else:
                for c, amt in list(br["wallet"].items()):
                    e.pay(("x", br), ("x", mine), c, amt)
                br["alive"] = False
        b["alive"] = False
        b["closed_t"] = s.t
        b["merged_into"] = a["id"]
        self.stats["acquisitions"] += 1
        s.event(f"{a['name']}が{b['name']}を買収した", settlement=a["home"])

    def _rich(self):
        """国を上回る経済力: 組織・商会の財布が、拠点の国の国庫を上回った（一度だけ記録）。"""
        s = self.sim
        holders = [("o", o) for o in self.alive()] + [("c", c) for c in s.economy.firms.companies if c["alive"]]
        for kind, o in holders:
            if o.get("richer"):
                continue
            base = s.settle.list[o["base"] if kind == "o" else o["home"]]
            nid = base.get("nation", -1)
            if nid < 0:
                continue
            n = s.nations.list[nid]
            cur = n.get("cur")
            if cur is None or not n["alive"]:
                continue
            if o["wallet"].get(cur, 0.0) > max(10.0, n.get("wallet", {}).get(cur, 0.0)):
                o["richer"] = s.t
                self.stats["richer_than_state"] += 1
                s.event(f"{o['name']}の財力が{n['name']}の国庫を上回った", settlement=base["id"], nation=nid)

    # ---------- 独立建国 ----------
    def _independence(self):
        s = self.sim
        for o in self.alive():
            if o["type"] not in ("傭兵団", "商業ギルド") or o.get("state") is not None:
                continue
            st = s.settle.list[o["base"]]
            nid = st.get("nation", -1)
            if nid < 0 or not st["alive"]:
                continue
            n = s.nations.list[nid]
            cap = s.nations.capital(n)
            if cap is None or cap["id"] == st["id"] or n["unrest"] <= 0.5:
                continue
            strong = (o["type"] == "傭兵団" and len(o["members"]) >= 15) or \
                     (o["type"] == "商業ギルド" and n.get("cur") is not None and o["wallet"].get(n["cur"], 0.0) > n.get("wallet", {}).get(n["cur"], 0.0))
            if not strong or s.rng.random() > 0.02:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            if mem.size < 10:
                continue
            n["settlements"].remove(st["id"])
            st["nation"] = -1
            child = s.nations._new_nation(st, o["leaders"][-1][1], mem, parent=n["id"])
            s.nations.key(n["id"], child["id"])["trust"] = -0.4
            o["state"] = child["id"]
            self.stats["independence"] += 1
            s.nations.stats["secessions"] += 1
            s.event(f"{o['name']}が{st['name']}で{n['name']}から独立し、{child['name']}を建てた", nation=child["id"], org=o["id"])
            return

    # ---------- 記録 ----------
    def records(self):
        """歴史ファイル用: 組織（商会・銀行も含む）の一覧。"""
        s, N = self.sim, self.sim.season
        out = []
        for o in self.list:
            out.append({"id": o["id"], "type": o["type"], "name": o["name"], "founder": f"S{N}-P{o['founder']}",
                        "leaders": [[t, f"S{N}-P{i}"] for t, i in o["leaders"]], "members": len(o["members"]), "base": f"S{N}-ST{o['base']}",
                        "alive": o["alive"], "founded_t": o["founded_t"], "assets": {str(k): round(v, 3) for k, v in o["wallet"].items()},
                        "history": o["history"][-20:], "state": f"S{N}-N{o['state']}" if o.get("state") is not None else None})
        for c in s.economy.firms.companies:
            out.append({"id": f"S{N}-C{c['id']}", "type": "商会", "name": c["name"], "founder": f"S{N}-P{c['owner']}",
                        "leaders": [[t, f"S{N}-P{i}"] for t, i in c.get("reps", [])], "base": f"S{N}-ST{c['home']}", "alive": c["alive"],
                        "founded_t": c["founded_t"], "branches": [f"S{N}-N{x}" for x in c.get("branches", [])],
                        "merged_into": f"S{N}-C{c['merged_into']}" if c.get("merged_into") is not None else None,
                        "assets": {str(k): round(v, 3) for k, v in c["wallet"].items()}})
        for b in s.economy.firms.banks:
            out.append({"id": f"S{N}-BK{b['id']}", "type": "銀行", "name": b["name"], "founder": f"S{N}-P{b['founder']}",
                        "alive": b["alive"], "founded_t": b["founded_t"], "assets": {str(k): round(v, 3) for k, v in b["wallet"].items()}})
        return out

    def summary(self) -> dict:
        kinds = {}
        for o in self.alive():
            kinds[o["type"]] = kinds.get(o["type"], 0) + 1
        return {"組織": kinds, "買収": self.stats["acquisitions"], "多国籍企業": self.stats["multinational"], "派閥の分裂": self.stats["splits"],
                "組織の独立建国": self.stats["independence"], "国を上回る財力": self.stats["richer_than_state"],
                "傭兵の契約": self.stats["contracts"], "解散": self.stats["dissolved"]}
