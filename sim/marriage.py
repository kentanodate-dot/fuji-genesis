"""婚姻の台帳と国ごとの婚姻制度（GPT_TASK:040-C。この架空世界のシミュレーションの規則）。

- 台帳（rel）が正本: 夫婦 1 組ごとに 2 人の ID・始まり・終わり・終わった理由。今の配偶者は cur（人 → 配偶者の一覧）
- 互換: 人の配列の spouse は「最初の（今いる）配偶者」。台帳と食い違わないように、結婚・死別はここだけで行う
- 制度: 国ごと（国のない集落は「一夫一妻・同性婚なし」の慣習）に 一夫一妻／一夫多妻／一妻多夫／複婚（性別を問わない）と、
  それとは別に同性婚を許すか、配偶者の上限（3〜4）。国の歴史の中でときどき変わる。変わっても今ある夫婦は解消しない（経過措置）
- 2 人目からの結婚: 制度が許し、今の配偶者全員の同意（社交性・嫉妬から）と、暮らしを支える力（お金・強さ・名声）がある時だけ
"""
from __future__ import annotations

import numpy as np

KINDS = ("一夫一妻", "一夫多妻", "一妻多夫", "複婚")
KIND_P = (0.50, 0.25, 0.10, 0.15)       # 国ができた時の制度（暫定）
SAME_SEX_P = 0.35                       # 同性婚を許す国の割合（暫定・制度とは別に決める）
LAW_CHECK = 600                         # 制度が変わるかを見る間隔（世界の時間）
LAW_CHANGE_P = 0.01                     # 1 回あたり、国の制度が変わる確率（暫定）
CUSTOM = {"kind": "一夫一妻", "same_sex": False, "max": 1, "since": 0}
SUPPORT_CASH = 15.0                     # 配偶者 1 人あたり、暮らしを支えるのに要るお金の目安


