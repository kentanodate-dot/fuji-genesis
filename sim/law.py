"""法律・犯罪（SPEC 採用方針 A〜H。法律変更・犯罪認定・治安・刑罰の条件と数値は未確定 → ここの値はすべて暫定）。

善悪を固定しない: 何をどれだけ重く罰するかは国の法（政治体制から決まり、体制が変われば改める）で違う。
- 国の法: 盗みの重さ・暴力の重さ・汚職への甘さ・死刑の有無。力の強い政治ほど重く、発言の強い政治ほど汚職に厳しい
- 犯罪: 動機（金銭欲・嫉妬・飢え・貧しさ）の強い大人が、まれに盗み・強盗（相手がけがをする）・殺人（嫉妬の強い相手に。死因「殺人」）をする。
  国の指導者の汚職（国庫から自分の懐へ。不満が高まり、腐敗した国には革命が起きやすくなる）
- 警察・衛兵: 国の集落の狩人が衛兵を兼ねる。衛兵が多いほど捕まりやすい。国のない集落は捕まりにくい
- 裁判・刑罰（国の法による）: 罰金（盗んだ額の 2 倍を国庫へ）・牢屋（しばらく働けない・罪を犯せない）・追放（集落を出される）・死刑（殺人で、死刑のある国だけ。死因「刑死」）
- 更生・社会復帰: 牢屋を出た人は金銭欲・嫉妬が下がる
- 盗賊団: 追放された罪人が 3 人以上集まると盗賊団（組織）になり、陸の荷を襲う（押収として記録）。闇市場は未実装（明記）
- 賞金首: 国は盗賊団の頭に賞金をかけ、冒険者が討伐する（頭は戦死、賞金は国庫から冒険者へ）
- 犯罪組織による建国: 15 人以上の盗賊団は、空いた土地に集落を作り国を名のることがある
お金はすべて既存の台帳（economy の pay）で動く。
"""
from __future__ import annotations

import numpy as np

from . import growth as G

CRIME_P = 0.002                 # 動機が最大の人が 10 分に罪を犯す確率
JAIL_S = 6 * 3600
BANDIT_MIN = 3
BANDIT_STATE = 15
BOUNTY = 20.0                   # 賞金（食料の値段 × この値）
NEAR = 6                        # 被害者は犯人の近く（このマス数以内）にいる人だけ
GANG_DIST = 30                  # 盗賊団になるのは、互いに近くにいる追放者だけ
DEATH_PENALTY_ENABLED = True    # 死刑はプロデューサー承認済み（GPT_DECISION:011-DEATH-PENALTY、2026-12-12）。国の法で有無が違う（一律ではない）


