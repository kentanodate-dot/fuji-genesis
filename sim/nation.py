"""国家形成・政治・外交・国家運営AI（Issue #2、SPEC: 国家・政治体制・国家間外交・AIの学習）。

集落 → 村（30人）→ 国家（60人・長がいる・暮らしが安定）。約 3 年（120 ティック）ごとにまとめて処理する。LLM は使わない。

政治体制: 「選び方（世襲・選挙・実力・合議）× 権力の集中 × 国民の参加」の組合せ。名前は組合せから決まり、
  既存の型に当てはまらない組合せは「独自体制」として記録する（AI による新しい体制の発案）。体制に固定の強弱はない
政権交代: 指導者の死（継承）・平和的な改革・クーデター・革命・分離独立・平和的合併。国家 ID・指導者・体制の履歴を残す
外交: 近くの国同士だけ（総当たりしない）。信用・不可侵・交易・同盟・属国・裏切り・共同戦線・難民・合併・戦争と講和
国家運営AI: 方針（開拓・研究・軍備・内政）を、結果（人口・食料・不満・領土）から学ぶ。うまくいっている隣国の体制を真似る
戦争: 暫定の集団計算（兵力 = 大人の戦闘能力・レベル・士気）。個体単位の戦闘（#2 B〜E）は後の段階で置き換える
"""
from __future__ import annotations

import numpy as np

from . import growth as G

NATION_TICKS = 120          # 約 3.3 年ごと
VILLAGE_POP = 30
NATION_POP = 60
NEIGHBOR_DIST = 120         # 首都同士がこの距離以内なら外交の相手
MAX_PARTNERS = 8            # 毎回必ず見る近い国の数（戦争中・属国・条約のある相手は別に必ず含む）
EXTRA_PARTNERS = 4          # それより遠い（範囲内の）国から毎回くじで選ぶ数。順番に全員と関われる（固定の上限にしない）
POLICIES = ["開拓", "研究", "軍備", "内政"]
SELECTS = ["世襲", "選挙", "実力", "合議"]
LEGIT_CAP = {"世襲": 0.9, "選挙": 0.9, "合議": 0.8, "実力": 0.5}
SYLL = list("アカサタナハマヤラワルガザダバリオノストミレクエ")


def gov_name(g: dict) -> tuple[str, bool]:
    """体制の組合せから名前を決める。既存の型に無い組合せは独自体制（True）。"""
    sel, p, v = g["select"], g["power"], g["voice"]
    if sel == "世襲" and p >= 0.6:
        return "王政", False
    if sel == "選挙" and v >= 0.5:
        return "民主制", False
    if sel == "実力" and p >= 0.7:
        return "独裁", False
    if sel == "合議" and v < 0.5:
        return "貴族寡頭制", False
    if sel == "合議":
        return "長老合議制", False
    if sel == "世襲" and p < 0.6 and v >= 0.5:
        return "立憲君主制", False
    return f"独自体制（{sel}・権力{p:.1f}・参加{v:.1f}）", True


