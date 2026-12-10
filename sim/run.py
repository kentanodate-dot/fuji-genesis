"""高速シミュレーション（描画・音声・LLM なし）。複数シードで 5 日分を回して評価する。

  .venv/bin/python -m sim.run --hours 120 --seeds 1 2 3
"""
from __future__ import annotations

import argparse
import json
import time

from .sim import Sim


def run(seed: int, hours: float, every_h: float = 6) -> dict:
    s = Sim(seed)
    t0 = time.time()
    rows = []
    nxt = 0.0
    while s.t < hours * 3600:
        s.step()
        if s.t / 3600 >= nxt:
            rows.append(s.snapshot()); nxt += every_h
    rows.append(s.snapshot())
    return {"seed": seed, "wall_s": round(time.time() - t0, 1), "fuji": s.world.fuji, "timeline": rows, "events": s.events[:20]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=120)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--out")
    a = ap.parse_args()
    res = [run(sd, a.hours) for sd in a.seeds]
    for r in res:
        last = r["timeline"][-1]
        peak = max(x["pop"] for x in r["timeline"])
        print(f"seed {r['seed']}: {r['wall_s']}s 実時間で {a.hours}h 分 / 最終人口 {last['pop']}（最大 {peak}） 富士誕生 {last['fuji_births']} "
              f"餓死 {last['deaths_starve']} 寿命 {last['deaths_age']} 採集 {last['gather']} 狩猟 {last['hunt']} 探索率 {last['explored']} "
              f"集落 {last['settlements']}（残 {last['living_settlements']}） 家 {last['houses']} 農業 {last['farms_discovered']} 自然出生 {last['natural_births']}")
    if a.out:
        json.dump(res, open(a.out, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
