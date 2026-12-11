"""外交候補の数と処理時間の計測（GPT_TASK:002-3）。国をまばら・密集に置き、過去の関係を大量に入れて比べる。

  .venv/bin/python -m tools.bench_diplomacy
"""
import time

import numpy as np

from sim.sim import Sim


def setup(n_nations, spread, history, seed=0):
    s = Sim(1, cap=100)
    N, sl = s.nations, s.settle.list
    rng = np.random.default_rng(seed)
    for i in range(n_nations):
        x, y = (int(v) for v in rng.integers(0, spread, 2))
        sl.append({"id": len(sl), "name": f"S{i}", "x": x, "y": y, "alive": True, "peak": 1, "nation": i, "store": 0.0,
                   "radius": 6, "happy": 0.7})
        N.list.append({"id": i, "name": f"N{i}", "alive": True, "settlements": [len(sl) - 1], "capital": len(sl) - 1,
                       "overlord": None})
    for _ in range(history):  # 過去の関係（今は戦争も属国もない）
        a, b = (int(v) for v in rng.integers(0, n_nations, 2))
        if a != b:
            N.key(a, b)
    for _ in range(5):        # 今戦争中の組
        a, b = (int(v) for v in rng.integers(0, n_nations, 2))
        if a != b:
            N._start_war(N.key(a, b), a)
    return s


def old_scan(N):
    return {k for k, r in N.rel.items() if r["war"] or r["vassal"] is not None}


def main():
    for name, n, spread, hist in (("まばら", 200, 512, 0), ("密集", 200, 100, 0), ("履歴多数", 200, 512, 19000)):
        s = setup(n, spread, hist)
        N = s.nations
        alive = N.list
        t0 = time.perf_counter(); pairs = N._pairs(alive); t1 = time.perf_counter()
        t2 = time.perf_counter(); old = old_scan(N); t3 = time.perf_counter()
        print(f"{name}: 国 {n}・総当たり {n * (n - 1) // 2} 組 → 候補 {len(pairs)} 組 / 関係の記録 {len(N.rel)} 件"
              f"（活動中 {len(N.active)}）/ 候補づくり {1000 * (t1 - t0):.2f}ms / 旧方式の履歴走査 {1000 * (t3 - t2):.2f}ms"
              f" / 索引と旧方式の一致 {set(N.active) == old}")


if __name__ == "__main__":
    main()
