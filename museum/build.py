"""世界歴史博物館のデータを作る（GPT_TASK:012-3。ローカルのみ・公開しない）。

歴史ファイル（history_S{N}.jsonl）・期の地図（map_S{N}_*）・終焉の名簿（end_roster_S{N}.json）から、
期ごとに分けた読み取り専用のキャッシュを作る（GPT_TASK:013-1 で世代管理に）:
- 入力の指紋 = 全入力ファイル（歴史・名簿・地図）の sha256 ＋ schema の版。指紋が同じ期は作り直さない（差分の同期）
- 新しい世代（gen-<指紋>）に全部を書き終えてから current.json を置き換える（原子的に公開。途中で止まっても古い世代のまま）。
  古いページが新しい世代に混ざらない。古い世代は 2 つまで残す
- 出力先は 1 つの世界だけ（world.json の世界 ID か src の場所）。別の世界の出力には書かない
- 名簿は end_roster_S{N}.json を優先（後から付いた名前・命名の監査はここ。歴史ファイルは書き換えない）
- 魂のつながり: 人物の永続 ID で重複を除き、期の順に並べ、全部のリンク先が実在するかを確かめる
- 実際に記録された事件・人物・国だけを使う（作り足さない）。情報（kind: info）の事実と噂・デマは分けて持つ
- 永続 ID で相互参照（人物 ↔ 国・集落・魂・家系・装備、事件 ↔ 関係 ID）
- 大きな一覧はページに分ける（1 ページ 100 件）。検索用に名前 → ID の索引を作る
  .venv/bin/python -m museum.build --src data/seasons/verify/seed1 --out data/museum/seed1
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import defaultdict
from pathlib import Path

PAGE = 100
CHUNK = 500
SCHEMA = 3

DEFAULT_NAME_RX = re.compile(r"^名もなき生存者（(S\d+-P\d+)）$")


def supplement_name(pid: str, species: str = "") -> str:
    """原名が失われた人の固定の補完名（046-A）。ID だけから決まる（毎回同じ・視聴者名は使わない）。実名ではない（表示側で「補完名・原名不明」と明示）。"""
    from sim.names import SYLL
    base = next((k for k in SYLL if k in (species or "")), "人間")
    syl = SYLL[base]
    h = int(hashlib.sha256(f"supp:{pid}".encode()).hexdigest()[:8], 16)
    out = []
    for _ in range(2 + h % 2):
        out.append(syl[h % len(syl)])
        h = (h * 1103515245 + 12345) & 0xFFFFFFFF
    return "".join(out)


def _life_names(src: Path, seasons: list[int]) -> dict:
    """終焉の生存者の生涯の名前を、永続 ID（期＋個体）の同一性が確かめられるものだけから集める（046-A）。
    優先: 名簿に保存された birth_name → 同じ期の歴史ファイルの同じ人物 ID の名前。番号だけを別の期の同じ番号で探さない。
    原本（歴史・名簿）は書き換えない。戻り値: {soul: {name, person, season, origin, method}}。名前を確かめられない魂は入れない。"""
    out = {}
    for n in seasons:
        rp = src / f"end_roster_S{n}.json"
        hp = src / f"history_S{n}.jsonl"
        roster = []
        if rp.exists():
            roster = json.loads(rp.read_text(encoding="utf-8")).get("roster", [])
        if not roster:
            continue
        names = {}
        want = {r["person"] for r in roster}
        with open(hp, encoding="utf-8") as f:
            for line in f:
                if '"kind": "person"' in line or '"kind":"person"' in line:
                    d = json.loads(line)
                    if d["id"] in want and d.get("name") and not DEFAULT_NAME_RX.match(d["name"]):
                        names[d["id"]] = d
        for r in roster:
            if r.get("birth_name"):
                out[r["soul"]] = {"name": r["birth_name"], "person": r["person"], "season": n, "origin": "名簿の生涯の名前", "method": "end_roster.birth_name"}
            elif r["person"] in names:
                out[r["soul"]] = {"name": names[r["person"]]["name"], "person": r["person"], "season": n, "origin": "歴史から復元",
                                  "method": f"history_S{n}.jsonl の同じ人物 ID（{r['person']}）の名前"}
    return out


def roster_view(r: dict, n: int, life: dict) -> dict:
    """名簿 1 人の表示用の名前（046-A）。命名 → 生涯の名前 → 歴史から復元 → 固定の補完名（原名不明を明示）。"""
    lf = life.get(r["soul"])
    base = {"life_name": (lf or {}).get("name"), "name_origin": None, "shown": None, "name_is_supplement": False}
    if r.get("name"):
        base.update(shown=r["name"], name_origin="命名")
    elif lf:
        base.update(shown=lf["name"], name_origin=lf["origin"])
    else:
        sp = supplement_name(r["person"], r.get("species", ""))
        base.update(shown=f"{sp}（補完名・原名不明）", name_origin="補完名（原名不明）", name_is_supplement=True, life_name=None)
    return {**r, **base}



def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def _pages(base: Path, name: str, rows: list):
    n = max(1, (len(rows) + PAGE - 1) // PAGE)
    for k in range(n):
        _write(base / f"{name}_p{k}.json", {"page": k, "pages": n, "total": len(rows), "rows": rows[k * PAGE:(k + 1) * PAGE]})
    return n


def _inputs(src: Path, n: int) -> list[Path]:
    return [p for p in (src / f"history_S{n}.jsonl", src / f"end_roster_S{n}.json", src / f"map_S{n}_start.json",
                        src / f"map_S{n}_start.npz", src / f"map_S{n}_end.json", src / f"map_S{n}_end.npz") if p.exists()]


def fingerprint(src: Path, n: int, extra: str = "") -> str:
    h = hashlib.sha256(f"schema{SCHEMA}{extra}".encode())
    for p in _inputs(src, n):
        h.update(p.name.encode())
        h.update(_sha(p).encode())
    return h.hexdigest()


def build_season(src: Path, out: Path, n: int, prev: Path | None = None, life: dict | None = None) -> dict:
    """1 期ぶんのキャッシュを out/S{N} に作る。前の世代（prev）に同じ指紋があればそのまま写す。"""
    hp = src / f"history_S{n}.jsonl"
    life = life or {}
    sha = fingerprint(src, n, hashlib.sha256(json.dumps(life, sort_keys=True, ensure_ascii=False).encode()).hexdigest())
    base = out / f"S{n}"
    meta_p = base / "meta.json"
    if prev is not None:
        pm = prev / f"S{n}" / "meta.json"
        try:
            if pm.exists() and json.loads(pm.read_text(encoding="utf-8")).get("sha") == sha:
                import shutil
                shutil.copytree(prev / f"S{n}", base)                     # 変わっていない（作り直さず前の世代から）
                return json.loads(pm.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    kinds = defaultdict(list)
    with open(hp, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                d = json.loads(line)
                kinds[d["kind"]].append(d)
    people = kinds["person"]
    repairs = []
    for p in people:                                        # 046-A: 旧版の既定名（名もなき生存者）で生まれた転生者は、魂から前世の名前へ（原本は変えない）
        m = DEFAULT_NAME_RX.match(p.get("name") or "")
        if not m:
            continue
        lf = life.get(p.get("soul"))
        p["name_original"] = p["name"]
        if lf:
            p["name"] = lf["name"]
            repairs.append({"id": p["id"], "soul": p["soul"], "name": lf["name"], "from": lf["person"], "origin": lf["origin"], "method": "魂 ID の一致（" + lf["method"] + "）"})
        else:
            p["name"] = supplement_name(p["id"], p.get("species", "")) + "（補完名・原名不明）"
            p["name_is_supplement"] = True
            repairs.append({"id": p["id"], "soul": p.get("soul"), "name": p["name"], "from": None, "origin": "補完名（原名不明）", "method": "ID からの固定の補完名"})
    by_id = {p["id"]: p for p in people}
    nations = kinds["nation"]
    sts = {s_["id"]: s_ for s_ in kinds["settlement"]}
    events = sorted(kinds["event"], key=lambda e: (e["t"], e["id"]))
    battles = kinds["battle"]
    # 人物名鑑（名前・種族・生没・死因・所属・功績）
    pl = [{"id": p["id"], "name": p.get("name") or p["id"], "species": p["species"], "born_t": p["born_t"], "died_t": p["died_t"],
           "cause": p["cause"], "nation": p.get("nation"), "settlement": p.get("settlement"), "kills": p.get("kills", 0),
           "hero": p.get("hero", False), "soul": p.get("soul"), "display_name": p.get("display_name")} for p in people]
    pl.sort(key=lambda p: (-int(p["hero"]), -p["kills"], p["id"]))
    pages_people = _pages(base, "people", pl)
    kids = defaultdict(list)                                # 家系（親 → 子）
    for c in people:
        for par in (c.get("mother"), c.get("father")):
            if par:
                kids[par].append(c["id"])
    evp = defaultdict(list)
    for e in events:
        if e.get("person"):
            evp[e["person"]].append(e["id"])
    ttl = defaultdict(list)
    for x in kinds["title"]:
        ttl[x.get("person")].append({"title": x["title"], "t": x["t"], "why": x.get("why")})
    chunks = defaultdict(dict)                              # 人物の詳細（生涯・家系）は 500 人ずつの束に（ファイルの数を増やしすぎない）
    for p in people:
        k = int(p["id"].rsplit("-P", 1)[1]) // CHUNK
        chunks[k][p["id"]] = {**p, "children": kids.get(p["id"], []), "events": evp.get(p["id"], [])[:200], "titles": ttl.get(p["id"], [])}
    for k, rows in chunks.items():
        _write(base / "person" / f"c{k}.json", rows)
    # 国家名鑑・歴代指導者
    nl = [{"id": nn["id"], "name": nn["name"], "founded_t": nn["founded_t"], "alive": nn["alive"],
           "leaders": [{"t": t, "id": pid, "name": by_id.get(pid, {}).get("name", pid)} for t, pid in nn.get("leaders", [])],
           "gov_history": nn.get("gov_history", []),
           "settlements": [x["name"] for x in sts.values() if x.get("nation") == nn["id"]]} for nn in nations]
    _write(base / "nations.json", nl)
    # 年表（重要度 2 以上をページ分け）・全事件（ページ分け）
    major = [e for e in events if e.get("level", 1) >= 2]
    pages_tl = _pages(base, "timeline", major)
    pages_ev = _pages(base, "events", events)
    # 戦争・災害の詳細
    wars = [{"id": b["id"], "t": b["t"], "sides": b.get("sides"), "size": b.get("size"), "dead": b.get("dead"), "winner": b.get("winner"),
             "cause": b.get("cause"), "where": b.get("where")} for b in battles]
    disasters = [e for e in events if e.get("type") == "終焉"]
    _write(base / "wars.json", {"battles": wars, "disasters": disasters})
    # 種族・神・神器・称号・魔物の里・系譜
    sp = defaultdict(lambda: {"count": 0, "heroes": 0})
    for p in people:
        sp[p["species"]]["count"] += 1
        sp[p["species"]]["heroes"] += int(p.get("hero", False))
    _write(base / "species.json", {"species": [{"name": k, **v} for k, v in sorted(sp.items(), key=lambda x: -x[1]["count"])],
                                   "lineage": kinds["lineage"]})
    items = [i for i in kinds["item"] if i.get("name") or i.get("q", 0) >= 4]
    _write(base / "items.json", items)
    _write(base / "titles.json", [{**x, "name": by_id.get(x.get("person"), {}).get("name")} for x in kinds["title"]])
    # 情報: 事実と噂・デマを分ける
    _write(base / "info.json", {"facts": [i for i in kinds["info"] if i.get("truth")], "rumors": [i for i in kinds["info"] if not i.get("truth")]})
    # ランキング（実際の記録から）
    last_t = events[-1]["t"] if events else 0
    for x, nn in zip(nl, nations):                          # 国の実際の存続期間（滅亡の時刻 − 建国。続いていれば期の最後まで）
        end = nn.get("fallen_t") if nn.get("fallen_t") is not None else last_t
        x["fallen_t"] = nn.get("fallen_t")
        x["years"] = round(max(0, end - x["founded_t"]) / 360, 1)
    rank = {"倒した数": sorted(pl, key=lambda p: -p["kills"])[:20],
            "長寿": sorted([p for p in pl if p["died_t"] >= 0], key=lambda p: -(p["died_t"] - p["born_t"]))[:20],
            "国の存続": sorted(nl, key=lambda nn: -nn["years"])[:20]}
    _write(base / "rankings.json", rank)
    # 終焉の名簿（前世 → 来世は次の期の人物の soul でつなぐ）
    rp = src / f"end_roster_S{n}.json"
    roster = kinds["end_survivor"]
    if rp.exists():                                         # 名簿のファイル（後から付いた名前・監査）を優先
        roster = json.loads(rp.read_text(encoding="utf-8")).get("roster", roster)
    roster = [roster_view(r, n, life) for r in roster]
    for r in roster:
        if r["name_origin"] != "命名":
            repairs.append({"id": r["person"], "soul": r["soul"], "name": r["shown"], "from": r["person"], "origin": r["name_origin"],
                            "method": (life.get(r["soul"]) or {}).get("method", "ID からの固定の補完名")})
    _write(base / "roster.json", roster)
    _write(base / "name_repairs.json", repairs)
    # 検索の索引（名前 → ID）
    idx = [{"k": p["name"], "id": p["id"], "t": "人物"} for p in pl] + [{"k": nn["name"], "id": nn["id"], "t": "国"} for nn in nl]
    idx += [{"k": i.get("name"), "id": i["id"], "t": "神器"} for i in items if i.get("name")]
    _write(base / "search.json", idx)
    _write(base / "gods.json", kinds["god"])
    # 地図（期の始まりと終わり）: 地形と国の領土の画像＋集落などの一覧
    for tag in ("start", "end"):
        mp = src / f"map_S{n}_{tag}.json"
        if mp.exists():
            _write(base / f"map_{tag}.json", json.loads(mp.read_text(encoding="utf-8")))
        npz = src / f"map_S{n}_{tag}.npz"
        if npz.exists():
            import numpy as np
            from sim import png
            z = np.load(npz)
            img = png.TERRAIN_RGB[np.clip(z["terrain"], 0, len(png.TERRAIN_RGB) - 1)].copy()
            own = z["owner_nation"]
            m = own >= 0
            k = own[m].astype(np.int64)
            tint = np.stack([(k * 97 + 60) % 200 + 40, (k * 57 + 120) % 200 + 40, (k * 31 + 200) % 200 + 40], axis=1)
            img[m] = (img[m] * 0.55 + tint * 0.45).astype(np.uint8)
            (base / f"map_{tag}.png").write_bytes(png.encode(img))
    meta = {"schema_version": SCHEMA, "season": n, "sha": sha, "people": len(people), "nations": len(nations), "events": len(events),
            "battles": len(battles), "pages": {"people": pages_people, "timeline": pages_tl, "events": pages_ev},
            "roster": len(roster), "first_t": events[0]["t"] if events else 0, "last_t": events[-1]["t"] if events else 0}
    _write(meta_p, meta)
    return meta


def _world(src: Path) -> str:
    w = src / "world.json"
    if w.exists():
        try:
            return json.loads(w.read_text(encoding="utf-8"))["world"]
        except (json.JSONDecodeError, KeyError):
            pass
    return f"src:{src.resolve()}"


class MuseumError(RuntimeError):
    pass


def build(src: str | Path, out: str | Path) -> dict:
    """新しい世代を作り終えてから current.json を置き換える（原子的に公開）。"""
    import shutil
    import time
    src, out = Path(src), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    world = _world(src)
    cur_p = out / "current.json"
    prev = None
    if cur_p.exists():
        cur = json.loads(cur_p.read_text(encoding="utf-8"))
        if cur.get("world") != world:
            raise MuseumError(f"出力先は別の世界（{cur.get('world')}）の博物館。書かない")
        prev = out / cur["gen"]
    seasons = sorted(int(p.stem.split("_S")[1]) for p in src.glob("history_S*.jsonl"))
    life = _life_names(src, seasons)
    lsha = hashlib.sha256(json.dumps(life, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    fp = hashlib.sha256((world + "".join(fingerprint(src, n, lsha) for n in seasons)).encode()).hexdigest()[:12]
    gen = f"gen-{fp}"
    if prev is not None and prev.name == gen and (prev / "index.json").exists():
        return json.loads((prev / "index.json").read_text(encoding="utf-8"))   # 何も変わっていない
    work = out / f"{gen}.building"
    if work.exists():
        shutil.rmtree(work)                                 # 途中で止まった作りかけは捨てて作り直す
    metas = [build_season(src, work, n, prev, life) for n in seasons]
    lives = defaultdict(dict)                               # 魂 → {(期, 人物 ID): 記録}（重複を除く）
    known = set()
    for n in seasons:
        base = work / f"S{n}"
        for f in sorted(base.glob("people_p*.json")):
            for p in json.loads(f.read_text(encoding="utf-8"))["rows"]:
                known.add(p["id"])
                if p.get("soul") and (p.get("display_name") or p["soul"] != f"soul-{p['id']}"):
                    lives[p["soul"]][(n, p["id"])] = {"season": n, "id": p["id"], "name": p["name"]}
        for r in json.loads((base / "roster.json").read_text(encoding="utf-8")):
            key = (n, r["person"])
            rec = lives[r["soul"]].get(key, {"season": n, "id": r["person"]})
            rec.update(name=r.get("shown") or r.get("name") or r.get("default_name"), end_survivor=True, later_name=r.get("later_name"))
            lives[r["soul"]][key] = rec
    souls = {k: [v[x] for x in sorted(v)] for k, v in lives.items()}   # 期の順
    broken = [x["id"] for v in souls.values() for x in v if x["id"] not in known]
    _write(work / "souls.json", souls)
    index = {"schema_version": SCHEMA, "world": world, "gen": gen, "seasons": metas, "latest": seasons[-1] if seasons else None,
             "broken_soul_links": broken, "built_at": round(time.time(), 3)}
    _write(work / "index.json", index)
    if (out / gen).exists():
        shutil.rmtree(out / gen)
    os.replace(work, out / gen)
    _write(cur_p, {"gen": gen, "world": world})             # ここで切り替わる（原子的）
    gens = sorted((p for p in out.glob("gen-*") if p.is_dir() and not p.name.endswith(".building")), key=lambda p: p.stat().st_mtime)
    for old in gens[:-2]:
        if old.name != gen:
            shutil.rmtree(old, ignore_errors=True)          # 古い世代は 2 つまで
    return index


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    idx = build(a.src, a.out)
    print(json.dumps({"seasons": [m["season"] for m in idx["seasons"]]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
