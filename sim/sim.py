"""世界基盤と生活のシミュレーション（描画・音声・LLM なし。高速に回せる）。

- 個体は配列（numpy）でまとめて処理する（個体ごとに LLM を使わない）
- 個体 ID は配列の番号で、一度使った番号は再利用しない（永続 ID）。配列は足りなくなったら倍に広げる（累計出生数に上限なし）
- 富士出生: 現実 1 分に 1 個体（全種族合計）。種族と最初の行き先はランダム（行き先は富士山から歩いて行ける陸地）
  富士出生は種族の成人年齢で生まれる。自然出生は 0 歳。寿命は総年齢
- 子ども（成人前）は働かず・子を作らない。親 ID（母・父）を保存する
- 同じマスで同時に食べる時は、そのマスの在庫の数だけが食べられる（食べられた者だけ空腹が減る）
"""
from __future__ import annotations

from collections import deque

import numpy as np

from .config import FIXED, PARAMS
from .species import PROVISIONAL_FUJI_WEIGHTS, SPECIES
from .world import T

NB = np.array([(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)])
YEAR = PARAMS["game_year_s"]
LIFE = np.array([s["life"] for s in SPECIES], np.float32)
ADULT = np.array([s["adult"] for s in SPECIES], np.float32)
NEED = np.array([s["food"] for s in SPECIES], np.float32)


def box_blur(a: np.ndarray, r: int) -> np.ndarray:
    """半径 r の平均（食べ物の「気配」）。"""
    p = np.pad(a, r, mode="constant")
    c = p.cumsum(0).cumsum(1)
    c = np.pad(c, ((1, 0), (1, 0)))
    k = 2 * r + 1
    return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)


def land_components(walkable: np.ndarray) -> np.ndarray:
    """歩いてつながっている陸地ごとの番号（海で分断された陸には行けない）。"""
    h, w = walkable.shape
    lab = np.full((h, w), -1, np.int32)
    n = 0
    for sy, sx in zip(*np.nonzero(walkable)):
        if lab[sy, sx] >= 0:
            continue
        q = deque([(sy, sx)]); lab[sy, sx] = n
        while q:
            y, x = q.popleft()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                yy, xx = y + dy, x + dx
                if 0 <= yy < h and 0 <= xx < w and walkable[yy, xx] and lab[yy, xx] < 0:
                    lab[yy, xx] = n; q.append((yy, xx))
        n += 1
    return lab


