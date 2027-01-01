"""集落・農業・建築・繁殖・職業（Issue #1・#7・#8）。10 分ごと（60 ティック）にまとめて処理する。

集落: 満腹の大人 5 人以上が集まった場所にできる。所属は 1 人 1 つ。同じ陸続き（海を挟まない）の人だけが入れる
領域: 人口に応じて広がる（まだ持ち主のいないマスだけ。重ならない）
職業: 大人を 集落の需要（畑・家・食料）と 本人の能力・才能 で振り分ける。乳児の母は育児で働かない。転職しても経験は残る
建築: 大工が自分の土地の木を切って家を建てる。家は古くなり、木材で修繕する。直せないと壊れる
農業: 農の才能がある者が発見。畑は農民の数だけ。農民がいなくなった畑は少しずつ元に戻る
備蓄と分配: 農民が畑の収穫を集落の倉に入れ、空腹の者（子ども優先）に配る
移住: 食料不足が続くと、一部の大人が集落を出て新しい土地へ（新しい集落ができ得る）
繁殖: 繁殖年齢の女性（出産間隔あり）と男性。種族の繁殖能力・食料・住宅・幸福度で決まる。家の空きが無いと生まれない
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .config import PARAMS
from .world import T

CHECK_TICKS = 60
HOUSE_CAP = 4
WOOD_PER_HOUSE = 3.0
FETCH_R = 20             # 自分の土地に森が無い時に木を取りに行く範囲（039）
FETCH_EFF = 0.5          # 運ぶ手間（同じ人手で切れる量の半分）
FARM_PER_FARMER = 4
RADIUS = 6
HOUSE_DECAY = 0.02       # 10 分ごとの家の傷み（約 80 年で壊れる）
INFANT_YEARS = 3


CIV_POINTS = ([0.0, 0.33, 0.66, 1.0], [1.25, 1.10, 0.90, 0.65])     # 文明の度合い → 出生の補正（GPT_TASK:040-A の暫定値）
CIV_TECHS = 12


def civ_level(st, mem_n: int) -> float:
    """集落の文明の度合い 0〜1（経済の段階 0〜3・人口・知っている技術の数から。実際の記録だけ）。"""
    econ = min(3, int(st.get("econ", 0))) / 3
    size = min(1.0, mem_n / 150)
    tech = min(1.0, bin(int(st.get("known", 0))).count("1") / CIV_TECHS)
    return round(0.4 * econ + 0.3 * size + 0.3 * tech, 3)


def civ_mult(st, mem_n: int) -> float:
    c = civ_level(st, mem_n)
    st["civ"] = c
    return float(np.interp(c, *CIV_POINTS))


class Settlements:
    def __init__(self, sim):
        self.sim = sim
        self.list: list[dict] = []
        self.home = np.full(sim.cap, -1, np.int32)
        w = sim.world
        self.base_cap, self.base_regen = w.food_cap.copy(), w.regen.copy()  # 畑にする前の土地の値（放置で戻る先）
        self.stats = {"settlements": 0, "natural_births": 0, "houses": 0, "houses_lost": 0, "repairs": 0, "farms_discovered": 0,
                      "wood_cut": 0.0, "wood_used": 0.0, "farm_tiles": 0, "farm_decayed": 0, "join_refused": 0,
                      "stored": 0.0, "shared": 0.0, "migrations": 0, "expansions": 0, "job_changes": 0}

    def grow(self, new_cap: int):
        a = np.full(new_cap, -1, np.int32)
        a[: self.home.size] = self.home
        self.home = a

    def step(self, tick: int):
        if tick % CHECK_TICKS:
            return
        s = self.sim
        idx = np.nonzero(s.alive[: s.n])[0]
        if idx.size == 0:
            return
        self._jobs_free(idx)
        self._found(idx)
        self._join(idx)
        for st in self.list:
            if st["alive"]:
                self._live(st)

    # ---- 無所属の大人の仕事（狩人か採集者） ----
    def found_at(self, cx, cy, members, why=""):
        """(cx, cy) に新しい集落を作る（海を渡った移住者など）。members がそのまま所属する。"""
        s = self.sim
        members = np.asarray(members, int)
        members = members[s.alive[members]]
        if members.size == 0 or not s.world.walkable[cy, cx]:
            return None
        sid = len(self.list)
        st = {"id": sid, "name": f"集落{sid + 1}", "x": int(cx), "y": int(cy), "wood": 0.0, "houses": 0, "house_cond": 1.0, "farming": False,
              "founded_t": s.t, "alive": True, "happy": 0.6, "born": 0, "farm": np.zeros((0, 2), int), "store": 0.0,
              "hungry_checks": 0, "radius": RADIUS, "research": 0.0, "peak": int(members.size), "origin": why}
        self.list.append(st)
        self._claim(st)
        self.stats["settlements"] += 1
        self.home[members] = sid
        s.aboard[members] = False
        return st

    def _jobs_free(self, idx):
        s = self.sim
        idx = idx[~s.aboard[idx]]                       # 船の上の人は除く
        free = idx[(self.home[idx] < 0) & s.adults(idx)]
        s.job[free] = np.where(s.bravery[free] > 0.5, G.J_HUNTER, G.J_GATHER)

    # ---- 集落ができる ----
    def _found(self, idx):
        s = self.sim
        idx = idx[~s.aboard[idx]]
        free = idx[(self.home[idx] < 0) & (s.hunger[idx] < 60) & s.adults(idx)]
        if free.size < 5:
            return
        x, y = s.x[free].astype(int), s.y[free].astype(int)
        grid = np.zeros((s.world.h, s.world.w), np.float32)
        np.add.at(grid, (y, x), 1)
        from .sim import box_blur
        dens = box_blur(grid, 3) * 49
        for _ in range(3):
            cy, cx = np.unravel_index(dens.argmax(), dens.shape)
            if dens[cy, cx] < 5:
                break
            if any(abs(st["x"] - cx) + abs(st["y"] - cy) < 12 for st in self.list if st["alive"]):
                dens[max(0, cy - 6):cy + 7, max(0, cx - 6):cx + 7] = 0
                continue
            near = free[(np.abs(x - cx) <= 3) & (np.abs(y - cy) <= 3)]
            if near.size < 5:
                dens[max(0, cy - 6):cy + 7, max(0, cx - 6):cx + 7] = 0
                continue
            founder = int(near[s.ability[near, G.F_LEAD].argmax() if s.ability[near, G.F_LEAD].any() else s.bravery[near].argmax()])
            cx, cy = int(s.x[founder]), int(s.y[founder])
            near = near[s.comp[s.y[near], s.x[near]] == s.comp[cy, cx]]
            sid = len(self.list)
            name = f"集落{sid + 1}"
            st = {"id": sid, "name": name, "x": cx, "y": cy, "wood": 0.0, "houses": 0, "house_cond": 1.0, "farming": False,
                  "founded_t": s.t, "alive": True, "happy": 0.6, "born": 0, "farm": np.zeros((0, 2), int), "store": 0.0,
                  "hungry_checks": 0, "radius": RADIUS, "research": 0.0, "peak": int(near.size)}
            self.list.append(st)
            self._claim(st)
            self.stats["settlements"] += 1
            self.home[near] = sid
            s.event(f"{name}ができた（{near.size}人）", settlement=sid, person=founder)
            dens[max(0, cy - 6):cy + 7, max(0, cx - 6):cx + 7] = 0

    def _claim(self, st: dict):
        """まだ持ち主のいない・同じ陸続きのマスだけを、その集落の土地にする（重ならない）。"""
        w, s, r = self.sim.world, self.sim, st["radius"]
        y0, y1, x0, x1 = max(0, st["y"] - r), st["y"] + r + 1, max(0, st["x"] - r), st["x"] + r + 1
        own = w.owner[y0:y1, x0:x1]
        same = s.comp[y0:y1, x0:x1] == s.comp[st["y"], st["x"]]
        own[(own < 0) & same] = st["id"]

    def _join(self, idx):
        s = self.sim
        free = idx[(self.home[idx] < 0) & ~s.aboard[idx]]   # 船の上の人はどこにも加わらない
        if free.size == 0:
            return
        kids = free[~s.adults(free)]  # 子ども: 母の集落に入る
        mom = s.mother[kids]
        has = mom >= 0
        self.home[kids[has]] = self.home[mom[has]]
        adults = free[s.adults(free)]
        for st in self.list:
            if not st["alive"] or adults.size == 0:
                continue
            near = adults[(np.abs(s.x[adults] - st["x"]) <= 8) & (np.abs(s.y[adults] - st["y"]) <= 8)]
            near = near[s.comp[s.y[near], s.x[near]] == s.comp[st["y"], st["x"]]]  # 海を挟んだ人は入れない
            if near.size == 0:
                continue
            p = 0.15 + 0.6 * s.social[near] * st["happy"]
            join = s.rng.random(near.size) < p
            self.home[near[join]] = st["id"]
            self.stats["join_refused"] += int((~join).sum())
            adults = adults[self.home[adults] < 0]

    # ---- 集落の暮らし ----
    def _live(self, st: dict):
        s, w = self.sim, self.sim.world
        mem = np.nonzero((self.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        if mem.size == 0:
            st["alive"] = False
            w.owner[w.owner == st["id"]] = -1
            self._release_farm(st)
            s.event(f"{st['name']}は誰もいなくなった", settlement=st["id"])
            return
        st["peak"] = max(st["peak"], int(mem.size))
        adult = mem[s.adults(mem)]
        # 乳児の母は育児で働かない
        infant = mem[~s.adults(mem) & (s.age[mem] < INFANT_YEARS * PARAMS["game_year_s"])]
        caring = np.isin(adult, s.mother[infant])
        workers = adult[~caring]
        self._assign_jobs(st, workers, mem)
        self._home_range(st, mem)
        self._expand(st, mem)
        self._build(st, workers, mem)
        self._farm(st, workers)
        self._store_and_share(st, workers, mem)
        self._research_and_lead(st, workers)
        self.sim.tech.step(st, mem)                 # 知識の集計・伝承・発明
        st["med_mult"] = self.sim.tech.medicine(st)
        fed = float((s.hunger[mem] < 50).mean())
        room = min(1.0, self.rooms(st) / mem.size)
        st["happy"] = 0.7 * st["happy"] + 0.3 * (0.6 * fed + 0.4 * room)
        self._migrate(st, adult, fed)
        self._breed(st, mem, adult, fed)

    def rooms(self, st) -> int:
        """住まいの数（家 ＋ 地下都市）。"""
        return st["houses"] * HOUSE_CAP + self.sim.underground.rooms(st)

    def _assign_jobs(self, st, workers, mem):
        """集落の需要（畑・家・食料）と本人の能力・才能で職業を決める。転職しても職業ごとの経験は残る。"""
        s = self.sim
        smiths_now = int((s.job[workers] == G.J_SMITH).sum())
        ruins_now = int((s.job[workers] == G.J_RUINS).sum())               # 1/1: 今いる遺跡調査員（毎回足して増え続けていた）
        workers = workers[~np.isin(s.job[workers], list(G.SPECIAL_JOBS))]   # 冒険者・遺跡調査員・鍛冶師・049 の 8 職は割り振り直さない
        if workers.size == 0:
            return
        old = s.job[workers].copy()
        need_houses = max(0, (max(0, int(mem.size * 1.2) - s.underground.rooms(st)) + HOUSE_CAP - 1) // HOUSE_CAP + 1 - st["houses"])   # 地下都市の住まいの分は家がいらない
        n_build = min(workers.size, max(1, need_houses // 2 + (1 if st["house_cond"] < 0.6 else 0)))
        if st.get("econ", 0) >= 2 and st.get("price") and st["price"]["tools"] > 5.0 * st["price"]["food"]:
            n_build = min(workers.size, n_build + 1)  # 道具が高い（足りない）→ 作り手を増やす（需要のある物を作る）
        n_farm = min(workers.size - n_build, max(0, workers.size // 3)) if st["farming"] else 0
        n_res = min(workers.size - n_build - n_farm, max(0, workers.size // 12))
        n_mer = min(workers.size - n_build - n_farm - n_res, workers.size // 15) if st.get("econ", 0) >= 2 else 0  # 貨幣ができたら商人
        fish_ok = (int(st.get("known", 0)) >> 23 & 1) and self.sim.ocean.coastal(st) is not None
        n_fish = min(workers.size - n_build - n_farm - n_res - n_mer, workers.size // 8) if fish_ok else 0   # 海に面し漁業を知れば漁師
        mine_ok = (int(st.get("known", 0)) >> 12 & 1) and (self.sim.magic.deposits_in(st) or self.sim.underground.can_dig(st))   # 坑道を掘る鉱夫も
        n_mine = min(workers.size - n_build - n_farm - n_res - n_mer, workers.size // 12) if mine_ok else 0  # 採掘を知り鉱脈があれば鉱夫
        # 適性 = 能力 + 才能（能力が同じなら才能の高い人）
        prod = s.ability[workers, G.F_PROD] + s.ranks[workers, G.F_PROD] * 2
        res = s.ability[workers, G.F_RESEARCH] + s.ranks[workers, G.F_RESEARCH] * 2 + s.desire[workers, 3] * 10   # 知識欲
        order = list(np.argsort(-prod))
        brave = 0.35 if st.get("policy") == "軍備" else 0.5  # 軍備の国は狩人（兵）が増える
        jobs = np.where(s.bravery[workers] > brave, G.J_HUNTER, G.J_GATHER).astype(np.int8)
        taken = np.zeros(workers.size, bool)
        for want, j in ((n_build, G.J_BUILDER), (n_farm, G.J_FARMER)):
            k = 0
            for i in order:
                if k >= want:
                    break
                if not taken[i]:
                    jobs[i] = j; taken[i] = True; k += 1
        k = 0
        for i in np.argsort(-res):
            if k >= n_res:
                break
            if not taken[i]:
                jobs[i] = G.J_RESEARCH; taken[i] = True; k += 1
        k = 0
        n_ruin = max(0, min(2, (workers.size + ruins_now) // 10) - ruins_now) if s.inheritance.near_open(st) else 0   # 近くに調べ終わっていない遺跡があれば、遺跡調査員を少し（人口の 1 割まで・最大 2 人）
        for i in np.argsort(-res):
            if k >= n_ruin:
                break
            if not taken[i]:
                jobs[i] = G.J_RUINS; taken[i] = True; k += 1
        k = 0
        need_arms = st.get("nation", -1) >= 0 or st.get("raided_t", -1e9) > s.t - 30 * 600          # 045: 武具が要る集落（国がある・魔物に襲われた）
        n_smith = max(0, min(2, workers.size // 15) - smiths_now) if need_arms and workers.size >= 8 else 0   # 鍛冶師は 15 人に 1 人・最大 2 人
        for i in order:  # 鍛冶師（生産の能力・才能の高い順）
            if k >= n_smith:
                break
            if not taken[i]:
                jobs[i] = G.J_SMITH; taken[i] = True; k += 1
        k = 0
        for i in order:  # 漁師
            if k >= n_fish:
                break
            if not taken[i]:
                jobs[i] = G.J_FISHER; taken[i] = True; k += 1
        k = 0
        for i in order:  # 鉱夫（生産の能力の高い順で、まだ仕事のない人）
            if k >= n_mine:
                break
            if not taken[i]:
                jobs[i] = G.J_MINER; taken[i] = True; k += 1
        trade = s.ability[workers, G.F_TRADE] + s.ranks[workers, G.F_TRADE] * 2 + s.desire[workers, 0] * 10   # 金銭欲
        k = 0
        for i in np.argsort(-trade):
            if k >= n_mer:
                break
            if not taken[i]:
                jobs[i] = G.J_MERCHANT; taken[i] = True; k += 1
        lead = s.ability[workers, G.F_LEAD] + s.ranks[workers, G.F_LEAD] * 2
        li = int(np.argmax(np.where(taken, -1e9, lead))) if (~taken).any() else None
        if li is not None:
            jobs[li] = G.J_LEADER
        s.job[workers] = jobs
        from .crafts import allocate_safely                                  # 049: 8 職の自律就職。普通の割り振りが済んだあと、採集者・狩人だった人だけから少数（研究者・農民・大工などは減らさない）
        for i, j in allocate_safely(s, st, workers).items():
            s.event(f"{s.nm(i)}が{G.JOBS[j]}になった（{st['name']}の需要）", level=1, person=int(i), settlement=st["id"])
        self.stats["job_changes"] += int((old != jobs).sum() - (old == G.J_NONE).sum())
        for j, f in G.JOB_FIELD.items():  # その職業で働いた経験（転職しても job_exp は残る）
            ids = workers[jobs == j]
            s.job_exp[ids, j] += 1

    def _home_range(self, st, mem):
        s, w, r = self.sim, self.sim.world, st["radius"]
        calm = mem[s.hunger[mem] < 50]
        tx = np.clip(st["x"] + s.rng.integers(-r, r + 1, calm.size), 0, w.w - 1)
        ty = np.clip(st["y"] + s.rng.integers(-r, r + 1, calm.size), 0, w.h - 1)
        ok = s.comp[ty, tx] == s.comp[st["y"], st["x"]]
        kid = ~s.adults(calm)  # 子どもは母についていく（sim.py）
        s.tx[calm[ok & ~kid]], s.ty[calm[ok & ~kid]] = tx[ok & ~kid], ty[ok & ~kid]

    def _expand(self, st, mem):
        kai = st.get("policy") == "開拓"  # 国の方針: 開拓なら土地を広げやすい
        r = min(18 if kai else 14, RADIUS + mem.size // (18 if kai else 25))  # 人口が増えたら土地を広げる
        if r > st["radius"]:
            st["radius"] = r
            self._claim(st)
            self.stats["expansions"] += 1

    def _area(self, st):
        r = st["radius"]
        return max(0, st["y"] - r), st["y"] + r + 1, max(0, st["x"] - r), st["x"] + r + 1

    def _fetch_wood(self, st, power: float):
        """近く（FETCH_R マス）の、どの集落の土地でもない森の木を切って運ぶ。木は実際に減る。"""
        w = self.sim.world
        y0, y1 = max(0, st["y"] - FETCH_R), st["y"] + FETCH_R + 1
        x0, x1 = max(0, st["x"] - FETCH_R), st["x"] + FETCH_R + 1
        wood = w.wood[y0:y1, x0:x1]
        free = (w.owner[y0:y1, x0:x1] < 0) & (wood > 0.5)
        avail = float(wood[free].sum())
        cut = float(min(avail, power))
        if cut <= 0:
            return
        wood[free] -= wood[free] * (cut / avail)
        st["wood"] += cut
        self.stats["wood_cut"] += cut
        self.stats["wood_fetched"] = self.stats.get("wood_fetched", 0.0) + cut

    def _build(self, st, workers, mem):
        s, w = self.sim, self.sim.world
        builders = workers[s.job[workers] == G.J_BUILDER]
        y0, y1, x0, x1 = self._area(st)
        mine = w.owner[y0:y1, x0:x1] == st["id"]
        if builders.size:
            power = float((1 + s.ability[builders, G.F_PROD] / 200).sum()) * 0.6  # 腕のいい大工ほど多く切れる
            wood = w.wood[y0:y1, x0:x1]
            forest = mine & (wood > 0.5)
            avail = float(wood[forest].sum())
            cut = float(min(avail, power))
            if cut > 0:
                wood[forest] -= wood[forest] * (cut / avail)
                st["wood"] += cut
                self.stats["wood_cut"] += cut
            if (cut < power * 0.5 and st["houses"] * HOUSE_CAP < mem.size     # 自分の土地に森が無く家が足りない → 近くの誰の土地でもない森から運ぶ（039: 運ぶ手間で半分）
                    and float((s.hunger[mem] < 50).mean()) >= 0.9):           # 食料が足りている集落だけ（餓死を増やさない）
                self._fetch_wood(st, (power - cut) * FETCH_EFF)
            s.gain(builders, G.F_PROD, 2.0)
        # 家の傷みと修繕
        if st["houses"]:
            st["house_cond"] -= HOUSE_DECAY * (0.6 if int(st.get("known", 0)) >> 11 & 1 else 1.0)  # 石材加工で傷みにくい
            if st["house_cond"] < 0.6 and builders.size:
                cost = st["houses"] * 0.3
                if st["wood"] >= cost:
                    st["wood"] -= cost; self.stats["wood_used"] += cost
                    st["house_cond"] = 1.0; self.stats["repairs"] += 1
            if st["house_cond"] <= 0:
                st["houses"] -= 1; st["house_cond"] = 0.5; self.stats["houses_lost"] += 1
        need = (mem.size + HOUSE_CAP - 1) // HOUSE_CAP
        while builders.size and st["wood"] >= WOOD_PER_HOUSE and st["houses"] < need + max(2, mem.size // 20):  # 人口の 2 割ほど空き家を用意
            st["wood"] -= WOOD_PER_HOUSE; st["houses"] += 1
            self.stats["houses"] += 1; self.stats["wood_used"] += WOOD_PER_HOUSE

    def _farm(self, st, workers):
        s, w = self.sim, self.sim.world
        farmers = workers[s.job[workers] == G.J_FARMER]
        if not st["farming"]:
            gifted = workers[s.ranks[workers, G.F_PROD] >= 3]  # 生産の才能（C 以上）がある大人が時々発見
            if gifted.size and s.rng.random() < 0.004 * gifted.size:
                st["farming"] = True
                self.stats["farms_discovered"] += 1
                s.event(f"{st['name']}で農業が始まった", settlement=st["id"], person=int(gifted[0]))
            return
        y0, y1, x0, x1 = self._area(st)
        want = int(farmers.size * FARM_PER_FARMER)
        if want <= 0:  # 農民がいない畑は少しずつ元の土地に戻る
            if len(st["farm"]):
                f = st["farm"]
                w.regen[f[:, 0], f[:, 1]] = np.maximum(self.base_regen[f[:, 0], f[:, 1]], w.regen[f[:, 0], f[:, 1]] * 0.8)
                self.stats["farm_decayed"] += 1
            return
        plains = np.argwhere((w.owner[y0:y1, x0:x1] == st["id"]) & (w.terrain[y0:y1, x0:x1] == T["平原"])) + [y0, x0]
        if plains.size == 0:
            return
        d = np.abs(plains[:, 0] - st["y"]) + np.abs(plains[:, 1] - st["x"])
        sel = plains[np.argsort(d)[:want]]
        skill = float(1 + s.ability[farmers, G.F_PROD].mean() / 300)
        w.food_cap[sel[:, 0], sel[:, 1]] = np.maximum(self.base_cap[sel[:, 0], sel[:, 1]], 10)
        w.regen[sel[:, 0], sel[:, 1]] = np.maximum(self.base_regen[sel[:, 0], sel[:, 1]], 0.05 * skill)
        if len(sel) > len(st["farm"]):
            self.stats["farm_tiles"] += len(sel) - len(st["farm"])
        if len(st["farm"]) > len(sel):  # 減った分の畑は放置
            gone = st["farm"][len(sel):]
            w.regen[gone[:, 0], gone[:, 1]] = np.maximum(self.base_regen[gone[:, 0], gone[:, 1]], w.regen[gone[:, 0], gone[:, 1]] * 0.8)
        st["farm"] = sel
        s.gain(farmers, G.F_PROD, 2.0)

    def _release_farm(self, st):
        w = self.sim.world
        if len(st["farm"]):
            f = st["farm"]
            w.regen[f[:, 0], f[:, 1]] = self.base_regen[f[:, 0], f[:, 1]]
            w.food_cap[f[:, 0], f[:, 1]] = self.base_cap[f[:, 0], f[:, 1]]

    def _store_and_share(self, st, workers, mem):
        """農民と採集者が畑・土地の余った食べ物を倉に入れ、空腹の者（子ども優先）に配る。"""
        s, w = self.sim, self.sim.world
        from .sim import NEED
        log = self.sim.economy.log
        rate = log.spoil_rate(st)                   # 倉の食料は少しずつ傷む（保存技術・倉庫で減る）
        self.stats["spoiled"] = self.stats.get("spoiled", 0.0) + st["store"] * rate
        st["store"] *= 1 - rate
        cap = log.store_cap(st, mem)                # 倉の上限は必要な備蓄量（消費・入荷までの時間・危機への備え）
        gatherers = workers[np.isin(s.job[workers], (G.J_FARMER, G.J_GATHER))]
        if gatherers.size and len(st["farm"]) and st["store"] < cap:
            f = st["farm"]
            farmers = max(1, int(np.count_nonzero(s.job[workers] == G.J_FARMER)))
            tool = 0.15 * min(1.0, st.get("tools", 0.0) / farmers)                # 道具があると多く収穫できる
            take = np.maximum(0, w.food[f[:, 0], f[:, 1]] - 3) * min(0.9, (0.5 + tool) * self.sim.tech.harvest_mult(st) * st.get("bless_harvest", 1.0))  # 技術で増える（土地にある分まで）
            room = cap - st["store"]
            if take.sum() > room:
                take *= room / take.sum()
            w.food[f[:, 0], f[:, 1]] -= take
            st["store"] += float(take.sum())
            st["harvest_now"] = st.get("harvest_now", 0.0) + float(take.sum())
            self.stats["stored"] += float(take.sum())
        st["out_ema"] = st.get("out_ema", 0.0) * 0.8
        rotate = st["store"] > 0.6 * st.get("target", 1e9)   # 倉に十分ある時は、少しお腹がすいた人も古い物から食べる（傷む前に使う）
        hungry = mem[s.hunger[mem] > (35 if rotate else 55)]
        used = 0.0
        if hungry.size and st["store"] > 0:
            order = hungry[np.lexsort((-s.hunger[hungry], s.adults(hungry)))]  # 子ども→空腹の強い順
            needs = NEED[s.species[order]].astype(np.float64)
            ok = np.cumsum(needs) <= st["store"]
            order, needs = order[ok], needs[ok]
            got = self.sim.economy.food_sale(st, order, needs)   # お金がある段階なら買う（払えない人は子ども・福祉の分）
            order, needs = order[got], needs[got]
            used = float(needs.sum())
            st["store"] -= used
            s.hunger[order] = np.maximum(0.0, s.hunger[order] - PARAMS["eat_amount"])
            self.stats["shared"] += used
        st["use_ema"] = 0.8 * st.get("use_ema", 0.0) + 0.2 * used

    def _research_and_lead(self, st, workers):
        s = self.sim
        res = workers[s.job[workers] == G.J_RESEARCH]
        pol = st.get("policy")  # 国の方針: 研究・軍備
        gain = float((1 + s.ability[res, G.F_RESEARCH] / 100).sum()) * (1.5 if pol == "研究" else 1.0) * s.tech.research_mult(st) * s.orgs.research_mult(st)   # 電気・計算機・研究機関
        st["research"] += gain
        st["research_now"] = st.get("research_now", 0.0) + gain   # 今回の研究（発明に使う）
        s.gain(res, G.F_RESEARCH, 3.0 if pol == "研究" else 2.0)
        lead = workers[s.job[workers] == G.J_LEADER]
        s.gain(lead, G.F_LEAD, 2.0)
        s.gain(workers[np.isin(s.job[workers], (G.J_HUNTER,))], G.F_COMBAT, 1.0 if pol == "軍備" else 0.5)

    def _migrate(self, st, adult, fed):
        """食料不足が 3 回続いたら、大人の一部が集落を出て遠くの土地へ（新しい集落を作ることがある）。"""
        s = self.sim
        st["hungry_checks"] = st["hungry_checks"] + 1 if fed < 0.35 else 0
        if st["hungry_checks"] < 3 or adult.size < 4:
            return
        go = adult[s.rng.random(adult.size) < 0.25 * (1.2 - s.social[adult])]  # 社交性の低い人ほど出ていく
        if go.size == 0:
            return
        self.home[go] = -1
        cand = s.reach if len(s.reach) else np.argwhere(s.world.walkable)
        pick = cand[s.rng.integers(0, len(cand), go.size)]
        same = s.comp[pick[:, 0], pick[:, 1]] == s.comp[s.y[go], s.x[go]]
        s.ty[go[same]], s.tx[go[same]] = pick[same, 0], pick[same, 1]
        st["hungry_checks"] = 0
        self.stats["migrations"] += int(go.size)
        s.event(f"{st['name']}から{go.size}人が食料を求めて移住した", settlement=st["id"])

    def _breed_note(self, st, why: str, n: int = 1):
        """自然出生の判定の結果を数える（集落ごと・世界全体。039 の診断。出生の確率は変えない）。"""
        st["breed_why"] = why
        d = st.setdefault("breed_log", {})
        d[why] = d.get(why, 0) + n
        w = self.stats.setdefault("breed_log", {})
        w[why] = w.get(why, 0) + n

    @staticmethod
    def cap_boost(st, vacancy: float, fed: float, s) -> float:
        """収容力に余裕のある安全な集落だけ、自然出生を小幅に上げる（039-2。人口が戻れば自然に 1.0 に戻る）。
        空き部屋の割合・食料・幸福度が十分な時だけ。世界の人口が多い時は止める。"""
        mx = PARAMS.get("cap_boost", 1.0)
        if mx <= 1.0 or vacancy < 0.15 or fed < 0.9 or st.get("happy", 0) < 0.6:
            return 1.0
        if int(s.alive[: s.n].sum()) >= PARAMS.get("cap_boost_stop_pop", 6000):
            return 1.0
        return 1.0 + (mx - 1.0) * min(1.0, (vacancy - 0.15) / 0.25)

    def _breed(self, st, mem, adult, fed):
        """繁殖年齢の女性が、出産間隔を空けて子を産む（種族の繁殖能力・食料・住宅・幸福度）。"""
        s = self.sim
        from .sim import FERT, FERT_END, INTERVAL, VIEWER_FERT_X, YEAR
        rooms = self.rooms(st)
        space = rooms - mem.size
        st["full_rate"] = round(mem.size / rooms, 3) if rooms else None   # 満室率（039: 集落ごとの診断）
        if space <= 0:
            return self._breed_note(st, "満室")
        if adult.size < 2:
            return self._breed_note(st, "大人が足りない")
        sp = s.species[adult]
        age_y = s.age[adult] / YEAR
        mothers = adult[(s.sex[adult] == 0) & (age_y <= FERT_END[sp]) & (s.t - s.last_birth[adult] >= INTERVAL[sp] * YEAR)]
        fathers = adult[(s.sex[adult] == 1) & (age_y <= FERT_END[sp] * 1.2) & (FERT[sp] > 0)]   # 不死族は子を作らない
        mar = s.marriage
        same_only = np.fromiter((bool(mar.spouses(m_)) and all(s.sex[h] == 0 for h in mar.spouses(m_)) for m_ in mothers.tolist()), bool, mothers.size)
        mothers = mothers[~same_only]                        # 同性の配偶者だけの人からは自然には生まれない（040-C の方針）
        if mothers.size == 0:
            return self._breed_note(st, "産める母がいない")
        if fathers.size == 0:
            return self._breed_note(st, "父になれる人がいない")
        p = PARAMS["birth_rate"] * FERT[s.species[mothers]] * fed ** PARAMS.get("fed_exp", 1.0) * st["happy"]   # 食料が足りないほど強く減る（039: fed_exp）
        p *= 1 + s.ability[mothers, G.F_FERT] / 500
        p *= civ_mult(st, mem_n=int(np.count_nonzero(s.settle.home[: s.n] == st["id"])))   # 文明が進むと子が減る（040-A・12/20 承認）
        vn = getattr(s, "viewer_names", None)
        if vn:                                                  # コメント参加者の夫婦は子ができやすい（12/20 プロデューサー承認。世界の出生率は変えない）
            keys = np.fromiter(vn.keys(), np.int64, len(vn))
            sp_ = s.spouse[mothers]
            pair = (sp_ >= 0) & (np.isin(mothers, keys) | np.isin(sp_, keys))
            p = np.where(pair, p * VIEWER_FERT_X, p)
        p *= self.cap_boost(st, space / rooms, fed, s)
        give = mothers[s.rng.random(mothers.size) < np.minimum(1.0, p)][:space]
        self._breed_note(st, "生まれた" if give.size else ("食料が足りない" if fed < 0.5 else "判定で外れた"), give.size or 1)
        for mother in give:
            same_sp = fathers[s.species[fathers] == s.species[mother]]
            pool = same_sp if (same_sp.size and s.rng.random() < 0.85) else fathers   # 同じ種族が多いが、別の種族とも結ばれる（混血）
            father = int(pool[s.rng.integers(0, pool.size)])
            fset = set(fathers.tolist())
            hs = [h for h in mar.spouses(int(mother)) if s.alive[h] and h in fset]
            if hs:
                father = hs[0] if len(hs) == 1 else hs[int(s.rng.integers(0, len(hs)))]   # 結婚した夫婦は互いを選ぶ（夫が複数なら誰か 1 人）
            gm = int(s.mother[mother])
            grand = s.ranks[gm] if gm >= 0 else None
            ranks = G.inherit_ranks(s.rng, s.ranks[mother], s.ranks[father], grand)
            i = s.new_person(int(s.x[mother]), int(s.y[mother]), int(s.species[mother]), 0.0, int(mother), father, ranks=ranks)
            s.last_birth[mother] = s.t
            s.gain(np.array([mother]), G.F_FERT, 1.0)
            self.home[i] = st["id"]
            st["born"] += 1
            self.stats["natural_births"] += 1
            if st["born"] == 1:
                s.event(f"{st['name']}で初めて子どもが生まれた", settlement=st["id"], person=i)
