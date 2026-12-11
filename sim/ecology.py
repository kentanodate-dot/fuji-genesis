"""生態系（Issue #7、SPEC: 生態系・食物連鎖）。普通の動物は地域ごとの頭数で持つ（低負荷）。

- 地域: 512×512 を 16×16 マスずつ（32×32 地域）。動物は 兎（小さな草食）・鹿（草食）・狼（肉食）
- 草食は地域の植物（world.food）を実際に食べて増える（食べた分だけ植物が減る）。足りなければ飢えて減る
- 狼は兎・鹿を捕まえて増える。獲物が足りなければ飢えて減る
- 混みすぎると隣の地域へ移る。世界からいなくなれば絶滅（記録する。復活は保証しない）
- 狩り: 狩人（職業）がいる地域で実際に動物を減らし、肉（食料）を得る。乱獲すれば減り、絶滅もあり得る
- 家畜化: 牧畜を知る集落が、近くの鹿を捕まえて家畜にする。家畜は倉の食料を食べて増え、つぶすと肉になる
検算: 動物（全種）「今の数（野生＋家畜）= 最初 + 生まれた − 死んだ（飢え・捕食・狩り・つぶした・魔物）」
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .world import T

CELL = 16
ANIMALS = ["兎", "鹿", "狼"]
RABBIT, DEER, WOLF = range(3)
EAT = np.array([0.05, 0.3, 0.0])        # 10 分ごとに 1 頭が食べる植物
BIRTH = np.array([0.25, 0.06, 0.04])    # 10 分ごとの出生率（食べ物が足りている時）
MEAT = np.array([0.5, 4.0, 2.0])        # 1 頭から取れる肉（食料）
LIVESTOCK_TECH = 20


class Ecology:
    def __init__(self, sim):
        self.sim = sim
        w = sim.world
        self.R = w.h // CELL
        rng = np.random.default_rng(sim.seed + 991)
        land = w.walkable.reshape(self.R, CELL, self.R, CELL).mean(axis=(1, 3))
        forest = (w.terrain == T["森林"]).reshape(self.R, CELL, self.R, CELL).mean(axis=(1, 3))
        plain = (w.terrain == T["平原"]).reshape(self.R, CELL, self.R, CELL).mean(axis=(1, 3))
        self.pop = np.zeros((3, self.R, self.R))
        self.pop[RABBIT] = land * (20 + 40 * plain) * rng.random((self.R, self.R))
        self.pop[DEER] = land * (5 + 15 * forest) * rng.random((self.R, self.R))
        self.pop[WOLF] = land * (1 + 3 * forest) * (rng.random((self.R, self.R)) < 0.3)
        self.land = land
        self.K = np.stack([land * (30 + 60 * plain), land * (5 + 25 * forest), land * (1 + 3 * forest)])   # 兎・鹿・狼の収容力
        self.initial = self.pop.sum(axis=(1, 2)).copy()
        z = {k: np.zeros(3) for k in ("born", "starved", "eaten", "hunted", "monster", "moved_in")}
        self.flow = z
        self.extinct: dict[str, float] = {}
        self.stats = {"meat": 0.0, "plants_eaten": 0.0, "domesticated": 0.0, "slaughtered": 0.0, "feed": 0.0}

    # ---------- 地域 ----------
    def region(self, x, y):
        return int(y) // CELL, int(x) // CELL

    def step(self):
        s, w = self.sim, self.sim.world
        P = self.pop
        R = self.R
        # 草食: 地域の植物を食べる
        plants = w.food.reshape(R, CELL, R, CELL).sum(axis=(1, 3)).astype(np.float64)
        want = P[RABBIT] * EAT[RABBIT] + P[DEER] * EAT[DEER]
        frac = np.where(want > 0, np.minimum(1.0, plants * 0.3 / np.maximum(want, 1e-9)), 1.0)
        eaten = want * frac
        self._take_plants(eaten, plants)
        self.stats["plants_eaten"] += float(eaten.sum())
        for k in (RABBIT, DEER):
            K = self.K[k] + 1e-9                                       # 地域の収容力（生息地の広さで決まる）
            b = P[k] * BIRTH[k] * np.clip(frac - 0.5, 0, 1) * 2 * np.clip(1 - P[k] / K, 0, 1)
            d = P[k] * 0.15 * (1 - frac) + P[k] * 0.05 * np.clip(P[k] / K - 1, 0, 1)   # 飢え・混みすぎ
            self._add(k, b, "born"); self._sub(k, d, "starved")
        # 狼: 兎・鹿を捕まえる（獲物が多いほど捕まえやすい）
        prey = P[RABBIT] * 0.5 + P[DEER] * 2.0
        hunt = P[WOLF] * 0.4 * prey / (prey + 20 + 1e-9)
        share_r = np.where(prey > 0, P[RABBIT] * 0.5 / np.maximum(prey, 1e-9), 0)
        take_r = np.minimum(P[RABBIT], hunt * share_r / 0.5)
        take_d = np.minimum(P[DEER], hunt * (1 - share_r) / 2.0)
        self._sub(RABBIT, take_r, "eaten"); self._sub(DEER, take_d, "eaten")
        got = take_r * 0.5 + take_d * 2.0
        need = P[WOLF] * 0.3
        fed = np.where(need > 0, np.minimum(1.0, got / np.maximum(need, 1e-9)), 1.0)
        Kw = self.K[WOLF] + 1e-9
        self._add(WOLF, P[WOLF] * BIRTH[WOLF] * np.clip(fed - 0.6, 0, 1) * 2.5 * np.clip(1 - P[WOLF] / Kw, 0, 1), "born")
        self._sub(WOLF, P[WOLF] * 0.12 * (1 - fed) + P[WOLF] * 0.05 * np.clip(P[WOLF] / Kw - 1, 0, 1), "starved")
        self._move()
        self._hunt()
        self._livestock()
        self._extinction()

    def _take_plants(self, eaten, plants):
        w = self.sim.world
        R = self.R
        f = w.food.reshape(R, CELL, R, CELL)
        ratio = np.where(plants > 0, 1 - eaten / np.maximum(plants, 1e-9), 1.0)
        f *= np.clip(ratio, 0, 1)[:, None, :, None].astype(np.float32)

    def _add(self, k, v, why):
        v = np.maximum(v, 0)
        self.pop[k] += v
        self.flow[why][k] += float(v.sum())

    def _sub(self, k, v, why):
        v = np.minimum(np.maximum(v, 0), self.pop[k])
        self.pop[k] -= v
        self.flow[why][k] += float(v.sum())
        return v

    def _move(self):
        """混みすぎた地域から、陸続きの隣の地域へ一部が移る（数は変わらない）。"""
        for k in range(3):
            P = self.pop[k]
            cap = self.K[k] + 1e-9
            out = np.where(P > cap, (P - cap) * 0.2, 0.0)
            P -= out
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                share = np.roll(np.roll(out / 4, dy, 0), dx, 1)
                P += np.where(self.land > 0.05, share, 0)
                lost = np.where(self.land > 0.05, 0, share)       # 海に向かった分は元の地域に戻す
                P += np.roll(np.roll(lost, -dy, 0), -dx, 1)

    # ---------- 狩り・家畜 ----------
    def _hunt(self):
        """狩人がいる地域で、実際に動物を減らし、肉を得る。所属がある狩人は集落の倉へ、ない狩人は自分で食べる。"""
        s = self.sim
        idx = np.nonzero(s.alive[: s.n] & (s.job[: s.n] == G.J_HUNTER))[0]
        if idx.size == 0:
            return
        ry, rx = s.y[idx] // CELL, s.x[idx] // CELL
        for k in (DEER, RABBIT, WOLF):
            avail = self.pop[k][ry, rx]
            p = 0.15 * avail / (avail + 5)
            hit = s.rng.random(idx.size) < p
            if not hit.any():
                continue
            cnt = np.zeros((self.R, self.R))
            np.add.at(cnt, (ry[hit], rx[hit]), 1.0)
            real = self._sub(k, np.minimum(cnt, self.pop[k]), "hunted")   # 実際にいる分だけ
            scale = np.where(cnt > 0, real / np.maximum(cnt, 1e-9), 0)[ry[hit], rx[hit]]
            meat = MEAT[k] * scale
            self._give_meat(idx[hit], meat)
            s.gain(idx[hit], G.F_COMBAT, 1.0)

    def _give_meat(self, who, meat):
        s = self.sim
        from .config import PARAMS
        home = s.settle.home[who]
        for i, h, m in zip(who, home, meat):
            if m <= 0:
                continue
            self.stats["meat"] += float(m)
            if h >= 0 and s.settle.list[int(h)]["alive"]:
                st = s.settle.list[int(h)]
                st["store"] += float(m)
                s.settle.stats["stored"] += float(m)          # 倉に入った食料（検算に入る）
            else:
                s.hunger[i] = max(0.0, float(s.hunger[i]) - PARAMS["eat_amount"] * min(1.0, float(m)))

    def _livestock(self):
        """牧畜を知る集落: 近くの鹿を捕まえて家畜にする。家畜は倉の食料を食べて増え、増えすぎた分はつぶして肉にする。"""
        s = self.sim
        from .tech import has
        for st in s.settle.list:
            if not st["alive"] or not has(st, LIVESTOCK_TECH):
                continue
            ry, rx = self.region(st["x"], st["y"])
            herd = st.get("livestock", 0.0)
            want = max(0.0, 0.3 * st.get("members", 0) - herd)
            if want > 0:
                got = float(self._sub(DEER, np.where(self._mask(ry, rx), min(want, 2.0), 0.0), "moved_in").sum())
                st["livestock"] = herd + got
                self.stats["domesticated"] += got
                self.flow["moved_in"][DEER] -= got                   # 野生から家畜へ（数は同じ。収支では家畜として数える）
            herd = st.get("livestock", 0.0)
            feed = min(st["store"], herd * 0.1)
            st["store"] -= feed
            s.settle.stats["shared"] += feed                         # 家畜が食べた分（倉から出た）
            self.stats["feed"] += feed
            born = herd * 0.05 * (feed / max(1e-9, herd * 0.1)) if herd > 0 else 0.0
            st["livestock"] = herd + born
            self.flow["born"][DEER] += born
            extra = max(0.0, st["livestock"] - 0.5 * st.get("members", 0))
            if extra > 0:
                st["livestock"] -= extra
                self.flow["hunted"][DEER] += extra
                self.stats["slaughtered"] += extra
                st["store"] += extra * MEAT[DEER]
                s.settle.stats["stored"] += extra * MEAT[DEER]
                self.stats["meat"] += extra * MEAT[DEER]

    def _mask(self, ry, rx):
        m = np.zeros((self.R, self.R), bool)
        m[ry, rx] = True
        return m

    def kill(self, k, ry, rx, n) -> float:
        """魔物が動物を食べる（実際にいる分だけ）。"""
        v = np.zeros((self.R, self.R))
        v[ry, rx] = n
        return float(self._sub(k, v, "monster").sum())

    def _extinction(self):
        s = self.sim
        for k, name in enumerate(ANIMALS):
            if self.pop[k].sum() < 1.0 and name not in self.extinct:
                self.extinct[name] = s.t
                s.event(f"野生の{name}が世界から姿を消した（絶滅）")

    def audit(self) -> dict:
        s = self.sim
        live = self.pop.sum(axis=(1, 2))
        herd = sum(st.get("livestock", 0.0) for st in s.settle.list)
        out = {}
        for k, name in enumerate(ANIMALS):
            f = self.flow
            expect = self.initial[k] + f["born"][k] - f["starved"][k] - f["eaten"][k] - f["hunted"][k] - f["monster"][k] - f["moved_in"][k]
            have = live[k] + (herd if k == DEER else 0.0)
            out[f"animal_{name}"] = have - expect
        return out

    def audit_scale(self) -> dict:
        return {f"animal_{n}": max(1.0, self.initial[k] + self.flow["born"][k]) for k, n in enumerate(ANIMALS)}

    def summary(self) -> dict:
        s = self.sim
        return {"野生": {n: round(float(self.pop[k].sum())) for k, n in enumerate(ANIMALS)},
                "家畜": round(sum(st.get("livestock", 0.0) for st in s.settle.list if st["alive"]), 1),
                "絶滅": list(self.extinct), "肉": round(self.stats["meat"]),
                "狩られた": {n: round(self.flow["hunted"][k]) for k, n in enumerate(ANIMALS)},
                "増減の内訳": {n: {"生まれた": round(self.flow["born"][k]), "飢え・混みすぎ": round(self.flow["starved"][k]),
                                "狼に食べられた": round(self.flow["eaten"][k]), "人に狩られた": round(self.flow["hunted"][k]),
                                "魔物に食べられた": round(self.flow["monster"][k])} for k, n in enumerate(ANIMALS)}}
