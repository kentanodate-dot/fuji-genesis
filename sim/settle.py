"""集落・農業・建築・繁殖（Issue #1・#7）。10 分ごと（60 ティック）にまとめて処理する。

- 集落の誕生: 満腹の大人が近く（半径 3 マス）に 5 人以上いる場所（実際に集まった時だけ）
- 所属: 1 人 1 つの集落だけ。近くの無所属の大人は、社交性に応じた確率で入る（無条件ではない）。子どもは母の集落に入る
- 領域: 集落の周り半径 6 マスのうち、まだ持ち主がいないマスだけがその集落の土地（重なりなし）
- 建築: 建築の才能がある大人が、自分たちの土地の森の木材を実際に切って家を建てる（家 1 軒 = 木材 3・4 人分）。最初の家も建てる
- 農業: 農の才能がある大人がいる集落は時々「農業」を発見する。畑は大人の農民 1 人につき 4 マスまで（働き手がいる分だけ）
- 繁殖: 大人の組と、食料・住宅・幸福度で出生。家に空きが無ければ生まれない。子は 0 歳・親 ID つき・種族は母と同じ（混血は後で）
"""
from __future__ import annotations

import numpy as np

from .config import PARAMS
from .world import T

CHECK_TICKS = 60
HOUSE_CAP = 4
WOOD_PER_HOUSE = 3.0
FARM_PER_FARMER = 4
RADIUS = 6


