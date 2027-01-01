"""科学・技術・知識の伝承・医療（Issue #3・#8・#4、SPEC: 文明・教育・知識継承・資源の有限性）。

- 技術は時間では進まない。研究者の研究（才能・能力・国の方針）・前提の技術・必要な資源（鉱石・魔力）・知る人がそろって初めて発明される
- 知識は一人ひとりが持つ（ビット列 know）。集落の知識 = 生きている所属者の知識 ＋ 文献（文字を知る集落だけ）
- 伝承: 親子・師弟（同じ集落の持ち主から）・学校（2 倍）・文献。持ち主も文献もなくなると失われ、また発明し直せる
- 伝播: 人の移住（知識は本人と一緒に動く）・商人の往来・条約のある国同士。秘匿の方針の国からは伝わりにくい
- 天才（研究の才能 SS 以上）は前提が 1 つ欠けていても 3 倍の手間で挑める（資源の条件は省けない）
- 医療: 病気による死亡（乳幼児・高齢者で高い）を、薬草学・医術・衛生・治癒魔法が減らす。種族別・年齢別に記録する
- 文明の上限は現代相当（計算機・電気・抗生物質の段階まで。それより先は作らない）
- 研究の方向: 集落の状況（飢え・病気・戦争・海・鉱脈・交易・国の方針）で、どの分野を先に研究するかが変わる（direction）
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
    20: ("牧畜", "農業", (), 500, None),
    21: ("翻訳魔法", "魔法", (16,), 2500, "mana"),
    22: ("辞書", "知識", (9, 10), 1800, None),
    23: ("漁業", "海洋", (), 400, None),
    24: ("造船", "海洋", (23, 11), 1200, None),
    25: ("坑道", "資源", (12, 11), 1400, None),
    26: ("地下都市", "建築", (25, 9), 3000, None),
    27: ("橋梁", "交通", (11, 7), 1500, None),
    28: ("鉄道", "交通", (8, 13), 4000, "ore"),
    29: ("内燃機関", "交通", (28, 18), 6000, "ore"),
    30: ("飛行機", "交通", (29, 16), 9000, "ore"),
    31: ("転移魔法", "魔法", (18, 21), 7000, "mana"),
    # ---- 近代〜現代相当（上限） ----
    32: ("印刷", "知識", (9, 10), 2500, None),             # 文献から覚えやすい・写しが広まりやすい
    33: ("火薬", "軍事", (13,), 3000, "ore"),              # 国の強さ 1.4 倍
    34: ("蒸気機関", "動力", (13, 7), 3500, "ore"),        # 採掘 1.3 倍・鉄道の燃料半分
    35: ("電気", "動力", (34, 16), 8000, "ore"),           # 研究 1.2 倍
    36: ("化学肥料", "農業", (35, 1), 6000, None),          # 収穫 +0.3
    37: ("予防接種", "医療", (6, 32), 6000, None),          # 病気の死亡 0.6 倍
    38: ("抗生物質", "医療", (37, 35), 9000, None),         # さらに 0.6 倍
    39: ("電信", "通信", (35, 9), 7000, "ore"),            # 国の中の教師の往来 2 倍
    40: ("計算機", "知識", (35, 39), 15000, "ore"),        # 研究 1.3 倍（現代相当の上限）
    41: ("魔導通信", "融合", (39, 21), 9000, "mana+ore"),  # 言葉の通じやすさが最低 0.8
}
NAME = {k: v[0] for k, v in TECHS.items()}
BIT = {k: np.int64(1) << np.int64(k) for k in TECHS}
MAGIC = {k for k, v in TECHS.items() if v[1] in ("魔法", "融合")}
SCHOOL_WOOD = 20.0                       # 学校の建物に使う木材（知識だけでは学校は動かない）
RES_COST = {"ore": 5.0, "mana": 20.0}   # 発明が成立した時に実際に使う量（研究の材料）
ACCIDENT_MANA = 5.0                      # 魔法の研究の事故で失われる土地の魔力
CHECK_YEARS = 600 / 360
ONSET_K = 3.0       # 発症はもとの病死の率の 3 倍。病人の 3 分の 1 が亡くなるので、医療なしの病死の率は今までと同じ
P_DIE, P_REC = 0.25, 0.5   # 病人の 10 分ごとの死亡・回復（医療なし）
BETA = 1.0          # うつる病気の広がりやすさ（暫定）
OUTBREAK = 0.002    # 100 人あたり 10 分ごとに新しい流行が始まる確率（暫定）          # 1 回の処理（10 分）＝ 約 1.67 年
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
        self.saved_by: dict[str, float] = {}              # 医療で防げた見込みの数（期待値。観測ではない）
        self.person_years: dict[str, float] = {}          # 観測の分母（年齢・医療の段階別の人年）
        self.deaths_by_stage: dict[str, int] = {}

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
        self._build_school(st)
        self._teach(st, mem)
        self._invent(st, mem)

    # ---------- 知っていること と 使えること ----------
    def usable(self, st, k) -> bool:
        """知識があり、さらに実際に使うための物（建物・材料・術者）がそろっているか。"""
        if not has(st, k):
            return False
        if k == 10:
            return bool(st.get("school_built"))
        if k == 13:
            return st.get("ore", 0.0) > 0
        if k in (15, 17):
            return self.sim.magic.casters(st, k, 2.0 if k == 15 else 5.0).size > 0
        return True

    def _build_school(self, st):
        if has(st, 10) and not st.get("school_built") and st["wood"] >= SCHOOL_WOOD + 5:
            st["wood"] -= SCHOOL_WOOD
            st["school_built"] = True
            self.stats["school_wood"] = self.stats.get("school_wood", 0.0) + SCHOOL_WOOD
            self.sim.event(f"{st['name']}に学校が建った", settlement=st["id"])

    def nation_spread(self):
        """同じ国の中の伝播: 学校のある集落から教師が出向いて教える。文字を知る集落どうしは文献を写し合う（読めないと写せない）。"""
        s = self.sim
        for n in s.nations.list:
            if not n["alive"]:
                continue
            sts = s.nations.sts(n)
            if len(sts) < 2:
                continue
            for a in sts:
                if self.usable(a, 10) and s.rng.random() < 0.15 * (2.0 if has(a, 39) else 1.0):   # 教師の往来（電信で 2 倍）
                    b = sts[int(s.rng.integers(len(sts)))]
                    if b is not a:
                        self._teacher(a, b)
                if has(a, 9) and int(a.get("books", 0)) and s.rng.random() < (0.15 if has(a, 32) else 0.05):   # 文献の写し（印刷で 3 倍）
                    b = sts[int(s.rng.integers(len(sts)))]
                    if b is not a and has(b, 9):
                        new = int(a["books"]) & ~int(b.get("books", 0))
                        if new:
                            b["books"] = int(b.get("books", 0)) | new
                            self.stats["spread_books"] = self.stats.get("spread_books", 0) + 1

    def _teacher(self, a, b):
        s = self.sim
        mem_a = np.nonzero((s.settle.home[: s.n] == a["id"]) & s.alive[: s.n])[0]
        held = int(np.bitwise_or.reduce(s.know[mem_a])) if mem_a.size else 0     # 教えられるのは生きた人が知っていることだけ
        ks = [k for k in TECHS if held >> k & 1 and not has(b, k) and all(has(b, q) for q in TECHS[k][2])]  # 前提を理解できること
        mem_b = np.nonzero((s.settle.home[: s.n] == b["id"]) & s.alive[: s.n] & s.adults(np.arange(s.n)))[0] if ks else []
        if not ks or len(mem_b) == 0 or s.rng.random() > s.language.factor(mem_a, b):   # 言葉の壁
            return
        k = ks[int(s.rng.integers(len(ks)))]
        s.know[mem_b[s.rng.random(len(mem_b)) < 0.1]] |= BIT[k]
        s.know[int(mem_b[0])] |= BIT[k]
        b["known"] = int(b.get("known", 0)) | (1 << k)
        self.stats["spread_teacher"] = self.stats.get("spread_teacher", 0) + 1

    def _teach(self, st, mem):
        """伝承: 集落の誰か（または文献）が知っていることを、知らない大人・成人した子が少しずつ覚える。"""
        s = self.sim
        if len(mem) == 0 or not st.get("known"):
            return
        adults = mem[s.adults(mem)]
        if adults.size == 0:
            return
        school = 2.0 if self.usable(st, 10) else 1.0
        held = int(np.bitwise_or.reduce(s.know[adults]))
        books = int(st.get("books", 0))
        for k in TECHS:
            if not (st["known"] >> k & 1):
                continue
            hold = (s.know[adults] & BIT[k]) != 0
            frac = float(hold.mean())
            # 師弟・親子: 持ち主が多いほど・学校があるほど覚えやすい。持ち主がいなくても文献から覚えられる（遅い）
            p = (0.02 + 0.08 * frac) * school if held >> k & 1 else (0.01 * school * (2.0 if has(st, 32) else 1.0) if books >> k & 1 else 0.0)   # 印刷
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
            ok &= st.get("ore", 0.0) >= RES_COST["ore"]
        if "mana" in need:
            ok &= self.sim.magic.land_mana(st) >= RES_COST["mana"]
        return ok

    def _consume(self, st, need) -> bool:
        """発明の材料を使う。全部そろっている時だけ、まとめて使う（一部だけ使って失敗、はしない）。"""
        if need is None:
            return True
        if not self._resources_ok(st, need):
            return False
        if "ore" in need:
            self.sim.magic.use_ore(st, RES_COST["ore"])
            self.stats["invent_ore"] = self.stats.get("invent_ore", 0.0) + RES_COST["ore"]
        if "mana" in need:
            self.sim.magic.use_land(st, RES_COST["mana"])
            self.stats["invent_mana"] = self.stats.get("invent_mana", 0.0) + RES_COST["mana"]
        return True

    def _invent(self, st, mem):
        """研究者の研究で、選んだ技術の進み具合が貯まる。貯まって資源もあれば発明。魔法の研究は事故もある。"""
        s = self.sim
        res = mem[(s.job[mem] == G.J_RESEARCH) & s.alive[mem]]
        gain = st.pop("research_now", 0.0)
        if res.size == 0 or gain <= 0:
            return
        genius = bool((s.ranks[res, G.F_RESEARCH] >= 7).any())
        cands = self.available(st, genius)   # 研究（理屈）は材料なしでも進む。完成の時に材料がそろうまで待つ
        if not cands:
            return
        if not st.get("target_tech") in [c[0] for c in cands]:
            st["target_tech"] = self.choose(st, cands, res, mem)
        k = st["target_tech"]
        cost = next(c[1] for c in cands if c[0] == k)
        leap = next(c[2] for c in cands if c[0] == k)
        rp = st.setdefault("rp", {})
        rp[k] = rp.get(k, 0.0) + gain
        if k in MAGIC:
            self._accident(st, res)
            res = res[s.alive[res]]                        # 事故で亡くなった人は発明者にしない
            if res.size == 0:
                return
        if rp[k] < cost:
            return
        if not self._consume(st, TECHS[k][4]):             # 材料が足りなければ、そろうまで待つ
            self.stats["invent_wait"] = self.stats.get("invent_wait", 0) + 1
            return
        who = int(res[np.argmax(s.ability[res, G.F_RESEARCH] + s.ranks[res, G.F_RESEARCH] * 10)])
        s.know[res] |= BIT[k]                              # 発明者と研究者仲間が知る
        st["known"] = int(st.get("known", 0)) | (1 << k)
        rp[k] = 0.0
        st["target_tech"] = None
        self.stats["genius_leaps"] += int(leap)
        if k in self.first:
            self.stats["independent" if k not in self.lost_once.get(st["id"], set()) else "reinventions"] += 1
            s.event(f"{st['name']}で「{NAME[k]}」が発明された（{s.nm(who)}）", settlement=st["id"], person=who)
        else:
            self.first[k] = {"t": s.t, "settlement": st["id"], "person": who}
            self.stats["inventions"] += 1
            s.event(level=3, text=f"世界で初めて「{NAME[k]}」が発明された（{st['name']}・{s.nm(who)}{'・天才の飛躍' if leap else ''}）",
                    settlement=st["id"], person=who)
        s.gain(np.array([who]), G.F_RESEARCH, 20.0)

    def choose(self, st, cands, res, mem) -> int:
        """次に研究する技術: 安い・魔法の才能があれば魔法・学んだ価値・研究の方向（状況）・少しの好み。"""
        s = self.sim
        vals = st.setdefault("tech_v", {})
        mag = float(s.ranks[res, G.F_MAGIC].mean()) if len(res) else 2.0
        dirw = self.direction(st, mem)
        def score(c):
            k = c[0]
            return (-c[1] / 1000 + (0.5 * (mag - 2) if k in MAGIC else 0) + vals.get(k, 0) + 0.6 * dirw.get(TECHS[k][1], 0.0)
                    + s.rng.random() * 0.3)
        return max(cands, key=score)[0]

    def _accident(self, st, res):
        """魔法の研究の事故: まれに研究者がけがをし、ごくまれに亡くなる。"""
        s = self.sim
        if s.rng.random() > 0.02:
            return
        v = int(res[int(s.rng.integers(res.size))])
        self.stats["magic_accidents"] += 1
        lost = self.sim.magic.use_land(st, ACCIDENT_MANA)          # 事故の費用: 失われた魔力
        self.stats["accident_mana"] = self.stats.get("accident_mana", 0.0) + lost
        dmg = float(s.rng.uniform(20, 120))                         # けがの重さ（HP が 0 以下で死亡）
        s.hp[v] = max(0.0, float(s.hp[v]) - dmg)
        if s.hp[v] <= 0:
            s.alive[v] = False
            s.mark_dead(np.array([v]), 6)
            self.stats["deaths_magic"] += 1
            s.event(f"{st['name']}で魔法の研究中に事故が起き、研究者{s.nm(v)}が亡くなった", settlement=st["id"], person=v)
        else:
            s.event(f"{st['name']}で魔法の研究中に事故が起き、研究者{s.nm(v)}がけがをした（HP {s.hp[v]:.0f}）", settlement=st["id"], person=v)

    # ---------- 伝播 ----------
    def spread(self, src_person: int, dst):
        """商人が着いた集落で、自分の知っている技術を 1 つ伝えることがある（秘匿の国からは伝わりにくい）。"""
        s = self.sim
        k_all = int(s.know[src_person]) & ~int(dst.get("known", 0))
        if not k_all or not dst["alive"]:
            return
        src_n = s.settle.list[int(s.settle.home[src_person])].get("nation", -1) if s.settle.home[src_person] >= 0 else -1
        p = 0.2 * s.language.factor([src_person], dst)     # 言葉が通じなければ伝わりにくい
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
            if s.rng.random() > (0.02 if x.get("secret") else 0.1) * s.language.between(cx, cy):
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
        m = 1.0 + 0.10 * has(st, 0) + 0.15 * has(st, 1) + 0.05 * has(st, 19) + 0.10 * has(st, 18) + 0.30 * has(st, 36)
        return m

    def research_mult(self, st) -> float:
        """研究の速さ（電気・計算機）。"""
        return (1.2 if has(st, 35) else 1.0) * (1.3 if has(st, 40) else 1.0)

    def direction(self, st, mem) -> dict:
        """研究の方向（分野ごとの重み）。集落の状況で決まり、記録する。"""
        s = self.sim
        w: dict[str, float] = {}
        def add(f, v):
            w[f] = w.get(f, 0.0) + v
        if st.get("hungry_checks", 0) > 0:
            add("農業", 1.0); add("保存", 0.5)
        if len(mem) and float((s.sick[mem] > 0).mean()) > 0.05:
            add("医療", 1.0)
        nid = st.get("nation", -1)
        if nid >= 0 and any(s.nations.rel[k]["war"] for k in s.nations.active if nid in k):
            add("軍事", 1.0)
        if s.ocean.coastal(st) is not None:
            add("海洋", 0.3)
        if s.magic.deposits_in(st) or s.underground.can_dig(st):
            add("資源", 0.3)
        if st.get("econ", 0) >= 2:
            add("交通", 0.4); add("通信", 0.3)
        pol = st.get("policy")
        if pol == "研究":
            add("知識", 0.5); add("動力", 0.3)
        elif pol == "軍備":
            add("軍事", 0.5)
        if w:
            top = max(w, key=w.get)
            st["direction"] = top
            self.stats[f"dir_{top}"] = self.stats.get(f"dir_{top}", 0) + 1
        return w

    def medicine(self, st) -> float:
        """病気の死亡率に掛ける倍率（医療・治癒魔法で下がる）。"""
        m = 1.0
        if has(st, 6):
            m = 0.2
        elif has(st, 5):
            m = 0.4
        elif has(st, 4):
            m = 0.7
        m *= (0.6 if has(st, 37) else 1.0) * (0.6 if has(st, 38) else 1.0)   # 予防接種・抗生物質
        m *= st.get("bless_heal", 1.0)            # 癒しの神の加護
        m *= st.get("doctor_mult", 1.0)           # 049: 医師の手当て（疫病の時）
        if has(st, 17) and st.get("healing"):
            m *= 1 - 0.4 * float(st["healing"])   # 術者の数と適性による効き
        return m

    def med_stage(self, st) -> str:
        return "衛生" if has(st, 6) else ("医術" if has(st, 5) else ("薬草学" if has(st, 4) else "なし"))

    def hygiene(self, st) -> float:
        return min(0.9, (0.6 if has(st, 6) else (0.3 if has(st, 5) else 0.0)) + st.get("tame_hyg", 0.0))   # 049: 従魔のスライムの清掃

    def disease(self):
        """病気（10 分ごと・全員）: 発症 → 回復 か 死亡。乳幼児と高齢者は発症しやすい。
        うつる病気は、集落の中で病人の割合・混み具合・衛生で広がり、病人が移動すれば一緒に運ばれる。
        医療は 死亡を減らし回復を早める。観測（実際の発症・回復・死亡・人年）と、医療の期待値を分けて記録する。"""
        from .species import SPECIES
        from .sim import ADULT, LIFE, YEAR
        s = self.sim
        idx = np.nonzero(s.alive[: s.n])[0]
        if idx.size == 0:
            return
        sp = s.species[idx]
        age_y = s.age[idx] / YEAR
        frac = s.age[idx] / (LIFE[sp] * YEAR)
        band = np.where(age_y < 0.3 * ADULT[sp], 0, np.where(frac >= 0.8, 1, 2))
        span = np.where(band == 0, 0.3 * ADULT[sp], np.where(band == 1, 0.2 * LIFE[sp], 0.5 * LIFE[sp]))
        base = np.array([HAZARD["乳幼児"], HAZARD["高齢"], HAZARD["その他"]])[band] / span
        base = np.where(sp == 6, 0.0, base)              # 不死族は病気にならない
        home = s.settle.home[idx]
        mult = np.ones(idx.size)
        stage = np.full(idx.size, "なし", dtype=object)
        for st in s.settle.list:
            if st["alive"]:
                m = home == st["id"]
                if m.any():
                    mult[m] = st.get("med_mult", 1.0)
                    stage[m] = self.med_stage(st)
        names = ("乳幼児", "高齢", "その他")
        # 人年（観測の分母）
        for b in range(3):
            for stg in ("なし", "薬草学", "医術", "衛生"):
                k = (b == band) & (stage == stg)
                if k.any():
                    key = f"{names[b]}・{stg}"
                    self.person_years[key] = self.person_years.get(key, 0.0) + float(k.sum()) * CHECK_YEARS
        sick = s.sick[idx] > 0
        # 発症（うつらない病気）
        clim = getattr(s, "climate", None)
        p_on = 1 - (1 - base * ONSET_K * (clim.disease_mult() if clim else 1.0)) ** CHECK_YEARS   # 冬は病気にかかりやすい
        on = ~sick & (s.rng.random(idx.size) < p_on)
        s.sick[idx[on]] = 1
        self.stats["onsets"] = self.stats.get("onsets", 0) + int(on.sum())
        self._infect(idx, home, sick)
        # 病人: 回復か死亡（医療で死亡が減り、回復が早まる）
        ill = sick
        r = s.rng.random(idx.size)
        p_die = P_DIE * mult
        p_rec = P_REC + (1 - mult) * 0.3
        die = ill & (r < p_die)
        rec = ill & ~die & (r < p_die + p_rec)
        s.sick[idx[rec]] = 0
        self.stats["recoveries"] = self.stats.get("recoveries", 0) + int(rec.sum())
        # 期待値（医療がなければ亡くなっていた見込み − 実際の見込み）。観測とは別に記録する
        saved = ill * (P_DIE - p_die)
        for b in range(3):
            self.saved_by[names[b]] = self.saved_by.get(names[b], 0.0) + float(saved[band == b].sum())
        dead = idx[die]
        if dead.size:
            s.alive[dead] = False
            s.mark_dead(dead, 3)
            s.sick[dead] = 0
            self.stats["deaths_disease"] += int(dead.size)
            for d, b, stg in zip(dead, band[die], stage[die]):
                key = f"{SPECIES[int(s.species[d])]['name']}・{names[int(b)]}"
                self.disease_by[key] = self.disease_by.get(key, 0) + 1
                k2 = f"{names[int(b)]}・{stg}"
                self.deaths_by_stage[k2] = self.deaths_by_stage.get(k2, 0) + 1

    def _infect(self, idx, home, sick_before):
        """うつる病気（sick=2）: 集落の中で、病人の割合 × 混み具合 ×（1 − 衛生）で広がる。まれに新しく発生する。"""
        s = self.sim
        for st in s.settle.list:
            if not st["alive"]:
                continue
            m = home == st["id"]
            n = int(m.sum())
            if n == 0:
                continue
            mem = idx[m]
            if s.rng.random() < OUTBREAK * n / 100:                      # 新しい流行の始まり
                v = int(mem[int(s.rng.integers(n))])
                if s.sick[v] == 0:
                    s.sick[v] = 2
                    self.stats["outbreaks"] = self.stats.get("outbreaks", 0) + 1
            inf = int((s.sick[mem] == 2).sum())
            if inf == 0:
                continue
            crowd = min(2.0, n / max(1.0, st["houses"] * 4))
            p = BETA * inf / n * crowd * (1 - self.hygiene(st))
            new = (s.sick[mem] == 0) & (s.rng.random(n) < p)
            s.sick[mem[new]] = 2
            self.stats["infections"] = self.stats.get("infections", 0) + int(new.sum())

    def rates(self) -> dict:
        """観測: 1000 人年あたりの病死（年齢・医療の段階別）。"""
        return {k: round(1000 * self.deaths_by_stage.get(k, 0) / v, 2) for k, v in self.person_years.items() if v >= 100}

    def summary(self) -> dict:
        s = self.sim
        live = [st for st in s.settle.list if st["alive"]]
        cnt = {NAME[k]: sum(1 for st in live if has(st, k)) for k in TECHS}
        use = {NAME[k]: sum(1 for st in live if self.usable(st, k)) for k in (10, 13, 15, 17)}
        return {"発明された技術": len(self.first), "技術を持つ集落の数": {k: v for k, v in cnt.items() if v},
                "実際に使えている集落の数": use,
                "伝播": {"商人": self.stats["spread_trade"], "条約": self.stats["spread_treaty"], "教師": self.stats.get("spread_teacher", 0),
                       "文献の写し": self.stats.get("spread_books", 0), "文献から学んだ": self.stats["from_books"]},
                "病死(種族・年齢)": dict(sorted(self.disease_by.items(), key=lambda x: -x[1])[:8]),
                "医療で防げた見込み(期待値)": {k: round(v, 1) for k, v in self.saved_by.items()},
                "病死/1000人年(観測)": self.rates(),
                "発症・感染・回復": {"発症": self.stats.get("onsets", 0), "感染": self.stats.get("infections", 0),
                                 "流行": self.stats.get("outbreaks", 0), "回復": self.stats.get("recoveries", 0)}}
