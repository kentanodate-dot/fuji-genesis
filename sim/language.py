"""言語と文字（Issue #4・SPEC: 言語・文字）。低負荷の抽象データ（文法は作らない）。

- 言語の種類: 基本の 7 種族にそれぞれの言葉（種族語）。混血の子は母の言葉。国ができてしばらくすると国の言葉が分かれる（派生元を記録）
- 文字: 文字を知る国・集落の言葉は書ける（script）。遺跡の文献はその集落の言葉で書かれる
- 共通語: 言葉の違う集落の間で交易（商人・物々交換）が重なると、その 2 つの言葉の共通語が生まれ、商人が覚える
- 通じやすさ（0.3〜1）: 相手の言葉を話す人（通訳）が集落にどれだけいるか（10% か 5 人で満額）。1 人いれば全員が分かる、にはしない
- 辞書: 技術「辞書」を知る集落は、交易・教師で接した言葉ごとに、文字の読める研究者が少しずつ辞書を作る（対応した言葉だけ 0.8）
- 翻訳魔法: 技術「翻訳魔法」を知り魔力のある術者が、魔力 3 を使って通じさせる（その時だけ 1）
- 言葉の壁: 知識の伝わり方（商人・教師・条約）と信用の育ち方に、通じやすさを掛ける
- 古代文字: 遺跡の言葉を知る人がいれば普通の速さ。知らなくても、文字の読める研究者が比べて研究を重ねると
  少しずつ速くなる（0.2 → 1）。辞書が対応していれば 0.8、翻訳魔法なら 1（魔力を使う）。
  前世の記憶に目覚めた転生者は、前世の主な言葉・2 つ目の言葉を読める（前世で知らなかった言葉は読めない）
- 死語: 話す人がいなくなった言葉は死語として記録（遺跡の文献には残る）
"""
from __future__ import annotations

import numpy as np

from .species import BASE, N_BASE, SPECIES

T_TRANSLATE_MAGIC, T_DICTIONARY = 21, 22
NATION_LANG_CHECKS = 30         # 建国から 30 回（約 5 時間）で国の言葉が分かれる
PIDGIN_TRADES = 20


