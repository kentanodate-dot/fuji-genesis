"""世界歴史博物館のデータを作る（GPT_TASK:012-3。ローカルのみ・公開しない）。

歴史ファイル（history_S{N}.jsonl）・期の地図（map_S{N}_*.json）・終焉の名簿（end_roster_S{N}.json）から、
期ごとに分けた読み取り専用のキャッシュ（museum_cache/）を作る。歴史ファイルの sha256 が同じなら作り直さない（差分の同期）。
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
from collections import defaultdict
from pathlib import Path

PAGE = 100
CHUNK = 500
SCHEMA = 1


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


def build_season(src: Path, out: Path, n: int) -> dict:
    """1 期ぶんのキャッシュ。"""
    hp = src / f"history_S{n}.jsonl"
    sha = _sha(hp)
    base = out / f"S{n}"
    meta_p = base / "meta.json"
    if meta_p.exists():
        try:
            if json.loads(meta_p.read_text(encoding="utf-8")).get("sha") == sha:
                return json.loads(meta_p.read_text(encoding="utf-8"))   # 変わっていない（作り直さない）
        except json.JSONDecodeError:
            pass
    kinds = defaultdict(list)
    with open(hp, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                d = json.loads(line)
                kinds[d["kind"]].append(d)
    people = kinds["person"]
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
    chunks = defaultdict(dict)                              # 人物の詳細（生涯・家系）は 500 人ずつの束に（ファイルの数を増やしすぎない）
    for p in people:
        k = int(p["id"].rsplit("-P", 1)[1]) // CHUNK
        chunks[k][p["id"]] = {**p, "children": kids.get(p["id"], []), "events": evp.get(p["id"], [])[:200]}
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
    _write(base / "titles.json", kinds["title"])
    # 情報: 事実と噂・デマを分ける
    _write(base / "info.json", {"facts": [i for i in kinds["info"] if i.get("truth")], "rumors": [i for i in kinds["info"] if not i.get("truth")]})
    # ランキング（実際の記録から）
    rank = {"倒した数": sorted(pl, key=lambda p: -p["kills"])[:20],
            "長寿": sorted([p for p in pl if p["died_t"] >= 0], key=lambda p: -(p["died_t"] - p["born_t"]))[:20],
            "国の存続": sorted(nl, key=lambda nn: nn["founded_t"])[:20]}
    _write(base / "rankings.json", rank)
    # 終焉の名簿（前世 → 来世は次の期の人物の soul でつなぐ）
    roster = kinds["end_survivor"]
    _write(base / "roster.json", roster)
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


def build(src: str | Path, out: str | Path) -> dict:
    src, out = Path(src), Path(out)
    seasons = sorted(int(p.stem.split("_S")[1]) for p in src.glob("history_S*.jsonl"))
    metas = [build_season(src, out, n) for n in seasons]
    souls = defaultdict(list)                               # 魂 → 生涯（前世・来世のリンク）
    for n in seasons:
        base = out / f"S{n}"
        for f in sorted(base.glob("people_p*.json")):
            for p in json.loads(f.read_text(encoding="utf-8"))["rows"]:
                if p.get("soul") and (p.get("display_name") or p["soul"] != f"soul-{p['id']}"):
                    souls[p["soul"]].append({"season": n, "id": p["id"], "name": p["name"]})
        for r in json.loads((base / "roster.json").read_text(encoding="utf-8")):
            souls[r["soul"]].insert(0, {"season": n, "id": r["person"], "name": r.get("name") or r.get("default_name"), "end_survivor": True})
    _write(out / "souls.json", {k: v for k, v in souls.items() if len(v) >= 1})
    index = {"schema_version": SCHEMA, "seasons": metas, "latest": seasons[-1] if seasons else None}
    _write(out / "index.json", index)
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
