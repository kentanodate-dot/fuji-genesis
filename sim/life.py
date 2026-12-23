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
ORIENTS = ("異性", "同性", "両方", "恋愛に関心が薄い")          # 架空の人物の恋愛の対象（040-B。病気・欠陥として扱わず、変えさせない）
ORIENT_P = (0.78, 0.07, 0.11, 0.04)                            # 暫定（GPT 試験案に沿う個人差）
RPREFS = ("強さ", "魅力", "名声", "財産", "知性", "人柄")       # 相手に何を重視するか
COURT_P = 0.6                    # 出会った相手に惹かれた時、想いを伝える確率（× 相手の魅力の評価）
LOVER_MARRY_P = 0.5              # 恋人どうしが会った時に結婚する確率（× 社交性）
SUITOR_EVENT = 3                 # この人数に求婚されたら「人気」の事件（1 人 1 回）
ROMANCE_EV_GAP = 1800            # 一般の人の恋愛の事件の間隔（世界の時間。出し過ぎない）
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
        self._assign_romance(a)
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
        meet |= s.lover[a] >= 0                                           # 恋人のいる人は毎回会う機会がある（040-B）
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
            lv = int(s.lover[i])
            if lv >= 0 and s.alive[lv] and place[lv] == place[i] and self.rng.random() < 0.5:
                j = lv                                            # 恋人とはよく会う（040-B）
            if j == i:
                continue
            boost = VIEWER_MARRY_X if (i in vn or j in vn) else 1.0      # コメント参加者は結婚しやすい（12/20 承認）
            if self._romance(int(i), j, boost, vn):
                pass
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

    def _assign_romance(self, a):
        """恋愛の好み・魅力をまだ持たない大人に割り当てる（生まれた時・古い保存の人。生活 AI の乱数だけを使う）。
        コメント参加者の人物は恋愛の対象を「異性」のまま（実在の視聴者の性的指向を推測・暗示しない）。"""
        s = self.sim
        new = a[s.rom_init[a] == 0]
        if new.size == 0:
            return
        s.orient[new] = self.rng.choice(len(ORIENTS), new.size, p=ORIENT_P)
        vn = getattr(s, "viewer_names", {})
        if vn:
            s.orient[new[np.isin(new, np.fromiter(vn.keys(), np.int64, len(vn)))]] = 0
        s.rpref[new] = self.rng.integers(0, len(RPREFS), new.size)
        s.charm[new] = np.clip(self.rng.normal(0.5, 0.18, new.size), 0.0, 1.0)
        s.rom_init[new] = 1

    def attracted(self, i: int, j: int) -> bool:
        """i の恋愛の対象に j が入るか（大人どうし・性別と本人の向き）。"""
        s = self.sim
        o, same = int(s.orient[i]), bool(s.sex[i] == s.sex[j])
        return o == 2 or (o == 0 and not same) or (o == 1 and same) or (o == 3 and self.rng.random() < 0.15)

    def appeal(self, i: int, j: int) -> float:
        """i から見た j の魅力（0〜1）: i が重視するもの（実際の能力・実績・財産・性格）と、j 自身の魅力。"""
        s = self.sim
        k = int(s.rpref[i])
        if k == 0:
            v = min(1.0, float(s.ability[j].max()) / 100 + float(s.kills[j]) / 20)
        elif k == 1:
            v = float(s.charm[j])
        elif k == 2:
            v = 1.0 if j in s.legends.heroes else 0.7 if any(t["person"] == j for t in s.fantasy.titles[-200:]) else 0.2
        elif k == 3:
            v = float(s.cash[j]) / (float(s.cash[j]) + 50.0) if s.cash[j] > 0 else 0.0
        elif k == 4:
            v = float(s.curiosity[j])
        else:
            v = float(s.social[j])
        return 0.6 * v + 0.4 * float(s.charm[j])

    def _can_marry(self, i: int, j: int) -> bool:
        s = self.sim
        if s.sex[i] != s.sex[j]:
            return self.fertile(i) and self.fertile(j)          # 男女の夫婦は 2 人とも子を作れる年齢の時だけ（12/20 承認）
        return True                                         # 同性の夫婦（大人どうし・一対一。子は自然には生まれない）

    def _romance(self, i: int, j: int, boost: float, vn) -> bool:
        """出会い → 想いを伝える（求婚・告白）→ 相手が受け入れれば恋人 → また会った時に結婚。片思い・断られることもある（040-B）。
        結婚は相互の合意だけ。家族（親子・きょうだい）とは恋愛しない。"""
        s = self.sim
        if s.rom_init[i] == 0 or s.rom_init[j] == 0 or self._kin(i, j):
            return False
        m = s.marriage
        if j in m.spouses(i):
            return False
        if s.lover[i] == j:                                  # 恋人どうし → 結婚（制度・今の配偶者の同意・暮らしの力も要る）
            if (self._can_marry(i, j) and m.can_wed(i, j) and self.rng.random() < min(1.0, LOVER_MARRY_P * boost * (s.social[i] + s.social[j]))
                    and m.consent_and_support(i) and m.consent_and_support(j)):
                m.wed(i, j, s.t)
                s.lover[i] = s.lover[j] = -1
                self.stats["marriages"] += 1
                if s.sex[i] == s.sex[j]:
                    self.stats["same_sex_marriages"] = self.stats.get("same_sex_marriages", 0) + 1
                    self._rom_event(f"{s.nm(i)}と{s.nm(j)}が結婚した（同性の夫婦）", i, j, "結婚", vn)
                for x, y in ((i, j), (j, i)):
                    k = len(m.spouses(x))
                    if k >= 2:
                        self.stats["multi_marriages"] = self.stats.get("multi_marriages", 0) + 1
                        self._rom_event(f"{s.nm(x)}が{k}人目の配偶者として{s.nm(y)}を迎えた（{m.law_of(x)['kind']}）", x, y, "結婚", vn)
                        break
                return True
            return False
        if s.lover[i] >= 0 or s.lover[j] >= 0 or not self.attracted(i, j):
            return False
        if (m.spouses(i) or m.spouses(j)) and not m.can_wed(i, j):
            return False                                     # 結婚している人は、制度が次の結婚を許す時だけ恋をする
        if m.spouses(i) or m.spouses(j):
            self.stats["multi_court"] = self.stats.get("multi_court", 0) + 1
        if self.rng.random() >= min(1.0, COURT_P * boost * self.appeal(i, j)):
            return False
        s.suitors[j] += 1
        self.stats["proposals"] = self.stats.get("proposals", 0) + 1
        if s.suitors[j] == SUITOR_EVENT:
            self._rom_event(f"{s.nm(j)}（{self._known_for(j)}）に {SUITOR_EVENT} 人目の求婚者が現れた", j, i, "求婚", vn)
        if self.attracted(j, i) and self.rng.random() < min(1.0, self.appeal(j, i) + 0.2):
            s.lover[i], s.lover[j] = j, i                    # 両想い → 恋人
            self.stats["couples"] = self.stats.get("couples", 0) + 1
            return True
        self.stats["unrequited"] = self.stats.get("unrequited", 0) + 1   # 片思い・断られた
        return False

    def _kin(self, i: int, j: int) -> bool:
        s = self.sim
        mi, fi, mj, fj = int(s.mother[i]), int(s.father[i]), int(s.mother[j]), int(s.father[j])
        return (j in (mi, fi) or i in (mj, fj) or (mi >= 0 and mi == mj) or (fi >= 0 and fi == fj))

    def _known_for(self, j: int) -> str:
        s = self.sim
        if j in s.legends.heroes:
            return "英雄"
        if s.kills[j] >= 5:
            return "強い戦士"
        if s.charm[j] >= 0.8:
            return "魅力的な人"
        if s.cash[j] >= 200:
            return "裕福な人"
        return "人気者"

    def _rom_event(self, text: str, i: int, j: int, etype: str, vn):
        """恋愛の事件。一般の人どうしは間隔を空ける（出し過ぎない）。架空の人物の出来事として出す。"""
        s = self.sim
        if i not in vn and j not in vn:
            if s.t - self.stats.get("rom_ev_t", -10**9) < ROMANCE_EV_GAP:
                return
            self.stats["rom_ev_t"] = int(s.t)
        s.event(text, level=1, type=etype, person=int(i), other=int(j))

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
        lost_sp = np.array(s.marriage.deaths(), np.int64)          # 死別は婚姻の台帳で（複数の配偶者も。040-C）
        lost_sp = lost_sp[np.isin(lost_sp, a)] if lost_sp.size else lost_sp
        if lost_sp.size:
            self.stats["widowed"] += int(lost_sp.size)
        lv = s.lover[a]
        s.lover[a[(lv >= 0) & ~s.alive[np.maximum(lv, 0)]]] = -1    # 恋人を亡くした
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
