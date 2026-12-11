"""種族の暮らし（SPEC: 不死族・混血・新種族・種族の絶滅と再出現・富士出生の種族割合のシーズン変動・種族別の生存条件）。

- 混血: 子の血の割合 = 両親の平均。種族は血の割合から決まる（8 割を超える血の種族に戻る。そうでなければ上位 2 つの混血）
- 世代: 混血の子は 親の世代 + 1。3 世代以上・50 人以上の混血は新種族として認める（名前・認めた時を記録し、次の期の富士出生に加わる）
- 不死族: 毎回 1 の魔力で生きる（土地の魔力、なければ自分の蓄え。不死族の蓄えは回復しない）。どちらもなければ弱り、体力が尽きれば死ぬ（死因「魔力の枯渇」）。病気にならない
- 絶滅: その期の中で、いた種族がいなくなれば記録する。次の期にまた富士山から生まれることはあり得る（保証しない）
- 富士出生の重み（調整案。SPEC の確定変更ではない）: 期の終わりに種族ごとの評価を作る
    評価 = 期を通した人口の割合（平時の時間平均）× 0.6 ＋ 活動の実績 × 0.4
    活動の実績 = 生まれた数あたりの生きた時間（相対）・集落で暮らした割合・飢えと魔力切れの死の少なさ・発明と英雄（文明への貢献）
    環境: 次の期の魔力の濃さで不死族の評価を補正（魔力が薄ければ下がる）
    数の少ない種族（生まれた数が少ない）は前の重みに寄せて平滑化（低サンプル）
    次の重み = 前の重み × 0.7 ＋ 評価 × 0.3、ただし 1 期の変化は ±3 ポイントまで。出たことのある種族には最低 0.5%（合計 20% まで）。
    正規化の後でも 変化幅・最低の確率・合計 1 が守られるよう、繰り返して調整する。総出生 7200/期・固定の種族比率なし
- 不死族の暫定値: 繁殖なし・老衰なし・需要は 10 分ごとに魔力 1（土地 → 蓄え）。魔力切れの死は、場所（富士山からの距離）と周りの魔力の容量を記録して原因を測る
"""
from __future__ import annotations

import numpy as np

from .species import BASE, N_BASE, PAIR_ID, SPECIES, UNDEAD

