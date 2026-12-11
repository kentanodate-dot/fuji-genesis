"""種族の暮らし（SPEC: 不死族・混血・新種族・種族の絶滅と再出現・富士出生の種族割合のシーズン変動・種族別の生存条件）。

- 混血: 子の血の割合 = 両親の平均。種族は血の割合から決まる（8 割を超える血の種族に戻る。そうでなければ上位 2 つの混血）
- 世代: 混血の子は 親の世代 + 1。3 世代以上・50 人以上の混血は新種族として認める（名前・認めた時を記録し、次の期の富士出生に加わる）
- 不死族: 毎回 1 の魔力で生きる（土地の魔力、なければ自分の蓄え。不死族の蓄えは回復しない）。どちらもなければ弱り、体力が尽きれば死ぬ（死因「魔力の枯渇」）。病気にならない
- 絶滅: その期の中で、いた種族がいなくなれば記録する。次の期にまた富士山から生まれることはあり得る（保証しない）
- 富士出生の重み: 期の終わりに「前の重み × 0.7 + その期の人口の最大の割合 × 0.3」。出たことのある種族には最低の確率（0.5%）を残す
  （最低の確率の合計は 20% まで）。合計は 1。総出生 7200/期・固定の種族比率なし・才能の累積強化なし
"""
from __future__ import annotations

import numpy as np

from .species import BASE, N_BASE, PAIR_ID, SPECIES, UNDEAD

GEN_NEW = 3
POP_NEW = 50
FLOOR = 0.005
FLOOR_CAP = 0.2


def species_of(blood: np.ndarray) -> int:
    """血の割合から種族を決める。"""
    top = np.argsort(-blood)
    if blood[top[0]] >= 0.8:
        return int(top[0])
    a, b = sorted((int(top[0]), int(top[1])))
    return PAIR_ID.get((a, b), int(top[0]))