class Law:
    def __init__(self, sim):
        self.sim = sim
        self.rng = np.random.default_rng(sim.seed * 17 + 3 + 1000 * sim.season)
        self.stats = {"theft": 0, "robbery": 0, "murder": 0, "corruption": 0, "caught": 0, "fines": 0.0, "jailed": 0, "exiled": 0,
                      "executed": 0, "released": 0, "bandit_raids": 0, "bounties": 0, "law_changes": 0, "stolen": 0.0, "embezzled": 0.0,
                      "deaths_murder": 0, "deaths_executed": 0, "bandit_states": 0}

    # ---------- 国の法 ----------
    def law(self, n) -> dict:
        g = n.get("gov", {})
        key = (g.get("select"), g.get("power"), g.get("voice"))
        if n.get("law_key") != key:                              # 体制が変われば法を改める
            p, v = float(g.get("power", 0.5)), float(g.get("voice", 0.5))
            n["law"] = {"theft": round(0.3 + 0.6 * p, 2), "violence": round(0.5 + 0.5 * p, 2), "corruption_tolerance": round(max(0.0, 0.6 - v), 2),
                        "death_penalty": bool(DEATH_PENALTY_ENABLED and p >= 0.7)}
            if n.get("law_key") is not None:
                self.stats["law_changes"] += 1
                self.sim.event(f"{n['name']}が法を改めた（死刑{'あり' if n['law']['death_penalty'] else 'なし'}）", nation=n["id"])
            n["law_key"] = key
        return n["law"]

    # ---------- 毎回 ----------
    def step(self):
        s = self.sim
        n = s.n
        self._release()
        a = np.nonzero(s.alive[:n] & s.adults(np.arange(n)) & (s.jailed[:n] <= s.t) & (s.settle.home[:n] >= 0) & ~s.aboard[:n])[0]
        if a.size:
            motive = (s.desire[a, 0] * 0.5 + s.jealousy[a] * 0.3 + (s.hunger[a] > 60) * 0.3 + (s.cash[a] < 0.5) * 0.2)
            doers = a[self.rng.random(a.size) < CRIME_P * motive ** 2]
            for i in doers:
                if s.alive[i] and s.jailed[i] <= s.t:             # 同じ回に先に亡くなった・捕まった人は動かない
                    self._crime(int(i))
        self._corruption()
        self._bandits()

    def _victim(self, i):
        """被害者: 実際に近くにいる人だけ（同じ場所・地上か同じ坑道・船の上ではない）。"""
        s = self.sim
        n = s.n
        near = (np.abs(s.x[:n].astype(int) - int(s.x[i])) + np.abs(s.y[:n].astype(int) - int(s.y[i])) <= NEAR)
        mem = np.nonzero(near & s.alive[:n] & (np.arange(n) != i) & ~s.aboard[:n] & (s.ug[:n] == s.ug[i]) & (s.jailed[:n] <= s.t))[0]
        return int(mem[self.rng.integers(mem.size)]) if mem.size else None

    def _crime(self, i):
        s = self.sim
        r = self.rng.random()
        if s.revenge[i] >= 0 and s.alive[s.revenge[i]] and r < 0.05:
            kind, v = "殺人", int(s.revenge[i])                 # 復讐（家族・友を殺した相手）
        elif s.jealousy[i] > 0.7 and s.rival[i] >= 0 and s.alive[s.rival[i]] and r < 0.02:
            kind, v = "殺人", int(s.rival[i])
        else:
            v = self._victim(i)
            if v is None:
                return
            kind = "強盗" if (s.bravery[i] > 0.6 and r < 0.2) else "盗み"
        stolen = 0.0
        if kind == "殺人" and abs(int(s.x[v]) - int(s.x[i])) + abs(int(s.y[v]) - int(s.y[i])) > NEAR:
            return                                                # 相手が近くにいなければ起きない
        if kind == "殺人":
            why = "復讐" if s.revenge[i] == v else "嫉妬"
            s.alive[v] = False
            s.mark_dead(np.array([v]), 11)
            self.stats["murder"] += 1
            self.stats["deaths_murder"] += 1
            if why == "復讐":
                s.revenge[i] = -1
                self.stats["revenge"] = self.stats.get("revenge", 0) + 1
            for k in (s.spouse[v], s.friend[v]):                 # 残された家族・友は復讐を誓うことがある
                if k >= 0 and s.alive[k] and s.revenge[k] < 0 and s.bravery[k] > 0.5:
                    s.revenge[k] = i
            s.event(f"{s.nm(i)} が {s.nm(v)} を殺した（{why}）", person=i, level=2)
        else:
            if s.cur[v] >= 0 and s.cash[v] > 1e-6 and (s.cur[i] == s.cur[v] or s.cash[i] <= 1e-9):
                stolen = s.economy.pay(("p", v), ("p", i), int(s.cur[v]), float(s.cash[v]) * 0.3)
                self.stats["stolen"] += stolen
            if kind == "強盗":
                s.hp[v] = max(1.0, float(s.hp[v]) - 20.0)
                self.stats["robbery"] += 1
                s.event(f"{s.nm(i)} が {s.nm(v)} を襲って{stolen:.1f}を奪った（強盗）", person=i)
            else:
                self.stats["theft"] += 1
        s.crimes[i] += 1
        self._trial(i, kind, stolen)

    def _trial(self, i, kind, stolen):
        """捕まるか（衛兵の数）→ 国の法で裁く。国がなければ捕まりにくく、捕まれば追放。"""
        s = self.sim
        st = s.settle.list[int(s.settle.home[i])]
        nid = st.get("nation", -1)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        guards = int((s.job[mem] == G.J_HUNTER).sum())
        p = (0.2 + 0.6 * min(1.0, guards / max(1.0, 0.1 * mem.size))) if nid >= 0 else 0.1
        if self.rng.random() > p:
            return
        self.stats["caught"] += 1
        if nid < 0:
            return self._exile(i, st)
        n = s.nations.list[nid]
        L = self.law(n)
        if kind != "盗み":
            s.event(f"{n['name']}で {s.nm(i)} が{kind}の罪で裁かれた", person=i, nation=nid)
        if kind == "殺人":
            if L["death_penalty"]:
                if not s.alive[i]:
                    return                                      # 二重の刑の執行はしない
                s.alive[i] = False
                s.mark_dead(np.array([i]), 12)
                self.stats["executed"] += 1
                self.stats["deaths_executed"] += 1
                s.event(f"{n['name']}で殺人の罪で {s.nm(i)} が死刑になった（判決と執行）", person=i, nation=nid, level=2)
                return
            return self._jail(i, L["violence"] * 3)
        sev = L["violence"] if kind == "強盗" else L["theft"]
        if stolen > 0 and n.get("cur") is not None and s.cur[i] == n["cur"]:
            self.stats["fines"] += s.economy.pay(("p", i), ("t", n), n["cur"], stolen * 2)
        if sev >= 0.8 and s.crimes[i] >= 3:
            self._exile(i, st)
        elif sev >= 0.5 or kind == "強盗":
            self._jail(i, sev)

    def _jail(self, i, sev):
        s = self.sim
        s.jailed[i] = s.t + int(JAIL_S * max(0.2, sev))
        s.job[i] = G.J_NONE
        self.stats["jailed"] += 1

    def _exile(self, i, st):
        s = self.sim
        s.settle.home[i] = -1
        s.ug[i] = 0
        s.exiled[i] = True
        self.stats["exiled"] += 1

    def _release(self):
        """牢屋を出た人: 更生（金銭欲・嫉妬が下がる）。牢屋にいる人は働かない。"""
        s = self.sim
        n = s.n
        inside = np.nonzero((s.jailed[:n] > s.t) & s.alive[:n])[0]
        s.job[inside] = G.J_NONE
        out = np.nonzero((s.jailed[:n] > 0) & (s.jailed[:n] <= s.t) & s.alive[:n])[0]
        if out.size:
            s.jailed[out] = 0
            s.desire[out, 0] *= 0.8
            s.jealousy[out] *= 0.5
            self.stats["released"] += int(out.size)

    def _corruption(self):
        """汚職: 汚職に甘い国の、金銭欲の強い指導者が国庫から懐へ。国の不満が高まる。"""
        s = self.sim
        for n in s.nations.list:
            if not n["alive"] or n.get("cur") is None or self.rng.random() > 0.1:
                continue
            L = self.law(n)
            lead = int(n["leader"])
            if not s.alive[lead] or s.desire[lead, 0] < 0.6 or self.rng.random() > L["corruption_tolerance"]:
                continue
            if s.cur[lead] != n["cur"] and s.cash[lead] > 1e-9:
                continue
            got = s.economy.pay(("t", n), ("p", lead), n["cur"], n["wallet"].get(n["cur"], 0.0) * 0.02)
            if got > 0:
                self.stats["corruption"] += 1
                self.stats["embezzled"] += got
                n["unrest"] = min(1.0, n["unrest"] + 0.03)       # 腐敗は不満を高める（革命の起きやすさ）
                n["corrupt"] = n.get("corrupt", 0) + 1

    # ---------- 盗賊団・賞金首・犯罪組織の国 ----------
    def _bandits(self):
        s = self.sim
        n = s.n
        ex = np.nonzero(s.exiled[:n] & s.alive[:n] & (s.settle.home[:n] < 0) & ~s.aboard[:n])[0]
        gangs = s.orgs.alive("盗賊団")
        free = ex[~np.isin(ex, [i for o in gangs for i in o["members"]])] if gangs else ex
        if free.size >= BANDIT_MIN:
            lead = int(free[np.argmax(s.bravery[free])])
            d = np.abs(s.x[free].astype(int) - int(s.x[lead])) + np.abs(s.y[free].astype(int) - int(s.y[lead]))
            free = free[(d <= GANG_DIST) & (s.comp[s.y[free].astype(int), s.x[free].astype(int)] == s.comp[int(s.y[lead]), int(s.x[lead])])]   # 近くの追放者だけ
        if free.size >= BANDIT_MIN:
            near = min((st for st in s.settle.list if st["alive"]), key=lambda st: abs(st["x"] - s.x[lead]) + abs(st["y"] - s.y[lead]), default=None)
            if near is not None:
                s.orgs._new("盗賊団", f"{near['name']}近くの盗賊団", lead, near, free.tolist(), -1)
        for o in s.orgs.alive("盗賊団"):
            m = np.array(o["members"], int)
            m = m[s.alive[m] & (s.settle.home[m] < 0)] if m.size else m
            o["members"] = m.tolist()
            if m.size < 2:
                s.orgs._dissolve(o, "仲間がいなくなった")
                continue
            self._raid(o, m)
            self._bounty(o, m)
            if m.size >= BANDIT_STATE and self.rng.random() < 0.01:
                self._bandit_state(o, m)

    def _raid(self, o, m):
        """盗賊団が陸の荷を襲う（押収として記録。荷は失われる）。"""
        s = self.sim
        L = s.economy.log
        if not L.ships or self.rng.random() > 0.05 * min(1.0, m.size / 5):
            return
        base = s.settle.list[o["base"]]
        cand = [sh for sh in L.ships if sh.get("mode") != "船" and (sh["src"] == base["id"] or sh["dst"] == base["id"])]
        if not cand:
            return
        sh = cand[int(self.rng.integers(len(cand)))]
        L.ships = [x for x in L.ships if x is not sh]
        L.stats[f"seized_{sh['good']}"] += sh["qty"]
        sh["seized"] = True
        s.economy.firms.arrive(sh)
        self.stats["bandit_raids"] += 1
        o["history"].append((s.t, f"荷を襲った（{sh['good']} {sh['qty']:.1f}）"))
        if sh["good"] == "food":
            self._black_market(o, sh["qty"])

    def _black_market(self, o, qty):
        """闇市場（GPT_TASK:011。値は暫定）: 盗んだ食料を、近くのお金のある集落の市場に半値で売る。
        食料はその集落の倉に入り（倉に入った量として記録）、代金は盗賊団の財布へ。"""
        s = self.sim
        base = s.settle.list[o["base"]]
        buyers = [st for st in s.settle.list if st["alive"] and st.get("econ", 0) >= 2 and st.get("price")
                  and abs(st["x"] - base["x"]) + abs(st["y"] - base["y"]) <= 60]
        if not buyers:
            return
        b = buyers[int(self.rng.integers(len(buyers)))]
        price = qty * b["price"]["food"] * 0.5
        paid = s.economy.pay(("m", b), ("o", o), b["cur"], price)
        if paid <= 0:
            return
        b["store"] += qty
        s.settle.stats["stored"] += qty
        self.stats["black_market"] = self.stats.get("black_market", 0.0) + qty
        o["history"].append((s.t, f"闇市場で{b['name']}に食料 {qty:.1f} を売った"))

    def _bounty(self, o, m):
        """賞金首: 拠点の国が頭に賞金をかけ、冒険者が討伐する。"""
        s = self.sim
        base = s.settle.list[o["base"]]
        nid = base.get("nation", -1)
        if nid < 0:
            return
        n = s.nations.list[nid]
        if not n["alive"] or n.get("cur") is None:
            return
        adv = np.nonzero((s.settle.home[: s.n] == base["id"]) & s.alive[: s.n] & (s.job[: s.n] == G.J_ADVENTURER))[0]
        if adv.size == 0 or self.rng.random() > 0.05 * min(1.0, adv.size / 5):
            return
        head = int(o["leaders"][-1][1])
        if not s.alive[head]:
            return
        s.alive[head] = False
        s.mark_dead(np.array([head]), 4)
        s.nations.stats["deaths_war"] += 1                       # 討伐の戦い（戦死に数える）
        hunter = int(adv[np.argmax(s.ability[adv, G.F_COMBAT])])
        if s.cur[hunter] == n["cur"] or s.cash[hunter] <= 1e-9:
            s.economy.pay(("t", n), ("p", hunter), n["cur"], BOUNTY * s.economy.firms.unit(base))
        self.stats["bounties"] += 1
        s.event(f"冒険者 {hunter} が{o['name']}の頭 {head} を討ち、賞金を得た", person=hunter, settlement=base["id"])

    def _bandit_state(self, o, m):
        """犯罪組織による建国: 空いた土地に集落を作り、国を名のる。"""
        s = self.sim
        lead = int(o["leaders"][-1][1])
        x, y = int(s.x[lead]), int(s.y[lead])
        if not s.world.walkable[y, x] or s.world.owner[y, x] >= 0:
            return
        st = s.settle.found_at(x, y, m, why="盗賊団が根城を築いた")
        if st is None:
            return
        s.exiled[m] = False
        child = s.nations._new_nation(st, lead, m)
        o["state"] = child["id"]
        self.stats["bandit_states"] += 1
        s.event(f"{o['name']}が根城に{child['name']}を建てた", nation=child["id"], org=o["id"], level=2)

    def summary(self) -> dict:
        st = self.stats
        return {"盗み": st["theft"], "強盗": st["robbery"], "殺人": st["murder"], "汚職": st["corruption"], "捕まった": st["caught"],
                "牢屋": st["jailed"], "追放": st["exiled"], "死刑": st["executed"], "更生": st["released"], "盗賊の襲撃": st["bandit_raids"],
                "賞金首の討伐": st["bounties"], "法の改正": st["law_changes"], "盗賊の建国": st["bandit_states"]}
