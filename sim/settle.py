"""集落・農業・建築・繁殖（Issue #1）。10 分ごと（60 ティック）にまとめて処理する。

- 集落の誕生: 満腹で近く（半径 3 マス）に 5 人以上が集まっている場所に、集落ができる（実際に集まった時だけ）
- 所属: 集落から 8 マス以内にいる無所属の人は、その集落に入る。所属した人は集落の近くで暮らす
- 建築: 才能「建築」の人が近くの森の木で家を建てる（家 1 軒 = 4 人分）
- 農業: 才能「農」の人がいる集落は、時々「農業」を発見する（時間だけでは発見しない）。発見後は周りの平原が畑になり食べ物が増える
- 繁殖: 食料・住宅・幸福度で出生率が変わる。家が足りないと生まれない（人口が際限なく増えない）
"""
from __future__ import annotations

import numpy as np

from .world import T

CHECK_TICKS = 60
HOUSE_CAP = 4


class Settlements:
    def __init__(self, sim):
        self.sim = sim
        self.list: list[dict] = []
        self.home = np.full(sim.CAP, -1, np.int32)   # 所属する集落（-1 = 無所属）
        self.stats = {"settlements": 0, "natural_births": 0, "houses": 0, "farms_discovered": 0}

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
        free = idx[(self.home[idx] < 0) & (s.hunger[idx] < 60)]
        if free.size < 5:
            return
        x, y = s.x[free].astype(int), s.y[free].astype(int)
        grid = np.zeros((s.world.h, s.world.w), np.int32)
        np.add.at(grid, (y, x), 1)
        from .sim import box_blur
        dens = box_blur(grid.astype(np.float32), 3) * 49  # 半径 3 マスの人数
        for _ in range(3):
            cy, cx = np.unravel_index(dens.argmax(), dens.shape)
            if dens[cy, cx] < 5:
                break
            if any(abs(st["x"] - cx) + abs(st["y"] - cy) < 10 for st in self.list if st["alive"]):
                dens[max(0, cy - 5):cy + 6, max(0, cx - 5):cx + 6] = 0
                continue
            sid = len(self.list)
            name = f"集落{sid + 1}"
            self.list.append({"id": sid, "name": name, "x": int(cx), "y": int(cy), "food": 0.0, "wood": 0.0, "houses": 1,
                              "farming": False, "founded_t": s.t, "alive": True, "happy": 0.6, "born": 0})
            self.stats["settlements"] += 1
            near = free[(np.abs(x - cx) <= 3) & (np.abs(y - cy) <= 3)]
            self.home[near] = sid
            founder = int(near[s.bravery[near].argmax()]) if near.size else None
            s.event(f"{name}ができた（{near.size}人）", settlement=sid, person=founder)
            dens[max(0, cy - 5):cy + 6, max(0, cx - 5):cx + 6] = 0

    def _join(self, idx):
        s = self.sim
        free = idx[self.home[idx] < 0]
        for st in self.list:
            if not st["alive"] or free.size == 0:
                continue
            near = free[(np.abs(s.x[free] - st["x"]) <= 8) & (np.abs(s.y[free] - st["y"]) <= 8)]
            self.home[near] = st["id"]
            free = free[self.home[free] < 0]

    # ---- 集落の暮らし ----
    def _live(self, st: dict):
        s, w = self.sim, self.sim.world
        mem = np.nonzero((self.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        if mem.size == 0:
            st["alive"] = False
            s.event(f"{st['name']}は誰もいなくなった", settlement=st["id"])
            return
        # 所属した人の探索の行き先は集落の近く（暮らしの範囲）
        s.tx[mem] = np.clip(st["x"] + s.rng.integers(-6, 7, mem.size), 0, w.w - 1)
        s.ty[mem] = np.clip(st["y"] + s.rng.integers(-6, 7, mem.size), 0, w.h - 1)
        y0, y1, x0, x1 = max(0, st["y"] - 6), st["y"] + 7, max(0, st["x"] - 6), st["x"] + 7
        area = w.terrain[y0:y1, x0:x1]
        # 建築: 建築の才能がある人 × 近くの森
        builders = int((s.talent[mem] == 3).sum())
        st["wood"] += builders * 0.5 * float((area == T["森林"]).mean() + 0.05)
        need = (mem.size + HOUSE_CAP - 1) // HOUSE_CAP
        while st["wood"] >= 3 and st["houses"] < need + 2:
            st["wood"] -= 3; st["houses"] += 1; self.stats["houses"] += 1
        # 農業の発見（農の才能がある人がいる時だけ・確率）
        farmers = int((s.talent[mem] == 2).sum())
        if not st["farming"] and farmers and s.rng.random() < 0.01 * farmers:
            st["farming"] = True
            self.stats["farms_discovered"] += 1
            s.event(f"{st['name']}で農業が始まった", settlement=st["id"], person=int(mem[s.talent[mem] == 2][0]))
        if st["farming"]:
            plains = area == T["平原"]
            w.food_cap[y0:y1, x0:x1][plains] = np.maximum(w.food_cap[y0:y1, x0:x1][plains], 10)
            w.regen[y0:y1, x0:x1][plains] = np.maximum(w.regen[y0:y1, x0:x1][plains], 0.12)
        # 幸福度: 満腹・家に余裕・
        fed = float((s.hunger[mem] < 50).mean())
        room = min(1.0, st["houses"] * HOUSE_CAP / mem.size)
        st["happy"] = 0.7 * st["happy"] + 0.3 * (0.6 * fed + 0.4 * room)
        # 繁殖: 大人の組 × 出生率（食料・住宅・幸福度）。家の空きが無ければ生まれない
        from .config import PARAMS
        adults = int((s.age[mem] > PARAMS["adult_years"] * PARAMS["game_year_s"]).sum())
        space = st["houses"] * HOUSE_CAP - mem.size
        rate = 0.02 * fed * st["happy"]
        births = min(space, int(s.rng.binomial(adults // 2, min(1.0, rate)))) if space > 0 and adults >= 2 else 0
        for _ in range(births):
            if s.n >= s.CAP:
                break
            i = s.new_person(st["x"], st["y"], parents=True)
            self.home[i] = st["id"]
            st["born"] += 1
            self.stats["natural_births"] += 1
        if births and st["born"] == births:
            s.event(f"{st['name']}で初めて子どもが生まれた", settlement=st["id"])