class Peoples:
    def __init__(self, sim):
        self.sim = sim
        from .species import PROVISIONAL_FUJI_WEIGHTS
        w = np.array(PROVISIONAL_FUJI_WEIGHTS, float)
        self.fuji_w = w / w.sum()
        self.recognized: dict[int, dict] = {}       # 新種族として認められた混血（種族 ID → 記録）
        self.seen: set[int] = set()                  # この期に一度でもいた種族
        self.peak: dict[int, int] = {}
        self.extinct: dict[int, float] = {}
        self.stats = {"hybrid_births": 0, "throwbacks": 0, "new_species": 0, "undead_mana": 0.0, "undead_land_mana": 0.0,
                      "deaths_mana": 0, "species_extinct": 0}

    # ---------- 出生 ----------
    def fuji_species(self) -> int:
        s = self.sim
        return int(s.rng.choice(len(SPECIES), p=self.fuji_w))

    def set_blood(self, i, sp, mother=-1, father=-1):
        s = self.sim
        if mother >= 0 and father >= 0:
            b = (s.blood[mother] + s.blood[father]) / 2
            s.blood[i] = b
            g = max(int(s.gen[mother]), int(s.gen[father]))
            new = species_of(b)
            s.species[i] = new
            if new >= N_BASE:
                s.gen[i] = g + 1
                self.stats["hybrid_births"] += 1
            else:
                s.gen[i] = 0
                if int(s.species[mother]) >= N_BASE or int(s.species[father]) >= N_BASE:
                    self.stats["throwbacks"] += 1       # 先祖返り
            return int(new)
        b = np.zeros(N_BASE, np.float32)
        if sp < N_BASE:
            b[sp] = 1.0
        else:
            pa, pb = SPECIES[sp]["pair"]
            b[pa] = b[pb] = 0.5
        s.blood[i] = b
        s.gen[i] = GEN_NEW if sp >= N_BASE else 0       # 新種族として富士から生まれた人は安定した世代
        return sp

    # ---------- 毎回 ----------
    def step(self):
        self._undead()
        self._census()

    def _undead(self):
        """不死族は魔力で生きる。自分の魔力 → 土地の魔力。足りなければ体力が減り、尽きれば死ぬ。"""
        s = self.sim
        ids = np.nonzero(s.alive[: s.n] & (s.species[: s.n] == UNDEAD))[0]
        if ids.size == 0:
            return
        for i in ids:                                    # まず土地の魔力、足りなければ自分の蓄え（回復しない）
            got = s.magic.use_land({"x": int(s.x[i]), "y": int(s.y[i]), "radius": 2}, 1.0)
            self.stats["undead_land_mana"] += got
            if got >= 1.0 - 1e-9:
                continue
            if s.mana[i] >= 1.0:
                s.magic.spend(np.array([i]), 1.0)
                self.stats["undead_mana"] += 1.0
            else:
                s.hp[i] -= 25.0
                if s.hp[i] <= 0:
                    s.alive[i] = False
                    s.mark_dead(np.array([i]), 8)
                    self.stats["deaths_mana"] += 1

    def _census(self):
        """種族ごとの人数: 新種族の認定・絶滅の記録・繁栄（最大の割合）の記録。"""
        s = self.sim
        ids = np.nonzero(s.alive[: s.n])[0]
        cnt = np.bincount(s.species[ids], minlength=len(SPECIES)) if ids.size else np.zeros(len(SPECIES), int)
        tot = max(1, ids.size)
        for sp in np.nonzero(cnt)[0]:
            sp = int(sp)
            self.seen.add(sp)
            self.peak[sp] = max(self.peak.get(sp, 0), int(cnt[sp]))
            self.share = getattr(self, "share", {})
            self.share[sp] = max(self.share.get(sp, 0.0), cnt[sp] / tot)
        for sp in list(self.seen):
            if cnt[sp] == 0 and sp not in self.extinct and self.peak.get(sp, 0) >= 5 and s.endtimes.phase == "平時":
                self.extinct[sp] = s.t
                self.stats["species_extinct"] += 1
                s.event(f"{SPECIES[sp]['name']}がこの世界から姿を消した（この期での絶滅）")
        for sp in range(N_BASE, len(SPECIES)):
            if sp in self.recognized or cnt[sp] < POP_NEW:
                continue
            m = ids[(s.species[ids] == sp) & (s.gen[ids] >= GEN_NEW)]
            if m.size >= POP_NEW:
                name = SPECIES[sp]["name"].replace("の混血", "の民")
                self.recognized[sp] = {"name": name, "t": s.t, "season": s.season, "pop": int(m.size)}
                self.stats["new_species"] += 1
                s.event(f"新しい種族「{name}」が生まれた（{SPECIES[sp]['name']}が {GEN_NEW} 世代以上続き {m.size} 人）")

    # ---------- 期の終わり ----------
    def next_weights(self):
        """次の期の富士出生の重み: 前の重み × 0.7 ＋ この期の最大の割合 × 0.3。出たことのある種族に最低の確率。合計 1。"""
        share = np.zeros(len(SPECIES))
        for sp, v in getattr(self, "share", {}).items():
            if sp < N_BASE or sp in self.recognized:
                share[sp] = v
        w = 0.7 * self.fuji_w + 0.3 * (share / share.sum() if share.sum() > 0 else self.fuji_w)
        ever = [sp for sp in range(len(SPECIES)) if sp < N_BASE or sp in self.recognized]
        floor = min(FLOOR, FLOOR_CAP / max(1, len(ever)))
        for sp in range(len(SPECIES)):
            w[sp] = max(w[sp], floor) if sp in ever else 0.0
        return w / w.sum()

    def summary(self):
        s = self.sim
        ids = np.nonzero(s.alive[: s.n])[0]
        cnt = np.bincount(s.species[ids], minlength=len(SPECIES)) if ids.size else np.zeros(len(SPECIES), int)
        return {"混血": {SPECIES[k]["name"]: int(cnt[k]) for k in range(N_BASE, len(SPECIES)) if cnt[k]},
                "不死族": int(cnt[UNDEAD]), "新種族": [v["name"] for v in self.recognized.values()],
                "この期の絶滅": [SPECIES[k]["name"] for k in self.extinct], "富士出生の重み": {
                    SPECIES[k]["name"]: round(float(self.fuji_w[k]), 3) for k in range(len(SPECIES)) if self.fuji_w[k] > 0}}