class Nations:
    def __init__(self, sim):
        self.sim = sim
        self.list: list[dict] = []
        self.rel: dict[tuple[int, int], dict] = {}
        self.active: set[tuple[int, int]] = set()   # 戦争中・属国の組だけの索引（履歴全体を毎回走査しない）
        self.stats = {"villages": 0, "nations_founded": 0, "nations_fallen": 0, "successions": 0, "reforms": 0, "coups": 0,
                      "revolutions": 0, "secessions": 0, "mergers": 0, "joins": 0, "treaties": 0, "betrayals": 0, "wars": 0,
                      "peaces": 0, "captures": 0, "vassals": 0, "deaths_war": 0, "refugees": 0, "refugees_refused": 0,
                      "imitations": 0, "novel_govs": 0, "trade_food": 0.0, "tribute_food": 0.0, "joint_fronts": 0, "unifications": 0}

    # ---------- 共通 ----------
    def ev(self, text, nation=None, **kw):
        self.sim.event(text, nation=nation, **kw)

    def sts(self, n):
        sl = self.sim.settle.list
        return [sl[i] for i in n["settlements"] if sl[i]["alive"]]

    def members(self, n):
        s = self.sim
        ids = [st["id"] for st in self.sts(n)]
        if not ids:
            return np.zeros(0, int)
        return np.nonzero(np.isin(self.sim.settle.home[: s.n], ids) & s.alive[: s.n])[0]

    def capital(self, n):
        sl = self.sim.settle.list
        c = sl[n["capital"]]
        if not c["alive"] or c.get("nation") != n["id"]:
            live = self.sts(n)
            if not live:
                return None
            c = max(live, key=lambda st: st["peak"])
            n["capital"] = c["id"]
        return c

    def key(self, a, b):
        k = (min(a, b), max(a, b))
        if k not in self.rel:
            self.rel[k] = {"k": k, "trust": 0.0, "treaty": None, "war": False, "weary": 0.0, "vassal": None, "since": self.sim.t}
        return self.rel[k]

    # ---------- 毎回の処理 ----------
    def step(self, tick: int):
        if tick % NATION_TICKS or tick == 0:
            return
        s = self.sim
        h = self.sim.settle.home[: s.n][s.alive[: s.n]]
        counts = np.bincount(h[h >= 0], minlength=len(self.sim.settle.list))  # 無所属(-1)は数えない
        self._villages(counts)
        self._found(counts)
        self._join(counts)
        for n in self.list:
            if n["alive"]:
                self._govern(n)
        alive = [n for n in self.list if n["alive"]]
        info = getattr(self.sim, "info", None)
        for a, b in self._pairs(alive):
            if info is not None:
                ab, ba = info.nation_knows(a, b), info.nation_knows(b, a)
                if not (ab or ba):
                    continue                                # 知らない国とは外交も戦争もしない（情報伝達）
                if not (ab and ba):
                    info.envoy(a, b) if ab else info.envoy(b, a)   # 片方だけが知っている: まず使者が伝える（接触）
                    continue
            if a["alive"] and b["alive"]:
                self._diplomacy(a, b)
        self._unification(alive)

    def _pairs(self, alive):
        """外交の相手の組: 首都を格子に分けて近い組だけ＋戦争中・属国の組（国が増えても総当たりしない）。"""
        cell: dict[tuple[int, int], list[tuple[dict, dict]]] = {}
        for n in alive:
            c = self.capital(n)
            if c is not None:
                cell.setdefault((c["x"] // NEIGHBOR_DIST, c["y"] // NEIGHBOR_DIST), []).append((n, c))
        seen = set()
        for (cx, cy), ns in cell.items():
            near = [m for dx in (-1, 0, 1) for dy in (-1, 0, 1) for m in cell.get((cx + dx, cy + dy), [])]
            for a, ca in ns:
                # 本当に距離以内の国のうち、近い順に MAX_PARTNERS か国まで（密集しても組の数は国の数に比例）
                d = [(abs(ca["x"] - cb["x"]) + abs(ca["y"] - cb["y"]), b["id"]) for b, cb in near if b is not a]
                d = sorted(x for x in d if x[0] <= NEIGHBOR_DIST)
                pick = d[:MAX_PARTNERS]
                rest = d[MAX_PARTNERS:]
                if rest:
                    idx = self.sim.rng.choice(len(rest), min(EXTRA_PARTNERS, len(rest)), replace=False)
                    pick += [rest[int(i)] for i in idx]
                seen.update((min(a["id"], bid), max(a["id"], bid)) for _, bid in pick)
        live = {n["id"] for n in alive}
        seen |= {k for k in self.active if k[0] in live and k[1] in live}   # 戦争中・属国・条約のある相手は必ず
        self.stats["pairs_checked"] = self.stats.get("pairs_checked", 0) + len(seen)
        return [(self.list[a], self.list[b]) for a, b in sorted(seen)]

    # ---------- 村と建国 ----------
    def _villages(self, counts):
        for st in self.sim.settle.list:
            if st["alive"] and st.get("rank") is None and counts[st["id"]] >= VILLAGE_POP:
                st["rank"] = "村"
                self.stats["villages"] += 1
                self.ev(f"{st['name']}が村になった（{int(counts[st['id']])}人）", settlement=st["id"])

    def _found(self, counts):
        s = self.sim
        for st in self.sim.settle.list:
            if not st["alive"] or st.get("nation", -1) >= 0 or counts[st["id"]] < NATION_POP or st["happy"] < 0.5:
                continue
            mem = np.nonzero((self.sim.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            lead = mem[(s.job[mem] == G.J_LEADER) & s.adults(mem)]
            if lead.size == 0:
                continue
            self._new_nation(st, int(lead[0]), mem)

    def _new_nation(self, st, leader, mem, parent=None):
        s = self.sim
        nid = len(self.list)
        base = "".join(s.rng.choice(SYLL, int(s.rng.integers(2, 4))))
        g = self._first_gov(leader)
        name, novel = gov_name(g)
        n = {"id": nid, "name": f"{base}国", "founder": leader, "leader": leader, "gov": g, "gov_name": name,
             "settlements": [st["id"]], "capital": st["id"], "founded_t": s.t, "alive": True, "legit": 0.6, "unrest": 0.0,
             "policy": "内政", "pv": {p: 0.0 for p in POLICIES}, "last": None, "parent": parent, "merged_into": None,
             "overlord": None, "gov_history": [(s.t, name)], "leaders": [(s.t, leader)], "growth": 0.0,
             "secret": bool(s.bravery[leader] > 0.75)}   # 技術秘匿の方針（好戦的な建国者ほど）
        self.list.append(n)
        st["nation"], st["policy"] = nid, n["policy"]
        self.stats["nations_founded"] += 1
        self.stats["novel_govs"] += int(novel)
        s.gain(np.array([leader]), G.F_POLITICS, 5.0)
        self.ev(f"{n['name']}が建国された（建国者 {self.sim.nm(leader)}・{name}・{mem.size}人）", nation=nid, settlement=st["id"], person=leader)
        return n

    def _first_gov(self, leader):
        """最初の体制: 建国者の性格で選び方の重みが変わる（決め打ちにしない）。"""
        s = self.sim
        b, so = float(s.bravery[leader]), float(s.social[leader])
        w = np.array([1.0, 0.4 + so, 0.3 + b, 0.4 + so * 0.6])  # 世襲・選挙・実力・合議
        sel = SELECTS[int(s.rng.choice(4, p=w / w.sum()))]
        return {"select": sel, "power": round(float(np.clip(0.3 + b * 0.4 + s.rng.normal(0, 0.15), 0.1, 1)), 1),
                "voice": round(float(np.clip(0.2 + so * 0.6 + s.rng.normal(0, 0.15), 0, 1)), 1)}

    def _join(self, counts):
        """国に入っていない近くの集落が、平和的に国へ加わるかを決める。"""
        sl = self.sim.settle.list
        s = self.sim
        for st in sl:
            if not st["alive"] or st.get("nation", -1) >= 0:
                continue
            best, bd = None, 1e9
            for n in self.list:
                c = self.capital(n) if n["alive"] else None
                if c is None or s.comp[c["y"], c["x"]] != s.comp[st["y"], st["x"]]:
                    continue
                d = abs(c["x"] - st["x"]) + abs(c["y"] - st["y"])
                if d < 45 and d < bd:
                    best, bd = n, d
            if best is None:
                continue
            npop = self.members(best).size
            p = 0.25 * min(1.0, npop / max(1.0, 3 * counts[st["id"]])) * (1.2 - best["unrest"])
            if s.rng.random() < p:
                self._attach(best, st)
                self.stats["joins"] += 1
                self.ev(f"{st['name']}が{best['name']}に加わった", nation=best["id"], settlement=st["id"])

    def _attach(self, n, st):
        old = st.get("nation", -1)
        if old >= 0 and st["id"] in self.list[old]["settlements"]:
            self.list[old]["settlements"].remove(st["id"])
        st["nation"], st["policy"] = n["id"], n["policy"]
        n["settlements"].append(st["id"])

    # ---------- 国内政治 ----------
    def _govern(self, n):
        s = self.sim
        if self.capital(n) is None:
            return self._fall(n, "最後の集落を失って")
        mem = self.members(n)
        adults = mem[s.adults(mem)]
        if adults.size == 0:
            return self._fall(n, "国民がいなくなって")
        if not s.alive[n["leader"]] or self.sim.settle.home[n["leader"]] not in n["settlements"]:
            self._succession(n, adults)
        fed = float((s.hunger[mem] < 50).mean())
        happy = float(np.mean([st["happy"] for st in self.sts(n)]))
        g = n["gov"]
        war = any(self.rel[k]["war"] for k in self.active if n["id"] in k)
        skill = min(1.0, float(s.ability[n["leader"], G.F_POLITICS]) / 40)  # 指導者の政治の能力
        size = min(0.3, 0.04 * (len(self.sts(n)) - 1))                        # 国が大きいほど治めにくい
        target = ((1 - fed) * 0.6 + (1 - happy) * 0.5 + g["power"] * (1 - g["voice"]) * 0.5 + (1 - skill) * 0.25
                  + size - n["legit"] * 0.3 + (0.15 if war else 0) + float(s.rng.normal(0, 0.05)))
        n["unrest"] = float(np.clip(0.8 * n["unrest"] + 0.2 * target, 0, 1))
        cap = LEGIT_CAP[g["select"]]  # 力で就いた政権は正統性が高くなりにくい
        n["legit"] = float(np.clip(n["legit"] + (0.02 if fed > 0.6 else -0.02) - 0.05 * n["unrest"], 0, cap))
        s.gain(np.array([n["leader"]]), G.F_POLITICS, 1.0)
        self._policy(n, mem, fed)
        self._politics(n, adults)
        if n["alive"]:
            self._secession(n)

    def _succession(self, n, adults):
        s = self.sim
        g = n["gov"]
        sel, old = g["select"], n["leader"]
        heirs = adults[(s.mother[adults] == old) | (s.father[adults] == old)] if sel == "世襲" else np.zeros(0, int)
        if heirs.size:
            new, how = int(heirs[np.argmax(s.ability[heirs, G.F_POLITICS] + s.rng.random(heirs.size))]), "世襲で子が継いだ"
        elif sel == "選挙":
            votes = s.social[adults] + s.ability[adults, G.F_POLITICS] / 50 + s.rng.random(adults.size) * 0.5
            new, how = int(adults[np.argmax(votes)]), "選挙で選ばれた"
        elif sel == "実力":
            new, how = int(adults[np.argmax(s.ability[adults, G.F_COMBAT] + s.ability[adults, G.F_LEAD] + s.rng.random(adults.size))]), "実力で就いた"
        else:
            sc = s.ability[adults, G.F_POLITICS] + s.ability[adults, G.F_LEAD] + s.age[adults] / 3600 + s.rng.random(adults.size)
            new, how = int(adults[np.argmax(sc)]), "合議で選ばれた" if sel == "合議" else "継ぐ子がなく有力者が就いた"
            if sel == "世襲":
                n["legit"] *= 0.7
        n["leader"] = new
        n["leaders"].append((s.t, new))
        self.stats["successions"] += 1
        self.ev(f"{n['name']}の新しい指導者 {self.sim.nm(new)}（{how}）", nation=n["id"], person=new)

    def _set_gov(self, n, g, why, leader=None):
        s = self.sim
        name, novel = gov_name(g)
        n["gov"] = g
        if leader is not None:
            n["leader"] = leader
            n["leaders"].append((s.t, leader))
        if name != n["gov_name"]:
            n["gov_name"] = name
            n["gov_history"].append((s.t, name))
            self.stats["novel_govs"] += int(novel)
        self.ev(f"{n['name']}で{why}（{name}）", nation=n["id"], person=leader)

    def _politics(self, n, adults):
        """改革・クーデター・革命・他国の真似。体制の優劣は固定しない（不満と正統性で決まる）。"""
        s, g, u, r = self.sim, n["gov"], n["unrest"], self.sim.rng.random()
        if u > 0.55 and g["voice"] < 0.5 and r < 0.3:
            pop = adults[np.argmax(s.social[adults] + s.ability[adults, G.F_POLITICS] / 50 + s.rng.random(adults.size) * 0.3)]
            ng = {"select": str(s.rng.choice(["選挙", "合議"])), "power": round(max(0.2, g["power"] - 0.3), 1), "voice": round(min(1.0, g["voice"] + 0.4), 1)}
            self.stats["revolutions"] += 1
            n["unrest"], n["legit"] = 0.2, 0.5
            return self._set_gov(n, ng, "革命が起きた", int(pop))
        brave = adults[(s.bravery[adults] > 0.8) & (adults != n["leader"])]
        if u > 0.45 and g["power"] >= 0.5 and brave.size and r < 0.15:
            usurper = int(brave[np.argmax(s.ability[brave, G.F_COMBAT] + s.desire[brave, 1] * 30 + s.rng.random(brave.size))])   # 支配欲の強い人
            self.stats["coups"] += 1
            n["legit"] = 0.3
            return self._set_gov(n, {"select": "実力", "power": 0.8, "voice": round(max(0.0, g["voice"] - 0.2), 1)}, "クーデターが起きた", usurper)
        if 0.3 < u <= 0.55 and r < 0.08:
            ng = dict(g)
            ng["power"] = round(float(np.clip(g["power"] + s.rng.choice([-0.2, 0.2]), 0.1, 1)), 1)
            ng["voice"] = round(float(np.clip(g["voice"] + s.rng.choice([-0.1, 0.2]), 0, 1)), 1)
            if s.rng.random() < 0.3:
                ng["select"] = str(s.rng.choice(SELECTS))
            self.stats["reforms"] += 1
            n["unrest"] *= 0.7
            return self._set_gov(n, ng, "政治改革が行われた")
        self._imitate(n)

    def _imitate(self, n):
        """不満が高い国は、うまくいっている隣国の体制を真似る（他国の成功した制度の模倣）。"""
        if n["unrest"] < 0.35 or self.sim.rng.random() > 0.1:
            return
        best = None
        for m in self.neighbors(n):
            if m["gov_name"] != n["gov_name"] and m["unrest"] < n["unrest"] - 0.15 and m["growth"] > n["growth"]:
                best = m if best is None or m["growth"] > best["growth"] else best
        if best:
            self.stats["imitations"] += 1
            self._set_gov(n, dict(best["gov"]), f"{best['name']}の体制を手本に改めた")

    def _secession(self, n):
        """首都から遠く、暮らしの悪い集落が独立する（分裂・独立）。"""
        s = self.sim
        cap = self.capital(n)
        for st in self.sts(n):
            if st["id"] == cap["id"]:
                continue
            far = abs(st["x"] - cap["x"]) + abs(st["y"] - cap["y"]) > 30
            if far and st["happy"] < 0.5 and n["unrest"] > 0.4 and s.rng.random() < 0.15:
                mem = np.nonzero((self.sim.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
                ad = mem[s.adults(mem)]
                if ad.size < 10:
                    continue
                n["settlements"].remove(st["id"])
                st["nation"] = -1
                lead = int(ad[np.argmax(s.ability[ad, G.F_LEAD] + s.bravery[ad])])
                child = self._new_nation(st, lead, mem, parent=n["id"])
                self.key(n["id"], child["id"])["trust"] = -0.4
                self.stats["secessions"] += 1
                self.ev(f"{st['name']}が{n['name']}から独立し{child['name']}となった", nation=child["id"], settlement=st["id"])
                return

    # ---------- 国家運営AI（方針の学習） ----------
    def _policy(self, n, mem, fed):
        s = self.sim
        terr = sum(st["radius"] for st in self.sts(n))
        now = (mem.size, fed, n["unrest"], terr)
        if n["last"] is not None:
            p0, f0, u0, t0 = n["last"]
            n["growth"] = (now[0] - p0) / max(1, p0)
            reward = n["growth"] * 2 + (fed - f0) + (u0 - n["unrest"]) + (terr - t0) / max(1, t0)
            n["pv"][n["policy"]] += 0.3 * (reward - n["pv"][n["policy"]])
        n["last"] = now
        aggr = self.aggr(n)
        prior = {"開拓": 0.02, "研究": 0.02, "軍備": 0.05 * aggr, "内政": 0.05 * n["unrest"]}
        if s.rng.random() < 0.15:  # まだ試していない方針も試す
            pick = str(s.rng.choice(POLICIES))
        else:
            pick = max(POLICIES, key=lambda p: n["pv"][p] + prior[p])
        n["policy"] = pick
        for st in self.sts(n):
            st["policy"] = pick
            if pick == "内政":
                st["happy"] = min(1.0, st["happy"] + 0.03)
        if pick == "内政":
            n["unrest"] *= 0.9

    def aggr(self, n):
        s = self.sim
        l = n["leader"]
        return float(s.bravery[l] * (1.2 - s.social[l]))

    # ---------- 外交 ----------
    def neighbors(self, n):
        s = self.sim
        c = self.capital(n)
        out = []
        for m in self.list:
            if m is n or not m["alive"] or c is None:
                continue
            d = self.capital(m)
            if d and s.comp[c["y"], c["x"]] == s.comp[d["y"], d["x"]] and abs(c["x"] - d["x"]) + abs(c["y"] - d["y"]) <= NEIGHBOR_DIST:
                out.append(m)
        return out

    def strength(self, n):
        s = self.sim
        mem = self.members(n)
        ad = mem[s.adults(mem)]
        if ad.size == 0:
            return 0.0, ad
        lv = G.level_of(s.exp[ad, G.F_COMBAT])
        w = np.where(s.job[ad] == G.J_HUNTER, 1.0, 0.3)
        val = float(((1 + s.ability[ad, G.F_COMBAT] / 50 + lv * 0.2) * w).sum())
        from .tech import has
        cap = self.capital(n)
        gun = 1.4 if cap is not None and has(cap, 33) else 1.0     # 火薬
        orgs = getattr(s, "orgs", None)
        merc = orgs.merc_strength(n) if orgs is not None else 0.0   # 雇った傭兵団
        return (val + merc) * (1 - n["unrest"] * 0.5) * (1.3 if n["policy"] == "軍備" else 1.0) * gun, ad

    def _diplomacy(self, a, b):
        s = self.sim
        ca, cb = self.capital(a), self.capital(b)
        if ca is None or cb is None:
            return
        r = self.rel.get((min(a["id"], b["id"]), max(a["id"], b["id"])))
        if r is not None and r["war"]:  # 戦争は距離に関係なく処理する（遠い同盟国の参戦も講和まで進む）
            return self._war(a, b, r)
        if r is not None and r["vassal"] is not None:
            self._tribute(r)
        if s.comp[ca["y"], ca["x"]] != s.comp[cb["y"], cb["x"]] or abs(ca["x"] - cb["x"]) + abs(ca["y"] - cb["y"]) > NEIGHBOR_DIST:
            return  # 遠い組は関係の記録を新しく作らない（履歴を増やさない）
        r = self.key(a["id"], b["id"])
        r["trust"] = float(np.clip(r["trust"] * 0.98 + self._friction(a, b, ca, cb) + (0.02 if r["treaty"] else 0.0), -1, 1))
        if r["treaty"] in ("交易", "同盟"):
            self._trade(a, b)
        for x, y in ((a, b), (b, a)):
            if self._consider_war(x, y, r):
                return
        self._treaty(a, b, r)

    def _friction(self, a, b, ca, cb):
        """信用の変化: 体制が同じなら近づき、土地が近い・食料が足りない・好戦的な指導者だと離れる。"""
        s = self.sim
        d = abs(ca["x"] - cb["x"]) + abs(ca["y"] - cb["y"])
        v = 0.01 if a["gov_name"] == b["gov_name"] else -0.005
        v -= 0.01 * (1 - s.language.between(ca, cb))   # 言葉が通じないと信用が育ちにくい
        if d < 60:
            v -= 0.02 * (60 - d) / 60  # 国境が近いと土地を争う
        for n in (a, b):
            mem = self.members(n)
            if mem.size and float((s.hunger[mem] >= 50).mean()) > 0.3:
                v -= 0.01
            v -= 0.01 * max(0.0, self.aggr(n) - 0.4)
        return v + float(s.rng.normal(0, 0.02))

    def _treaty(self, a, b, r):
        s, t, rnd = self.sim, r["trust"], self.sim.rng.random()
        pa, pb = self.members(a).size, self.members(b).size
        if t > 0.7 and min(pa, pb) < 0.4 * max(pa, pb) and rnd < 0.1:
            big, small = (a, b) if pa >= pb else (b, a)
            return self._merge(big, small)
        nxt = {None: ("不可侵", 0.1), "不可侵": ("交易", 0.35), "交易": ("同盟", 0.6)}.get(r["treaty"])
        if nxt and t > nxt[1] and rnd < 0.15:
            r["treaty"] = nxt[0]
            self._mark(r)
            r["trust"] = min(1.0, t + 0.05)
            self.stats["treaties"] += 1
            self.ev(f"{a['name']}と{b['name']}が{nxt[0]}を結んだ", nation=a["id"], other=b["id"])
        elif r["treaty"] is None and rnd < 0.05:
            r["trust"] += 0.1  # 使者の往来

    def _trade(self, a, b):
        self.sim.tech.treaty_spread(a, b)   # 交易・同盟のある国同士で技術が伝わる
        """交易: 倉に余裕がある国から足りない国へ食料が流れる（信用が上がる）。"""
        ca, cb = self.capital(a), self.capital(b)
        rich, poor = (ca, cb) if ca["store"] > cb["store"] else (cb, ca)
        amt = (rich["store"] - poor["store"]) * 0.1
        if amt > 1:
            rich["store"] -= amt
            poor["store"] += amt
            self.stats["trade_food"] += amt
            self.key(a["id"], b["id"])["trust"] = min(1.0, self.key(a["id"], b["id"])["trust"] + 0.01)

    def _tribute(self, r):
        lord, vas = self.list[r["vassal"][0]], self.list[r["vassal"][1]]
        cl, cv = self.capital(lord), self.capital(vas)
        if cl and cv and cv["store"] > 0:
            amt = cv["store"] * 0.1
            cv["store"] -= amt
            cl["store"] += amt
            self.stats["tribute_food"] += amt

    def _merge(self, big, small):
        for st in list(self.sts(small)):
            self._attach(big, st)
        small["merged_into"] = big["id"]
        self.stats["mergers"] += 1
        self.ev(f"{small['name']}が{big['name']}に平和的に合併した", nation=big["id"], other=small["id"])
        self._fall(small, "合併により", quiet=True)

    def _consider_war(self, x, y, r):
        s = self.sim
        sx, _ = self.strength(x)
        sy, _ = self.strength(y)
        if sy <= 0:
            return False
        mem = self.members(x)
        hungry = float((s.hunger[mem] >= 50).mean()) if mem.size else 0.0
        cy = self.capital(y)
        want = self.aggr(x) > 0.5 and (r["trust"] < -0.1 or (hungry > 0.4 and cy["store"] > 50)) and sx / sy > 1.2
        if not want or s.rng.random() > 0.15:
            return False
        if r["treaty"] in ("不可侵", "同盟", "交易"):
            self.stats["betrayals"] += 1
            for m in self.list:  # 裏切った国は、他の国からの信用も落ちる
                if m["alive"] and m is not x:
                    self.key(x["id"], m["id"])["trust"] -= 0.2
            self.ev(f"{x['name']}が{y['name']}との{r['treaty']}を破った（裏切り）", nation=x["id"], other=y["id"])
        self._start_war(r, x["id"])
        r["trust"] = -0.6
        self.stats["wars"] += 1
        self.ev(f"{x['name']}が{y['name']}に宣戦した", nation=x["id"], other=y["id"])
        self._allies_join(x, y)
        return True

    def _start_war(self, r, attacker):
        """すべての開戦（通常の宣戦・同盟国の参戦）の入口。戦争と属国は同時に成り立たない: 開戦で属国関係を解く。"""
        if r["vassal"] is not None:
            lord = r["vassal"][0]
            self._release(r, "反乱を起こし" if attacker != lord else "支配国に攻められ")
        r.update(war=True, treaty=None, weary=0.0, since=self.sim.t, attacker=attacker)
        self._mark(r)

    def _mark(self, r):
        if r["war"] or r["vassal"] is not None or r["treaty"]:
            self.active.add(r["k"])
        else:
            self.active.discard(r["k"])

    def _allies_join(self, attacker, defender):
        """守る側の同盟国が加わる（共通の脅威への共同戦線）。"""
        for m in self.neighbors(defender):
            if m is attacker:
                continue
            rd = self.key(m["id"], defender["id"])
            ra = self.key(m["id"], attacker["id"])
            if rd["treaty"] == "同盟" and not ra["war"]:
                self._start_war(ra, m["id"])
                self.stats["joint_fronts"] += 1
                self.ev(f"{m['name']}が同盟国{defender['name']}を守るため{attacker['name']}と戦う", nation=m["id"], other=attacker["id"])

    def _war(self, a, b, r):
        """暫定の集団戦: 兵力に応じて双方に死者が出る。差が大きいと集落を奪う。疲れると講和。"""
        s = self.sim
        sa, ada = self.strength(a)
        sb, adb = self.strength(b)
        if sa <= 0 or sb <= 0:
            return self._peace(a, b, r, sa >= sb)
        ca, cb = self.capital(a), self.capital(b)
        far = s.comp[ca["y"], ca["x"]] != s.comp[cb["y"], cb["x"]] or abs(ca["x"] - cb["x"]) + abs(ca["y"] - cb["y"]) > NEIGHBOR_DIST * 1.5
        if far:  # 遠くて戦えない: 戦闘は起きず、疲れがたまって講和する
            r["weary"] += 0.15
            if r["weary"] > 0.6:
                self._peace(a, b, r, False)
            return
        # 個体戦闘: 互いに相手に近い集落から兵（実在の住民。狩人が先）を出して戦う。攻める側は a（宣戦した側）
        atk, dfn = (a, b) if r.get("attacker", a["id"]) == a["id"] else (b, a)
        front_d = min(self.sts(dfn), key=lambda x: min(abs(x["x"] - y["x"]) + abs(x["y"] - y["y"]) for y in self.sts(atk)))
        res = s.combat.battle(self._troops(atk, front_d), self._troops(dfn, front_d), (front_d["x"], front_d["y"]), "war",
                              names=(atk["name"], dfn["name"]))
        r["weary"] += 0.1 + 0.02 * sum(res["dead"])
        if res["winner"] is None:
            return
        win, lose = (atk, dfn) if res["winner"] == 0 else (dfn, atk)
        lost_w, lost_l = (res["dead"][0], res["dead"][1]) if res["winner"] == 0 else (res["dead"][1], res["dead"][0])
        ratio = (lost_l + 1) / (lost_w + 1)
        if win is atk and ratio > 1.5 and s.rng.random() < 0.5:   # 攻めた側が大きく勝てば、前線の集落を奪う
            self._capture(win, lose)
        if not lose["alive"] or self.capital(lose) is None:
            return self._peace(win, lose, r, True, conquered=True)
        if r["weary"] > 0.6 and s.rng.random() < r["weary"] - 0.4:
            self._peace(win, lose, r, ratio > 2.0)

    def _troops(self, n, near, k=40):
        """兵: 前線（near）に近い集落の大人から、狩人・戦闘の能力が高い順に最大 k 人。"""
        s = self.sim
        sts = sorted(self.sts(n), key=lambda x: abs(x["x"] - near["x"]) + abs(x["y"] - near["y"]))[:3]
        ids = np.nonzero(np.isin(s.settle.home[: s.n], [x["id"] for x in sts]) & s.alive[: s.n])[0]
        ids = ids[s.adults(ids) & (s.hp[ids] >= 50)]          # けが人（HP 50 未満）は休ませる
        if ids.size == 0:
            return []
        score = (s.job[ids] == G.J_HUNTER) * 100 + s.ability[ids, G.F_COMBAT] + s.rng.random(ids.size)
        pick = ids[np.argsort(-score)[:k]]
        orgs = getattr(s, "orgs", None)
        if orgs is not None:                                   # 雇った傭兵も実際に出陣する（兵力の計算と同じ人）
            m = orgs.mercs_of(n)
            m = m[s.adults(m) & (s.hp[m] >= 50)] if m.size else m
            if m.size:
                pick = np.unique(np.concatenate([pick, m[:k]]))
                sts = sts + [s.settle.list[int(h)] for h in np.unique(s.settle.home[m[:k]]) if s.settle.list[int(h)] not in sts]
        home = {x["id"]: x for x in sts}
        for x in sts:
            s.equipment.arm(pick[s.settle.home[pick] == x["id"]], x)   # 武器庫から装備を持たせる
        from .sim import NEED
        for x in sts:                                          # 補給: 出陣する兵の食料を集落の倉から出す。足りなければ空腹で戦う
            mine = pick[s.settle.home[pick] == x["id"]]
            need = float(NEED[s.species[mine]].sum()) * 0.5
            give = min(x["store"], need)
            x["store"] -= give
            s.settle.stats["shared"] += give
            self.stats["supply_food"] = self.stats.get("supply_food", 0.0) + give
            if give < need - 1e-9:
                s.hunger[mine] = np.maximum(s.hunger[mine], 70.0)
        return [s.combat.person(int(i), home.get(int(s.settle.home[i]))) for i in pick]

    def _capture(self, win, lose):
        s = self.sim
        cw = self.capital(win)
        live = self.sts(lose)
        if not live or cw is None:
            return
        st = min(live, key=lambda x: abs(x["x"] - cw["x"]) + abs(x["y"] - cw["y"]))
        self._refugees(lose, st, win)
        self._attach(win, st)
        st["happy"] *= 0.7
        self.stats["captures"] += 1
        self.ev(f"{win['name']}が{lose['name']}の{st['name']}を奪った", nation=win["id"], other=lose["id"], settlement=st["id"])
        if not self.sts(lose):
            self._fall(lose, f"{win['name']}に征服されて")

    def _refugees(self, lose, st, win):
        """占領された集落から一部が逃げる。受け入れるかは周りの国が決める（難民受入・拒否）。"""
        s = self.sim
        mem = np.nonzero((self.sim.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        go = mem[s.rng.random(mem.size) < 0.2 * (1 - s.bravery[mem])]
        if go.size == 0:
            return
        hosts = [m for m in self.neighbors(lose) if m is not win and not self.key(m["id"], win["id"])["war"]]
        host = hosts[int(s.rng.integers(len(hosts)))] if hosts else None
        if host and self.aggr(host) < 0.6 and self.capital(host):
            hc = self.capital(host)
            ok = s.comp[s.y[go], s.x[go]] == s.comp[hc["y"], hc["x"]]
            self.sim.settle.home[go[ok]] = hc["id"]
            s.tx[go[ok]], s.ty[go[ok]] = hc["x"], hc["y"]
            self.stats["refugees"] += int(ok.sum())
            self.ev(f"{st['name']}から{int(ok.sum())}人が{host['name']}へ逃れ、受け入れられた", nation=host["id"], settlement=st["id"])
        else:
            self.sim.settle.home[go] = -1
            self.stats["refugees_refused"] += int(go.size)
            self.ev(f"{st['name']}から{go.size}人が逃れたが、受け入れる国がなかった", nation=lose["id"], settlement=st["id"])

    def _peace(self, win, lose, r, dominant, conquered=False):
        r.update(war=False, weary=0.0, since=self.sim.t)
        r["trust"] = -0.3
        self._mark(r)
        self.stats["peaces"] += 1
        if conquered or not lose["alive"]:
            self.ev(f"{win['name']}と{lose['name']}の戦争が終わった（征服）", nation=win["id"], other=lose["id"])
            return
        if dominant and self._can_vassalize(win, lose):
            r["vassal"] = (win["id"], lose["id"])
            lose["overlord"] = win["id"]
            self._mark(r)
            self.stats["vassals"] += 1
            self.ev(f"{lose['name']}が{win['name']}の属国となって講和した", nation=win["id"], other=lose["id"])
        else:
            r["treaty"] = "不可侵"
            self._mark(r)
            self.ev(f"{win['name']}と{lose['name']}が講和し、不可侵を結んだ", nation=win["id"], other=lose["id"])

    # ---------- 滅亡・統一 ----------
    def _fall(self, n, why, quiet=False):
        if not n["alive"]:
            return
        n["alive"] = False
        n["fallen_t"] = self.sim.t
        for st in self.sts(n):
            st["nation"] = -1
        for k in [k for k in self.active if n["id"] in k]:
            self.rel[k]["war"] = False
            self.rel[k]["treaty"] = None   # 滅んだ国との条約は終わる
            self._mark(self.rel[k])
        self._release_vassals(n)
        self.stats["nations_fallen"] += 1
        if not quiet:
            self.ev(f"{n['name']}が{why}滅亡した", nation=n["id"])

    def _can_vassalize(self, lord, vas):
        """属国にできるか: すでに別の支配国がある国は不可（重複防止）、支配の連鎖が輪になる組も不可（循環防止）。"""
        if vas["overlord"] is not None or lord is vas:
            return False
        cur, seen = lord, set()
        while cur["overlord"] is not None and cur["id"] not in seen:
            seen.add(cur["id"])
            if cur["overlord"] == vas["id"]:
                return False
            cur = self.list[cur["overlord"]]
        return True

    def _release(self, r, why):
        lord, vas = self.list[r["vassal"][0]], self.list[r["vassal"][1]]
        r["vassal"] = None
        self._mark(r)
        if vas["overlord"] == lord["id"]:
            vas["overlord"] = None
        self.stats["vassal_released"] = self.stats.get("vassal_released", 0) + 1
        if vas["alive"]:
            self.ev(f"{vas['name']}が{why}{lord['name']}の属国から外れた", nation=vas["id"], other=lord["id"])

    def _release_vassals(self, n):
        """滅んだ国が関わる属国関係をすべて解く（支配国が滅べば属国は独立、属国が滅べば関係は消える）。"""
        for r in [self.rel[k] for k in list(self.active)]:
            if r["vassal"] is not None and n["id"] in r["vassal"]:
                self._release(r, "支配国の滅亡で" if r["vassal"][0] == n["id"] else "滅亡で")

    def _unification(self, alive):
        """1 つの国が、集落に住む人のほとんどを治めたら統一（ゲームは終わらない。内乱・独立は続く）。"""
        alive = [n for n in alive if n["alive"]]
        if not alive or getattr(self, "_unified", None) is not None:
            return
        s = self.sim
        settled = int((self.sim.settle.home[: s.n] >= 0)[s.alive[: s.n]].sum())
        top = max(alive, key=lambda n: self.members(n).size)
        if len(alive) == 1 and settled > 500 and self.members(top).size > 0.9 * settled:
            self._unified = top["id"]
            self.stats["unifications"] += 1
            self.ev(f"{top['name']}が世界を統一した（内乱・独立の可能性は続く）", nation=top["id"])

    # ---------- 記録 ----------
    def summary(self) -> dict:
        alive = [n for n in self.list if n["alive"]]
        govs: dict[str, int] = {}
        for n in alive:
            key = "独自体制" if n["gov_name"].startswith("独自") else n["gov_name"]
            govs[key] = govs.get(key, 0) + 1
        treaties: dict[str, int] = {}
        for k, r in self.rel.items():
            if self.list[k[0]]["alive"] and self.list[k[1]]["alive"]:
                t = "戦争中" if r["war"] else (r["treaty"] or "なし")
                treaties[t] = treaties.get(t, 0) + 1
        pops = sorted((self.members(n).size for n in alive), reverse=True)
        pol: dict[str, int] = {}
        for n in alive:
            pol[n["policy"]] = pol.get(n["policy"], 0) + 1
        return {"存続": len(alive), "滅亡": self.stats["nations_fallen"], "体制": govs, "関係": treaties, "方針": pol,
                "人口上位": pops[:5], "国民の合計": int(sum(pops))}