GEN_NEW = 3
MAX_STEP = 0.03          # 1 期の重みの変化の上限（調整案）
SMOOTH_K = 50.0          # 低サンプルの平滑化（生まれた数がこれくらいで半分ずつ）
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
        n = len(SPECIES)
        self.acc = np.zeros(n)            # 平時の人口の時間合計（10 分ごとの人数の合計）
        self.acc_settled = np.zeros(n)    # 集落で暮らした人数の時間合計
        self.births = np.zeros(n)         # 生まれた数（富士＋自然）
        self.deaths = np.zeros(n)
        self.bad_deaths = np.zeros(n)     # 飢え・魔力切れで死んだ数（資源の不足）
        self.checks = 0
        self.mana_deaths_where: list[tuple] = []
        self.stats = {"hybrid_births": 0, "throwbacks": 0, "new_species": 0, "undead_mana": 0.0, "undead_land_mana": 0.0,
                      "deaths_mana": 0, "species_extinct": 0, "undead_deficit": 0}

    # ---------- 出生 ----------
    def fuji_species(self) -> int:
        s = self.sim
        return int(s.rng.choice(len(SPECIES), p=self.fuji_w))

    def on_death(self, ids, cause):
        s = self.sim
        sp = s.species[np.atleast_1d(np.asarray(ids, int))]
        np.add.at(self.deaths, sp, 1)
        if cause in (2, 8):
            np.add.at(self.bad_deaths, sp, 1)

    def set_blood(self, i, sp, mother=-1, father=-1):
        r = self._set_blood(i, sp, mother, father)
        self.births[r] += 1
        return r

    def _set_blood(self, i, sp, mother=-1, father=-1):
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
                self.stats["undead_deficit"] += 1
                if s.hp[i] <= 0:                          # 魔力切れの死の場所と周りの魔力の容量（原因の測定）
                    fx, fy = s.world.fuji
                    y0, x0 = max(0, int(s.y[i]) - 2), max(0, int(s.x[i]) - 2)
                    self.mana_deaths_where.append((int(abs(int(s.x[i]) - fx) + abs(int(s.y[i]) - fy)),
                                                   round(float(s.magic.cap[y0:y0 + 5, x0:x0 + 5].sum()), 1), s.endtimes.phase))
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
        if s.endtimes.phase == "平時":                     # 評価は平時の暮らしで（終焉の時期は含めない）
            self.acc += cnt
            st_ids = ids[s.settle.home[ids] >= 0]
            if st_ids.size:
                self.acc_settled += np.bincount(s.species[st_ids], minlength=len(SPECIES))
            self.checks += 1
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
    def evaluate(self):
        """種族ごとの評価（合計 1）。期を通した人口の割合と活動の実績、次の期の環境、低サンプルの平滑化。"""
        s = self.sim
        n = len(SPECIES)
        ever = np.array([sp < N_BASE or sp in self.recognized for sp in range(n)])
        share = self.acc / self.acc.sum() if self.acc.sum() > 0 else self.fuji_w.copy()
        b = np.maximum(self.births, 1.0)
        life = self.acc / b                                  # 生まれた数あたりの生きた時間（相対）
        life = life / life[ever].max() if life[ever].max() > 0 else life
        settled = np.where(self.acc > 0, self.acc_settled / np.maximum(self.acc, 1e-9), 0.0)
        bad = 1 - np.minimum(1.0, self.bad_deaths / b)       # 飢え・魔力切れの少なさ
        contrib = np.zeros(n)
        for f in s.tech.first.values():                      # 文明への貢献: 世界初の発明・英雄
            if 0 <= f["person"] < s.n:
                contrib[int(s.species[f["person"]])] += 1
        for h in s.legends.heroes:
            contrib[int(s.species[h])] += 2
        contrib = contrib / contrib.max() if contrib.max() > 0 else contrib
        act = (life * 0.3 + settled * 0.3 + bad * 0.2 + contrib * 0.2) * (self.births > 0)
        act = act / act[ever].sum() if act[ever].sum() > 0 else act
        score = 0.6 * share + 0.4 * act
        dens = float(s.magic.cap.mean()) / max(1e-9, float(getattr(s.magic, "cap0_mean", 0) or s.magic.cap.mean()))
        score[UNDEAD] *= min(1.0, max(0.3, dens))            # 次の期の魔力の濃さ（不死族の糧）
        k = SMOOTH_K                                          # 数の少ない種族は前の重みに寄せる
        score = (self.births * score + k * self.fuji_w) / (self.births + k)
        score = np.where(ever, score, 0.0)
        return score / score.sum() if score.sum() > 0 else self.fuji_w.copy()

    def next_weights(self, score=None):
        """次の期の富士出生の重み（1 期 ±3 ポイント・最低 0.5%・合計 1 を、正規化の後でも守る）。"""
        n = len(SPECIES)
        prev = self.fuji_w
        ever = np.array([sp < N_BASE or sp in self.recognized for sp in range(n)])
        floor = min(FLOOR, FLOOR_CAP / max(1, int(ever.sum())))
        w = 0.7 * prev + 0.3 * (self.evaluate() if score is None else score)
        lo = np.where(ever, np.maximum(floor, prev - MAX_STEP), 0.0)
        hi = np.where(ever, np.where(prev > 0, prev + MAX_STEP, MAX_STEP + floor), 0.0)   # 新しく加わった種族は 0 から
        lo = np.minimum(lo, hi)
        for _ in range(200):
            w = np.clip(w, lo, hi)
            gap = 1.0 - w.sum()
            if abs(gap) < 1e-12:
                break
            room = (hi - w) if gap > 0 else (w - lo)          # 合計 1 に、範囲を守ったまま配る
            if room.sum() <= 1e-15:
                break
            w = w + gap * room / room.sum()
        return w

    def report(self):
        """種族ごとの記録（評価の材料）: 平均の人口・生まれた数・死んだ数・資源不足の死・集落の割合。"""
        n = len(SPECIES)
        avg = self.acc / max(1, self.checks)
        return {SPECIES[k]["name"]: {"平均人口": round(float(avg[k]), 1), "生まれた": int(self.births[k]), "死んだ": int(self.deaths[k]),
                                     "飢え・魔力切れ": int(self.bad_deaths[k]),
                                     "集落の割合": round(float(self.acc_settled[k] / self.acc[k]), 3) if self.acc[k] else None}
                for k in range(n) if self.births[k] or self.acc[k]}

    def summary(self):
        s = self.sim
        ids = np.nonzero(s.alive[: s.n])[0]
        cnt = np.bincount(s.species[ids], minlength=len(SPECIES)) if ids.size else np.zeros(len(SPECIES), int)
        return {"混血": {SPECIES[k]["name"]: int(cnt[k]) for k in range(N_BASE, len(SPECIES)) if cnt[k]},
                "不死族": int(cnt[UNDEAD]), "新種族": [v["name"] for v in self.recognized.values()],
                "この期の絶滅": [SPECIES[k]["name"] for k in self.extinct], "富士出生の重み": {
                    SPECIES[k]["name"]: round(float(self.fuji_w[k]), 3) for k in range(len(SPECIES)) if self.fuji_w[k] > 0}}
