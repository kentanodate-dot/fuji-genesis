"""経済（SPEC: 経済・貨幣、企業・組織、Issue #12）。10 分ごと（集落の処理と同じ間隔）に動く。

文明の段階で解放する（時間だけでは進まない。研究・取引の実績・国家で決まる）:
  0 原始: 集落の中で分け合うだけ
  1 物々交換: 農業があり研究が進んだ集落が、近くの集落と余った物を交換する
  2 貨幣の自然発生: 物々交換を重ねた集落で、集落の貨幣（貝貨）が生まれる。市場・値段・収入・商人が動き出す
  3 国家の通貨: 国の研究が進むと国が通貨を出す。税・国家財政・通貨発行・為替（他国の通貨との交換）
  4 商会・企業（firms.py）: 稼いだ商人が商会を作る。赤字の道筋から撤退し、儲かる道筋を学ぶ
  5 銀行（firms.py）: 預金・融資・利息・貸倒れ・取り付け
資源は作らない: 物は集落の倉・輸送中・人の手にあるものだけが動く。お金は「発行した量 − 回収した量」と、
  全員・全市場・全国庫・全商会・全銀行の持ち分の合計が一致する（テストで確かめる）。
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .logistics import Logistics

BARTER_RESEARCH = 150.0
MONEY_RESEARCH = 600.0
MONEY_BARTERS = 10
NATION_CUR_RESEARCH = 2500.0
TRADE_RANGE = 80
MINT_PER_MEMBER = 6.0
ECON_NAMES = ["原始", "物々交換", "貨幣", "国家通貨"]
FISCAL = ["減税", "増税", "通貨発行", "緊縮", "据え置き"]


class Economy:
    def __init__(self, sim):
        self.sim = sim
        self.log = Logistics(sim)
        self.cur: list[dict] = []          # 通貨: id・名前・発行者・発行量・回収量
        self.stats = {"barters": 0, "money_born": 0, "nation_currencies": 0, "minted": 0.0, "burned": 0.0,
                      "food_sold": 0.0, "food_welfare": 0.0, "income_paid": 0.0, "tax": 0.0, "wages": 0.0,
                      "tools_made": 0.0, "tools_worn": 0.0, "wood_to_tools": 0.0, "fx_trades": 0, "fiscal_crisis": 0,
                      "hyperinflation": 0, "fiscal_imitations": 0}
        from .firms import Firms
        self.firms = Firms(self)

    # ---------- 口座（お金はここを通してしか動かさない） ----------
    def bal(self, acc, c) -> float:
        k, o = acc
        if k == "p":
            return float(self.sim.cash[o]) if self.sim.cur[o] == c else 0.0
        if k == "m":
            return o["mcash"] if o.get("cur", -1) == c else 0.0
        return o["wallet"].get(c, 0.0)       # 国庫・商会・銀行は通貨ごとの財布

    def add(self, acc, c, v):
        v = float(v)  # お金は必ず float64 で持つ（float32 が混ざると丸めのずれが積み上がる）
        k, o = acc
        if k == "p":
            if self.sim.cur[o] != c:
                if self.sim.cash[o] > 1e-9:
                    raise ValueError("別の通貨を持っている人には払えない")
                self.sim.cur[o] = c
            self.sim.cash[o] += v
        elif k == "m":
            o["mcash"] += v
        else:
            o["wallet"][c] = o["wallet"].get(c, 0.0) + v

    def pay(self, src, dst, c, amt) -> float:
        """払えるだけ払う（持っている以上は払わない）。払った額を返す。"""
        amt = float(min(amt, self.bal(src, c)))
        if amt <= 1e-9:
            return 0.0
        self.add(src, c, -amt)
        self.add(dst, c, amt)
        return amt

    def mint(self, c, dst, amt):
        amt = float(amt)
        self.cur[c]["minted"] += amt
        self.stats["minted"] += amt
        self.add(dst, c, amt)
        self._note_liability(c, amt)

    def burn(self, c, src, amt):
        amt = min(amt, self.bal(src, c))
        self.add(src, c, -amt)
        self.cur[c]["burned"] += amt
        self.stats["burned"] += amt
        self._note_liability(c, -amt)
        return amt

    def _note_liability(self, c, v):
        """銀行券・商会券は、作る・消すと発行者の流通債務（裏付けの記録）も同じだけ増減する（どの経路で消えても記録が合う）。"""
        iss = self.cur[c]["issuer"]
        if iss[0] in ("b", "c") and v:
            o = (self.firms.banks if iss[0] == "b" else self.firms.companies)[iss[1]]
            o["backing"] = o.get("backing", 0.0) + v

    def money_total(self, c) -> float:
        """通貨 c を持っている全員の合計（検証用）。"""
        s = self.sim
        t = float(s.cash[: s.n][s.cur[: s.n] == c].sum())
        t += sum(st["mcash"] for st in s.settle.list if st.get("cur", -1) == c)
        t += sum(n["wallet"].get(c, 0.0) for n in s.nations.list if "wallet" in n)
        t += self.firms.holdings(c)
        orgs = getattr(s, "orgs", None)
        if orgs is not None:
            t += orgs.holdings(c)                          # 組織の財布（ギルド・傭兵団・研究機関・宗教団体）
        fin = getattr(s, "finance", None)
        if fin is not None:
            t += fin.holdings(c)                           # 国外支部の財布
        return t

    # ---------- 毎回の処理 ----------
    def step(self, tick: int, check: int):
        if tick % check:
            return
        s = self.sim
        for sh in self.log.step():
            self.firms.arrive(sh)
        h = s.settle.home[: s.n]
        counts = np.bincount(h[(h >= 0) & s.alive[: s.n]], minlength=len(s.settle.list))
        for st in s.settle.list:
            if not st["alive"]:
                continue
            st["members"] = int(counts[st["id"]])
            st["store"], st["wood"] = float(st["store"]), float(st["wood"])  # 丸めの誤差を防ぐ（float64 で持つ）
            self.log.check_tech(st)
            self._stage(st)
            if st.get("econ", 0) >= 2:
                self._market(st)
        self._barter()
        self._nation_currency()
        self.firms.step()
        self._fiscal()
        self.log.build_roads()
        self._price_level()

    # ---------- 段階の解放 ----------
    def _stage(self, st):
        e = st.get("econ", 0)
        if e == 0 and st["farming"] and st["research"] >= BARTER_RESEARCH:
            st["econ"], st["barters"] = 1, 0
            self.sim.event(f"{st['name']}で物々交換が始まった", settlement=st["id"])
        elif e == 1 and st["research"] >= MONEY_RESEARCH and st.get("barters", 0) >= MONEY_BARTERS:
            self._new_money(st)

    def _new_money(self, st):
        """集落の貨幣が自然に生まれる（貝貨）。生まれた時に人数に応じた量だけ出回る。"""
        s = self.sim
        cid = len(self.cur)
        self.cur.append({"id": cid, "name": f"{st['name']}の貝貨", "issuer": ("s", st["id"]), "minted": 0.0, "burned": 0.0,
                         "index": 1.0, "hist": [1.0]})
        st.update(econ=2, cur=cid, mcash=0.0, price={"food": 1.0, "wood": 2.0, "tools": 4.0}, tools=st.get("tools", 0.0))
        self._seed_money(st, cid, MINT_PER_MEMBER * max(1, st["members"]))
        self.stats["money_born"] += 1
        s.event(f"{st['name']}で貨幣（{self.cur[cid]['name']}）が生まれた", settlement=st["id"])

    def _seed_money(self, st, cid, total):
        """最初に出回るお金: 半分は市場、半分は所属者に等分（お金を持っていない人だけ）。"""
        s = self.sim
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        mem = mem[s.cash[mem] <= 1e-9]
        self.mint(cid, ("m", st), total / 2)
        for i in mem:
            self.mint(cid, ("p", int(i)), total / 2 / max(1, mem.size))

    # ---------- 物々交換 ----------
    def _barter(self):
        """お金を持たない集落同士が、余った物と足りない物を直接交換する（同じ陸続き・近い所だけ）。"""
        s, sl = self.sim, self.sim.settle.list
        bs = [st for st in sl if st["alive"] and st.get("econ", 0) >= 1]
        for a in bs:
            if a.get("econ", 0) != 1:
                continue
            best = None
            for b in bs:
                if b is a or self.log.dist(a, b) > TRADE_RANGE or s.comp[a["y"], a["x"]] != s.comp[b["y"], b["x"]]:
                    continue
                gain = self._need(a, "wood") * self._spare(b, "wood") + self._need(b, "food") * self._spare(a, "food")
                if gain > 0 and (best is None or gain > best[0]):
                    best = (gain, b)
            if best is None:
                continue
            b = best[1]
            food = min(self._spare(a, "food"), 3.0 * self._need(b, "food") + 5)
            wood = min(self._spare(b, "wood"), self._need(a, "wood") + 2)
            if food < 1 or wood < 0.5:
                continue
            self.log.ship("food", food, a, b, {"kind": "barter"})
            self.log.ship("wood", wood, b, a, {"kind": "barter"})
            s.language.on_trade(a, b)
            a["barters"] = a.get("barters", 0) + 1
            b["barters"] = b.get("barters", 0) + 1
            self.stats["barters"] += 1

    def _spare(self, st, g):
        if g == "food":
            return max(0.0, st["store"] - st.get("target", 2.0 * st.get("members", 0)))  # 必要な備蓄を超えた分
        return max(0.0, st["wood"] - 6.0)

    def _need(self, st, g):
        if g == "food":
            return max(0.0, st.get("target", st.get("members", 0)) - st["store"]) / 4
        return max(0.0, 8.0 - st["wood"]) if st["houses"] * 4 < st.get("members", 0) * 1.2 else 0.0

    # ---------- 市場（値段・収入・道具） ----------
    def food_sale(self, st, order, needs):
        """倉の食料を配る時に、お金がある段階なら買ってもらう。払えない人は子どもと福祉の分だけ無料。"""
        if st.get("econ", 0) < 2:
            return np.ones(order.size, bool)
        s, c, p = self.sim, st["cur"], st["price"]["food"]
        cost = needs * p
        same = s.cur[order] == c
        can = same & (s.cash[order] >= cost)
        kids = ~s.adults(order)
        nat = self.nation(st)
        welfare = nat.get("welfare", 0.3) if nat else 0.5
        free = ~can & (kids | (s.rng.random(order.size) < welfare))
        for i, v in zip(order[can], cost[can]):
            self.pay(("p", int(i)), ("m", st), c, float(v))
        st["sold_now"] = st.get("sold_now", 0.0) + float(needs[can].sum())
        st["demand_now"] = st.get("demand_now", 0.0) + float(needs.sum())
        self.stats["food_sold"] += float(needs[can].sum())
        self.stats["food_welfare"] += float(needs[free].sum())
        return can | free

    def _market(self, st):
        s, c = self.sim, st["cur"]
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        self._convert_movers(st, mem)
        prod = mem[np.isin(s.job[mem], (G.J_FARMER, G.J_GATHER))]
        harvest = st.pop("harvest_now", 0.0)
        if prod.size and harvest > 0:  # 収穫を市場が買い取る（収入）。税は国へ
            budget = min(st["mcash"] * 0.5, harvest * st["price"]["food"] * 0.8)
            self._pay_income(st, prod, budget, G.F_PROD)
        self._consume(st, mem)
        self._tools(st, mem)
        self._prices(st, mem)

    def _consume(self, st, mem):
        """暮らしの買い物: 少しお腹がすいた大人が、所持金の一部で市場の食料を買って食べる（お金が回る）。"""
        s, c, p = self.sim, st["cur"], st["price"]["food"]
        from .config import PARAMS
        from .sim import NEED
        buy = mem[(s.cur[mem] == c) & (s.cash[mem] > 1e-6) & (s.hunger[mem] > 30) & s.adults(mem)]
        if buy.size == 0:
            return
        need = NEED[s.species[buy]].astype(np.float64)
        budget = s.cash[buy] * 0.2                          # 買い物に使うお金
        offer = max(0.0, st["store"] - 2.0 * st.get("members", 0)) * 0.3   # 市場に出す食料
        if offer < 1.0:
            return                                          # 売る物がほとんどない時は取引なし（値段はそのまま）
        clear = float(budget.sum()) / offer                 # 使えるお金 ÷ 売れる量（需要と供給）
        p = float(np.clip(p * np.clip(clear / p, 0.7, 1.3), 0.01, 1e5))
        st["price"]["food"] = p
        q = np.minimum(need, budget / p)
        if q.sum() > offer:
            q *= offer / q.sum()
        spent = 0.0
        for i, v in zip(buy, q):
            spent += self.pay(("p", int(i)), ("m", st), c, float(v) * p)
        nat = self.nation(st)
        if nat and nat.get("cur") == c:
            self.fin(nat, "turnover", spent)
        got = float(q.sum())
        st["store"] -= got
        s.settle.stats["shared"] += got           # 倉から出て食べられた量（収支に入る）
        s.hunger[buy] = np.maximum(0.0, s.hunger[buy] - PARAMS["eat_amount"] * (q / need)).astype(np.float32)
        self.stats["food_sold"] += got

    def _pay_income(self, st, workers, budget, field):
        s, c = self.sim, st["cur"]
        if budget <= 1e-9 or workers.size == 0:
            return
        w = 1.0 + s.ability[workers, field] / 50
        share = budget * w / w.sum()
        nat = self.nation(st)
        rate = nat["tax"] if nat and nat.get("cur") == c else 0.0
        for i, v in zip(workers, share):
            i = int(i)
            if s.cur[i] != c and s.cash[i] > 1e-9:
                continue
            got = self.pay(("m", st), ("p", i), c, float(v))
            if rate and got:
                t = self.pay(("p", i), ("t", nat), c, got * rate)
                self.stats["tax"] += t
                self.fin(nat, "tax", t)
            if nat and nat.get("cur") == c:
                self.fin(nat, "turnover", got)
            self.stats["income_paid"] += got

    def _tools(self, st, mem):
        """大工が木材から道具を作る（木材 2 → 道具 1）。道具は畑の収穫を増やし、使うと傷む。"""
        s = self.sim
        st["tools"] = st.get("tools", 0.0)
        from .tech import has
        metal = has(st, 13)
        worn = st["tools"] * (0.018 if metal else 0.03)   # 冶金の道具は長持ち
        st["tools"] -= worn
        self.stats["tools_worn"] += worn
        farmers = int(np.count_nonzero(s.job[mem] == G.J_FARMER))
        builders = mem[s.job[mem] == G.J_BUILDER]
        want = max(0.0, farmers - st["tools"])
        k = min(float(builders.size), st["wood"] / 2 - 3, want)
        if k < 1:
            return
        k = float(int(k))
        ore = self.sim.magic.use_ore(st, k) if metal else 0.0   # 冶金: 鉱石 1 で木材 1 を置き換え、燃料に木材 0.5
        fuel = min(0.5 * ore, max(0.0, st["wood"] - (2 * k - ore)))
        st["wood"] -= 2 * k - ore + fuel
        st["tools"] += k
        self.stats["tools_made"] += k
        self.stats["wood_to_tools"] += 2 * k - ore + fuel
        self.sim.magic.stats["smelt_wood"] += fuel
        self._pay_income(st, builders, min(st["mcash"] * 0.3, k * st["price"]["tools"] * 0.8), G.F_PROD)

    def _prices(self, st, mem):
        """需要と供給で値段が動く（足りない物は高く、余った物は安く）。"""
        p = st["price"]
        st.pop("demand_now", None)
        st.pop("sold_now", None)
        farmers = int(np.count_nonzero(self.sim.job[mem] == G.J_FARMER))
        need_w = max(1.0, st.get("members", 0) * 0.3)
        # 道具・木材は食料の値段を基準に、足りなければ高く（最大で約 1.6 倍）、余れば安く
        p["tools"] = 4.0 * p["food"] * float(np.exp(0.5 * np.tanh((farmers - st["tools"]) / (farmers + st["tools"] + 1))))
        p["wood"] = 2.0 * p["food"] * float(np.exp(0.5 * np.tanh((need_w - st["wood"]) / (need_w + st["wood"] + 1))))

    def _convert_movers(self, st, mem):
        """他の通貨を持って移ってきた人は、国庫で両替する（両替できなければ古いお金のまま）。"""
        s, c = self.sim, st["cur"]
        other = mem[(s.cur[mem] != c) & (s.cur[mem] >= 0) & (s.cash[mem] > 1e-9)]
        for i in other[:50]:
            self.exchange(("p", int(i)), int(s.cur[i]), c, float(s.cash[i]))

    def nation(self, st):
        nid = st.get("nation", -1)
        return self.sim.nations.list[nid] if nid >= 0 else None

    # ---------- 国家の通貨・為替 ----------
    def _nation_currency(self):
        s = self.sim
        for n in s.nations.list:
            if not n["alive"] or n.get("cur") is not None:
                continue
            sts = s.nations.sts(n)
            if not any(st.get("econ", 0) >= 2 for st in sts) or sum(st["research"] for st in sts) < NATION_CUR_RESEARCH:
                continue
            cid = len(self.cur)
            self.cur.append({"id": cid, "name": f"{n['name']}の通貨", "issuer": ("n", n["id"]), "minted": 0.0, "burned": 0.0,
                             "index": 1.0, "hist": [1.0]})
            n.update(cur=cid, wallet=n.get("wallet", {}), tax=0.1, welfare=0.3, fv={f: 0.0 for f in FISCAL}, fiscal="据え置き",
                     flast=None)
            olds = [self.cur[st["cur"]]["index"] for st in sts if st.get("econ", 0) >= 2]
            self.cur[cid]["index"] = float(np.mean(olds))      # 最初は今までの貝貨と同じ価値（1:1 で交換）
            self.cur[cid]["hist"] = [self.cur[cid]["index"]]
            for st in sts:
                if st.get("econ", 0) >= 1:
                    self.adopt(st, n, first=True)
            self.stats["nation_currencies"] += 1
            s.event(f"{n['name']}が国の通貨を出した", nation=n["id"])
        for n in s.nations.list:  # 国に加わった集落・奪われた集落も国の通貨に切り替える
            if n["alive"] and n.get("cur") is not None:
                for st in s.nations.sts(n):
                    if st.get("econ", 0) >= 1 and st.get("cur") != n["cur"]:
                        self.adopt(st, n)

    def adopt(self, st, n, first=False):
        """集落が国の通貨に切り替わる。古いお金は回収し、同じ価値の新しいお金を渡す（建国時の通貨は 1:1、その後は為替で換算）。
        まだお金のない集落には、貝貨の誕生と同じく人数に応じた量だけ配る。"""
        s, new = self.sim, n["cur"]
        old = st.get("cur", -1)
        if st.get("econ", 0) < 2:
            pf = self.cur[new]["index"]
            st.update(econ=3, cur=new, mcash=0.0, price={"food": pf, "wood": 2 * pf, "tools": 4 * pf}, tools=st.get("tools", 0.0))
            self._seed_money(st, new, MINT_PER_MEMBER * max(1, st.get("members", 0)) * pf)
            return
        rate = 1.0 if first else self.fx(old, new)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & (s.cur[: s.n] == old))[0]
        for i in mem:
            v = self.burn(old, ("p", int(i)), float(s.cash[i]))
            self.mint(new, ("p", int(i)), v * rate)
        v = self.burn(old, ("m", st), st["mcash"])
        st["cur"] = new
        self.mint(new, ("m", st), v * rate)
        for g in st["price"]:
            st["price"][g] *= rate
        st["econ"] = 3

    def fx(self, a, b) -> float:
        """為替: 通貨 a の 1 は通貨 b のいくらか（それぞれの物価で決まる）。"""
        return self.cur[b]["index"] / max(1e-9, self.cur[a]["index"])

    def exchange(self, acc, a, b, amt) -> float:
        """通貨 b を出した国の国庫で両替する。国庫に b が足りなければ両替できる分だけ。"""
        if a == b or amt <= 1e-9:
            return 0.0
        iss = self.cur[b]["issuer"]
        if iss[0] == "u":                                   # 共通通貨: 加盟国の国庫が応じる
            n = self.sim.finance.union_treasury(iss[1], b, amt)
            if n is None:
                return 0.0
        elif iss[0] != "n":
            return 0.0
        else:
            n = self.sim.nations.list[iss[1]]
        if not n["alive"]:
            return 0.0
        rate = self.fx(a, b)
        full = amt
        amt = min(amt, self.bal(("t", n), b) / max(1e-9, rate))
        if amt <= 1e-9 or (acc[0] == "p" and amt < full - 1e-9):
            return 0.0  # 人は 1 つの通貨しか持てないので、全額を替えられる時だけ両替する
        self.pay(acc, ("t", n), a, amt)
        if acc[0] == "p" and self.sim.cash[acc[1]] <= 1e-9:
            self.sim.cash[acc[1]] = 0.0
        self.pay(("t", n), acc, b, amt * rate)
        self.stats["fx_trades"] += 1
        return amt * rate

    def _price_level(self):
        """通貨ごとの物価（食料の値段の平均）。インフレを記録する。"""
        sl = self.sim.settle.list
        for c in self.cur:
            ps = [st["price"]["food"] for st in sl if st["alive"] and st.get("cur") == c["id"]]
            if not ps:
                continue
            c["index"] = float(np.mean(ps))
            c["hist"] = (c["hist"] + [c["index"]])[-30:]
            if len(c["hist"]) >= 10 and c["index"] > 2.0 * c["hist"][-10] and not c.get("hyper"):
                c["hyper"] = True
                self.stats["hyperinflation"] += 1
                self.sim.event(f"{c['name']}の物価が急に上がった（インフレ）")
            elif len(c["hist"]) >= 10 and c["index"] < 1.5 * c["hist"][-10]:
                c["hyper"] = False

    # ---------- 国家財政と経済政策AI ----------
    def _fiscal(self):
        for n in self.sim.nations.list:
            if n["alive"] and n.get("cur") is not None:
                self._budget(n)
                if self.sim.ticks % (3 * 60) == 0:
                    self._fiscal_ai(n)

    def _budget(self, n):
        """国庫から指導者・研究者・兵（戦争中の狩人）に給料を払う。足りなければ通貨発行か、払えない（不満が増える）。"""
        s, c = self.sim, n["cur"]
        mem = s.nations.members(n)
        war = any(s.nations.rel[k]["war"] for k in s.nations.active if n["id"] in k)
        jobs = [G.J_LEADER, G.J_RESEARCH] + ([G.J_HUNTER] if war else [])
        paid = mem[np.isin(s.job[mem], jobs) & ((s.cur[mem] == c) | (s.cash[mem] <= 1e-9))]
        if paid.size == 0:
            return
        cap = s.settle.list[n["capital"]]
        wage = 0.3 * (cap["price"]["food"] if cap.get("price") else 1.0) * n.get("wage_mult", 1.0)  # 緊縮で給料の水準が下がる
        need = wage * paid.size
        have = self.bal(("t", n), c)
        if have < need and n["fiscal"] == "通貨発行":  # 発行は 1 回あたり流通量の 0.5% まで
            cap_m = 0.005 * (self.cur[c]["minted"] - self.cur[c]["burned"])
            fin = getattr(s, "finance", None)
            if fin is not None:
                cap_m *= fin.mint_share(n)                    # 共通通貨は加盟国が人口の割合で発行を分担する
            add = min(need - have, cap_m)
            self.mint(c, ("t", n), add)
            if fin is not None:
                fin.minted_by(n, add)
            self.fin(n, "minted", add)
            have += add
        if have < need and getattr(s, "finance", None) is not None:   # 足りなければ借りる（銀行・他国・組織から。借りを記録）
            have += s.finance.borrow_state(n, need - have)
        self.fin(n, "need", need)
        if have < need * 0.5:
            n["unpaid"] = n.get("unpaid", 0) + 1
            n["unrest"] = min(1.0, n["unrest"] + 0.05)
            if n["unpaid"] == 3:
                self.stats["fiscal_crisis"] += 1
                s.event(f"{n['name']}の国庫が空になり、給料が払えない（財政危機）", nation=n["id"])
        else:
            n["unpaid"] = 0
        per = min(wage, have / paid.size)
        spent = 0.0
        for i in paid:
            spent += self.pay(("t", n), ("p", int(i)), c, per)
        self.stats["wages"] += spent
        self.fin(n, "wages", spent)
        self.fin(n, "unpaid", max(0.0, need - spent))

    def fin(self, n, key, v):
        """国ごとの財政の記録（累計）。税収・給料・未払い・必要額・発行・国内の取引額。"""
        f = n.setdefault("fin", {"tax": 0.0, "wages": 0.0, "unpaid": 0.0, "need": 0.0, "minted": 0.0, "turnover": 0.0})
        f[key] += float(v)

    def _fiscal_reward(self, n) -> tuple[float, dict]:
        """その国だけの期間の成績。他国の好況は入らない（国の記録・国民・自国通貨だけを見る）。"""
        s, c = self.sim, self.cur[n["cur"]]
        mem = s.nations.members(n)
        f = dict(n.get("fin", {}))
        last = n.get("fin_last") or {k: 0.0 for k in f}
        d = {k: f.get(k, 0.0) - last.get(k, 0.0) for k in f}
        idx = max(1e-9, c["index"])
        real = d.get("turnover", 0.0) / idx                       # 物価で割った実質の取引額
        prev_real = n.get("real_last", real)
        growth = float(np.clip((real - prev_real) / max(1.0, prev_real), -1, 1))
        fed = float((s.hunger[mem] < 50).mean()) if mem.size else 0.0
        infl = c["index"] / c["hist"][-4] - 1 if len(c["hist"]) >= 4 else 0.0
        unpaid = d.get("unpaid", 0.0) / max(1e-9, d.get("need", 0.0)) if d.get("need", 0.0) > 0 else 0.0
        reserve = min(1.0, self.bal(("t", n), n["cur"]) / max(1e-9, d.get("need", 0.0) or 1.0))  # 国庫が何回分の給料に足りるか
        reward = growth + (fed - n.get("fed_last", fed)) + 0.3 * reserve - 0.7 * unpaid - 5 * infl * infl - n["unrest"]
        rec = {"t_h": round(s.t / 3600, 1), "方針": n["fiscal"], "税収": round(d.get("tax", 0.0), 2), "給料": round(d.get("wages", 0.0), 2),
               "未払い": round(d.get("unpaid", 0.0), 2), "発行": round(d.get("minted", 0.0), 2), "実質取引": round(real, 2),
               "食べられている": round(fed, 3), "物価上昇": round(infl, 4), "成績": round(reward, 3)}
        return reward, {"fin": f, "real": real, "fed": fed, "rec": rec}

    def _apply_fiscal(self, n, pick):
        n["fiscal"] = pick
        if pick == "減税":
            n["tax"] = max(0.02, n["tax"] - 0.03)
        elif pick == "増税":
            n["tax"] = min(0.4, n["tax"] + 0.03)
        elif pick == "緊縮":  # 支出を実際に減らす（給料の水準と福祉）
            n["wage_mult"] = max(0.4, n.get("wage_mult", 1.0) * 0.85)
            n["welfare"] = max(0.05, n["welfare"] - 0.05)
        elif pick == "据え置き":
            n["wage_mult"] = min(1.0, n.get("wage_mult", 1.0) + 0.05)
            n["welfare"] = min(0.6, n["welfare"] + 0.02)

    def _fiscal_ai(self, n):
        """経済政策を、その国の期間の成績（実質取引・暮らし・国庫・未払い・物価・不満）から学ぶ。隣国の税率も参考にする。"""
        s = self.sim
        reward, now = self._fiscal_reward(n)
        if n.get("fin_last") is not None:
            n["fv"][n["fiscal"]] += 0.3 * (reward - n["fv"][n["fiscal"]])
            n["freward"] = reward
            n["fin_hist"] = (n.get("fin_hist", []) + [now["rec"]])[-30:]
        n["fin_last"], n["real_last"], n["fed_last"] = now["fin"], now["real"], now["fed"]
        pick = str(s.rng.choice(FISCAL)) if s.rng.random() < 0.15 else max(FISCAL, key=lambda f: n["fv"][f])
        self._apply_fiscal(n, pick)
        for m in s.nations.neighbors(n):
            if m.get("cur") is not None and m.get("freward", -9) > n.get("freward", -9) + 0.2 and s.rng.random() < 0.2:
                n["tax"] = m["tax"]
                self.stats["fiscal_imitations"] += 1
                s.event(f"{n['name']}が{m['name']}の税制を参考にした（税率 {m['tax']:.2f}）", nation=n["id"])
                break

    # ---------- 検算（資産・負債・物資の収支） ----------
    def audit(self) -> dict:
        """ずれ（0 なら正しい）を返す。お金・預金・貸出・物資のどれも、どこからも湧かない・消えないことを確かめる。"""
        s, sl, L, F = self.sim, self.sim.settle.list, self.log.stats, self.firms
        out = {}
        for c in self.cur:  # お金: 発行 − 回収 = 全員の持ち分
            out[f"money_{c['id']}"] = (c["minted"] - c["burned"]) - self.money_total(c["id"])
        deps = sum(sum(b["deposits"].values()) for b in F.banks)
        out["deposits"] = deps - float(s.deposit[: s.n].sum())      # 銀行の預金台帳 = 人の預金
        out["loans_to_closed"] = float(sum(l["principal"] for b in F.banks for l in b["loans"] if not F.companies[l["company"]]["alive"]))
        for g in ("food", "wood", "tools"):   # 輸送: 積んだ = 着いた + 失った + 奪われた + 輸送中
            out[f"ship_{g}"] = L[f"shipped_{g}"] - L[f"arrived_{g}"] - L[f"lost_{g}"] - L[f"seized_{g}"] - self.log.in_transit(g)
        st_ = s.settle.stats
        food = sum(x["store"] for x in sl)
        out["food"] = food - (st_["stored"] + L["arrived_food"] - st_["shared"] - st_.get("spoiled", 0.0) - L["shipped_food"])
        wood = sum(x["wood"] for x in sl)
        out["wood"] = wood - (st_["wood_cut"] + s.inheritance.stats.get("ruin_materials", 0.0) - st_["wood_used"] - self.stats["wood_to_tools"] - L["road_wood"] - L["warehouse_wood"]
                              - s.tech.stats.get("school_wood", 0.0) - s.equipment.stats["equip_wood"] - s.equipment.stats["repair_wood"]
                              - s.ocean.stats["port_wood"] - s.ocean.stats["ship_wood"]
                              - s.underground.stats["support_wood"] - s.underground.stats["upkeep_wood"] - s.underground.stats["entrance_wood"] - s.transport.wood_used()
                              - L["shipped_wood"] + L["arrived_wood"])
        tools = sum(x.get("tools", 0.0) for x in sl)
        out["tools"] = tools - (self.stats["tools_made"] - self.stats["tools_worn"] - L["shipped_tools"] + L["arrived_tools"])
        out["negative_cash"] = float(min(0.0, s.cash[: s.n].min() if s.n else 0.0))
        out.update(s.magic.audit())   # 魔力・鉱物の収支
        out.update(s.ecology.audit())  # 動物（野生＋家畜）
        out.update(s.monsters.audit())  # 魔物の数
        out.update(s.equipment.audit())  # 装備の数・同じ品を 2 人が持っていないか
        out.update(s.dungeons.audit())   # ダンジョンの魔物・鉱石・魔石
        out.update(s.religion.audit())   # 信仰の量
        out.update(s.ocean.audit())      # 魚・船
        out.update(s.underground.audit())   # 地下の体積
        fs = F.stats  # 未収金: 発生 = 払った + 貸倒れ + 残り
        out["receivables"] = fs.get("receivable_new", 0.0) - fs.get("receivable_paid", 0.0) - fs.get("receivable_lost", 0.0) - F.receivables()
        if getattr(s, "finance", None) is not None:
            out.update(s.finance.audit())  # 借り: 発生 = 返した + 貸倒れ + 減額 + 残り
        return out

    def audit_scale(self) -> dict:
        """各検算の「総量」（ずれを総量に対する割合で見るため。小数の丸め誤差と本当のずれを区別する）。"""
        s, L = self.sim, self.log.stats
        sc = {f"money_{c['id']}": max(1.0, c["minted"]) for c in self.cur}
        sc["receivables"] = max(1.0, self.firms.stats.get("receivable_new", 0.0))
        if getattr(s, "finance", None) is not None:
            sc.update(s.finance.audit_scale())
        sc.update(s.magic.audit_scale())
        sc.update(s.ecology.audit_scale())
        sc["monsters"] = 1.0
        sc["items"] = 1.0
        sc["double_held"] = 1.0
        sc["faith"] = max(1.0, s.religion.stats["prayer_total"])
        sc.update(s.ocean.audit_scale())
        sc.update(s.underground.audit_scale())
        sc["cult"] = max(1.0, s.legends.stats["cult_total"])
        sc["faith_dup"] = 1.0
        sc.update(dungeon_monsters=1.0, dungeon_ore=max(1.0, s.dungeons.stats["ore_total"]),
                  dungeon_stone=max(1.0, s.dungeons.stats["stone_total"]), stone_held=max(1.0, s.dungeons.stats["stone_total"]))
        sc.update(food=max(1.0, s.settle.stats["stored"] + L["arrived_food"]),
                  wood=max(1.0, s.settle.stats["wood_cut"] + L["arrived_wood"]),
                  tools=max(1.0, self.stats["tools_made"] + L["arrived_tools"]))
        for g in ("food", "wood", "tools"):
            sc[f"ship_{g}"] = max(1.0, L[f"shipped_{g}"])
        return sc

    def audit_ok(self, rel: float = 1e-6) -> dict:
        """総量の 100 万分の 1 を超えるずれだけを返す（空なら正しい）。"""
        a, sc = self.audit(), self.audit_scale()
        return {k: v for k, v in a.items() if abs(v) > rel * sc.get(k, 1.0) + 1e-9}

    # ---------- 記録 ----------
    def food_flow(self) -> dict:
        """倉の食料の出入り（Issue #14）: 収穫・食べた・出荷・入荷・傷んだ・今の在庫・在庫が何回分（10分単位）の消費か。"""
        s, L, st_ = self.sim, self.log.stats, self.sim.settle.stats
        live = [x for x in s.settle.list if x["alive"]]
        stock = sum(x["store"] for x in live)
        use = sum(x.get("use_ema", 0.0) for x in live)
        return {"収穫": round(st_["stored"]), "食べた": round(st_["shared"]), "出荷": round(L["shipped_food"]),
                "入荷": round(L["arrived_food"]), "傷んだ": round(st_.get("spoiled", 0.0)), "在庫": round(stock),
                "必要な備蓄": round(sum(x.get("target", 0.0) for x in live)),
                "在庫は何回分の消費か": round(stock / use, 1) if use > 0 else None,
                "傷んだ割合": round(st_.get("spoiled", 0.0) / max(1.0, st_["stored"]), 3)}

    def gini(self, ids) -> float:
        s = self.sim
        w = np.sort(s.cash[ids] + s.deposit[ids])
        if w.size == 0 or w.sum() <= 0:
            return 0.0
        k = np.arange(1, w.size + 1)
        return float((2 * (k * w).sum() / (w.size * w.sum())) - (w.size + 1) / w.size)

    def summary(self) -> dict:
        s, sl = self.sim, self.sim.settle.list
        ids = np.nonzero(s.alive[: s.n] & (s.cur[: s.n] >= 0))[0]   # お金を使っている人の中の格差
        stage = {}
        for st in sl:
            if st["alive"]:
                k = ECON_NAMES[min(3, st.get("econ", 0))]
                stage[k] = stage.get(k, 0) + 1
        out = {"段階": stage, "通貨": len(self.cur), "格差(ジニ)": round(self.gini(ids), 3),
               "物価": {c["name"]: round(c["index"], 2) for c in self.cur if c["index"] and any(
                   st["alive"] and st.get("cur") == c["id"] for st in sl)},
               "税率": {n["name"]: round(n["tax"], 2) for n in s.nations.list if n["alive"] and n.get("cur") is not None},
               "物流": self.log.summary(), "倉の内訳": self.food_flow()}
        out.update(self.firms.summary())
        return out
