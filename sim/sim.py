"""原始人生活の最小シミュレーション（描画・音声・LLM なし。高速に回せる）。

人間は配列（numpy）でまとめて処理する（1 人ずつ LLM を使わない。7,200 人でも軽い）。
1 ティック = 現実時間 PARAMS["tick_s"] 秒。富士山から現実時間 1 分に 1 人生まれ、最初の行き先はランダム。
行動（効用で選ぶ）: 空腹なら食べ物の多い方へ移動して採集・狩猟、満腹なら探索（最初はランダムな行き先へ）。
"""
from __future__ import annotations

import numpy as np

from .config import FIXED, PARAMS
from .world import T, World

NB = np.array([(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)])


def box_blur(a: np.ndarray, r: int) -> np.ndarray:
    """半径 r の平均（食べ物の「気配」: 遠くの食べ物の方へ向かうため）。"""
    p = np.pad(a, r, mode="constant")
    c = p.cumsum(0).cumsum(1)
    c = np.pad(c, ((1, 0), (1, 0)))
    k = 2 * r + 1
    return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)


class Sim:
    CAP = FIXED["fuji_births_per_season"] + 50000  # 配列の大きさ（自然出生の分も余裕を持つ）

    def __init__(self, seed: int):
        self.seed = seed
        self.rng = np.random.default_rng(seed + 1)
        self.world = World(seed)
        n = self.CAP
        self.n = 0                                   # これまでに生まれた人数
        self.alive = np.zeros(n, bool)
        self.x = np.zeros(n, np.int16); self.y = np.zeros(n, np.int16)
        self.tx = np.zeros(n, np.int16); self.ty = np.zeros(n, np.int16)   # 探索の行き先
        self.hunger = np.zeros(n, np.float32)
        self.starve = np.zeros(n, np.int16)
        self.age = np.zeros(n, np.float32)           # 秒
        self.life = np.zeros(n, np.float32)          # 寿命（秒）
        self.wait = np.zeros(n, np.int8)             # 移動の待ち（地形コスト）
        self.curiosity = np.zeros(n, np.float32); self.bravery = np.zeros(n, np.float32); self.talent = np.zeros(n, np.int8)
        self.gathered = np.zeros(n, np.int32); self.hunted = np.zeros(n, np.int32)
        self.t = 0                                   # 経過秒
        self.next_birth = 0
        self.stats = {"fuji_births": 0, "deaths_starve": 0, "deaths_age": 0, "gather": 0, "hunt": 0}
        self.events: list[dict] = []                 # 歴史（実際に起きた事だけ）
        self.explored = np.zeros_like(self.world.walkable)
        self._scent = None
        from .settle import Settlements
        self.settle = Settlements(self)
        self.ticks = 0

    # ---- 誕生 ----
    def new_person(self, x: int, y: int, parents: bool = False) -> int:
        """新しい人（富士山からの誕生・自然出生の共通部分）。"""
        i = self.n
        self.n += 1
        self.alive[i] = True
        self.x[i], self.y[i] = x, y
        self.tx[i], self.ty[i] = x, y
        self.hunger[i] = 20
        self.age[i] = 0
        self.life[i] = max(20.0, self.rng.normal(PARAMS["lifespan_years_mean"], PARAMS["lifespan_years_sd"])) * PARAMS["game_year_s"]
        self.curiosity[i], self.bravery[i] = self.rng.random(), self.rng.random()
        self.talent[i] = self.rng.integers(0, 6)
        return i

    def spawn_fuji(self):
        fx, fy = self.world.fuji
        i = self.new_person(fx, fy)
        w = self.world
        while True:  # 最初の行き先は毎回ランダム（歩ける場所）
            tx, ty = int(self.rng.integers(0, w.w)), int(self.rng.integers(0, w.h))
            if w.walkable[ty, tx]:
                break
        self.tx[i], self.ty[i] = tx, ty
        self.stats["fuji_births"] += 1
        if self.stats["fuji_births"] == 1:
            self.event("最初の人間が富士山から生まれた", person=i)

    def event(self, text: str, **kw):
        self.events.append({"t": self.t, "text": text, **kw})

    # ---- 1 ティック ----
    def step(self):
        dt = PARAMS["tick_s"]
        season_s = FIXED["season_hours"] * 3600
        while self.next_birth <= self.t and self.t < season_s and self.stats["fuji_births"] < FIXED["fuji_births_per_season"]:
            self.spawn_fuji()
            self.next_birth += FIXED["fuji_birth_interval_s"]
        w = self.world
        w.tick()
        if self._scent is None or self.t % 300 == 0:
            self._scent = box_blur(w.food, PARAMS["sight"])
        idx = np.nonzero(self.alive[: self.n])[0]
        if idx.size:
            self._act(idx, dt)
        self.settle.step(self.ticks)
        self.ticks += 1
        self.t += dt

    def _act(self, idx: np.ndarray, dt: int):
        w = self.world
        self.hunger[idx] += PARAMS["hunger_per_tick"]
        self.age[idx] += dt
        x, y = self.x[idx].astype(np.int32), self.y[idx].astype(np.int32)
        self.explored[y, x] = True
        hungry = self.hunger[idx] > 40
        # 食べる（今いるマスに食べ物があれば）
        can_eat = (self.hunger[idx] > 30) & (w.food[y, x] >= 1)
        if can_eat.any():
            e = idx[can_eat]
            np.subtract.at(w.food, (y[can_eat], x[can_eat]), 1)
            w.food = np.maximum(w.food, 0)
            self.hunger[e] = np.maximum(0, self.hunger[e] - PARAMS["eat_amount"])
            terr = w.terrain[y[can_eat], x[can_eat]]
            hunt = ((terr == T["森林"]) | (terr == T["山岳"])) & (self.bravery[e] > 0.5)  # 勇敢な者は森・山で狩り、それ以外は採集
            self.hunted[e[hunt]] += 1; self.gathered[e[~hunt]] += 1
            self.stats["hunt"] += int(hunt.sum()); self.stats["gather"] += int((~hunt).sum())
        # 移動（地形コストのぶん待つ）
        self.wait[idx] = np.maximum(0, self.wait[idx] - 1)
        mv = self.wait[idx] == 0
        if mv.any():
            m = idx[mv]
            mx, my = x[mv], y[mv]
            cand_x = np.clip(mx[:, None] + NB[:, 0][None, :], 0, w.w - 1)
            cand_y = np.clip(my[:, None] + NB[:, 1][None, :], 0, w.h - 1)
            ok = w.walkable[cand_y, cand_x]
            # 空腹: 食べ物の気配が強い方へ / 満腹: 行き先へ（好奇心が強いほど寄り道が少ない）
            scent = self._scent[cand_y, cand_x]
            dist = np.hypot(cand_x - self.tx[m][:, None], cand_y - self.ty[m][:, None])
            noise = self.rng.random(cand_x.shape) * 0.8
            score = np.where(hungry[mv][:, None], scent * 3 - dist * 0.01, -dist * (0.5 + self.curiosity[m][:, None]) ) + noise
            score[~ok] = -1e9
            best = score.argmax(1)
            nx, ny = cand_x[np.arange(m.size), best], cand_y[np.arange(m.size), best]
            self.x[m], self.y[m] = nx, ny
            self.wait[m] = w.cost[ny, nx].astype(np.int8) - 1
            # 行き先に着いたら、新しい行き先（近くの未探索の方）
            arrived = np.hypot(nx - self.tx[m], ny - self.ty[m]) < 2
            if arrived.any():
                a = m[arrived]
                self.tx[a] = np.clip(self.x[a] + self.rng.integers(-20, 21, a.size), 0, w.w - 1)
                self.ty[a] = np.clip(self.y[a] + self.rng.integers(-15, 16, a.size), 0, w.h - 1)
        # 死亡（飢え・寿命）
        full = self.hunger[idx] >= 100
        self.hunger[idx] = np.minimum(self.hunger[idx], 100)
        self.starve[idx] = np.where(full, self.starve[idx] + 1, 0)
        starve = self.starve[idx] >= PARAMS["starve_ticks"]
        old = self.age[idx] >= self.life[idx]
        dead = idx[starve | old]
        if dead.size:
            self.alive[dead] = False
            self.stats["deaths_starve"] += int(starve.sum()); self.stats["deaths_age"] += int((old & ~starve).sum())
            if self.stats["deaths_starve"] and self.stats["deaths_starve"] == int(starve.sum()) and starve.any():
                self.event("初めて餓死者が出た", person=int(idx[starve][0]))

    # ---- 集計 ----
    def snapshot(self) -> dict:
        a = self.alive[: self.n]
        return {"t_h": round(self.t / 3600, 2), "pop": int(a.sum()), **self.stats, **self.settle.stats,
                "living_settlements": sum(1 for x in self.settle.list if x["alive"]),
                "avg_hunger": round(float(self.hunger[: self.n][a].mean()), 1) if a.any() else None,
                "food": round(float(self.world.food.sum())), "explored": round(float(self.explored.mean()), 3)}
