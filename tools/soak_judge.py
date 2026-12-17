"""統合の長時間試験（tools/longrun.py の出力）の合否を、記録から機械的に判定する（GPT_TASK:019-D・Codex 018 RUNBOOK の基準を採用）。

  .venv/bin/python -m tools.soak_judge --out /tmp/fg_long5 --hours 12 --kills 1 --page-crashes 2 --season-switch --rotation-switches 1

判定: 合格（PASS）・不合格（FAIL）・保留（HOLD＝記録が足りない・観測できていない）。記録が無いものは推測で埋めず保留にする。
基準:
- 時間: 監視の記録の run_s が求める時間以上（初期化・停止の時間で補わない）。監視の記録の間隔は 90 秒以下（最初を除く）
- 事件: 欠番 0・重複 0（全期間）
- 障害注入: 本体の強制終了の数どおり・再開はその数と同じ（予期しない再開 0）。ページの強制終了は 60 秒以内に正常な描画へ戻る
- 予期しない異常（監視の検知のうち意図した注入の直後でないもの）0・自動の復旧の断念なし
- 録画: 区切りごとの fps が 29.5〜30.5・大きさが小さすぎない（止まった画面を疑う）
- 博物館の同期: すべて成功。期の切替（指定時）
- 配信枠の分割（モック）: 終わった枠は 終了・within・final・案内（ひまり・チャット・概要欄）済み・0 秒超 43200 秒未満、確認待ちなし、同じ Part の枠の重複なし、切替の回数
- 資源: ディスクの空きの最小 1GB 以上（録画の停止の線）。本体のメモリ・空きのメモリは記録する
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

LIMIT_S = 43200
METRIC_GAP_S = 90
FPS_RANGE = (29.5, 30.5)
MIN_SEG_BYTES = 2_000_000           # 10 分で 2MB 未満は止まった画面を疑う（720p30・veryfast の実測は 6.8MB 以上）
RECOVER_S = 60


def _jsonl(p: Path):
    rows, bad = [], 0
    if not p.exists():
        return None, 0
    for ln in p.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            bad += 1
    return rows, bad


def judge(out: Path, hours: float, kills: int, page_crashes: int, season_switch: bool, rotation_switches: int) -> dict:
    out = Path(out)
    checks = []

    def add(name, ok, detail):
        checks.append({"name": name, "result": "PASS" if ok is True else "FAIL" if ok is False else "HOLD", "detail": detail})

    rows, bad = _jsonl(out / "metrics.jsonl")
    if not rows:
        add("監視の記録", None, "metrics.jsonl が無い・空")
        return {"verdict": "HOLD", "checks": checks}
    run_s = max(r.get("run_s", r.get("t", 0)) for r in rows)
    add("時間", run_s >= hours * 3600 - 120, f"run_s 最大 {run_s} 秒（求める {int(hours * 3600)} 秒・監視の 1 分の粒度を許す）")
    walls = [r["wall"] for r in rows if "wall" in r]
    import datetime as dt
    ts = [dt.datetime.strptime(w, "%Y-%m-%d %H:%M:%S").timestamp() for w in walls]
    gaps = [round(b - a) for a, b in zip(ts[1:], ts[2:]) if b - a > METRIC_GAP_S]
    add("監視の記録の間隔", not gaps and bad <= 1, f"90 秒を超えた間隔 {gaps[:5]}（{len(gaps)} 回）・読めない行 {bad}")
    add("事件の欠番・重複", max(r.get("eseq_gaps", 0) for r in rows) == 0 and max(r.get("duplicate_ids", 0) for r in rows) == 0,
        f"最後 {rows[-1].get('events')} 件・欠番の最大 {max(r.get('eseq_gaps', 0) for r in rows)}・重複の最大 {max(r.get('duplicate_ids', 0) for r in rows)}")
    last = rows[-1]
    k, rs = len(last.get("kills", [])), last.get("restarts", 0)
    add("本体の障害注入と再開", k == kills and rs == k, f"強制終了 {k}（求める {kills}）・再開 {rs}（予期しない再開 {rs - k}）")

    wd, _ = _jsonl(out / "watchdog.jsonl")
    if wd is None:
        add("録画の監視", None, "watchdog.jsonl が無い")
    else:
        unexpected = [e for e in wd if e["kind"] == "検知" and not e.get("intended")]
        add("予期しない異常", not unexpected and not last.get("gave_up"),
            f"予期しない検知 {len(unexpected)} 回 {[e.get('state') for e in unexpected][:5]}・復旧の断念 {bool(last.get('gave_up'))}")
        t0 = ts[0] - rows[0].get("run_s", 0) if rows[0].get("run_s") is not None else None
        injected = [t0 + c for c in last.get("page_crashes", [])] if t0 is not None else []
        back = [e["t"] for e in wd if e["kind"] == "復帰"]
        rec = []
        for t in injected:
            nxt = [b - t for b in back if b >= t]
            rec.append(round(min(nxt), 1) if nxt else None)
        ok = len(injected) == page_crashes and all(r is not None and r <= RECOVER_S for r in rec)
        add("ページの障害注入と復帰", ok, f"注入 {len(injected)}（求める {page_crashes}）・正常な描画への復帰まで {rec} 秒（{RECOVER_S} 秒以内）")

    recs = [r["record"] for r in rows if r.get("record")]
    if not recs:
        add("録画", None, "区切りの記録が無い")
    else:
        fps = [x["fps"] for x in recs]
        small = [x["bytes"] for x in recs if x["bytes"] < MIN_SEG_BYTES]
        add("録画", min(fps) >= FPS_RANGE[0] and max(fps) <= FPS_RANGE[1] and not small,
            f"fps {min(fps)}〜{max(fps)}・2MB 未満の区切り {len(small)}")

    log = (out / "longrun.log").read_text(encoding="utf-8") if (out / "longrun.log").exists() else ""
    mus = re.findall(r"博物館の同期 code=(-?\d+)", log)
    add("博物館の同期", bool(mus) and all(c == "0" for c in mus), f"{len(mus)} 回・失敗 {sum(c != '0' for c in mus)}")
    seasons = [r.get("season") for r in rows if r.get("season")]
    switched = len(set(seasons)) > 1
    if season_switch:
        add("期の切替", switched, f"期 {sorted(set(seasons))}")

    rot_p = out / "rotation.json"
    if rotation_switches:
        if not rot_p.exists():
            add("配信枠の分割", None, "rotation.json が無い")
        else:
            st = json.loads(rot_p.read_text(encoding="utf-8"))
            ended = [s for s in st["slots"] if s["state"] != "配信中"]
            bad_slots = [s["part"] for s in ended if not (s["state"] == "終了" and s.get("duration_status") == "within" and s.get("final") is True
                                                           and s.get("length_s") and 0 < s["length_s"] < LIMIT_S
                                                           and s.get("ann") and all(v is True for v in s["ann"].values()))]
            yt = json.loads((out / "youtube_mock.json").read_text(encoding="utf-8")) if (out / "youtube_mock.json").exists() else {"broadcasts": {}}
            tags = [b["tag"] for b in yt["broadcasts"].values()]
            add("配信枠の分割", len(ended) >= rotation_switches and not bad_slots and len(tags) == len(set(tags)),
                f"終わった枠 {len(ended)}（求める切替 {rotation_switches}）・基準に合わない枠 {bad_slots}・枠の長さ {[s.get('length_s') for s in ended]}・"
                f"Part の重複 {len(tags) - len(set(tags))}")

    free = min(r.get("free_gb", 99) for r in rows)
    add("ディスク", free >= 1.0, f"空きの最小 {free}GB")
    rss = [r.get("live_rss_mb") for r in rows if r.get("live_rss_mb")]
    add("資源の記録", True, f"本体のメモリ {rss[0] if rss else None} → {rss[-1] if rss else None}MB（最大 {max(rss) if rss else None}）・"
                          f"空きのメモリの最小 {min((r.get('mem_avail_mb') or 10**9) for r in rows)}MB")
    res = [c["result"] for c in checks]
    verdict = "FAIL" if "FAIL" in res else "HOLD" if "HOLD" in res else "PASS"
    return {"verdict": verdict, "checks": checks, "run_s": run_s}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--hours", type=float, default=12)
    ap.add_argument("--kills", type=int, default=1)
    ap.add_argument("--page-crashes", type=int, default=2)
    ap.add_argument("--season-switch", action="store_true")
    ap.add_argument("--rotation-switches", type=int, default=0)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    r = judge(Path(a.out), a.hours, a.kills, a.page_crashes, a.season_switch, a.rotation_switches)
    for c in r["checks"]:
        print(f"{c['result']:4} {c['name']}: {c['detail']}")
    print(f"判定: {r['verdict']}")
    if a.json:
        Path(a.json).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(0 if r["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