class Language:
    def __init__(self, sim):
        self.sim = sim
        self.langs: list[dict] = [{"id": k, "name": f"{BASE[k]['name']}語", "parent": None, "kind": "種族語", "script": False,
                                   "dead": False, "season": sim.season} for k in range(N_BASE)]
        self.trades: dict[tuple[int, int], int] = {}
        self.pidgin: dict[tuple[int, int], int] = {}
        self.stats = {"nation_langs": 0, "pidgins": 0, "barrier_blocks": 0, "dead_langs": 0, "learned_second": 0}

    # ---------- 生まれた時 ----------
    def born(self, i, mother):
        s = self.sim
        sp = int(s.species[i])
        if mother >= 0:
            s.lang[i] = s.lang[mother]                   # 母の言葉
        else:
            s.lang[i] = sp if sp < N_BASE else min(SPECIES[sp]["pair"])
        s.lang2[i] = -1

    def new_lang(self, name, parent, kind):
        lg = {"id": len(self.langs), "name": name, "parent": parent, "kind": kind, "script": False, "dead": False, "season": self.sim.season}
        self.langs.append(lg)
        return lg

    # ---------- 毎回 ----------
    def step(self):
        self._settlements()
        self._nations()
        self.build_dicts()
        self._dead()

    def _settlements(self):
        s = self.sim
        from .tech import has
        for st in s.settle.list:
            if not st["alive"]:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            if mem.size:
                st["lang"] = int(np.bincount(s.lang[mem]).argmax())
                if has(st, 9):
                    self.langs[st["lang"]]["script"] = True  # 文字を知る集落の言葉は書ける

    def _nations(self):
        """国ができてしばらくすると国の言葉が分かれる。国民は 2 つ目の言葉として少しずつ覚え、生まれる子は国の言葉で育つ。"""
        s = self.sim
        for n in s.nations.list:
            if not n["alive"]:
                continue
            if n.get("lang") is None and s.t - n["founded_t"] >= NATION_LANG_CHECKS * 600:
                cap = s.nations.capital(n)
                if cap is None or "lang" not in cap:
                    continue
                parent = cap["lang"]
                lg = self.new_lang(f"{n['name']}語", parent, "国語")
                n["lang"] = lg["id"]
                self.stats["nation_langs"] += 1
                s.event(f"{n['name']}の言葉が{self.langs[parent]['name']}から分かれて{lg['name']}になった", nation=n["id"])
            if n.get("lang") is not None:
                mem = s.nations.members(n)
                learn = mem[(s.lang[mem] != n["lang"]) & (s.lang2[mem] < 0) & (s.rng.random(mem.size) < 0.02)]
                s.lang2[learn] = n["lang"]
                self.stats["learned_second"] += int(learn.size)
                kids = mem[~s.adults(mem) & (s.lang[mem] != n["lang"])]
                s.lang[kids] = n["lang"]

    def _dead(self):
        s = self.sim
        a = s.alive[: s.n]
        spoken = set(np.unique(s.lang[: s.n][a]).tolist()) | set(np.unique(s.lang2[: s.n][a & (s.lang2[: s.n] >= 0)]).tolist())
        for lg in self.langs:
            if lg["dead"] or lg["id"] in spoken:
                continue
            if lg["kind"] != "種族語" or s.t > 6 * 3600:      # 種族語は最初の数時間は話す人が出てくるのを待つ
                if lg.get("ever"):
                    lg["dead"] = True
                    lg["dead_t"] = s.t
                    self.stats["dead_langs"] += 1
                    s.event(f"{lg['name']}を話す人がいなくなった（死語）")
        for k in spoken:
            if 0 <= k < len(self.langs):
                self.langs[k]["ever"] = True
                if self.langs[k]["dead"]:
                    self.langs[k]["dead"] = False

    # ---------- 言葉が通じるか ----------
    def langs_of(self, ids):
        s = self.sim
        ids = np.asarray(ids, int)
        if ids.size == 0:
            return set()
        return set(np.unique(s.lang[ids]).tolist()) | set(np.unique(s.lang2[ids][s.lang2[ids] >= 0]).tolist())

    def members(self, st):
        s = self.sim
        return np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]

    def translator(self, st, spend=True) -> bool:
        """翻訳魔法の術者がいれば、魔力 3 を使って通じさせる。"""
        from .tech import has
        s = self.sim
        if not has(st, T_TRANSLATE_MAGIC):
            return False
        who = s.magic.casters(st, T_TRANSLATE_MAGIC, 3.0)
        if who.size == 0:
            return False
        if spend:
            s.magic.spend(who[:1], 3.0)
            self.stats["translations"] = self.stats.get("translations", 0) + 1
        return True

    def factor(self, a_ids, st_b, spend=True) -> float:
        """a の人々の言葉が、集落 b でどれだけ通じるか（0.3〜1）。"""
        if st_b is None:
            return 1.0
        s = self.sim
        la = self.langs_of(a_ids)
        mem = self.members(st_b)
        if mem.size == 0 or not la:
            return 1.0
        speak = np.isin(s.lang[mem], list(la)) | np.isin(s.lang2[mem], list(la))
        ratio = min(1.0, float(speak.sum()) / max(5.0, 0.1 * mem.size))
        f = 0.3 + 0.7 * ratio
        from .tech import has
        if f < 0.8 and has(st_b, 41):
            f = 0.8                                          # 魔導通信
        if f < 0.8 and la & set(st_b.get("dicts", [])):
            f = 0.8                                          # 辞書が対応している言葉
        if f < 1.0 and self.translator(st_b, spend):
            f = 1.0
        if f < 1.0:
            self.stats["barrier_blocks"] += 1
        self._contact(st_b, la)
        return f

    def between(self, st_a, st_b) -> float:
        return self.factor(self.members(st_a), st_b, spend=False)

    def common(self, st_a, st_b) -> bool:
        return self.between(st_a, st_b) >= 0.8

    def _contact(self, st, langs):
        c = st.setdefault("contacts", [])
        for l in langs:
            if l != st.get("lang") and l not in c:
                c.append(l)

    def build_dicts(self):
        """辞書を知る集落: 接した言葉ごとに、文字の読める研究者が少しずつ辞書を作る。"""
        from .tech import BIT, has
        s = self.sim
        for st in s.settle.list:
            if not st["alive"] or not has(st, T_DICTIONARY):
                continue
            mem = self.members(st)
            res = mem[(s.job[mem] == 5) & ((s.know[mem] & BIT[9]) != 0)]
            if res.size == 0:
                continue
            prog = st.setdefault("dict_prog", {})
            d = st.setdefault("dicts", [])
            for l in st.get("contacts", []):
                if l in d:
                    continue
                prog[l] = prog.get(l, 0.0) + 0.02 * min(3, res.size)
                if prog[l] >= 1.0:
                    d.append(l)
                    self.stats["dicts"] = self.stats.get("dicts", 0) + 1
                    s.event(f"{st['name']}が{self.langs[l]['name']}の辞書を作った", settlement=st["id"])

    # ---------- 共通語 ----------
    def on_trade(self, st_a, st_b, merchants=()):
        """言葉の違う集落の間の交易が重なると共通語が生まれ、商人が覚える。"""
        s = self.sim
        la, lb = st_a.get("lang"), st_b.get("lang")
        if la is None or lb is None or la == lb:
            return
        k = (min(la, lb), max(la, lb))
        self.trades[k] = self.trades.get(k, 0) + 1
        if k not in self.pidgin and self.trades[k] >= PIDGIN_TRADES:
            lg = self.new_lang(f"{self.langs[k[0]]['name']}と{self.langs[k[1]]['name']}の共通語", k[0], "共通語")
            self.pidgin[k] = lg["id"]
            self.stats["pidgins"] += 1
            s.event(f"交易の中で{lg['name']}が生まれた")
        if k in self.pidgin:
            for i in merchants:
                if s.lang2[i] < 0:
                    s.lang2[i] = self.pidgin[k]

    # ---------- 古代文字 ----------
    def read_speed(self, ruin, st, readers) -> float:
        """遺跡の言葉を知る人がいれば 1。知らなくても研究を重ねると 0.2 → 1。辞書が対応 0.8、翻訳魔法 1、前世の言葉 1。"""
        s = self.sim
        rl = ruin.get("lang")
        if rl is None or rl in self.langs_of(readers):
            return 1.0
        for i in readers:
            k = s.soul_of.get(int(i))
            v = s.legends.souls_perm.get(k, {}) if k else {}
            if k in s.awakened and rl in (v.get("lang"), v.get("lang2")):
                return 1.0                               # 前世で使っていた言葉（主・2 つ目）
        study = ruin.get("study", 0.0)
        ruin["study"] = min(1.0, study + 0.01)           # 比べて研究を重ねる（知らない言葉でも少しずつ）
        sp = 0.2 + 0.8 * study
        if rl in st.get("dicts", []):
            sp = max(sp, 0.8)
        if sp < 1.0 and self.translator(st):
            sp = 1.0
        return sp

    def summary(self):
        s = self.sim
        a = s.alive[: s.n]
        cnt = np.bincount(s.lang[: s.n][a], minlength=len(self.langs)) if a.any() else np.zeros(len(self.langs), int)
        return {"話されている言葉": {lg["name"]: int(cnt[lg["id"]]) for lg in self.langs if cnt[lg["id"]]},
                "国の言葉": self.stats["nation_langs"], "共通語": self.stats["pidgins"], "死語": [lg["name"] for lg in self.langs if lg["dead"]],
                "文字のある言葉": sum(1 for lg in self.langs if lg["script"])}