class Settlements:
    def __init__(self, sim):
        self.sim = sim
        self.list: list[dict] = []
        self.home = np.full(sim.cap, -1, np.int32)   # 所属する集落（-1 = 無所属）。1 人 1 つ
        self.stats = {"settlements": 0, "natural_births": 0, "houses": 0, "farms_discovered": 0, "wood_cut": 0.0,
                      "farm_tiles": 0, "join_refused": 0}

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
        self._found(idx)
        self._join(idx)
        for st in self.list:
            if st["alive"]:
                self._live(st)

    # ---- 集落ができる ----
    def _found(self, idx):
        s = self.sim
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
            founder = int(near[s.bravery[near].argmax()])
            cx, cy = int(s.x[founder]), int(s.y[founder])  # 集落の中心は創設者がいる陸地
            sid = len(self.list)
            name = f"集落{sid + 1}"
            st = {"id": sid, "name": name, "x": int(cx), "y": int(cy), "wood": 0.0, "houses": 0, "farming": False,
                  "founded_t": s.t, "alive": True, "happy": 0.6, "born": 0, "farm_tiles": 0}
            self.list.append(st)
            self._claim(st)
            self.stats["settlements"] += 1
            self.home[near] = sid
            s.event(f"{name}ができた（{near.size}人）", settlement=sid, person=founder)
            dens[max(0, cy - 6):cy + 7, max(0, cx - 6):cx + 7] = 0

    def _claim(self, st: dict):
        """まだ持ち主のいないマスだけを、その集落の土地にする（重ならない）。"""
        w = self.sim.world
        y0, y1, x0, x1 = max(0, st["y"] - RADIUS), st["y"] + RADIUS + 1, max(0, st["x"] - RADIUS), st["x"] + RADIUS + 1
        own = w.owner[y0:y1, x0:x1]
        own[(own < 0) & w.walkable[y0:y1, x0:x1]] = st["id"]

    def _join(self, idx):
        s = self.sim
        free = idx[self.home[idx] < 0]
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
            if near.size == 0:
                continue
            p = 0.15 + 0.6 * s.social[near] * st["happy"]  # 社交的で、幸せな集落ほど入りやすい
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
            s.event(f"{st['name']}は誰もいなくなった", settlement=st["id"])
            return
        adult = mem[s.adults(mem)]
        calm = mem[s.hunger[mem] < 50]  # 空腹でない者は集落の近くで暮らす（空腹の者は食べ物を探しに行ける）
        tx = np.clip(st["x"] + s.rng.integers(-RADIUS, RADIUS + 1, calm.size), 0, w.w - 1)
        ty = np.clip(st["y"] + s.rng.integers(-RADIUS, RADIUS + 1, calm.size), 0, w.h - 1)
        ok = s.comp[ty, tx] == s.comp[st["y"], st["x"]]
        s.tx[calm[ok]], s.ty[calm[ok]] = tx[ok], ty[ok]
        y0, y1, x0, x1 = max(0, st["y"] - RADIUS), st["y"] + RADIUS + 1, max(0, st["x"] - RADIUS), st["x"] + RADIUS + 1
        mine = w.owner[y0:y1, x0:x1] == st["id"]
        # 建築: 建築の才能がある大人が、自分の土地の森の木を実際に切る
        builders = int((s.talent[adult] == 3).sum())
        if builders:
            wood = w.wood[y0:y1, x0:x1]
            forest = mine & (wood > 0.5)
            avail = float(wood[forest].sum())
            cut = min(avail, builders * 0.6)
            if cut > 0:
                wood[forest] -= wood[forest] * (cut / avail)
                st["wood"] += cut
                self.stats["wood_cut"] += cut
        need = (mem.size + HOUSE_CAP - 1) // HOUSE_CAP
        while st["wood"] >= WOOD_PER_HOUSE and st["houses"] < need + 2:
            st["wood"] -= WOOD_PER_HOUSE; st["houses"] += 1; self.stats["houses"] += 1
        # 農業の発見（農の才能がある大人がいる時だけ・確率）
        farmers = int((s.talent[adult] == 2).sum())
        if not st["farming"] and farmers and s.rng.random() < 0.01 * farmers:
            st["farming"] = True
            self.stats["farms_discovered"] += 1
            s.event(f"{st['name']}で農業が始まった", settlement=st["id"], person=int(adult[s.talent[adult] == 2][0]))
        if st["farming"]:
            want = farmers * FARM_PER_FARMER  # 働き手がいる分だけ畑にできる
            plains = np.argwhere(mine & (w.terrain[y0:y1, x0:x1] == T["平原"]))
            if plains.size:
                d = np.abs(plains[:, 0] + y0 - st["y"]) + np.abs(plains[:, 1] + x0 - st["x"])
                sel = plains[np.argsort(d)[:want]] + [y0, x0]
                w.food_cap[sel[:, 0], sel[:, 1]] = np.maximum(w.food_cap[sel[:, 0], sel[:, 1]], 10)
                w.regen[sel[:, 0], sel[:, 1]] = np.maximum(w.regen[sel[:, 0], sel[:, 1]], 0.06)
                self.stats["farm_tiles"] += max(0, len(sel) - st["farm_tiles"])
                st["farm_tiles"] = max(st["farm_tiles"], len(sel))
        # 幸福度: 満腹・家に余裕
        fed = float((s.hunger[mem] < 50).mean())
        room = min(1.0, st["houses"] * HOUSE_CAP / mem.size)
        st["happy"] = 0.7 * st["happy"] + 0.3 * (0.6 * fed + 0.4 * room)
        # 繁殖: 大人の組 × 出生率（食料・住宅・幸福度）。家に空きが無ければ生まれない
        space = st["houses"] * HOUSE_CAP - mem.size
        if space <= 0 or adult.size < 2:
            return
        rate = PARAMS["birth_rate"] * fed * st["happy"]
        births = min(space, int(s.rng.binomial(adult.size // 2, min(1.0, rate))))
        for _ in range(births):
            mother, father = s.rng.choice(adult, 2, replace=False)
            i = s.new_person(int(s.x[mother]), int(s.y[mother]), int(s.species[mother]), 0.0, int(mother), int(father))  # 母のいる場所に 0 歳で
            self.home[i] = st["id"]
            st["born"] += 1
            self.stats["natural_births"] += 1
            if st["born"] == 1:
                s.event(f"{st['name']}で初めて子どもが生まれた", settlement=st["id"], person=i)
