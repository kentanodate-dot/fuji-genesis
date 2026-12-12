"""四季・昼夜・気候（SPEC 確定: 世界マップの気候・四季・昼夜。具体値は未確定 → ここの値はすべて暫定）。

時間: シミュレーションの 360 秒 = ゲーム内 1 年。1 ティック（10 秒）は約 10 日なので、1 年は 36 ティック。
- 四季: 春・夏・秋・冬（9 ティックずつ）。植物の回復の速さが季節で変わる（春 1.25・夏 1.05・秋 1.15・冬 0.55。温和な所の年平均は 1）
- 気候帯: 緯度（南北の位置）と地形で、寒い・温和・暑い。寒い所の冬はもっと厳しく（0.2）、暑い所は夏に乾く（0.6）
- 病気: 冬は病気にかかりやすい（冬 1.3 倍・ほかは 0.9 倍。年平均は 1）
- 異常気象: 毎年、まれに冷夏・干ばつ・暖冬が起き、その年の回復が変わる（事件として記録）。気候は年ごとに少し揺らぐ
- 昼夜: 1 ティックが約 10 日なので、昼夜はシミュレーションでは扱わない（観戦画面の演出として、状態に昼夜の位相を載せる）
"""
from __future__ import annotations

import numpy as np

from .world import T

YEAR_S = 360
SEASONS = ("春", "夏", "秋", "冬")
REGEN = {"春": 1.25, "夏": 1.05, "秋": 1.15, "冬": 0.55}   # 温和な所の 1 年の平均は 1（今までと同じ）
COLD_WINTER, HOT_SUMMER = 0.2, 0.6
DISEASE_WINTER, DISEASE_OTHER = 1.3, 0.9        # 1 年の平均は 1（今までと同じ）
ANOMALY_P = 0.08                 # 1 年に異常気象が起きる確率
DAY_REAL_S = 120                 # 演出: 実時間 2 分で昼夜が一回り（シミュレーションには影響しない）


class Climate:
    def __init__(self, sim):
        self.sim = sim
        w = sim.world
        self.rng = np.random.default_rng(sim.seed * 19 + 7 + 1000 * sim.season)
        lat = np.abs(np.arange(w.h) - w.h / 2) / (w.h / 2)                 # 0 赤道 → 1 極
        lat2 = np.repeat(lat[:, None], w.w, axis=1)
        self.zone = np.where((lat2 > 0.7) | (w.terrain == T["雪原"]), 0, np.where((lat2 < 0.2) | (w.terrain == T["砂漠"]), 2, 1)).astype(np.int8)
        self.year = -1
        self.anomaly = None
        self.factor = np.ones((w.h, w.w), np.float32)
        self.stats = {"anomalies": 0, "years": 0}
        self.season_now = None

    def season(self, t=None) -> str:
        t = self.sim.t if t is None else t
        return SEASONS[int((t % YEAR_S) / (YEAR_S / 4))]

    def daylight(self, wall: float) -> float:
        """演出用の昼の明るさ（0 夜 〜 1 昼）。シミュレーションには使わない。"""
        return float(0.5 + 0.5 * np.cos(2 * np.pi * (wall % DAY_REAL_S) / DAY_REAL_S))

    def step(self):
        """毎ティック: 季節が変われば植物の回復の倍率を作り直す。年が変われば異常気象を決める。"""
        s = self.sim
        y = int(s.t // YEAR_S)
        if y != self.year:
            self.year = y
            self.stats["years"] += 1
            self.anomaly = None
            r = self.rng.random()
            if r < ANOMALY_P:
                self.anomaly = ("冷夏", "干ばつ", "暖冬")[int(self.rng.integers(3))]
                self.stats["anomalies"] += 1
                s.event(f"創世暦 {y} 年は{self.anomaly}になった")
            self.season_now = None
        se = self.season()
        if se == self.season_now:
            return
        self.season_now = se
        f = np.full(self.zone.shape, REGEN[se], np.float32)
        if se == "冬":
            f[self.zone == 0] = COLD_WINTER
            if self.anomaly == "暖冬":
                f *= 1.5
        if se == "夏":
            f[self.zone == 2] = HOT_SUMMER
            if self.anomaly == "干ばつ":
                f *= 0.5
            if self.anomaly == "冷夏":
                f *= 0.7
        self.factor = f

    def disease_mult(self) -> float:
        return DISEASE_WINTER if self.season() == "冬" else DISEASE_OTHER

    def summary(self) -> dict:
        return {"季節": self.season(), "創世暦": int(self.sim.t // YEAR_S), "異常気象": self.anomaly, "異常気象の回数": self.stats["anomalies"]}
