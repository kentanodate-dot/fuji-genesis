"""科学・技術・知識の伝承・医療（Issue #3・#8・#4、SPEC: 文明・教育・知識継承・資源の有限性）。

- 技術は時間では進まない。研究者の研究（才能・能力・国の方針）・前提の技術・必要な資源（鉱石・魔力）・知る人がそろって初めて発明される
- 知識は一人ひとりが持つ（ビット列 know）。集落の知識 = 生きている所属者の知識 ＋ 文献（文字を知る集落だけ）
- 伝承: 親子・師弟（同じ集落の持ち主から）・学校（2 倍）・文献。持ち主も文献もなくなると失われ、また発明し直せる
- 伝播: 人の移住（知識は本人と一緒に動く）・商人の往来・条約のある国同士。秘匿の方針の国からは伝わりにくい
- 天才（研究の才能 SS 以上）は前提が 1 つ欠けていても 3 倍の手間で挑める（資源の条件は省けない）
- 医療: 病気による死亡（乳幼児・高齢者で高い）を、薬草学・医術・衛生・治癒魔法が減らす。種族別・年齢別に記録する
- 文明の上限は現代相当。この表はその手前（近世相当）まで。後続の段階で表を足す
"""
from __future__ import annotations

import numpy as np

from . import growth as G

# id: (名前, 分野, 前提, 研究の手間, 必要な物)
TECHS = {
    0: ("輪作", "農業", (), 300, None),
    1: ("灌漑", "農業", (0,), 800, None),
    2: ("干物と塩漬け", "保存", (), 250, None),
    3: ("燻製と保存庫", "保存", (2,), 900, None),
    4: ("薬草学", "医療", (), 300, None),
    5: ("医術", "医療", (4, 9), 1500, None),
    6: ("衛生", "医療", (5,), 3000, None),
    7: ("車輪", "交通", (), 500, None),
    8: ("舗装道路", "交通", (7, 11), 2000, None),
    9: ("文字", "知識", (), 600, None),
    10: ("学校", "知識", (9,), 1200, None),
    11: ("石材加工", "建築", (), 400, None),
    12: ("採掘", "資源", (11,), 700, None),
    13: ("冶金", "資源", (12,), 1500, "ore"),
    14: ("魔力感知", "魔法", (), 400, "mana"),
    15: ("生活魔法", "魔法", (14,), 900, "mana"),
    16: ("魔法理論", "魔法", (14, 9), 2000, "mana"),
    17: ("治癒魔法", "魔法", (16, 4), 2500, "mana"),
    18: ("魔導工学", "融合", (16, 13), 4000, "mana+ore"),
    19: ("暦", "知識", (9,), 1000, None),
}
NAME = {k: v[0] for k, v in TECHS.items()}
BIT = {k: np.int64(1) << np.int64(k) for k in TECHS}
MAGIC = {k for k, v in TECHS.items() if v[1] in ("魔法", "融合")}
CHECK_YEARS = 600 / 360          # 1 回の処理（10 分）＝ 約 1.67 年
# 病気で亡くなる割合（医療なし）を「その時期を通して」で決める。種族の寿命の長さに比例して時期も長いので、
# 長寿の種族ほど病死しやすい、ということにならない。乳幼児（成人年齢の 3 割まで）・高齢（寿命の 8 割以上）・その他
HAZARD = {"乳幼児": 0.08, "高齢": 0.25, "その他": 0.08}


def has(st, k) -> bool:
    return bool(int(st.get("known", 0)) >> k & 1)


