"""負荷の測定: N 人（既定 3 万人）を富士から生まれさせ、決まったティック数を回して 1 ティックの時間と最大メモリを測る。
  .venv/bin/python -m tools.bench_load --people 30000 --ticks 600
600 ティックには集落・経済・海・地下・交通などの処理（60 ティックごと）が 10 回入る。

持続負荷の隔離 fixture（GPT_TASK:013-4。自然の推移とは別。本番の規則は変えない）:
  --hold   … 人口の条件: 60 ティックごとに死んだ分を富士から補充して --people 人を保つ（fixture だけの補充）
  --fed    … 資源の条件: 毎ティック空腹を 0 にする（fixture だけ。飢えによる減少を除く）
  .venv/bin/python -m tools.bench_load --people 30000 --ticks 3600 --hold --fed"""
from __future__ import annotations

import argparse
import json
import resource
import time

import numpy as np

from sim.sim import Sim


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--people", type=int, default=30000)
    ap.add_argument("--ticks", type=int, default=600)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--from-checkpoint", default=None, help="成熟した状態（checkpoint.save）から始め、足りない人数を富士から足す")
    ap.add_argument("--hold", action="store_true")
    ap.add_argument("--fed", action="store_true")
    a = ap.parse_args()
    if a.from_checkpoint:
        from sim import checkpoint
        s = checkpoint.load(a.from_checkpoint)
    else:
        s = Sim(a.seed, cap=int(a.people * (4 if a.hold else 1.3)))   # 補充すると死者の分だけ枠が要る
    start_alive = int(s.alive[: s.n].sum())
    for _ in range(max(0, a.people - start_alive)):
        s.spawn_fuji()
    ms, pops, rss, added = [], [], [], 0
    for k in range(a.ticks):
        if a.fed:
            s.hunger[: s.n] = 0.0
        t0 = time.perf_counter()
        s.step()
        ms.append((time.perf_counter() - t0) * 1000)
        if k % 60 == 0:
            alive = int(s.alive[: s.n].sum())
            if a.hold:
                for _ in range(max(0, a.people - alive)):
                    if s.n >= len(s.alive):
                        break                                 # 配列の上限（cap）に達したら補充しない
                    s.spawn_fuji()
                    added += 1
            pops.append(alive)
            rss.append(round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    ms = np.array(ms)
    out = {"from": a.from_checkpoint or "新しい世界", "alive_before": start_alive, "people_start": max(a.people, start_alive),
           "alive_end": int(s.alive[: s.n].sum()), "pop_trace": pops, "ticks": a.ticks,
           "ms_mean": round(float(ms.mean()), 1), "ms_p95": round(float(np.percentile(ms, 95)), 1), "ms_max": round(float(ms.max()), 1),
           "ms_per_tick": round(float(ms.mean()), 1),
           "fixture": {"hold": a.hold, "fed": a.fed, "fuji_added": added}, "rss_trace_mb": rss,
           "ms_by_hour": [round(float(ms[i:i + 360].mean()), 1) for i in range(0, len(ms), 360)],
           "ms_check_ticks_mean": round(float(ms[::60].mean()), 1),
           "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024), "audit_bad": s.economy.audit_ok()}
    print(json.dumps(out, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
