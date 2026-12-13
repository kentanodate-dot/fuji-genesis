"""管理画面の状態の集計（読むだけ）: CPU・メモリ・ディスク・新しさ・費用・エラー・進み・世界の統計。

ファイルと ps と /proc を読むだけで、本体・ひまり・配信には何も書かない。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from himari.commentator import MONTH_YEN, STOP_AT

SEASON_H = 120
ERR = re.compile(r"Traceback|ERROR|Error|エラー|例外")


def _read(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def proc(pattern: str) -> dict | None:
    """引数に pattern を含むプロセス（本体など）の CPU とメモリ。見つからなければ None。"""
    out = subprocess.run(["ps", "-eo", "pid=,%cpu=,rss=,etimes=,args="], capture_output=True, text=True).stdout.splitlines()
    for ln in out:
        a = ln.split(None, 4)
        if len(a) == 5 and pattern in a[4] and "systemd-run" not in a[4]:
            return {"pid": int(a[0]), "cpu": float(a[1]), "rss_mb": int(a[2]) // 1024, "up_s": int(a[3])}
    return None


def system(path: Path) -> dict:
    mem = {}
    for ln in Path("/proc/meminfo").read_text().splitlines():
        k, v = ln.split(":", 1)
        mem[k] = int(v.split()[0]) // 1024
    st = os.statvfs(path)
    return {"load": [round(x, 2) for x in os.getloadavg()], "cpus": os.cpu_count(),
            "mem_total_mb": mem.get("MemTotal"), "mem_avail_mb": mem.get("MemAvailable"),
            "disk_free_gb": round(st.f_bavail * st.f_frsize / 1e9, 1), "disk_total_gb": round(st.f_blocks * st.f_frsize / 1e9, 1)}


_du_cache: dict[str, tuple[float, int]] = {}


def du_mb(p: Path, every_s: float = 300) -> int | None:
    """データの大きさ（重いので 5 分ごと）。"""
    k = str(p)
    hit = _du_cache.get(k)
    if hit and time.time() - hit[0] < every_s:
        return hit[1]
    r = subprocess.run(["du", "-sk", k], capture_output=True, text=True).stdout.split()
    v = int(r[0]) // 1024 if r else None
    _du_cache[k] = (time.time(), v)
    return v


def errors(logs: list[Path], tail_bytes: int = 200_000) -> dict:
    n, last = 0, []
    for p in logs:
        try:
            with open(p, "rb") as f:
                f.seek(max(0, p.stat().st_size - tail_bytes))
                txt = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        for ln in txt.splitlines():
            if ERR.search(ln):
                n += 1
                last.append(f"{p.name}: {ln[:200]}")
    return {"count": n, "last": last[-5:]}


def world(live: Path) -> dict:
    st = _read(live / "state.json") or {}
    sd = _read(live / "stats.json") or {}
    now = time.time()
    nat = sd.get("nations") or []
    return {
        "world": st.get("world"), "season": st.get("season"), "phase": st.get("phase"), "cause": st.get("cause"),
        "season_h": round(st.get("t", 0) / 3600, 1), "season_plan_h": SEASON_H, "year": st.get("year"),
        "pop": st.get("pop"), "nations": len(nat), "species": sd.get("species"),
        "births_fuji": sd.get("births_fuji"), "births_natural": sd.get("births_natural"),
        "fresh": {"state_age_s": round(now - st["wall"], 1) if st.get("wall") else None,
                  "stats_age_s": round(now - sd["wall"], 1) if sd.get("wall") else None, "seq": st.get("seq"), "eseq": st.get("eseq")},
    }


def cost(himari: Path | None) -> dict:
    if not himari:
        return {"mode": "未接続"}
    c = _read(himari / "commentary.json") or {}
    line = c.get("line") or {}
    return {"month": c.get("month"), "spent_yen": c.get("budget_spent_yen"), "cap_yen": MONTH_YEN, "stop_at_yen": round(MONTH_YEN * STOP_AT),
            "broken": c.get("budget_broken"), "mode": line.get("mode"), "how": line.get("how")}


def control(live: Path) -> dict:
    c = _read(live / "control.json") or {}
    d = _read(live / "control_done.json") or {}
    return {"paused": bool(c.get("pause")), "save_req": c.get("save", 0), "save_done": d.get("save", 0),
            "backup_req": c.get("backup", 0), "backup_done": d.get("backup", 0), "backup_file": d.get("backup_file")}


def alerts(path: Path | None, n: int = 10) -> list[dict]:
    """録画の監視などからの通知（新しい順に n 件）。"""
    if not path or not path.exists():
        return []
    rows = []
    for ln in path.read_text(encoding="utf-8").splitlines()[-n:]:
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return rows[::-1]


def collect(live: Path, himari: Path | None, logs: list[Path], tests: Path | None, alerts_path: Path | None = None) -> dict:
    out = {"t": round(time.time(), 1), "system": system(live), "data_mb": du_mb(live),
           "live": proc(f"--out {live.parent}") or proc(str(live)), "himari_proc": proc("tools.himari_loop") or proc("himari"),
           "world": world(live), "cost": cost(himari), "errors": errors(logs), "control": control(live), "alerts": alerts(alerts_path)}
    if tests and tests.exists():
        out["tests"] = _read(tests)
    return out
