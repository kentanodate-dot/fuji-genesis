"""シーズンを続けて回す（終焉 → 継承 → 次のシーズン）。途中で止まっても二重に進めない・壊れても予備から戻す。

  .venv/bin/python -m sim.seasons --seed 1 --seasons 2 --out data/seasons

保存の順番（再起動に強くする）:
  1. シーズン N を全滅まで回す
  2. 永続の歴史 history_S{N}.jsonl を書く（表示用のキャッシュとは別の、消さない記録）
  3. 引き継ぎ legacy_S{N}.pkl.gz を一時ファイルに書いて置き換え、同じ内容を .bak にも書く
  4. 次のシーズンは legacy_S{N} から作る
再起動した時: legacy_S{N} があればシーズン N は終わっているので、回し直さない（同じシーズンを二重に進めない）。
legacy が壊れていれば .bak から読む。pickle なので、このフォルダ（信頼できるローカル）以外からは読まない。
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import pickle
import resource
import time
from pathlib import Path

from .run import _plain
from .season import make_legacy
from .sim import Sim


def _write(path: Path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wb") as f:
        pickle.dump(obj, f, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, path)


def load_legacy(out: Path, n: int):
    """legacy_S{n} を読む。壊れていれば予備（.bak）から。どちらもなければ None。"""
    for p in (out / f"legacy_S{n}.pkl.gz", out / f"legacy_S{n}.pkl.gz.bak"):
        if not p.exists():
            continue
        try:
            with gzip.open(p, "rb") as f:
                return pickle.load(f)
        except Exception:
            continue
    return None


def save_legacy(out: Path, n: int, lg: dict):
    _write(out / f"legacy_S{n}.pkl.gz", lg)
    _write(out / f"legacy_S{n}.pkl.gz.bak", lg)


def write_history(out: Path, sim):
    """シーズンの永続の歴史（事件・戦い・功績）。ID はシーズンをまたいで一意（S{N}-E{i} など）。"""
    p = out / f"history_S{sim.season}.jsonl"
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for i, e in enumerate(sim.events):
            f.write(json.dumps({"kind": "event", "id": f"S{sim.season}-E{i}", **e}, ensure_ascii=False, default=_plain) + "\n")
        for b in sim.combat.history:
            f.write(json.dumps({"kind": "battle", "id": f"S{sim.season}-B{b['id']}", **b}, ensure_ascii=False, default=_plain) + "\n")
        for a in sim.combat.achievements:
            f.write(json.dumps({"kind": "achievement", "season": sim.season, **a}, ensure_ascii=False, default=_plain) + "\n")
    os.replace(tmp, p)
    return p.stat().st_size


def run_season(sim, row_every_h=6.0, live=None):
    t0, c0 = time.time(), time.process_time()
    rows, nxt = [], 0.0
    while not sim.endtimes.done():
        sim.step()
        if sim.t / 3600 >= nxt:
            r = sim.snapshot()
            r["audit_bad"] = {k: round(float(v), 6) for k, v in sim.economy.audit_ok().items()}
            rows.append(r)
            nxt += row_every_h
            if live:
                with open(live, "a", encoding="utf-8") as f:
                    f.write(json.dumps(r, ensure_ascii=False, default=_plain) + "\n")
    last = sim.snapshot()
    last["audit_bad"] = {k: round(float(v), 6) for k, v in sim.economy.audit_ok().items()}
    rows.append(last)
    return {"season": sim.season, "wall_s": round(time.time() - t0, 1), "cpu_s": round(time.process_time() - c0, 1),
            "rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "rows": rows}


def run_seasons(seed: int, n: int, out: str | Path, live_dir=None) -> list[dict]:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    results = []
    lg = None
    for k in range(1, n + 1):
        done = load_legacy(out, k)
        if done is not None:                                   # すでに終わったシーズン（再起動）: 回し直さない
            lg = done
            results.append({"season": k, "skipped": True})
            continue
        sim = Sim(seed, legacy=lg)
        assert sim.season == k
        r = run_season(sim, live=(Path(live_dir) / f"seed{seed}_S{k}_live.jsonl") if live_dir else None)
        r["history_bytes"] = write_history(out, sim)
        lg = make_legacy(sim)
        save_legacy(out, k, lg)
        r["legacy_bytes"] = (out / f"legacy_S{k}.pkl.gz").stat().st_size
        results.append(r)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--seasons", type=int, default=2)
    ap.add_argument("--out", default="data/seasons")
    a = ap.parse_args()
    res = run_seasons(a.seed, a.seasons, Path(a.out) / f"seed{a.seed}", live_dir="docs/runs")
    summ = []
    for r in res:
        if r.get("skipped"):
            summ.append(r)
            continue
        last = r["rows"][-1]
        summ.append({k: r[k] for k in ("season", "wall_s", "cpu_s", "rss_mb", "history_bytes", "legacy_bytes")} |
                    {"last": {k: last[k] for k in ("t_h", "pop", "fuji_births", "natural_births", "endtimes", "inheritance", "audit_bad")}})
    Path(f"docs/runs/seasons_seed{a.seed}.json").write_text(json.dumps({"seed": a.seed, "seasons": summ, "rows": [r.get("rows") for r in res]},
                                                                      ensure_ascii=False, default=_plain, indent=1))
    print(json.dumps(summ, ensure_ascii=False, default=_plain))


if __name__ == "__main__":
    main()
