"""種族の環境派生・系譜（SPEC: 種族の派生・新種族。派生の条件と効果の値は未確定 → ここの値はすべて暫定）。

- 環境派生: ある種族が、寒い・暑い気候帯の集落で、その土地で生まれた子が 30 人以上・3 世代以上続くと、
  その土地に適応した系統（例「雪国の人間」）として認める。その集落で生まれる子はこの系統を受け継ぐ（母から）
- 適応: 系統の人は、生まれた気候帯にいる時、お腹が減りにくい（1 割）。それ以外の土地では普通
- 系譜: 系統（派生元の種族・気候帯・生まれた集落・認めた時）と、混血の新種族（peoples の承認）を一つの系譜として記録する
"""
from __future__ import annotations

import numpy as np

from .species import SPECIES

ZONE_NAME = {0: "雪国", 2: "砂漠"}
MIN_NATIVES = 30
MIN_GEN = 3
ADAPT = 0.9


class Lineage:
    def __init__(self, sim):
        self.sim = sim
        self.variants: list[dict] = []
        self.stats = {"variants": 0}

    def zone_of(self, st) -> int:
        return int(self.sim.climate.zone[st["y"], st["x"]])

    def born(self, i, mother):
        s = self.sim
        s.variant[i] = s.variant[mother] if mother >= 0 else -1
        h = s.settle.home[mother] if mother >= 0 else -1
        if h >= 0:
            st = s.settle.list[int(h)]
            v = st.get("variant", {}).get(int(s.species[i]))
            if v is not None:
                s.variant[i] = v                                  # その土地の系統を受け継ぐ
        s.native[i] = int(h) if h >= 0 else -1

    def step(self):
        """土地で生まれた子が多く、世代を重ねた種族を、その土地の系統として認める。"""
        s = self.sim
        n = s.n
        for st in s.settle.list:
            if not st["alive"]:
                continue
            z = self.zone_of(st)
            if z not in ZONE_NAME:
                continue
            nat = np.nonzero((s.native[:n] == st["id"]) & s.alive[:n] & (s.settle.home[:n] == st["id"]))[0]
            if nat.size < MIN_NATIVES:
                continue
            sp = s.species[nat]
            for k in np.unique(sp):
                grp = nat[sp == k]
                if grp.size < MIN_NATIVES or st.setdefault("variant", {}).get(int(k)) is not None:
                    continue
                if int(s.gen_local[grp].max()) < MIN_GEN:
                    continue
                v = {"id": len(self.variants), "name": f"{ZONE_NAME[z]}の{SPECIES[int(k)]['name']}", "species": SPECIES[int(k)]["name"],
                     "zone": z, "origin": st["id"], "t": s.t, "season": s.season}
                self.variants.append(v)
                st["variant"][int(k)] = v["id"]
                s.variant[grp] = v["id"]
                self.stats["variants"] += 1
                s.event(f"{st['name']}の{SPECIES[int(k)]['name']}が土地に適応し「{v['name']}」と呼ばれるようになった", settlement=st["id"], level=2)

    def hunger_mult(self, idx) -> np.ndarray:
        """系統の人は生まれた気候帯でお腹が減りにくい。"""
        s = self.sim
        m = np.ones(idx.size, np.float32)
        v = s.variant[idx]
        has = v >= 0
        if not has.any() or not self.variants:
            return m
        vz = np.array([self.variants[int(x)]["zone"] for x in v[has]])
        here = s.climate.zone[s.y[idx[has]].astype(int), s.x[idx[has]].astype(int)]
        m[np.nonzero(has)[0][vz == here]] = ADAPT
        return m

    def tree(self) -> list[dict]:
        """系譜: 環境の系統と、混血の新種族。"""
        s, N = self.sim, self.sim.season
        out = [{"kind": "環境の系統", **{k: v[k] for k in ("id", "name", "species", "zone", "t", "season")},
                "origin": f"S{N}-ST{v['origin']}"} for v in self.variants]
        for name, rec in getattr(s.peoples, "recognized", {}).items():
            out.append({"kind": "混血の新種族", "name": name, "detail": rec})
        return out

    def summary(self) -> dict:
        return {"環境の系統": [v["name"] for v in self.variants]}
