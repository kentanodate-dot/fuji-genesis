"""地形の生成（シード固定で再現可能）。中央付近に創世の富士山を置く。"""
from __future__ import annotations

import numpy as np

from .config import PARAMS, TERRAINS

T = {name: i for i, name in enumerate(TERRAINS)}


def _noise(rng: np.random.Generator, w: int, h: int, scale: int) -> np.ndarray:
    """値ノイズ（粗い乱数を拡大して滑らかにする）。"""
    gw, gh = w // scale + 2, h // scale + 2
    g = rng.random((gh, gw))
    ys, xs = np.mgrid[0:h, 0:w] / scale
    x0, y0 = xs.astype(int), ys.astype(int)
    fx, fy = xs - x0, ys - y0
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a, b = g[y0, x0], g[y0, x0 + 1]
    c, d = g[y0 + 1, x0], g[y0 + 1, x0 + 1]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


class World:
    def __init__(self, seed: int):
        w, h = PARAMS["world_w"], PARAMS["world_h"]
        self.w, self.h = w, h
        rng = np.random.default_rng(seed)
        elev = 0.6 * _noise(rng, w, h, 24) + 0.3 * _noise(rng, w, h, 10) + 0.1 * _noise(rng, w, h, 4)
        ys, xs = np.mgrid[0:h, 0:w]
        # 陸を真ん中に寄せる（端は海）
        edge = np.minimum.reduce([xs, w - 1 - xs, ys, h - 1 - ys]) / (min(w, h) / 2)
        elev = elev * 0.7 + np.clip(edge, 0, 1) * 0.45
        # 創世の富士山（中央付近の高い山）
        self.fuji = (int(w * 0.5 + rng.integers(-8, 9)), int(h * 0.5 + rng.integers(-6, 7)))
        fx, fy = self.fuji
        d = np.hypot(xs - fx, ys - fy)
        elev = np.maximum(elev, 1.0 - d / 14)
        moist = _noise(rng, w, h, 18)
        temp = 1 - ys / h * 0.8 - elev * 0.5 + _noise(rng, w, h, 30) * 0.3  # 北（上）ほど寒い
        t = np.full((h, w), T["平原"], np.int8)
        t[moist > 0.62] = T["森林"]
        t[(moist < 0.28) & (temp > 0.35)] = T["砂漠"]
        t[(moist > 0.75) & (elev < 0.5)] = T["沼地"]
        t[temp < 0.12] = T["雪原"]
        t[elev > 0.78] = T["山岳"]
        t[elev < np.quantile(elev, 1 - PARAMS["land_ratio"])] = T["海洋"]  # 陸地が全体の 30% になる高さで海にする
        # 川: 富士山から下る道を何本か
        for _ in range(4):
            x, y = fx + int(rng.integers(-3, 4)), fy + int(rng.integers(-3, 4))
            for _ in range(200):
                if not (0 < x < w - 1 and 0 < y < h - 1) or t[y, x] == T["海洋"]:
                    break
                if t[y, x] != T["山岳"] or d[y, x] > 3:
                    t[y, x] = T["河川"]
                nb = [(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
                nb = [(a, b) for a, b in nb if 0 <= a < w and 0 <= b < h]
                x, y = min(nb, key=lambda p: elev[p[1], p[0]] + rng.random() * 0.05)
        t[fy, fx] = T["山岳"]
        self.terrain = t
        self.elev = elev
        cap = np.array([PARAMS["food_cap"][n] for n in TERRAINS], np.float32)
        self.food_cap = cap[t]
        self.food = self.food_cap * 0.6
        self.regen = np.array([PARAMS["food_regen"][n] for n in TERRAINS], np.float32)[t]
        self.cost = np.array([PARAMS["move_cost"][n] for n in TERRAINS], np.float32)[t]
        self.walkable = t != T["海洋"]
        # 木材（森の木。切ると減り、ゆっくり育つ）と、マスの持ち主（どの集落の畑・領域か。-1 = なし）
        self.wood = np.where(t == T["森林"], 20.0, 0.0).astype(np.float32)
        self.wood_cap = self.wood.copy()
        self.owner = np.full((h, w), -1, np.int32)

    def tick(self, factor=None):
        """factor: 季節・気候による回復の倍率（climate）。"""
        self.food = np.minimum(self.food_cap, self.food + (self.regen if factor is None else self.regen * factor))
        self.wood = np.minimum(self.wood_cap, self.wood + self.wood_cap * 0.0002)
