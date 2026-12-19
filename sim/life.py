"""性格・欲望・人間関係（SPEC 採用方針 A〜H。数値・行動選択式・関係形成条件は未確定 → ここの値はすべて暫定）。

- 欲望: 金銭欲・支配欲・名誉欲・知識欲（0〜1）。生まれ持った性格（好奇心・勇敢さ・社交性）から決まり、経験で変わる
- 人生の目標: いちばん強い欲望から（富・権力・名誉・知識）。かなえたら記録する
- 人間関係: 同じ集落の人と出会い、友情（社交性が高いほど）・恋愛と結婚（大人の男女）・競争相手（同じ仕事で能力が近い）ができる。
  結婚した夫婦は子を持つ時に互いを選ぶ（家族愛）。友は欲望が少しずつ似てくる（出会いによる思想の変化）
- 嫉妬・裏切り: 競争相手が自分より上に立つと嫉妬がたまる（法・犯罪の動機にも使う）
- 恐怖・トラウマと成長: 戦いで大けがをした人・家族や友を亡くした人はトラウマを負い、勇敢さが下がる。時間とともに回復し、乗り越えると成長する
- 自律の行動への反映: 知識欲 → 研究者に選ばれやすい、金銭欲 → 商人、支配欲 → 指導者・クーデター（政治）、名誉欲 → 冒険者・兵
"""
from __future__ import annotations

import numpy as np

from . import growth as G

DESIRES = ("金銭欲", "支配欲", "名誉欲", "知識欲")
GOALS = ("富", "権力", "名誉", "知識")
MEET = 0.05                      # 10 分ごとに、大人が誰かと出会う割合
FRIEND_SOCIAL = 0.5
MARRY_P = 0.3
VIEWER_MARRY_X = 10.0             # コメント参加者の結婚のしやすさ（12/20 プロデューサー承認）
TRAUMA_HP = 30.0
HEAL = 0.02


