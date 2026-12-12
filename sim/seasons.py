"""シーズンを続けて回す（終焉 → 継承 → 次のシーズン）。途中で止まっても二重に進めない・壊れても予備から戻す。

  .venv/bin/python -m sim.seasons --seed 1 --seasons 2 --out data/seasons

保存の順番（再起動に強くする）:
  1. シーズン N を全滅まで回す
  2. 永続の歴史 history_S{N}.jsonl を書く（表示用のキャッシュとは別の、消さない記録）
  3. 引き継ぎ legacy_S{N}.pkl.gz を一時ファイルに書いて置き換え、同じ内容を .bak にも書く
  4. 次のシーズンは legacy_S{N} から作る
再起動した時: legacy_S{N} があればシーズン N は終わっているので、回し直さない（同じシーズンを二重に進めない）。
  途中で止めた状態（state_S{N}_unfinished）があれば、そこから続ける（新しく作り直さない）。
引き継ぎの確認: 形式・seed・期の番号・全滅・永続の歴史ファイルの有無と指紋（sha256）。合わなければ使わない。
  本番も予備も使えなければ LegacyError で止める（終わった期を勝手に回し直さない・上書きしない）。
pickle なので、このフォルダ（信頼できるローカル）以外からは読まない。
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import pickle
import resource
import time
from pathlib import Path

from .run import _plain
from .season import NotExtinct, finalize, make_legacy
from .sim import Sim


def _write(path: Path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wb") as f:
        pickle.dump(obj, f, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, path)


class LegacyError(Exception):
    """引き継ぎファイルが使えない（壊れている・別の seed・全滅していない・歴史が欠けている）。止める。"""


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def check_legacy(lg, out: Path, n: int, seed) -> str | None:
    """使えない理由（なければ None）。"""
    if not isinstance(lg, dict) or lg.get("version") != 1:
        return "形式が違う"
    if lg.get("season") != n:
        return f"期の番号が違う（{lg.get('season')}）"
    if seed is not None and lg.get("seed") != seed:
        return f"seed が違う（{lg.get('seed')}）"
    c = lg.get("checks", {})
    if not c.get("extinct"):
        return "全滅していない引き継ぎ"
    hp = out / f"history_S{n}.jsonl"
    if not hp.exists():
        return "永続の歴史ファイルがない"
    if c.get("history_sha") != sha(hp):
        return "永続の歴史ファイルが引き継ぎと合わない（欠損・書き換え）"
    return None


def load_legacy(out: Path, n: int, seed=None):
    """legacy_S{n} を読んで確かめる。だめなら予備（.bak）。両方なければ None、あるのに使えなければ LegacyError。"""
    why = []
    paths = [out / f"legacy_S{n}.pkl.gz", out / f"legacy_S{n}.pkl.gz.bak"]
    if not any(p.exists() for p in paths):
        return None
    for p in paths:
        if not p.exists():
            why.append(f"{p.name}: ない")
            continue
        try:
            with gzip.open(p, "rb") as f:
                lg = pickle.load(f)
        except Exception as e:
            why.append(f"{p.name}: 読めない（{type(e).__name__}）")
            continue
        bad = check_legacy(lg, out, n, seed)
        if bad is None:
            return lg
        why.append(f"{p.name}: {bad}")
    raise LegacyError(f"第{n}期の引き継ぎが使えない: " + " / ".join(why))


def save_legacy(out: Path, n: int, lg: dict):
    lg["checks"] = {"extinct": True, "seed": lg["seed"], "season": n, "history_sha": sha(out / f"history_S{n}.jsonl")}
    _write(out / f"legacy_S{n}.pkl.gz", lg)
    _write(out / f"legacy_S{n}.pkl.gz.bak", lg)


def trim_histories(sim, keep=3):
    """装備と魔物の長い履歴は永続の歴史ファイルに書いた後、引き継ぎには最近の分だけ残す（参照を残す）。"""
    ref = f"history_S{sim.season}.jsonl"
    for x in sim.equipment.items + sim.monsters.list:
        h = x.get("history", [])
        if len(h) > keep:
            x["history_refs"] = x.get("history_refs", []) + [ref]
            x["history"] = h[-keep:]


def memory_report(sim) -> dict:
    """メモリの内訳（バイト。pickle の大きさで近似）: 人の配列・事件・戦い・魔物・装備・遺跡・神・言語・集落・国。"""
    def size(o):
        try:
            return len(pickle.dumps(o, protocol=pickle.HIGHEST_PROTOCOL))
        except Exception:
            return -1
    arrays = sum(getattr(sim, f).nbytes for f in list(sim.FIELDS) + list(sim.MATRIX))
    return {"人の配列（死者を含む）": arrays, "生きている人": int(sim.alive[: sim.n].sum()), "記録した人数": int(sim.n),
            "事件": size(sim.events), "戦い": size(sim.combat.history), "功績": size(sim.combat.achievements),
            "魔物": size(sim.monsters.list), "装備": size(sim.equipment.items), "遺跡": size(sim.ruins), "神": size(sim.religion.gods),
            "言語": size(sim.language.langs), "集落": size(sim.settle.list), "国": size(sim.nations.list)}


PERSON_KEYS = ("person",)
LOCAL_KEYS = {"settlement": "S{s}-ST{v}", "nation": "S{s}-N{v}", "other": "S{s}-N{v}", "battle": "S{s}-B{v}"}
WORLD_KEYS = {"monster": "M{v}", "item": "I{v}", "dungeon": "D{v}"}   # 世界で一意（シーズンをまたいで同じ）


def perm_ids(sim, rec: dict) -> dict:
    """記録の中の ID を、シーズンをまたいで一意な永続 ID に直す（元の値は local_ に残す）。"""
    out = {}
    for k, v in rec.items():
        if v is None or isinstance(v, (dict, list, tuple)):
            out[k] = v
            continue
        if k in PERSON_KEYS:
            out[k] = f"S{sim.season}-P{v}"
            out["soul"] = sim.soul_of.get(int(v)) or f"soul-S{sim.season}-P{v}"
        elif k in LOCAL_KEYS:
            out[k] = LOCAL_KEYS[k].format(s=sim.season, v=v)
        elif k in WORLD_KEYS:
            out[k] = WORLD_KEYS[k].format(v=v)
        else:
            out[k] = v
    return out


def write_history(out: Path, sim):
    """シーズンの永続の歴史（公開用。住民が知っていることとは別）。事件・戦い・功績・人物の生涯。
    どの記録も ID はシーズンをまたいで一意（S{N}-E{i}・S{N}-B{id}・S{N}-P{id}・soul-…・M/I/D{id}）。"""
    from .sim import DEATH
    from .species import SPECIES
    s, N = sim, sim.season
    p = out / f"history_S{N}.jsonl"
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        def put(d):
            f.write(json.dumps(d, ensure_ascii=False, default=_plain) + "\n")
        for i, e in enumerate(s.events):
            put({**perm_ids(s, e), "kind": "event", "id": f"S{N}-E{i}"})
        for b in s.combat.history:
            put({**{k: v for k, v in b.items() if k != "id"}, "kind": "battle", "id": f"S{N}-B{b['id']}", "local_id": b["id"],
                 "kills": [[_ref(s, x) for x in kv] for kv in b.get("kills", [])],
                 "defenders": [f"S{N}-P{i}" for i in b.get("defenders", [])]})
        for a in s.combat.achievements:
            put({"kind": "achievement", "battle": f"S{N}-B{a['battle']}", "t": a["t"], "by": _ref(s, a["by"]), "victim": _ref(s, a["victim"]),
                 "cause": a["cause"]})
        from .names import name as pname
        for i in range(s.n):                                   # 人物の生涯（誕生・死因・親子・所属・装備・魂）
            h = int(s.settle.home[i])
            st = s.settle.list[h] if h >= 0 else None
            put({"kind": "person", "id": f"S{N}-P{i}", "name": pname(s, i), "soul": s.soul_of.get(i) or f"soul-S{N}-P{i}",
                 "species": SPECIES[int(s.species[i])]["name"], "sex": int(s.sex[i]), "born_t": int(s.born_t[i]), "fuji": bool(s.fuji[i]),
                 "died_t": int(s.died_t[i]), "cause": DEATH[int(s.cause[i])],
                 "mother": f"S{N}-P{s.mother[i]}" if s.mother[i] >= 0 else None, "father": f"S{N}-P{s.father[i]}" if s.father[i] >= 0 else None,
                 "settlement": f"S{N}-ST{h}" if st else None, "nation": f"S{N}-N{st['nation']}" if st and st.get("nation", -1) >= 0 else None,
                 "weapon": f"I{int(s.weapon[i])}" if s.weapon[i] >= 0 else None, "kills": int(s.kills[i]),
                 "hero": i in s.legends.heroes, "job": int(s.job[i]),
                 "goal": s.lifeai.goal(i), "goal_met": bool(s.goal_met[i]),                    # 人生の目標（生活 AI）
                 "display_name": s.display_names.get(i),                                     # 終焉の生存者の魂の表示名
                 "spouse": f"S{N}-P{s.spouse[i]}" if s.spouse[i] >= 0 else None,
                 "friend": f"S{N}-P{s.friend[i]}" if s.friend[i] >= 0 else None})
        for it in s.equipment.items:                            # 装備と魔物の全履歴（引き継ぎでは最近の分だけになる）
            put({"kind": "item", "id": f"I{it['id']}", "name": it.get("name"), "kind_of": it["kind"], "mat": it["mat"], "q": it["q"],
                 "alive": it["alive"], "where": list(it["where"]), "history": it["history"]})
        for m in s.monsters.list:
            put({"kind": "monster", "id": f"M{m['id']}", "kind_of": m["kind"], "lv": m["lv"], "alive": m["alive"],
                 "died": m.get("died"), "history": m["history"]})
        for st in s.settle.list:
            put({"kind": "settlement", "id": f"S{N}-ST{st['id']}", "name": st["name"], "x": st["x"], "y": st["y"], "peak": st["peak"],
                 "nation": f"S{N}-N{st['nation']}" if st.get("nation", -1) >= 0 else None})
        for sh in s.ocean.ships:                                # 海・地下・交通の構造化記録（GPT_TASK:009-2b）
            put({"kind": "ship", "id": sh["id"], "home": f"S{N}-ST{sh['home']}", "alive": sh["alive"], "lost": sh.get("lost"),
                 "built_t": sh["built_t"], "history": sh["history"]})
        for v in s.ocean.voyage_log:
            put({"kind": "voyage", **v})
        for st in s.settle.list:
            if st.get("port_id"):
                put({"kind": "port", "id": st["port_id"], "settlement": f"S{N}-ST{st['id']}", "alive": bool(st.get("port"))})
        U = s.underground
        for r, sv in U.sites.items():
            put({"kind": "tunnel", "id": f"S{N}-U{r[0]}_{r[1]}", "settlement": f"S{N}-ST{sv['st']}", "city": sv["city"],
                 "dug": [round(float(v), 2) for v in U.dug[r]], "entrances": sv["entrances"], "since": sv.get("since")})
        TR = s.transport
        for b in TR.bridge_info.values():
            put({"kind": "facility", "type": "橋", **b, "by": f"S{N}-ST{b['by']}"})
        for r in TR.rails.values():
            put({"kind": "facility", "type": "鉄道", "id": r["id"], "a": r["a"], "b": r["b"], "done": r["done"], "t": r["t0"], "by": f"S{N}-ST{r['by']}"})
        for st in s.settle.list:
            if st.get("airport_id"):
                put({"kind": "facility", "type": "空港", "id": st["airport_id"], "x": st["x"], "y": st["y"], "t": st.get("airport_t"),
                     "by": f"S{N}-ST{st['id']}"})
        for g in s.religion.gods:                               # 神（名鑑用）
            put({"kind": "god", "id": f"G{g['id']}", "name": g["name"], "domain": g.get("domain"), "origin": g.get("origin"),
                 "faith": round(float(g.get("faith", 0.0)), 2), "state": g.get("state"),
                 "hero": f"S{N}-P{g['hero']}" if isinstance(g.get("hero"), (int,)) else g.get("hero"), "history": g.get("history", [])[-20:]})
        for r in s.survivors.records():                         # 終焉の生存者の名簿（前世・来世のリンクは魂 ID）
            put(r)
        for r in s.fantasy.records():                           # 称号・魔物の里
            put(r)
        for v in s.lineage.tree():                              # 種族の系譜（環境の系統・混血の新種族）
            put({"kind": "lineage", **v})
        for o in s.orgs.records():                              # 組織（商会・銀行・ギルド・傭兵団・研究機関・宗教団体）
            put({"kind": "org", **o})
        for it in s.info.items:                                 # 情報（事実か噂・デマかを区別。GPT_TASK:010）
            put({"kind": "info", "id": it["id"], "event": it["event"], "t": it["t"], "truth": it["truth"], "text": it["text"],
                 "about_nation": f"S{N}-N{it['nation']}" if it.get("nation") is not None else None})
        for n in s.nations.list:
            put({"kind": "nation", "id": f"S{N}-N{n['id']}", "name": n["name"], "gov_history": n["gov_history"],
                 "leaders": [[t, f"S{N}-P{x}"] for t, x in n["leaders"]], "founded_t": n["founded_t"], "alive": n["alive"],
                 "fallen_t": n.get("fallen_t")})
    os.replace(tmp, p)
    return p.stat().st_size


def write_roster(out: Path, sim):
    """終焉の生存者の名簿（博物館・命名の受付・ひまりが読む）。一時ファイル → 置き換え。"""
    p = out / f"end_roster_S{sim.season}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"season": sim.season, "judge_t": sim.survivors.judge_t, "rule": sim.survivors.rule,
                               "roster": sim.survivors.records(), "audit": sim.survivors.audit}, ensure_ascii=False, default=_plain), encoding="utf-8")
    os.replace(tmp, p)


def _ref(s, r):
    k, v = r[0], r[1]
    return f"S{s.season}-P{v}" if k == "p" else f"M{v}"


def run_season(sim, row_every_h=6.0, live=None, limit_h=None):
    """全滅まで回す。limit_h（検証用）を過ぎても全滅しなければ NotExtinct（移行しない）。"""
    t0, c0 = time.time(), time.process_time()
    rows, nxt = [], 0.0
    while not sim.endtimes.done():
        if limit_h is not None and sim.endtimes.over_limit(limit_h):
            raise NotExtinct(f"第{sim.season}期: 上限 {limit_h}h を過ぎても {int(sim.alive[: sim.n].sum())} 人が生きている")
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


def save_survivors(out: Path, sim, why: str):
    """全滅しなかった時の記録（次の期へは移らない）。生存者の ID・維持資源・理由と、復元用の状態。"""
    ids = [i for i in range(sim.n) if sim.alive[i]]
    rec = {"season": sim.season, "t_h": round(sim.t / 3600, 2), "why": why, "survivors": [f"S{sim.season}-P{i}" for i in ids],
           "food_in_stores": float(sum(st["store"] for st in sim.settle.list if st["alive"])),
           "plants": float(sim.world.food.sum()), "animals": float(sim.ecology.pop.sum()), "phase": sim.endtimes.phase}
    (out / f"survivors_S{sim.season}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    _write(out / f"state_S{sim.season}_unfinished.pkl.gz", sim)


def run_seasons(seed: int, n: int, out: str | Path, live_dir=None, limit_h=None) -> list[dict]:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    results = []
    lg = None
    for k in range(1, n + 1):
        done = load_legacy(out, k, seed)                       # 使えなければ LegacyError で止まる（回し直さない）
        if done is not None:                                   # すでに終わったシーズン（再起動）: 回し直さない
            lg = done
            results.append({"season": k, "skipped": True})
            continue
        unf = out / f"state_S{k}_unfinished.pkl.gz"
        if unf.exists():                                       # 途中で止めた状態から続ける（作り直さない）
            with gzip.open(unf, "rb") as f:
                sim = pickle.load(f)
            if sim.season != k or sim.seed != seed:
                raise LegacyError(f"途中の状態が第{k}期・seed {seed} のものではない")
            results.append({"season": k, "resumed_from_unfinished": True})
        else:
            sim = Sim(seed, legacy=lg)
            from . import maps
            maps.write(out, sim, "start")                      # 期の始まりの地図（博物館・観戦画面）
        assert sim.season == k
        try:
            r = run_season(sim, live=(Path(live_dir) / f"seed{seed}_S{k}_live.jsonl") if live_dir else None, limit_h=limit_h)
        except NotExtinct as e:                                # 生存者・資源・理由・復元用の状態を別に保存して止める（移行しない）
            save_survivors(out, sim, str(e))
            raise
        finalize(sim)
        r["history_bytes"] = write_history(out, sim)
        write_roster(out, sim)
        from . import maps
        r["map_bytes"] = maps.write(out, sim, "end")            # 期の終わりの地図
        r["memory"] = memory_report(sim)
        trim_histories(sim)
        lg = make_legacy(sim)
        save_legacy(out, k, lg)
        if unf.exists():
            os.replace(unf, unf.with_suffix(".gz.done"))       # 続きから終えた途中の状態は印を付けて残す
        r["legacy_bytes"] = (out / f"legacy_S{k}.pkl.gz").stat().st_size
        results.append(r)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--seasons", type=int, default=2)
    ap.add_argument("--out", default="data/seasons")
    ap.add_argument("--mode", choices=["verify", "live"], default="verify", help="検証と運用の保存先を分ける")
    ap.add_argument("--limit-h", type=float, default=None, help="検証用: 本編の後この時間で全滅しなければ失敗として止める")
    a = ap.parse_args()
    try:
        res = run_seasons(a.seed, a.seasons, Path(a.out) / a.mode / f"seed{a.seed}", live_dir="docs/runs", limit_h=a.limit_h)
    except NotExtinct as e:
        print(f"全滅していないので次の期へ移りませんでした: {e}")
        raise SystemExit(2)
    summ = []
    for r in res:
        if r.get("skipped"):
            summ.append(r)
            continue
        last = r["rows"][-1]
        summ.append({k: r[k] for k in ("season", "wall_s", "cpu_s", "rss_mb", "history_bytes", "legacy_bytes", "memory")} |
                    {"last": {k: last[k] for k in ("t_h", "pop", "fuji_births", "natural_births", "endtimes", "inheritance", "audit_bad")}})
    Path(f"docs/runs/seasons_seed{a.seed}.json").write_text(json.dumps({"seed": a.seed, "seasons": summ, "rows": [r.get("rows") for r in res]},
                                                                      ensure_ascii=False, default=_plain, indent=1))
    print(json.dumps(summ, ensure_ascii=False, default=_plain))


if __name__ == "__main__":
    main()
