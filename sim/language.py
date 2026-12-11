"""言語と文字（Issue #4・SPEC: 言語・文字）。低負荷の抽象データ（文法は作らない）。

- 言語の種類: 基本の 7 種族にそれぞれの言葉（種族語）。混血の子は母の言葉。国ができてしばらくすると国の言葉が分かれる（派生元を記録）
- 文字: 文字を知る国・集落の言葉は書ける（script）。遺跡の文献はその集落の言葉で書かれる
- 共通語: 言葉の違う集落の間で交易（商人・物々交換）が重なると、その 2 つの言葉の共通語が生まれ、商人が覚える
- 翻訳: 技術「翻訳魔法」（魔法理論・魔力）と「辞書」（文字・学校）。知っている集落は、どの言葉でも理解できる
- 言葉の壁: 知識の伝わり方（商人・教師・条約）は、共通の言葉か翻訳がなければ 3 割に。条約の信用の上がり方は半分に
- 古代文字: 遺跡の言葉を知る（または翻訳できる）なら普通の速さ、知らなければ 5 分の 1 の速さで解読。
  前世の記憶に目覚めた転生者は、前世の言葉を読める（前世で知らなかった言葉は読めない）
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
        ids = np.asarray(ids)
        if ids.size == 0:
            return set()
        return set(np.unique(s.lang[ids]).tolist()) | set(np.unique(s.lang2[ids][s.lang2[ids] >= 0]).tolist())

    def translates(self, st) -> bool:
        from .tech import has
        return bool(st) and (has(st, T_DICTIONARY) or has(st, T_TRANSLATE_MAGIC))

    def factor(self, a_ids, st_b) -> float:
        """a の人々（の言葉）と、集落 b の言葉が通じるか。通じなければ 0.3（翻訳があれば 1）。"""
        s = self.sim
        if st_b is None:
            return 1.0
        mem = np.nonzero((s.settle.home[: s.n] == st_b["id"]) & s.alive[: s.n])[0]
        if self.langs_of(a_ids) & self.langs_of(mem) or self.translates(st_b):
            return 1.0
        self.stats["barrier_blocks"] += 1
        return 0.3

    def common(self, st_a, st_b) -> bool:
        s = self.sim
        ma = np.nonzero((s.settle.home[: s.n] == st_a["id"]) & s.alive[: s.n])[0]
        return self.factor(ma, st_b) >= 1.0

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
        """遺跡の言葉を知る（または翻訳・前世の記憶）なら 1、知らなければ 0.2。"""
        s = self.sim
        rl = ruin.get("lang")
        if rl is None or self.translates(st) or rl in self.langs_of(readers):
            return 1.0
        for i in readers:
            k = s.soul_of.get(int(i))
            if k and k in s.awakened and s.legends.souls_perm.get(k, {}).get("lang") == rl:
                return 1.0                               # 前世で使っていた言葉
        return 0.2

    def summary(self):
        s = self.sim
        a = s.alive[: s.n]
        cnt = np.bincount(s.lang[: s.n][a], minlength=len(self.langs)) if a.any() else np.zeros(len(self.langs), int)
        return {"話されている言葉": {lg["name"]: int(cnt[lg["id"]]) for lg in self.langs if cnt[lg["id"]]},
                "国の言葉": self.stats["nation_langs"], "共通語": self.stats["pidgins"], "死語": [lg["name"] for lg in self.langs if lg["dead"]],
                "文字のある言葉": sum(1 for lg in self.langs if lg["script"])}