class Life:
    def __init__(self, sim):
        self.sim = sim
        self.rng = np.random.default_rng(sim.seed * 13 + 5 + 1000 * sim.season)   # 本体の乱数の流れを変えない
        self.stats = {"friends": 0, "marriages": 0, "rivals": 0, "widowed": 0, "trauma": 0, "overcame": 0, "goals_met": 0,
                      "jealousy": 0, "changed": 0}

    def desire_only(self, i):
        self.born(i)

    def born(self, i):
        """生まれ持った欲望（性格から）。"""
        s = self.sim
        r = self.rng.random(4) * 0.4
        s.desire[i] = np.clip(np.array([0.3 + r[0] + (1 - s.social[i]) * 0.2, 0.2 + r[1] + s.bravery[i] * 0.3,
                                        0.2 + r[2] + s.bravery[i] * 0.3, 0.2 + r[3] + s.curiosity[i] * 0.4]), 0, 1)
        s.trauma[i] = 0.0
        s.jealousy[i] = 0.0

    def goal(self, i) -> str:
        return GOALS[int(np.argmax(self.sim.desire[i]))]

    def step(self):
        s = self.sim
        n = s.n
        a = np.nonzero(s.alive[:n] & s.adults(np.arange(n)) & (s.settle.home[:n] >= 0) & ~s.aboard[:n])[0]   # 船の上では出会わない
        if a.size == 0:
            return
        self._losses(a)
        self._meet(a)
        self._heal(a)
        self._jealousy(a)

    def _meet(self, a):
        """出会い: 同じ集落の誰かと。友情・恋愛・競争相手ができる。友は欲望が似てくる。"""
        s = self.sim
        meet = self.rng.random(a.size) < MEET
        vn0 = getattr(s, "viewer_names", None)
        if vn0:
            meet |= np.isin(a, np.fromiter(vn0.keys(), np.int64, len(vn0)))     # コメント参加者は毎回出会いがある（12/20 承認）
        who = a[meet]
        if who.size == 0:
            return
        place = s.settle.home.astype(np.int64) * 100000 + s.ug           # 同じ場所（集落の地上か、同じ坑道）の人とだけ出会う
        order = np.argsort(place[a], kind="stable")
        sa = a[order]
        h = place[sa]
        starts = np.searchsorted(h, place[who], "left")
        ends = np.searchsorted(h, place[who], "right")
        vn = getattr(s, "viewer_names", {})
        for i, lo, hi in zip(who, starts, ends):
            if hi - lo < 2:
                continue
            j = int(sa[int(self.rng.integers(lo, hi))])
            if j == i:
                continue
            boost = VIEWER_MARRY_X if (i in vn or j in vn) else 1.0      # コメント参加者は結婚しやすい（12/20 承認）
            if (s.spouse[i] < 0 and s.spouse[j] < 0 and s.sex[i] != s.sex[j] and self.fertile(i) and self.fertile(j)
                    and self.rng.random() < MARRY_P * boost * (s.social[i] + s.social[j]) / 2):   # 2 人とも子を作れる年齢の時だけ結婚（12/20 承認）
                s.spouse[i], s.spouse[j] = j, i
                self.stats["marriages"] += 1
            elif s.friend[i] < 0 and s.social[i] > FRIEND_SOCIAL and s.social[j] > FRIEND_SOCIAL * 0.6:
                s.friend[i] = j                                   # i から j への友情（片方向）
                if s.friend[j] < 0:
                    s.friend[j] = i                               # j も友がいなければ、互いの友情
                    self.stats["mutual"] = self.stats.get("mutual", 0) + 1
                self.stats["friends"] += 1
            elif s.rival[i] < 0 and s.job[i] == s.job[j] and abs(float(s.ability[i].max() - s.ability[j].max())) < 5:
                s.rival[i] = j
                self.stats["rivals"] += 1
            if s.friend[i] == j:                                  # 出会いによる思想の変化（友は少しずつ似る）
                mix = (s.desire[i] + s.desire[j]) / 2
                s.desire[i] = s.desire[i] * 0.95 + mix * 0.05
                self.stats["changed"] += 1

    def fertile(self, i) -> bool:
        """子を作れる年齢か（settle.py の出産の条件と同じ: 女は fert_end まで・男は fert_end × 1.2 まで、大人であること）。"""
        from .sim import ADULT, FERT, FERT_END, YEAR
        s = self.sim
        sp = int(s.species[i])
        age_y = float(s.age[i]) / YEAR
        end = FERT_END[sp] * (1.0 if s.sex[i] == 0 else 1.2)
        return FERT[sp] > 0 and ADULT[sp] <= age_y <= end

    def _losses(self, a):
        """家族・友を亡くした・大けがをした人はトラウマを負う（勇敢さが下がる）。"""
        s = self.sim
        sp = s.spouse[a]
        lost_sp = a[(sp >= 0) & ~s.alive[np.maximum(sp, 0)]]
        if lost_sp.size:
            s.spouse[lost_sp] = -1
            self.stats["widowed"] += int(lost_sp.size)
        fr = s.friend[a]
        lost_fr = a[(fr >= 0) & ~s.alive[np.maximum(fr, 0)]]
        if lost_fr.size:
            s.friend[lost_fr] = -1
        rv = s.rival[a]
        s.rival[a[(rv >= 0) & ~s.alive[np.maximum(rv, 0)]]] = -1
        hurt = a[(s.hp[a] < TRAUMA_HP) & (s.trauma[a] < 0.5)]
        hit = np.unique(np.concatenate([lost_sp, lost_fr, hurt]))
        if hit.size:
            s.trauma[hit] = np.minimum(1.0, s.trauma[hit] + 0.5)
            s.bravery[hit] = np.maximum(0.0, s.bravery[hit] - 0.1)     # 恐怖
            self.stats["trauma"] += int(hit.size)

    def _heal(self, a):
        """時間とともにトラウマは癒え、乗り越えた人は成長する（勇敢さが戻り、少し強くなる）。"""
        s = self.sim
        t = a[s.trauma[a] > 0]
        if t.size == 0:
            return
        before = s.trauma[t].copy()
        s.trauma[t] = np.maximum(0.0, s.trauma[t] - HEAL * (0.5 + s.social[t]))   # 社交的な人ほど早く立ち直る
        over = t[(before > 0) & (s.trauma[t] == 0)]
        if over.size:
            s.bravery[over] = np.minimum(1.0, s.bravery[over] + 0.15)   # 精神的な成長
            self.stats["overcame"] += int(over.size)

    def _jealousy(self, a):
        """嫉妬: 競争相手が自分より上（能力・財産）にいると、嫉妬がたまる。"""
        s = self.sim
        rv = s.rival[a]
        has = a[rv >= 0]
        if has.size == 0:
            return
        r = s.rival[has]
        above = (s.ability[r].max(axis=1) > s.ability[has].max(axis=1)) | (s.cash[r] > s.cash[has] * 1.5 + 1)
        s.jealousy[has] = np.clip(s.jealousy[has] * 0.98 + np.where(above, 0.05, -0.02), 0, 1)
        fr = s.friend[has]
        traitor = has[(s.jealousy[has] > 0.8) & (fr >= 0) & (fr == s.rival[has])]   # 友が競争相手でもあり、嫉妬が強い: 裏切る
        if traitor.size:
            s.friend[traitor] = -1
            self.stats["betrayals"] = self.stats.get("betrayals", 0) + int(traitor.size)
        self.stats["jealousy"] = int((s.jealousy[a] > 0.5).sum())

    def check_goals(self):
        """人生の目標をかなえた人（一度だけ数える）: 富 = 集落で一番の財産、権力 = 国の指導者、名誉 = 英雄、知識 = 研究の能力 60 以上。"""
        s = self.sim
        n = s.n
        a = np.nonzero(s.alive[:n] & ~s.goal_met[:n])[0]
        if a.size == 0:
            return
        g = np.argmax(s.desire[a], axis=1)
        leaders = {int(nn["leader"]) for nn in s.nations.list if nn["alive"]}
        met = np.zeros(a.size, bool)
        met |= (g == 1) & np.isin(a, list(leaders))
        met |= (g == 2) & np.isin(a, list(s.legends.heroes))
        met |= (g == 3) & (s.ability[a, G.F_RESEARCH] >= 60)
        if (g == 0).any():
            rich = a[g == 0]
            h = s.settle.home[rich]
            top = np.zeros(rich.size, bool)
            for k, i in enumerate(rich):
                if h[k] >= 0:
                    mem = np.nonzero((s.settle.home[:n] == h[k]) & s.alive[:n])[0]
                    top[k] = mem.size >= 10 and s.cash[i] >= s.cash[mem].max() - 1e-9 and s.cash[i] > 0
            met[np.nonzero(g == 0)[0]] |= top
        done = a[met]
        if done.size:
            s.goal_met[done] = True
            self.stats["goals_met"] += int(done.size)

    def summary(self) -> dict:
        st = self.stats
        return {"友": st["friends"], "互いの友": st.get("mutual", 0), "結婚": st["marriages"], "競争相手": st["rivals"], "伴侶を亡くした": st["widowed"],
                "トラウマ": st["trauma"], "乗り越えた": st["overcame"], "嫉妬の強い人": st["jealousy"], "目標をかなえた": st["goals_met"]}
