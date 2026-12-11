"""高速シミュレーション（描画・音声・LLM なし）。複数シードで 5 日分を回して評価する。

  .venv/bin/python -m sim.run --hours 120 --seeds 1 2 3
"""
from __future__ import annotations

import argparse
import json
import time

from .sim import Sim


def _plain(o):
    """numpy の数値などを JSON に書ける形にする（保存で止まらないように）。"""
    return o.item() if hasattr(o, "item") else str(o)


def run(seed: int, hours: float, every_h: float = 2, live: str | None = None) -> dict:
    """live を指定すると、途中経過を 1 行ずつ追記する（長い検証の途中でも確認できる）。"""
    import resource
    s = Sim(seed)
    t0 = time.time(); c0 = time.process_time()
    rows = []
    nxt = 0.0
    out = open(live, "w") if live else None
    while s.t < hours * 3600:
        s.step()
        if s.t / 3600 >= nxt:
            row = s.snapshot()
            row["audit"] = {k: round(float(v), 6) for k, v in s.economy.audit().items() if abs(v) > 1e-6}  # 収支のずれ（絶対値）
            row["audit_bad"] = {k: round(float(v), 6) for k, v in s.economy.audit_ok().items()}  # 総量の 100 万分の 1 超（空なら正しい）
            row["wall_s"] = round(time.time() - t0, 1); row["cpu_s"] = round(time.process_time() - c0, 1)
            row["rss_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
            rows.append(row); nxt += every_h
            if out:
                out.write(json.dumps(row, ensure_ascii=False, default=_plain) + "\n"); out.flush()
    rows.append(s.snapshot())
    if out:
        out.close()
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    return {"seed": seed, "wall_s": round(time.time() - t0, 1), "cpu_s": round(time.process_time() - c0, 1), "max_rss_mb": rss,
            "fuji": s.world.fuji, "timeline": rows, "events": s.events[:30],
            "nation_events": [e for e in s.events if e.get("nation") is not None][:400],
            "nations": [{k: v for k, v in n.items() if k not in ("pv", "last")} for n in s.nations.list]}


def bench(n_alive: int, ticks: int = 60) -> dict:
    """負荷試験: 生存個体 n_alive 人を置いて、1 ティックあたりの処理時間を測る。"""
    import resource
    s = Sim(11, cap=n_alive + 100)
    rng = s.rng
    for k in range(n_alive):
        y, x = s.reach[rng.integers(0, len(s.reach))]
        s.new_person(int(x), int(y), int(rng.integers(0, 6)), 20.0)
    t0 = time.time()
    for _ in range(ticks):
        s.step()
    per = (time.time() - t0) / ticks
    return {"alive": int(s.alive[: s.n].sum()), "ms_per_tick": round(per * 1000, 1), "realtime_ratio": round(10 / per, 1),
            "max_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=120)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--out")
    ap.add_argument("--bench", type=int, default=0, help="負荷試験: 生存個体数")
    a = ap.parse_args()
    if a.bench:
        print(json.dumps(bench(a.bench), ensure_ascii=False, default=_plain)); return
    import os
    os.makedirs("docs/runs", exist_ok=True)
    res = []
    for sd in a.seeds:  # シードごとに保存（途中経過は docs/runs/seed{N}_live.jsonl）
        r = run(sd, a.hours, live=f"docs/runs/seed{sd}_live.jsonl")
        json.dump(r, open(f"docs/runs/seed{sd}.json", "w"), ensure_ascii=False, default=_plain, indent=1)
        res.append(r)
    for r in res:
        last = r["timeline"][-1]
        peak = max(x["pop"] for x in r["timeline"])
        print(f"seed {r['seed']}: {r['wall_s']}s（CPU {r['cpu_s']}s・最大メモリ {r['max_rss_mb']}MB）で {a.hours}h 分 / 最終人口 {last['pop']}（最大 {peak}） 富士誕生 {last['fuji_births']} "
              f"餓死 {last['deaths_starve']} 寿命 {last['deaths_age']} 採集 {last['gather']} 狩猟 {last['hunt']} 探索率 {last['explored']} "
              f"集落 {last['settlements']}（残 {last['living_settlements']}） 家 {last['houses']} 農業 {last['farms_discovered']} 畑 {last['farm_tiles']} 木材 {round(last['wood_cut'])} "
              f"自然出生 {last['natural_births']} 子ども {last['children']} 種族 {last['species']} 同時採食で食べられず {last['eat_blocked']} "
              f"移住 {last['migrations']} 倉に入れた {round(last['stored'])} 配った {round(last['shared'])} 学習 {last['learning']} "
              f"国家 {last['nations']} 建国 {last['nations_founded']} 戦争 {last['wars']} 戦死 {last['deaths_war']} 経済 {last['economy']}")
    if a.out:
        json.dump(res, open(a.out, "w"), ensure_ascii=False, default=_plain, indent=1)


if __name__ == "__main__":
    main()
