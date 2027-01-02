"""偉人・師弟・名家・武具の注文（MUSE_TASK:049 / GPT_TASK:046 C）。職業の実機能は sim/crafts.py、記録はその book に入れる。

- 偉人: 賢者・名工/名匠・聖人・豪商・巨匠・名君（英雄は sim/legend.py の現行のまま）。職に就いただけではならず、数値の根拠と事件・代表作を残す。1 人 1 分類 1 回
- 師弟: 熟練者が同じ集落の大人の学習者を引き受け、時間をかけて習熟させる。独立・流派（3 世代）を記録。死者は教えない・循環しない
- 名家: 3 人以上の功績者が 3 世代にわたって同じ血筋（母・父の系譜）にいる時だけ。家名は最初の功績者の名＋「家」。能力の保証はない
- 注文: 武器を持たない冒険者・英雄が、同じ集落の鍛冶師に注文し、製作・納品・支払い（貨幣の移動）を台帳に残す
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .crafts import FIELD, PRO_JOBS, book, crowded, job_cap, pid
from .tech import has

MENTOR_MIN_K = 2                 # 師匠になれる腕の段階（熟練）
MENTOR_STEPS = 8                 # 独立までの修行（10 分ごとの回数）
MENTOR_WAIT = 20                 # 独立の枠が空くのを待つ最大
FAMILY_MIN_MEMBERS, FAMILY_MIN_GEN = 3, 3
ORDER_TIMEOUT = 30
ORDER_MIN_CASH = 0.05            # この世界の通貨は小さい（中央値は 0.002 ほど）。ある程度持つ人だけが注文できる
SAINT_SAVED = 150
SAGE_FIRSTS = 2
MERCHANT_X = 12.0
LEADER_YEARS, LEADER_GROWTH, LEADER_POP = 30, 1.5, 100
WORKSHOP_JOBS = ("鍛冶師", "魔道具師", "芸術家", "建築家")
JOB_BY_NAME = {v: k for k, v in PRO_JOBS.items()}


def ensure(s) -> "Renown":
    r = s.__dict__.get("renown")
    if r is None:
        r = s.renown = Renown(s)
    return r


class Renown:
    def __init__(self, sim):
        self.sim = sim
        self.n = 0
        self.stats = {"greats": 0, "mentors": 0, "independent": 0, "schools": 0, "families": 0, "orders": 0, "delivered": 0, "cancelled": 0}

    def step(self):
        s = self.sim
        self.n += 1
        self._orders()
        self._mentors()
        if self.n % 3 == 0:
            self._greats()
            self._reign()
        if self.n % 5 == 0:
            self._families()

    # ---------- 偉人 ----------
    def _grant(self, i: int, cat: str, basis: str, work: str | None = None, extra: dict | None = None) -> None:
        s, b = self.sim, book(self.sim)
        key = pid(s, i)
        if any(g["pid"] == key and g["cat"] == cat for g in b["greats"]):
            return
        r = b["pros"].get(key)
        g = {"id": f"S{s.season}-G{len(b['greats'])}", "pid": key, "name": s.nm(i), "cat": cat, "title": f"{cat} {s.nm(i)}", "season": s.season, "t": int(s.t),
             "year": int(s.t // 360), "basis": basis, "work": work or (r["works"][-1] if r and r["works"] else None), "job": r["job"] if r else None,
             "settlement": r["settlement"] if r else None, "master": r["master"] if r else None, "alive": True, **(extra or {})}
        b["greats"].append(g)
        self.stats["greats"] += 1
        s.event(f"{s.nm(i)}が{cat}と認められた（{basis}）", level=3, person=int(i))
        m = r and r.get("master") and b["pros"].get(r["master"])
        if m:
            m["count"]["great_students"] = m["count"].get("great_students", 0) + 1
            s.event(f"{m['name']}の弟子の{s.nm(i)}が{cat}になった", level=2, person=m["person"])

    def _greats(self):
        s, b = self.sim, book(self.sim)
        by_person: dict[int, int] = {}
        for f in s.tech.first.values():
            by_person[int(f["person"])] = by_person.get(int(f["person"]), 0) + 1
        for r in list(b["pros"].values()):
            if r["season"] != s.season:
                continue
            i, c = r["person"], r["count"]
            if r["job"] == "鍛冶師":
                sm = s.equipment.__dict__.get("smiths", {}).get(r["pid"])
                if sm and s.equipment.title_k(i) >= 3 and sm["named"] >= 3:
                    self._grant(i, "名工", f"銘品 {sm['named']}・作った武具 {sm['made']}", sm["works"][-1] if sm["works"] else None)
            elif r["job"] in ("魔道具師", "錬金術師") and r["k"] >= 3 and (c.get("devices", 0) >= 8 or c.get("potions", 0) >= 60):
                self._grant(i, "名匠", f"{r['job']}・成果 {r['score']:.0f}・道具 {c.get('devices', 0)}・薬 {c.get('potions', 0)}")
            if r["job"] == "医師" and c.get("saved", 0) >= SAINT_SAVED:
                self._grant(i, "聖人", f"治した人 {c.get('saved', 0)}・診た人の記録 {r['acts']}")
            if r["job"] == "錬金術師" and c.get("cures", 0) >= SAINT_SAVED:
                self._grant(i, "聖人", f"薬で救った人 {c.get('cures', 0)}")
            wond = sum(1 for l in b["landmarks"] if l["wonder"] and l["architect_pid"] == r["pid"])
            if r["job"] == "建築家" and (c.get("landmarks", 0) >= 4 or wond >= 3):
                self._grant(i, "巨匠", f"大きな建物 {c.get('landmarks', 0)}・世界遺産 {wond}")
            if r["job"] in ("音楽家", "吟遊詩人") and r["score"] >= 60 and (c.get("pieces", 0) + c.get("songs", 0)) >= 8:   # 1/2
                top = max((w for w in b["works"] if w["author_pid"] == r["pid"]), key=lambda w: w["value"], default=None)
                self._grant(i, "巨匠", f"曲 {c.get('pieces', 0) + c.get('songs', 0)}・最高の価値 {top['value'] if top else 0}", top["name"] if top else None)
            if r["job"] == "芸術家" and r["score"] >= 60 and c.get("works", 0) >= 8:
                top = max((w for w in b["works"] if w["author_pid"] == r["pid"]), key=lambda w: w["value"], default=None)
                self._grant(i, "巨匠", f"作品 {c.get('works', 0)}・最高の価値 {top['value'] if top else 0}", top["name"] if top else None)
            n_first = by_person.get(i, 0)
            if n_first >= SAGE_FIRSTS or (n_first >= 1 and r["job"] in ("錬金術師", "魔道具師", "歴史家") and r["score"] >= 40):
                self._grant(i, "賢者", f"世界初の発明 {n_first}")
        for i, n_first in by_person.items():
            if n_first >= SAGE_FIRSTS and i < s.n:
                self._grant(i, "賢者", f"世界初の発明 {n_first}")
        self._merchants()
        for g in b["greats"]:
            if g["season"] == s.season and g["alive"] and not s.alive[int(g["pid"].split("-P")[1])]:
                g["alive"] = False

    def _merchants(self):
        s = self.sim
        a = np.nonzero(s.alive[: s.n] & (s.job[: s.n] == G.J_MERCHANT))[0]
        if a.size == 0:
            return
        allc = s.cash[np.nonzero(s.alive[: s.n])[0]]
        bar = max(200.0, MERCHANT_X * float(np.median(allc)))
        for i in a:
            lv = int(G.level_of(s.exp[i, G.F_TRADE]))
            if float(s.cash[i]) >= bar and lv >= 8:
                self._grant(int(i), "豪商", f"所持金 {float(s.cash[i]):.0f}（中央値の {float(s.cash[i]) / max(1.0, float(np.median(allc))):.0f} 倍）・商業の腕 Lv{lv}")

    def _reign(self):
        """名君: 同じ指導者が 30 年以上、国の人口を 1.5 倍以上（100 人以上）に伸ばした。"""
        s = self.sim
        rg = self.__dict__.setdefault("reign", {})
        for n in s.nations.list:
            if not n.get("alive", True):
                continue
            pop = sum(1 for _ in [])
            try:
                pop = int(sum(s.settle.list[k].get("members", 0) for k in n["settlements"]))
            except (KeyError, IndexError):
                continue
            r = rg.get(n["id"])
            if r is None or r["leader"] != n["leader"]:
                rg[n["id"]] = {"leader": int(n["leader"]), "t0": s.t, "pop0": max(1, pop)}
                continue
            if s.alive[r["leader"]] and s.t - r["t0"] >= LEADER_YEARS * 360 and pop >= LEADER_POP and pop >= LEADER_GROWTH * r["pop0"]:
                self._grant(int(r["leader"]), "名君", f"{n['name']}を{int((s.t - r['t0']) // 360)}年治め、人口 {r['pop0']}→{pop}")

    # ---------- 師弟 ----------
    def _active(self) -> dict:
        s, b = self.sim, book(self.sim)
        return {m["apprentice_person"]: m for m in b["mentors"] if m["season"] == s.season and m["status"] == "修行中"}

    def _mentors(self):
        s, b = self.sim, book(self.sim)
        active = self._active()
        per_master: dict[str, int] = {}
        for m in active.values():
            per_master[m["master_pid"]] = per_master.get(m["master_pid"], 0) + 1
        for a, m in list(active.items()):                                      # 修行の進み・終わり
            mp = int(m["master_pid"].split("-P")[1])
            if not s.alive[mp] or int(s.job[mp]) not in PRO_JOBS:
                self._end(m, "中断", "師匠が亡くなった" if not s.alive[mp] else "師匠が職を離れた")
            elif not s.alive[a]:
                self._end(m, "中断", "弟子が亡くなった")
            elif s.settle.home[a] != s.settle.home[mp]:
                self._end(m, "中断", "別の集落へ移った")
            else:
                m["steps"] += 1
                s.gain(np.array([a]), FIELD[int(s.job[mp])], 1.2 * (1.0 + 0.1 * book(s)["pros"][m["master_pid"]]["k"]))
                if m["steps"] >= MENTOR_STEPS:
                    self._graduate(m, a, mp)
        for key, r in list(b["pros"].items()):                                 # 新しい弟子
            if r["season"] != s.season or not r["alive"] or r["k"] < MENTOR_MIN_K or r["job"] not in JOB_BY_NAME or s.rng.random() > 0.25:
                continue
            cap = 2 + int(r["k"] >= 3)
            if per_master.get(key, 0) >= cap:
                continue
            mp = r["person"]
            h = int(s.settle.home[mp])
            if h < 0:
                continue
            fld = FIELD[JOB_BY_NAME[r["job"]]]
            mem = np.nonzero((s.settle.home[: s.n] == h) & s.alive[: s.n] & np.isin(s.job[: s.n], (G.J_NONE, G.J_HUNTER, G.J_GATHER)))[0]
            mem = [int(x) for x in mem if s.adults(np.array([x]))[0] and int(s.ranks[x, fld]) >= 2 and int(x) not in active and int(x) != mp
                   and s.mother[x] != mp and s.father[x] != mp and s.mother[mp] != x and s.father[mp] != x and not self._was_master_of(int(x), key)]
            if not mem:
                continue
            a = max(mem, key=lambda x: float(s.ability[x, fld]) + 2 * int(s.ranks[x, fld]))
            rec = {"pid": f"S{s.season}-M{len(b['mentors'])}", "season": s.season, "master_pid": key, "master": r["name"], "apprentice_person": a,
                   "apprentice_pid": pid(s, a), "apprentice": s.nm(a), "job": r["job"], "subject": r["job"] + "の技", "start_t": int(s.t),
                   "start_year": int(s.t // 360), "steps": 0, "wait": 0, "status": "修行中", "outcome": None}
            b["mentors"].append(rec)
            per_master[key] = per_master.get(key, 0) + 1
            active[a] = rec
            self.stats["mentors"] += 1
            s.event(f"{r['title']} {r['name']}が{s.nm(a)}を弟子にした（{r['job']}）", level=2, person=int(mp))

    def _was_master_of(self, x: int, master_key: str) -> bool:
        """循環の防止: 候補者が、すでにこの師匠の師匠の系譜にいるなら弟子にしない。"""
        s, b = self.sim, book(self.sim)
        cur, seen = master_key, set()
        while cur and cur not in seen:
            seen.add(cur)
            if cur == pid(s, x):
                return True
            cur = (b["pros"].get(cur) or {}).get("master")
        return False

    def _end(self, m, status, why):
        s = self.sim
        m.update(status=status, outcome=why, end_t=int(s.t), end_year=int(s.t // 360))

    def _graduate(self, m, a, mp):
        s, b = self.sim, book(self.sim)
        from .crafts import ensure
        job = int(s.job[mp])
        st = s.settle.list[int(s.settle.home[a])]
        have = int((s.job[: s.n][(s.settle.home[: s.n] == st["id"]) & s.alive[: s.n]] == job).sum())
        if job == G.J_SMITH and a in s.legends.heroes:
            return self._end(m, "修行終了", "英雄は鍛冶師になれない")
        if job != G.J_SMITH and (have >= job_cap(st) or crowded(s, st)) or job == G.J_SMITH and have >= job_cap(st):
            m["wait"] += 1
            if m["wait"] > MENTOR_WAIT:
                self._end(m, "修行終了", "独立できる枠がなかった（技は身についた）")
            return
        s.job[a] = job
        c = ensure(s)
        c.hire(a, job, "弟子の独立")
        rec = c.pro(a, job)
        rec["master"] = m["master_pid"]
        mr = b["pros"][m["master_pid"]]
        if rec["pid"] not in mr["students"]:
            mr["students"].append(rec["pid"])
        self._end(m, "独立", f"{PRO_JOBS[job]}として独立した")
        self.stats["independent"] += 1
        s.event(f"{m['apprentice']}が{m['master']}の弟子から独立し、{PRO_JOBS[job]}になった", level=2, person=int(a))
        self._school(rec)

    def _school(self, rec):
        """師匠→弟子→孫弟子と 3 世代つながったら流派（工房）。名は最初の師匠から。"""
        s, b = self.sim, book(self.sim)
        chain, cur = [rec["pid"]], rec
        while cur.get("master") and cur["master"] in b["pros"] and cur["master"] not in chain:
            cur = b["pros"][cur["master"]]
            chain.append(cur["pid"])
        if len(chain) < 3:
            return
        root = b["pros"][chain[-1]]
        sch = next((x for x in b["schools"] if x["founder_pid"] == root["pid"]), None)
        if sch is None:
            nm = f"{root['name']}{'工房' if root['job'] in WORKSHOP_JOBS else '流'}"
            sch = {"id": f"S{s.season}-SC{len(b['schools'])}", "name": nm, "founder_pid": root["pid"], "founder": root["name"], "job": root["job"],
                   "season": s.season, "t": int(s.t), "year": int(s.t // 360), "members": [root["pid"]], "generations": 1}
            b["schools"].append(sch)
            self.stats["schools"] += 1
            s.event(f"{root['name']}の技が 3 世代に伝わり、「{nm}」と呼ばれるようになった", level=3, person=root["person"])
        for p in reversed(chain):
            if p not in sch["members"]:
                sch["members"].append(p)
        sch["generations"] = max(sch["generations"], len(chain))

    # ---------- 武具の注文 ----------
    def _orders(self):
        s, b = self.sim, book(self.sim)
        open_ = [o for o in b["orders"] if o["season"] == s.season and o["status"] in ("受注", "製作中")]
        for o in open_:
            self._work_order(o)
        busy = {o["client_person"] for o in open_ if o["status"] in ("受注", "製作中")}
        if s.rng.random() > 0.5:
            return
        smiths = np.nonzero(s.alive[: s.n] & (s.job[: s.n] == G.J_SMITH))[0]
        for sm in smiths:
            h = int(s.settle.home[sm])
            if h < 0 or sum(1 for o in open_ if o["smith_person"] == int(sm)) >= 3:
                continue
            st = s.settle.list[h]
            mem = np.nonzero((s.settle.home[: s.n] == h) & s.alive[: s.n] & (s.weapon[: s.n] < 0))[0]
            cl = [int(c) for c in mem if (int(s.job[c]) == G.J_ADVENTURER or int(c) in s.legends.heroes or (int(s.job[c]) == G.J_HUNTER and s.bravery[c] > 0.5))
                  and int(c) not in busy and float(s.cash[c]) >= ORDER_MIN_CASH and s.cur[c] == s.cur[sm] and s.adults(np.array([c]))[0]]
            if not cl:
                continue
            if sum(1 for it in s.equipment.armory(st) if it["kind"] != "鎧") >= len(cl):        # 武器庫の武器で足りるなら、注文しない
                continue
            c = max(cl, key=lambda x: float(s.cash[x]))
            o = {"pid": f"S{s.season}-O{len(b['orders'])}", "season": s.season, "client_person": c, "client_pid": pid(s, c), "client": s.nm(c),
                 "smith_person": int(sm), "smith_pid": pid(s, sm), "smith": s.nm(sm), "settlement": st["name"], "kind": "剣" if int(s.bravery[c] * 10) % 2 else "槍",
                 "price": round(float(s.cash[c]) * 0.3, 4), "t": int(s.t), "year": int(s.t // 360), "status": "受注", "wait": 0, "events": [],
                 "client_role": "英雄" if c in s.legends.heroes else ("冒険者" if int(s.job[c]) == G.J_ADVENTURER else "狩人（守り手）")}
            b["orders"].append(o)
            open_.append(o)
            busy.add(c)
            self.stats["orders"] += 1
            s.event(f"{o['client_role']}の{o['client']}が鍛冶師 {o['smith']}に{o['kind']}を注文した（{o['price']}）", level=2, person=c)
            return

    def _work_order(self, o):
        s, b = self.sim, book(self.sim)
        c, sm = o["client_person"], o["smith_person"]
        if not s.alive[c]:
            return self._close(o, "取消", "注文主が亡くなった（支払いも資材も動いていない）")
        if not s.alive[sm] or int(s.job[sm]) != G.J_SMITH or s.settle.home[sm] != s.settle.home[c]:
            o["wait"] += 1
            if o["wait"] > ORDER_TIMEOUT:
                self._close(o, "取消", "製作者がいなくなった")
            return
        if s.weapon[c] >= 0:
            return self._close(o, "取消", "別の武器を手に入れた")
        st = s.settle.list[int(s.settle.home[c])]
        it = s.equipment.forge(st, sm, kind=o["kind"])
        if it is None:
            o["wait"] += 1
            o["status"] = "製作中"
            if o["wait"] > ORDER_TIMEOUT:
                self._close(o, "取消", "資材が足りず作れなかった")
            return
        price = min(o["price"], float(s.cash[c]))
        s.cash[c] -= price
        s.cash[sm] += price
        s.equipment._give(it, c, "w")
        o.update(status="納品", item=it["id"], paid=round(price, 2), done_t=int(s.t), item_name=it.get("name"), quality=["粗悪", "普通", "良品", "名品", "伝説"][it["q"]])
        b["ledger"].append({"t": int(s.t), "season": s.season, "kind": "武具", "ref": o["pid"], "from": o["client_pid"], "to": o["smith_pid"], "amount": round(price, 2)})
        self.stats["delivered"] += 1
        s.event(f"鍛冶師 {o['smith']}が{o['client']}の注文の{o['quality']}の{it['kind']}を納めた（{o['paid']}）", level=2, person=sm, item=it["id"])

    def _close(self, o, status, why):
        o.update(status=status, outcome=why)
        self.stats["cancelled"] += 1

    # ---------- 名家 ----------
    def _families(self):
        s, b = self.sim, book(self.sim)
        pts: dict[int, float] = {}
        roles: dict[int, str] = {}
        for r in b["pros"].values():
            if r["season"] == s.season and r["k"] >= 1:
                pts[r["person"]] = pts.get(r["person"], 0.0) + 1 + r["k"]
                roles[r["person"]] = r["job"]
        for g in b["greats"]:
            if g["season"] == s.season:
                i = int(g["pid"].split("-P")[1])
                pts[i] = pts.get(i, 0.0) + 5
                roles.setdefault(i, g["cat"])
        for i in s.legends.heroes:
            pts[int(i)] = pts.get(int(i), 0.0) + 3
            roles.setdefault(int(i), "英雄")
        if len(pts) < FAMILY_MIN_MEMBERS:
            return
        notable = sorted(pts, key=lambda i: s.born_t[i])
        nset = set(notable)
        parent = {i: i for i in notable}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        gen: dict[int, int] = {}
        for j in notable:                                                      # 年上から。血筋（母・父）をたどって、功績者の祖先を探す
            anc, frontier, depth = {}, [int(j)], 0
            while frontier and depth < 5:
                nxt = []
                for x in frontier:
                    for p in (int(s.mother[x]), int(s.father[x])):
                        if p >= 0 and p not in anc:
                            anc[p] = depth + 1
                            nxt.append(p)
                frontier = nxt
                depth += 1
            ups = [a for a in anc if a in nset]
            gen[j] = 1 + max((gen[a] for a in ups if a in gen), default=-1)
            for a in ups:
                parent[find(j)] = find(a)
        groups: dict[int, list[int]] = {}
        for j in notable:
            groups.setdefault(find(j), []).append(j)
        for root, mem in groups.items():
            if len(mem) < FAMILY_MIN_MEMBERS or len({gen[m] for m in mem}) < FAMILY_MIN_GEN:
                continue
            self._family(min(mem, key=lambda m: (gen[m], s.born_t[m])), mem, gen, pts, roles)

    def _family(self, founder: int, mem: list[int], gen, pts, roles):
        s, b = self.sim, book(self.sim)
        fid = f"S{s.season}-F{founder}"
        fam = b["families"].get(fid)
        new = fam is None
        cnt: dict[str, int] = {}
        for m in mem:
            cnt[roles[m]] = cnt.get(roles[m], 0) + 1
        top = max(cnt, key=lambda k: cnt[k])
        kind = {"英雄": "英雄の一族", "鍛冶師": "鍛冶の名家", "豪商": "商家", "商人": "商家", "賢者": "学者の家", "医師": "医家", "芸術家": "芸術の家", "建築家": "建築の家"}.get(top, f"{top}の家")
        alive = [m for m in mem if s.alive[m]]
        rep = max(alive or mem, key=lambda m: pts[m])
        home0 = book(s)["pros"].get(pid(s, founder), {}).get("settlement")
        members = [{"pid": pid(s, m), "name": s.nm(m), "gen": gen[m], "role": roles[m], "alive": bool(s.alive[m]), "points": pts[m]} for m in sorted(mem, key=lambda m: (gen[m], m))]
        branches = []
        marriages = []
        for m in mem:
            h = int(s.settle.home[m]) if s.alive[m] else -1
            hn = s.settle.list[h]["name"] if h >= 0 else None
            if hn and home0 and hn != home0:
                branches.append({"pid": pid(s, m), "name": s.nm(m), "settlement": hn})
            sp = int(s.spouse[m]) if s.spouse[m] >= 0 else -1
            if sp >= 0:
                marriages.append({"member": s.nm(m), "spouse": s.nm(sp), "spouse_pid": pid(s, sp), "spouse_notable": sp in pts})
        kids = np.nonzero(s.alive[: s.n] & (np.isin(s.mother[: s.n], mem) | np.isin(s.father[: s.n], mem)))[0]
        status = "存続" if alive else ("衰退" if kids.size else "断絶")
        fam_new = {"id": fid, "name": f"{s.nm(founder)}家", "founder_pid": pid(s, founder), "founder": s.nm(founder), "kind": kind, "season": s.season,
                   "members": members, "generations": len({gen[m] for m in mem}), "rep_pid": pid(s, rep), "rep": s.nm(rep), "branches": branches,
                   "marriages": marriages, "status": status, "living_descendants": int(kids.size), "t": fam["t"] if fam else int(s.t),
                   "year": fam["year"] if fam else int(s.t // 360)}
        b["families"][fid] = fam_new
        if new:
            self.stats["families"] += 1
            s.event(f"{fam_new['name']}（{kind}）が{fam_new['generations']}世代にわたる名家と呼ばれるようになった（代表 {fam_new['rep']}）", level=3, person=int(rep))
        elif fam["status"] != status and status in ("衰退", "断絶"):
            s.event(f"{fam_new['name']}は{status}した", level=2, person=int(rep))

    # ---------- 期の終わり・公開 ----------
    def season_end(self):
        s, b = self.sim, book(self.sim)
        for o in b["orders"]:
            if o["season"] == s.season and o["status"] in ("受注", "製作中"):
                self._close(o, "取消", "期の終わりで注文が絶えた")
        for m in b["mentors"]:
            if m["season"] == s.season and m["status"] == "修行中":
                self._end(m, "中断", "期の終わり")
        for f in b["families"].values():
            if f["season"] == s.season:
                f["status"] = "期の終わりで記録を閉じた（次の期には続かない）"
        for g in b["greats"]:
            if g["season"] == s.season:
                g["alive"] = False
        for p, ls in list(b["lessons"].items()):                               # 授業の細かい記録は集計だけ残す
            r = b["pros"].get(p)
            if r is not None:
                r["lessons_total"] = round(sum(ls.values()), 1)
        b["lessons"] = {}
        b["works"] = self._trim(b["works"], 400, lambda w: w["value"])
        for k, cap in (("mentors", 500), ("ledger", 500), ("orders", 500), ("tames", 300)):
            b[k] = b[k][-cap:]
        if len(b["pros"]) > 1500:
            keep = sorted(b["pros"].values(), key=lambda r: -r["score"])[:1500]
            b["pros"] = {r["pid"]: r for r in keep}

    @staticmethod
    def _trim(rows, cap, key):
        if len(rows) <= cap:
            return rows
        keep = set(id(r) for r in sorted(rows, key=lambda r: -key(r))[:cap])
        return [r for r in rows if id(r) in keep]

    def public(self) -> dict:
        """博物館・配信画面に出す記録（stats.json）。全期ぶんの実記録だけ。"""
        s, b = self.sim, book(self.sim)
        pros = sorted(b["pros"].values(), key=lambda r: -r["score"])[:120]
        keep = ("pid", "name", "job", "season", "score", "acts", "fail", "k", "title", "works", "count", "settlement", "alive", "master", "students")
        slim = lambda w: {**{k: v for k, v in w.items() if k != "entries"}, "entries_n": len(w.get("entries", []))}     # 年代記の本文は重いので件数だけ
        works = [slim(w) for w in sorted(b["works"], key=lambda w: -w["value"])[:120]]
        return {"pros": [{k: r.get(k) for k in keep} | {"students": len(r.get("students", [])),
                                                                                     "master_name": (b["pros"].get(r.get("master")) or {}).get("name")} for r in pros], "greats": [{**g, "master_name": (b["pros"].get(g.get("master")) or {}).get("name")} for g in b["greats"][-150:]], "mentors": b["mentors"][-100:],
                "schools": b["schools"][-50:], "families": list(b["families"].values())[-50:], "orders": b["orders"][-60:], "ledger": b["ledger"][-50:],
                "works": works, "recipes": b["recipes"][-50:], "landmarks": b["landmarks"][-100:], "tames": b["tames"][-50:],
                "chronicles": [slim(w) for w in b["works"] if w["cat"] == "chronicle"][-20:]}