class Marriage:
    def __init__(self, sim):
        self.sim = sim
        self.rng = np.random.default_rng(sim.seed * 17 + 9 + 1000 * sim.season)   # 本体の乱数の流れを変えない
        self.rel: list[dict] = []
        self.cur: dict[int, list[int]] = {}
        self.migrated = False
        self.last_law = 0
        self.history: list[dict] = []       # 制度の移り変わり（博物館用）
        self.stats = {"weddings": 0, "multi": 0, "same_sex": 0, "widowed": 0, "law_changes": 0}

    # ---- 台帳 ----
    def spouses(self, i: int) -> list[int]:
        return self.cur.get(int(i), [])

    def wed(self, i: int, j: int, t: float):
        s = self.sim
        i, j = int(i), int(j)
        if j in self.spouses(i):
            return
        self.rel.append({"a": i, "b": j, "t0": int(t), "t1": None, "why": None})
        for x, y in ((i, j), (j, i)):
            self.cur.setdefault(x, []).append(y)
            if s.spouse[x] < 0:
                s.spouse[x] = y
        self.stats["weddings"] += 1
        if len(self.cur[i]) > 1 or len(self.cur[j]) > 1:
            self.stats["multi"] += 1
        if s.sex[i] == s.sex[j]:
            self.stats["same_sex"] += 1

    def end(self, i: int, j: int, why: str, t: float):
        s = self.sim
        for r in reversed(self.rel):
            if r["t1"] is None and {r["a"], r["b"]} == {i, j}:
                r["t1"], r["why"] = int(t), why
                break
        for x, y in ((i, j), (j, i)):
            lst = self.cur.get(x, [])
            if y in lst:
                lst.remove(y)
            if not lst:
                self.cur.pop(x, None)
            if s.spouse[x] == y:
                s.spouse[x] = lst[0] if lst else -1     # 最初の配偶者が亡くなったら、残る配偶者を最初にする

    def migrate(self):
        """古い保存の夫婦（spouse の配列だけ）を台帳へ移す。双方が一致している組だけ（1 回）。"""
        s = self.sim
        self.migrated = True
        idx = np.nonzero(s.alive[: s.n] & (s.spouse[: s.n] >= 0))[0]
        for i in idx.tolist():
            j = int(s.spouse[i])
            if i < j and s.alive[j] and int(s.spouse[j]) == i and j not in self.spouses(i):
                self.rel.append({"a": i, "b": j, "t0": int(s.t), "t1": None, "why": "移行"})
                self.cur.setdefault(i, []).append(j)
                self.cur.setdefault(j, []).append(i)

    def deaths(self) -> list[int]:
        """亡くなった人の結婚を終える（死別）。残された人の一覧を返す（トラウマに使う）。"""
        s = self.sim
        left = []
        for i in [k for k in self.cur if not s.alive[k]]:
            for j in list(self.cur.get(i, [])):
                self.end(i, j, "死別", s.t)
                if s.alive[j]:
                    left.append(j)
                    self.stats["widowed"] += 1
        return left

    # ---- 制度 ----
    def law_of(self, i: int) -> dict:
        s = self.sim
        h = int(s.settle.home[i])
        if h < 0:
            return CUSTOM
        nid = s.settle.list[h].get("nation")
        if nid is None or nid < 0:
            return CUSTOM
        n = s.nations.list[nid] if 0 <= nid < len(s.nations.list) else None
        if not n or not n.get("alive"):
            return CUSTOM
        if "marriage" not in n:
            n["marriage"] = self._new_law()
        return n["marriage"]

    def _new_law(self) -> dict:
        k = KINDS[int(self.rng.choice(len(KINDS), p=KIND_P))]
        return {"kind": k, "same_sex": bool(self.rng.random() < SAME_SEX_P), "max": 1 if k == "一夫一妻" else int(self.rng.integers(3, 5)),
                "since": int(self.sim.t)}

    def can_wed(self, i: int, j: int) -> bool:
        """制度が i と j の結婚を許すか（2 人とも、それぞれの今の配偶者の数で判断）。"""
        s = self.sim
        same = bool(s.sex[i] == s.sex[j])
        for x, y in ((i, j), (j, i)):
            law = self.law_of(x)
            if same and not law["same_sex"]:
                return False
            k = len(self.spouses(x))
            if k == 0:
                continue
            if k >= law["max"]:
                return False
            kind, male = law["kind"], bool(s.sex[x] == 1)
            ok = kind == "複婚" or (kind == "一夫多妻" and male and s.sex[y] == 0) or (kind == "一妻多夫" and not male and s.sex[y] == 1)
            if not ok:
                return False
        return True

    def consent_and_support(self, i: int) -> bool:
        """もう配偶者がいる人が次の結婚をする時: 今の配偶者全員の同意と、暮らしを支える力。"""
        s = self.sim
        sp = self.spouses(i)
        if not sp:
            return True
        for k in sp:
            if self.rng.random() > (0.5 + 0.5 * float(s.social[k])) * (1.0 - float(s.jealousy[k])):
                self.stats["multi_refused"] = self.stats.get("multi_refused", 0) + 1
                return False                                 # 反対された
        strong = int(s.kills[i]) >= 3 or i in s.legends.heroes or float(s.ability[i].max()) >= 40   # 強さ・名声・腕（稼ぐ力）
        ok = strong or float(s.cash[i]) >= SUPPORT_CASH * len(sp)
        if not ok:
            self.stats["multi_poor"] = self.stats.get("multi_poor", 0) + 1
        return ok

    def step(self):
        s = self.sim
        if not self.migrated:
            self.migrate()
        if s.t - self.last_law < LAW_CHECK:
            return
        self.last_law = int(s.t)
        for n in s.nations.list:
            if not n.get("alive"):
                continue
            if "marriage" not in n:
                n["marriage"] = self._new_law()
                self._record(n, None)
            elif self.rng.random() < LAW_CHANGE_P:
                old = dict(n["marriage"])
                n["marriage"] = self._new_law()
                if (old["kind"], old["same_sex"]) != (n["marriage"]["kind"], n["marriage"]["same_sex"]):
                    self.stats["law_changes"] += 1
                    self._record(n, old)

    def _record(self, n: dict, old: dict | None):
        s, law = self.sim, n["marriage"]
        self.history.append({"t": int(s.t), "nation": n["id"], "name": n["name"], "kind": law["kind"], "same_sex": law["same_sex"],
                             "max": law["max"], "old": old["kind"] if old else None})
        self.history = self.history[-300:]
        if old is None:
            return                                           # 建国時の制度は国の情報に出すだけ（事件は変わった時）
        ss = "・同性婚も認める" if law["same_sex"] else ""
        s.event(f"{n['name']}の婚姻の制度が{old['kind']}から{law['kind']}に変わった{ss}（今の夫婦はそのまま）", level=2, type="婚姻制度",
                nation=n["id"])

    def summary(self) -> dict:
        alive = sum(1 for i in self.cur if self.sim.alive[i])
        multi = sum(1 for i, v in self.cur.items() if len(v) > 1 and self.sim.alive[i])
        return {**{k: v for k, v in self.stats.items()}, "married_alive": alive, "multi_alive": multi, "laws": self.history[-20:]}
