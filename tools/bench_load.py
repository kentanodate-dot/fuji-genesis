"""負荷の測定: N 人（既定 3 万人）を富士から生まれさせ、決まったティック数を回して 1 ティックの時間と最大メモリを測る。
  .venv/bin/python -m tools.bench_load --people 30000 --ticks 600
600 ティックには集落・経済・海・地下・交通などの処理（60 ティックごと）が 10 回入る。"""
from __future__ import annotations

import argparse
import json
import resource
import time

from sim.sim import Sim


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--people", type=int, default=30000)
    ap.add_argument("--ticks", type=int, default=600)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    s = Sim(a.seed, cap=int(a.people * 1.3))
    for _ in range(a.people):
        s.spawn_fuji()
    t0 = time.perf_counter()
    for _ in range(a.ticks):
        s.step()
    dt = time.perf_counter() - t0
    ms = dt / a.ticks * 1000
    out = {"people_start": a.people, "alive_end": int(s.alive[: s.n].sum()), "ticks": a.ticks, "ms_per_tick": round(ms, 1),
           "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024), "audit_bad": s.economy.audit_ok()}
    print(json.dumps(out, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
