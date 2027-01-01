"""046-A 名前の監査: 期ごとに名簿人数・保存済み・復元・復元不能・ID が主表示のままの件数・転生リンクを数える（読み取りだけ）。
  .venv/bin/python -m tools.name_audit --museum data/broadcast/museum [--json]
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ID_ONLY = re.compile(r"^S\d+-P\d+$|^\d+$")


def audit(museum: Path) -> list[dict]:
    cur = json.loads((museum / "current.json").read_text(encoding="utf-8"))
    g = museum / cur["gen"]
    idx = json.loads((g / "index.json").read_text(encoding="utf-8"))
    souls = json.loads((g / "souls.json").read_text(encoding="utf-8"))
    out = []
    for m in idx["seasons"]:
        n = m["season"]
        base = g / f"S{n}"
        roster = json.loads((base / "roster.json").read_text(encoding="utf-8"))
        rep = json.loads((base / "name_repairs.json").read_text(encoding="utf-8")) if (base / "name_repairs.json").exists() else []
        origin = {}
        for r in roster:
            origin[r.get("name_origin")] = origin.get(r.get("name_origin"), 0) + 1
        saved = origin.get("命名", 0) + origin.get("名簿の生涯の名前", 0)
        restored = origin.get("歴史から復元", 0)
        lost = origin.get("補完名（原名不明）", 0)
        id_primary = sum(1 for r in roster if ID_ONLY.match(r.get("shown") or ""))
        no_next = sum(1 for r in roster if not any(x["season"] > n for x in souls.get(r["soul"], [])))
        rebirth_fix = len(rep) - len(roster)
        out.append({"season": n, "roster": len(roster), "saved": saved, "restored": restored, "unrecoverable": lost,
                    "id_primary": id_primary, "no_next_life_link": no_next, "rebirth_names_repaired": max(0, rebirth_fix)})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--museum", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rows = audit(Path(a.museum))
    if a.json:
        print(json.dumps(rows, ensure_ascii=False))
        return
    for r in rows:
        print(f"第{r['season']}期: 名簿{r['roster']}・保存済み{r['saved']}・復元{r['restored']}・復元不能{r['unrecoverable']}・ID主表示{r['id_primary']}"
              f"・次期リンクなし{r['no_next_life_link']}・転生先の名前を補正{r['rebirth_names_repaired']}")


if __name__ == "__main__":
    main()
