"""航海・戦争・交易・地下・魔法が同時に動く fixture で、収支と負荷を測る（GPT_TASK:010-3）。
  .venv/bin/python -m tools.bench_busy --from-checkpoint /tmp/fg_mature_s2_90h.pkl.gz --ticks 600
ゲームのルールは変えない。fixture の準備として、試験の状態だけを整える:
- 別の陸地の海岸に、本物の住民で港の集落を作る（実際の建造で港と船）。両方の港に食料（収支に記録して置く）
- 国が 2 つ以上あれば、実際の宣戦の処理で戦争を始める
- 地下（坑道と地下都市）と魔法（研究）は、成熟状態に自然にあるものを使う
その後は本体を普通に進める（航海を出すかどうかも本体が決める）。10 分ごとに検算・人口の収支を確かめる。
"""
from __future__ import annotations

import argparse
import json
import resource
import time

import numpy as np

from sim import checkpoint
from sim.tech import BIT


def arrange(s):
    oc = s.ocean
    from sim.sim import land_components
    lab = land_components(oc.nav)
    main = np.bincount(lab[oc.nav]).argmax()
    sts = [st for st in s.settle.list if st["alive"] and oc.coastal(st) is not None]
    def open_sea(st):
        g = oc._nav_start(*oc.pt(st))
        return g is not None and lab[g] == main
    def has_cur(st):
        nid = st.get("nation", -1)
        return nid >= 0 and s.nations.list[nid].get("cur") is not None and st.get("price")
    opens = [st for st in sts if open_sea(st)]
    a = next((st for st in opens if has_cur(st)), opens[0] if opens else None)   # 通貨のある国の港を優先
    notes = []
    if a is not None:
        here = s.comp[a["y"], a["x"]]
        pts = np.argwhere(oc._coast & (s.comp != here) & (s.world.owner < 0))
        cy, cx = oc.coastal(a)
        for y, x in pts[np.argsort(np.abs(pts[:, 0] - cy) + np.abs(pts[:, 1] - cx))][:400]:
            if oc.route(oc.pt(a), (int(x), int(y))) is not None:
                mem = np.nonzero((s.settle.home[: s.n] == a["id"]) & s.alive[: s.n])[0]
                b = s.settle.found_at(int(x), int(y), mem[s.adults(mem)][-10:], why="試験の準備")
                nid = a.get("nation", -1)
                if nid >= 0 and s.nations.list[nid].get("cur") is not None:   # 同じ国・同じ通貨の港にする（海の交易の代金が払えるように）
                    n = s.nations.list[nid]
                    n["settlements"].append(b["id"])
                    b["nation"] = nid
                    b["cur"], b["econ"] = n["cur"], max(2, b.get("econ", 0))
                    b["price"] = dict(a["price"])
                    b["mcash"] = b.get("mcash", 0.0)
                    s.economy.mint(n["cur"], ("m", b), 500.0)          # 島の市場にお金を置く（準備・発行として記録）: 代金が払えるように
                    notes.append("島の港を本土と同じ国・通貨にし、島の市場に 500 を発行（準備）")
                for st in (a, b):
                    st["known"] = int(st.get("known", 0)) | int(BIT[23]) | int(BIT[24]) | int(BIT[11])
                    for _ in range(3):
                        s.settle.stats["wood_cut"] += max(0.0, 80.0 - st["wood"])
                        st["wood"] = max(st["wood"], 80.0)
                        oc._shipyard(st)
                    s.settle.stats["stored"] += 2000.0
                    st["store"] += 2000.0
                notes.append(f"港: {a['name']} と {b['name']}（別の陸地）")
                break
    alive = [n for n in s.nations.list if n["alive"]]
    if len(alive) >= 2:
        x, y = alive[0], alive[1]
        s.nations._start_war(s.nations.key(x["id"], y["id"]), x["id"])
        notes.append(f"戦争: {x['name']} 対 {y['name']}")
    return notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-checkpoint", required=True)
    ap.add_argument("--ticks", type=int, default=600)
    ap.add_argument("--people", type=int, default=0, help="この人数まで富士から足す（成熟した世界の負荷）")
    a = ap.parse_args()
    s = checkpoint.load(a.from_checkpoint)
    notes = arrange(s)
    alive0 = int(s.alive[: s.n].sum())
    for _ in range(max(0, a.people - alive0)):
        s.spawn_fuji()
    if a.people:
        notes.append(f"富士から {max(0, a.people - alive0)} 人を足した（準備）")
    def counts():
        return {"航海": s.ocean.stats["voyages"], "着いた航海": s.ocean.stats["arrived"], "海の交易の代金": round(s.ocean.stats["trade_paid"], 2),
                "戦い": s.combat.stats["battles"], "戦死": s.nations.stats["deaths_war"], "掘った体積": round(s.underground.stats["dug"], 1),
                "魔力を使った": round(s.magic.stats["p_used"], 1), "交易の荷（着いた食料）": round(s.economy.log.stats["arrived_food"], 1),
                "情報": s.info.stats["items"], "犯罪": s.law.stats["theft"] + s.law.stats["robbery"]}
    c0 = counts()
    cpu0 = time.process_time()
    wall0 = time.perf_counter()
    v0, ug0 = s.ocean.stats["voyages"], s.underground.stats["dug"]
    ms, bad, bal, trace = [], [], [], []
    for k in range(a.ticks):
        t0 = time.perf_counter()
        s.step()
        ms.append((time.perf_counter() - t0) * 1000)
        if k % 60 == 59:
            au = s.economy.audit_ok()
            if au:
                bad.append({"tick": k, "audit": au})
            r = s.snapshot()
            d = sum(r[x] for x in ("deaths_age", "deaths_starve", "deaths_disease", "deaths_war", "deaths_magic", "deaths_monster",
                                   "deaths_disaster", "deaths_mana", "deaths_sea", "deaths_cave", "deaths_murder", "deaths_executed"))
            bal.append(r["fuji_births"] + r["natural_births"] - d - r["pop"])
            trace.append(r["pop"])
    ms = np.array(ms)
    c1 = counts()
    wars = sum(1 for r in s.nations.rel.values() if r["war"])
    pops_all = pops if "pops" in dir() else []
    print(json.dumps({"準備": notes, "人数（始め→終わり）": [alive0 if not a.people else max(a.people, alive0), int(s.alive[: s.n].sum())],
                      "期間": f"{a.ticks} ティック（ゲーム内 {a.ticks * 10 / 3600:.1f} 時間）", "実時間_秒": round(time.perf_counter() - wall0, 1),
                      "CPU_秒": round(time.process_time() - cpu0, 1),
                      "この間の増え方": {k: round(c1[k] - c0[k], 2) for k in c0}, "ticks": a.ticks, "ms_mean": round(float(ms.mean()), 1), "ms_p95": round(float(np.percentile(ms, 95)), 1),
                      "ms_max": round(float(ms.max()), 1), "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
                      "検算のずれ": bad, "人口収支": sorted(set(bal)), "人口の推移（10分ごと）": trace,
                      "海の交易で払えなかった額": round(s.economy.firms.stats.get("port_unpaid", 0.0), 2), "航海": s.ocean.stats["voyages"] - v0, "海の交易の代金": round(s.ocean.stats["trade_paid"], 2),
                      "戦争中": wars, "戦い": s.combat.stats["battles"], "掘った体積": round(s.underground.stats["dug"] - ug0, 1),
                      "地下にいる人": s.underground.summary_people(), "魔法の発明": sum(1 for k in s.tech.first if k in (14, 15, 16, 17, 18, 21, 31, 41)),
                      "交易の荷": {g: round(s.economy.log.stats[f"arrived_{g}"], 1) for g in ("food", "wood", "tools")},
                      "情報": s.info.summary()["情報"], "組織": s.orgs.summary()["組織"], "犯罪": s.law.summary()["盗み"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