class Sim:
    FIELDS = {"alive": bool, "x": np.int16, "y": np.int16, "tx": np.int16, "ty": np.int16, "hunger": np.float32,
              "starve": np.int16, "age": np.float32, "life": np.float32, "wait": np.int8, "curiosity": np.float32,
              "bravery": np.float32, "social": np.float32, "talent": np.int8, "species": np.int8,
              "mother": np.int64, "father": np.int64, "born_t": np.int64, "gathered": np.int32, "hunted": np.int32, "fuji": bool}

    def __init__(self, seed: int, cap: int = 20000):
        from .world import World
        self.seed = seed
        self.rng = np.random.default_rng(seed + 1)
        self.world = World(seed)
        self.cap = 0
        self.n = 0
        for f, dt in self.FIELDS.items():
            setattr(self, f, np.zeros(0, dt))
        self._grow(cap)
        self.t = 0
        self.ticks = 0
        self.next_birth = 0
        self.stats = {"fuji_births": 0, "deaths_starve": 0, "deaths_age": 0, "gather": 0, "hunt": 0, "eat_blocked": 0,
                      "food_eaten": 0.0, "grows": 0}
        self.events: list[dict] = []
        self.explored = np.zeros_like(self.world.walkable)
        self._scent = None
        self.comp = land_components(self.world.walkable)
        fx, fy = self.world.fuji
        self.fuji_comp = self.comp[fy, fx]
        self.reach = np.argwhere(self.comp == self.fuji_comp)  # 富士山から歩いて行ける陸地（y, x）
        from .settle import Settlements
        self.settle = Settlements(self)

    # ---- 配列 ----
    def _grow(self, new_cap: int):
        """配列を広げる（ID は配列の番号のまま。中身はそのまま移す）。"""
        for f, dt in self.FIELDS.items():
            old = getattr(self, f)
            fill = -1 if f in ("mother", "father") else 0
            a = np.full(new_cap, fill, dt)
            a[: old.size] = old
            setattr(self, f, a)
        self.cap = new_cap
        if hasattr(self, "settle"):
            self.settle.grow(new_cap)
            self.stats["grows"] += 1

    def new_person(self, x: int, y: int, species: int, age_years: float, mother: int = -1, father: int = -1) -> int:
        if self.n >= self.cap:
            self._grow(self.cap * 2)
        i = self.n
        self.n += 1
        self.alive[i] = True
        self.x[i], self.y[i] = x, y
        self.tx[i], self.ty[i] = x, y
        self.hunger[i] = 20
        self.species[i] = species
        self.age[i] = age_years * YEAR
        self.life[i] = max(ADULT[species] + 5, self.rng.normal(LIFE[species], LIFE[species] * 0.15)) * YEAR  # 総年齢での寿命
        self.curiosity[i], self.bravery[i], self.social[i] = self.rng.random(), self.rng.random(), self.rng.random()
        self.talent[i] = self.rng.integers(0, 6)  # 0 狩り 1 採集 2 農 3 建築 4 研究 5 統率
        self.mother[i], self.father[i] = mother, father
        self.born_t[i] = self.t
        return i

    def spawn_fuji(self):
        fx, fy = self.world.fuji
        sp = int(self.rng.choice(len(SPECIES), p=PROVISIONAL_FUJI_WEIGHTS))
        i = self.new_person(fx, fy, sp, float(ADULT[sp]))  # 富士出生は成人年齢で生まれる
        self.fuji[i] = True
        ty, tx = self.reach[self.rng.integers(0, len(self.reach))]  # 最初の行き先は毎回ランダム（歩いて行ける陸地）
        self.tx[i], self.ty[i] = tx, ty
        self.stats["fuji_births"] += 1
        if self.stats["fuji_births"] == 1:
            self.event(f"最初の{SPECIES[sp]['name']}が富士山から生まれた", person=i)

    def event(self, text: str, **kw):
        self.events.append({"t": self.t, "text": text, **kw})

    def adults(self, idx: np.ndarray) -> np.ndarray:
        return self.age[idx] >= ADULT[self.species[idx]] * YEAR

    # ---- 1 ティック ----
    def step(self):
        dt = PARAMS["tick_s"]
        season_s = FIXED["season_hours"] * 3600
        while self.next_birth <= self.t and self.t < season_s and self.stats["fuji_births"] < FIXED["fuji_births_per_season"]:
            self.spawn_fuji()
            self.next_birth += FIXED["fuji_birth_interval_s"]
        w = self.world
        w.tick()
        if self._scent is None or self.ticks % 30 == 0:
            self._scent = box_blur(w.food, PARAMS["sight"])
        idx = np.nonzero(self.alive[: self.n])[0]
        if idx.size:
            self._act(idx, dt)
        self.settle.step(self.ticks)
        self.ticks += 1
        self.t += dt

    def _eat(self, idx: np.ndarray, x: np.ndarray, y: np.ndarray):
        """同じマスの在庫の数だけ食べられる（順番はランダム）。食べた者だけ空腹が減る。"""
        w = self.world
        want = self.hunger[idx] > 30
        if not want.any():
            return
        e, ex, ey = idx[want], x[want], y[want]
        cell = ey.astype(np.int64) * w.w + ex
        order = np.lexsort((self.rng.random(e.size), cell))
        e, ex, ey, cell = e[order], ex[order], ey[order], cell[order]
        first = np.r_[True, cell[1:] != cell[:-1]]
        start = np.maximum.accumulate(np.where(first, np.arange(cell.size), 0))
        rank = np.arange(cell.size) - start                        # そのマスで何番目か
        need = NEED[self.species[e]]
        # 同じマスでは在庫を順番に分ける（必要量が違う種族が混ざっても、累計が在庫を超えない人までが食べられる）
        cum = np.cumsum(need)
        base = np.where(first, cum - need, 0.0)
        base = np.maximum.accumulate(base)
        ok = (cum - base) <= w.food[ey, ex] + 1e-6
        self.stats["eat_blocked"] += int((~ok).sum())
        if not ok.any():
            return
        e2, x2, y2, n2 = e[ok], ex[ok], ey[ok], need[ok]
        np.subtract.at(w.food, (y2, x2), n2)
        w.food = np.maximum(w.food, 0)
        self.stats["food_eaten"] += float(n2.sum())
        self.hunger[e2] = np.maximum(0, self.hunger[e2] - PARAMS["eat_amount"])
        terr = w.terrain[y2, x2]
        hunt = ((terr == T["森林"]) | (terr == T["山岳"])) & (self.bravery[e2] > 0.5)
        self.hunted[e2[hunt]] += 1; self.gathered[e2[~hunt]] += 1
        self.stats["hunt"] += int(hunt.sum()); self.stats["gather"] += int((~hunt).sum())
        del rank

    def _act(self, idx: np.ndarray, dt: int):
        w = self.world
        self.hunger[idx] += PARAMS["hunger_per_tick"]
        self.age[idx] += dt
        x, y = self.x[idx].astype(np.int32), self.y[idx].astype(np.int32)
        self.explored[y, x] = True
        hungry = self.hunger[idx] > 40
        self._eat(idx, x, y)
        # 移動（地形コストのぶん待つ）
        self.wait[idx] = np.maximum(0, self.wait[idx] - 1)
        mv = self.wait[idx] == 0
        if mv.any():
            m = idx[mv]
            mx, my = x[mv], y[mv]
            cand_x = np.clip(mx[:, None] + NB[:, 0][None, :], 0, w.w - 1)
            cand_y = np.clip(my[:, None] + NB[:, 1][None, :], 0, w.h - 1)
            ok = w.walkable[cand_y, cand_x]
            scent = self._scent[cand_y, cand_x]
            dist = np.hypot(cand_x - self.tx[m][:, None], cand_y - self.ty[m][:, None])
            noise = self.rng.random(cand_x.shape) * 0.8
            score = np.where(hungry[mv][:, None], scent * 3 - dist * 0.01, -dist * (0.5 + self.curiosity[m][:, None])) + noise
            score[~ok] = -1e9
            best = score.argmax(1)
            nx, ny = cand_x[np.arange(m.size), best], cand_y[np.arange(m.size), best]
            self.x[m], self.y[m] = nx, ny
            self.wait[m] = w.cost[ny, nx].astype(np.int8) - 1
            arrived = np.hypot(nx - self.tx[m], ny - self.ty[m]) < 2
            if arrived.any():
                a = m[arrived]
                tx = np.clip(self.x[a] + self.rng.integers(-20, 21, a.size), 0, w.w - 1)
                ty = np.clip(self.y[a] + self.rng.integers(-15, 16, a.size), 0, w.h - 1)
                same = self.comp[ty, tx] == self.comp[self.y[a], self.x[a]]  # 海の向こうは行き先にしない
                self.tx[a[same]], self.ty[a[same]] = tx[same], ty[same]
        # 死亡（飢え・寿命）
        full = self.hunger[idx] >= 100
        self.hunger[idx] = np.minimum(self.hunger[idx], 100)
        self.starve[idx] = np.where(full, self.starve[idx] + 1, 0)
        starve = self.starve[idx] >= PARAMS["starve_ticks"]
        old = self.age[idx] >= self.life[idx]
        dead = idx[starve | old]
        if dead.size:
            self.alive[dead] = False
            first_starve = self.stats["deaths_starve"] == 0 and starve.any()
            self.stats["deaths_starve"] += int(starve.sum()); self.stats["deaths_age"] += int((old & ~starve).sum())
            if first_starve:
                self.event("初めて餓死者が出た", person=int(idx[starve][0]))

    # ---- 集計 ----
    def snapshot(self) -> dict:
        a = self.alive[: self.n]
        ids = np.nonzero(a)[0]
        sp = np.bincount(self.species[ids], minlength=len(SPECIES)) if ids.size else np.zeros(len(SPECIES), int)
        child = int((~self.adults(ids)).sum()) if ids.size else 0
        return {"t_h": round(self.t / 3600, 2), "year": int(self.t / YEAR), "pop": int(a.sum()), "children": child,
                "species": {SPECIES[i]["name"]: int(c) for i, c in enumerate(sp)}, **self.stats, **self.settle.stats,
                "food_eaten": round(self.stats["food_eaten"]),
                "living_settlements": sum(1 for s in self.settle.list if s["alive"]),
                "avg_hunger": round(float(self.hunger[: self.n][a].mean()), 1) if a.any() else None,
                "food": round(float(self.world.food.sum())), "explored": round(float(self.explored.mean()), 3)}