class Tech:
    def __init__(self, sim):
        self.sim = sim
        self.stats = {"inventions": 0, "reinventions": 0, "genius_leaps": 0, "lost": 0, "learned": 0, "from_books": 0,
                      "spread_trade": 0, "spread_treaty": 0, "independent": 0, "deaths_disease": 0, "magic_accidents": 0, "deaths_magic": 0}
        self.first: dict[int, dict] = {}                  # 世界で最初の発明（発明者・集落・時刻）
        self.lost_once: dict[int, set] = {}               # 集落ごとに一度失った技術（作り直したら「再発明」）
        self.disease_by: dict[str, int] = {}              # 種族・年齢別の病死
        self.saved_by: dict[str, float] = {}              # 医療で防げた見込みの数（期待値）

    # ---------- 集落の知識 ----------
    def known(self, st, mem) -> int:
        k = int(np.bitwise_or.reduce(self.sim.know[mem])) if len(mem) else 0
        return k | int(st.get("books", 0))

    def step(self, st, mem):
        """集落ごと（10 分ごと）: 知識の集計・失われた知識・伝承・発明・病気。"""
        s = self.sim
        before = int(st.get("known", 0))
        now = self.known(st, mem)
        lost = before & ~now
        for k in TECHS:
            if lost >> k & 1:
                self.stats["lost"] += 1
                self.lost_once.setdefault(st["id"], set()).add(k)
                s.event(f"{st['name']}から「{NAME[k]}」の知識が失われた（知る人も文献もない）", settlement=st["id"])
        st["known"] = now
        if has(st, 9):                                     # 文字があれば、知っていることを文献に残す
            st["books"] = int(st.get("books", 0)) | now
        self._teach(st, mem)
        self._invent(st, mem)

    def _teach(self, st, mem):
        """伝承: 集落の誰か（または文献）が知っていることを、知らない大人・成人した子が少しずつ覚える。"""
        s = self.sim
        if len(mem) == 0 or not st.get("known"):
            return
        adults = mem[s.adults(mem)]
        if adults.size == 0:
            return
        school = 2.0 if has(st, 10) else 1.0
        held = int(np.bitwise_or.reduce(s.know[adults]))
        books = int(st.get("books", 0))
        for k in TECHS:
            if not (st["known"] >> k & 1):
                continue
            hold = (s.know[adults] & BIT[k]) != 0
            frac = float(hold.mean())
            # 師弟・親子: 持ち主が多いほど・学校があるほど覚えやすい。持ち主がいなくても文献から覚えられる（遅い）
            p = (0.02 + 0.08 * frac) * school if held >> k & 1 else (0.01 * school if books >> k & 1 else 0.0)
            if p <= 0:
                continue
            talent = 1.0 + s.ranks[adults, G.F_EDU] * 0.1
            learn = ~hold & (s.rng.random(adults.size) < p * talent)
            if learn.any():
                s.know[adults[learn]] |= BIT[k]
                n = int(learn.sum())
                self.stats["learned"] += n
                if not (held >> k & 1):
                    self.stats["from_books"] += n
                    s.gain(adults[learn], G.F_EDU, 1.0)

    def available(self, st, genius=False):
        """今この集落で研究できる技術（前提がそろい、まだ知らない）。天才は前提が 1 つ欠けていてもよい。"""
        out = []
        for k, (_, _, pre, cost, need) in TECHS.items():
            if has(st, k):
                continue
            miss = [p for p in pre if not has(st, p)]
            if not miss:
                out.append((k, cost, False))
            elif genius and len(miss) == 1:
                out.append((k, cost * 3, True))
        return out

    def _resources_ok(self, st, need) -> bool:
        if need is None:
            return True
        ok = True
        if "ore" in need:
            ok &= st.get("ore", 0.0) >= 1.0
        if "mana" in need:
            ok &= self.sim.magic.land_mana(st) >= 5.0
        return ok

    def _invent(self, st, mem):
        """研究者の研究で、選んだ技術の進み具合が貯まる。貯まって資源もあれば発明。魔法の研究は事故もある。"""
        s = self.sim
        res = mem[(s.job[mem] == G.J_RESEARCH) & s.alive[mem]]
        gain = st.pop("research_now", 0.0)
        if res.size == 0 or gain <= 0:
            return
        genius = bool((s.ranks[res, G.F_RESEARCH] >= 7).any())
        cands = [c for c in self.available(st, genius) if self._resources_ok(st, TECHS[c[0]][4])]
        if not cands:
            return
        if not st.get("target_tech") in [c[0] for c in cands]:
            vals = st.setdefault("tech_v", {})
            mag = float(s.ranks[res, G.F_MAGIC].mean())
            def score(c):  # 安い・魔法の才能があれば魔法・学んだ価値（使って役に立ったか）・少しの好み
                k = c[0]
                return -c[1] / 1000 + (0.5 * (mag - 2) if k in MAGIC else 0) + vals.get(k, 0) + s.rng.random() * 0.3
            st["target_tech"] = max(cands, key=score)[0]
        k = st["target_tech"]
        cost = next(c[1] for c in cands if c[0] == k)
        leap = next(c[2] for c in cands if c[0] == k)
        rp = st.setdefault("rp", {})
        rp[k] = rp.get(k, 0.0) + gain
        if k in MAGIC:
            self._accident(st, res)
        if rp[k] < cost:
            return
        who = int(res[np.argmax(s.ability[res, G.F_RESEARCH] + s.ranks[res, G.F_RESEARCH] * 10)])
        s.know[res] |= BIT[k]                              # 発明者と研究者仲間が知る
        st["known"] = int(st.get("known", 0)) | (1 << k)
        rp[k] = 0.0
        st["target_tech"] = None
        self.stats["genius_leaps"] += int(leap)
        if k in self.first:
            self.stats["independent" if k not in self.lost_once.get(st["id"], set()) else "reinventions"] += 1
            s.event(f"{st['name']}で「{NAME[k]}」が発明された（{who}）", settlement=st["id"], person=who)
        else:
            self.first[k] = {"t": s.t, "settlement": st["id"], "person": who}
            self.stats["inventions"] += 1
            s.event(f"世界で初めて「{NAME[k]}」が発明された（{st['name']}・{who}{'・天才の飛躍' if leap else ''}）",
                    settlement=st["id"], person=who)
        s.gain(np.array([who]), G.F_RESEARCH, 20.0)

    def _accident(self, st, res):
        """魔法の研究の事故: まれに研究者がけがをし、ごくまれに亡くなる。"""
        s = self.sim
        if s.rng.random() > 0.02:
            return
        v = int(res[int(s.rng.integers(res.size))])
        self.stats["magic_accidents"] += 1
        if s.rng.random() < 0.15:
            s.alive[v] = False
            self.stats["deaths_magic"] += 1
            s.event(f"{st['name']}で魔法の研究中に事故が起き、研究者 {v} が亡くなった", settlement=st["id"], person=v)
        else:
            s.hunger[v] = min(100.0, float(s.hunger[v]) + 40.0)
            s.event(f"{st['name']}で魔法の研究中に事故が起き、研究者 {v} がけがをした", settlement=st["id"], person=v)

    # ---------- 伝播 ----------
    def spread(self, src_person: int, dst):
        """商人が着いた集落で、自分の知っている技術を 1 つ伝えることがある（秘匿の国からは伝わりにくい）。"""
        s = self.sim
        k_all = int(s.know[src_person]) & ~int(dst.get("known", 0))
        if not k_all or not dst["alive"]:
            return
        src_n = s.settle.list[int(s.settle.home[src_person])].get("nation", -1) if s.settle.home[src_person] >= 0 else -1
        p = 0.2
        if src_n >= 0 and src_n != dst.get("nation", -1) and s.nations.list[src_n].get("secret"):
            p *= 0.2
        if s.rng.random() > p:
            return
        ks = [k for k in TECHS if k_all >> k & 1 and all(has(dst, q) for q in TECHS[k][2])]
        if not ks:
            return
        k = ks[int(s.rng.integers(len(ks)))]
        mem = np.nonzero((s.settle.home[: s.n] == dst["id"]) & s.alive[: s.n])[0]
        if mem.size:
            s.know[int(mem[int(s.rng.integers(mem.size))])] |= BIT[k]
            dst["known"] = int(dst.get("known", 0)) | (1 << k)
            self.stats["spread_trade"] += 1

    def treaty_spread(self, a, b):
        """交易・同盟のある国同士: 首都の間で技術が伝わることがある（秘匿の国からは伝わりにくい）。"""
        s = self.sim
        ca, cb = s.nations.capital(a), s.nations.capital(b)
        if ca is None or cb is None:
            return
        for x, cx, cy in ((a, ca, cb), (b, cb, ca)):
            if s.rng.random() > (0.02 if x.get("secret") else 0.1):
                continue
            new = int(cx.get("known", 0)) & ~int(cy.get("known", 0))
            ks = [k for k in TECHS if new >> k & 1 and all(has(cy, q) for q in TECHS[k][2])]
            mem = np.nonzero((s.settle.home[: s.n] == cy["id"]) & s.alive[: s.n] & (s.job[: s.n] == G.J_RESEARCH))[0]
            if ks and mem.size:
                k = ks[int(s.rng.integers(len(ks)))]
                s.know[mem] |= BIT[k]
                cy["known"] = int(cy.get("known", 0)) | (1 << k)
                self.stats["spread_treaty"] += 1

    # ---------- 効果 ----------
    def harvest_mult(self, st) -> float:
        m = 1.0 + 0.10 * has(st, 0) + 0.15 * has(st, 1) + 0.05 * has(st, 19) + 0.10 * has(st, 18)
        return m

    def medicine(self, st) -> float:
        """病気の死亡率に掛ける倍率（医療・治癒魔法で下がる）。"""
        m = 1.0
        if has(st, 6):
            m = 0.2
        elif has(st, 5):
            m = 0.4
        elif has(st, 4):
            m = 0.7
        if has(st, 17) and st.get("healing"):
            m *= 0.6
        return m

    def disease(self):
        """病気（10 分ごと・全員）。乳幼児と高齢者で高い。住む集落の医療で下がる。種族別・年齢別に記録する。"""
        from .species import SPECIES
        from .sim import LIFE, YEAR
        s = self.sim
        idx = np.nonzero(s.alive[: s.n])[0]
        if idx.size == 0:
            return
        from .sim import ADULT
        sp = s.species[idx]
        age_y = s.age[idx] / YEAR
        frac = s.age[idx] / (LIFE[sp] * YEAR)
        band = np.where(age_y < 0.3 * ADULT[sp], 0, np.where(frac >= 0.8, 1, 2))
        span = np.where(band == 0, 0.3 * ADULT[sp], np.where(band == 1, 0.2 * LIFE[sp], 0.5 * LIFE[sp]))  # その時期の長さ（年）
        base = np.array([HAZARD["乳幼児"], HAZARD["高齢"], HAZARD["その他"]])[band] / span  # 1 年あたり
        home = s.settle.home[idx]
        mult = np.ones(idx.size)
        for st in s.settle.list:
            if st["alive"] and st.get("med_mult", 1.0) != 1.0:
                mult[home == st["id"]] = st["med_mult"]
        p = 1 - (1 - base * mult) ** CHECK_YEARS
        dead = idx[s.rng.random(idx.size) < p]
        names = ("乳幼児", "高齢", "その他")
        saved = (1 - (1 - base) ** CHECK_YEARS) - p
        for b in range(3):
            self.saved_by[names[b]] = self.saved_by.get(names[b], 0.0) + float(saved[band == b].sum())
        if dead.size:
            s.alive[dead] = False
            self.stats["deaths_disease"] += int(dead.size)
            db = band[np.isin(idx, dead)]
            for d, b in zip(dead, db):
                key = f"{SPECIES[int(s.species[d])]['name']}・{names[int(b)]}"
                self.disease_by[key] = self.disease_by.get(key, 0) + 1

    def summary(self) -> dict:
        s = self.sim
        live = [st for st in s.settle.list if st["alive"]]
        cnt = {NAME[k]: sum(1 for st in live if has(st, k)) for k in TECHS}
        return {"発明された技術": len(self.first), "技術を持つ集落の数": {k: v for k, v in cnt.items() if v},
                "病死(種族・年齢)": dict(sorted(self.disease_by.items(), key=lambda x: -x[1])[:8]),
                "医療で防げた見込み": {k: round(v, 1) for k, v in self.saved_by.items()}}
