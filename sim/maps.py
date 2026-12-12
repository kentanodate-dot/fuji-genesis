"""期ごとの地図（博物館・観戦画面用。GPT_TASK:009-2c）。

軽い出力: 地形（uint8）・土地の持ち主（集落 ID、int32 → 国 ID に変換した int16）を npz（圧縮）に、
集落・国・道路・海路（航海の記録）・港・坑道・交通の設備・遺跡の位置を JSON に。どの物にも永続 ID を付ける。
書き方は一時ファイル → 置き換え（途中で止まっても壊れたファイルを残さない）。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

SCHEMA = 1


def _atomic_bytes(path: Path, data: bytes):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def snapshot(sim) -> tuple[dict, dict]:
    """(配列, 一覧) を返す。配列は npz に、一覧は JSON にする。"""
    s, w, N = sim, sim.world, sim.season
    sl = s.settle.list
    nat = np.full(len(sl) + 1, -1, np.int16)
    for st in sl:
        if st["alive"] and st.get("nation", -1) >= 0:
            nat[st["id"]] = st["nation"]
    own = w.owner
    nation_map = np.where(own >= 0, nat[np.clip(own, 0, len(sl))], -1).astype(np.int16)
    arrays = {"terrain": w.terrain.astype(np.uint8), "owner_nation": nation_map, "owner_settlement": own.astype(np.int32)}
    lists = {
        "schema_version": SCHEMA, "world": {"seed": s.seed, "season": N, "w": int(w.w), "h": int(w.h), "fuji": list(map(int, w.fuji))},
        "t": int(s.t), "phase": s.endtimes.phase,
        "settlements": [{"id": f"S{N}-ST{st['id']}", "name": st["name"], "x": int(st["x"]), "y": int(st["y"]), "alive": bool(st["alive"]),
                         "nation": f"S{N}-N{st['nation']}" if st.get("nation", -1) >= 0 else None, "port": st.get("port_id") if st.get("port") else None}
                        for st in sl],
        "nations": [{"id": f"S{N}-N{n['id']}", "name": n["name"], "alive": bool(n["alive"])} for n in s.nations.list],
        "roads": [[f"S{N}-ST{a}", f"S{N}-ST{b}"] for a, b in s.economy.log.roads],
        "sea_routes": [{"voyage": v["id"], "from": v["from"], "to": v["to"], "goal": v["goal"], "result": v["result"]}
                       for v in s.ocean.voyage_log[-200:]],
        "tunnels": [{"id": f"S{N}-U{r[0]}_{r[1]}", "x": int(r[1] * 16 + 8), "y": int(r[0] * 16 + 8), "city": sv["city"],
                     "dug": round(float(s.underground.dug[r].sum()), 1)} for r, sv in s.underground.sites.items()],
        "facilities": ([{"id": b["id"], "type": "橋", "x": b["x"], "y": b["y"]} for b in s.transport.bridge_info.values()]
                       + [{"id": r["id"], "type": "鉄道", "a": r["a"], "b": r["b"], "done": r["done"]} for r in s.transport.rails.values()]
                       + [{"id": st["airport_id"], "type": "空港", "x": st["x"], "y": st["y"]} for st in sl if st.get("airport_id")]),
        "ruins": [{"id": r["id"], "kind": r["kind"], "x": int(r["x"]), "y": int(r["y"]), "season": r["season"]} for r in getattr(s, "ruins", [])],
    }
    return arrays, lists


def write(out: str | Path, sim, tag: str) -> int:
    """map_S{N}_{tag}.npz と .json を書く（tag は start / end）。書いたバイト数を返す。"""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    arrays, lists = snapshot(sim)
    base = out / f"map_S{sim.season}_{tag}"
    import io
    buf = io.BytesIO()
    np.savez_compressed(buf, **arrays)
    _atomic_bytes(base.with_suffix(".npz"), buf.getvalue())
    js = json.dumps(lists, ensure_ascii=False).encode("utf-8")
    _atomic_bytes(base.with_suffix(".json"), js)
    return len(buf.getvalue()) + len(js)
