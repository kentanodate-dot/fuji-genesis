"""YouTube の 12 時間の上限の前に、次の Part の公開枠へ切り替える（公式 API・オーナー承認の書き込み認証）。

  .venv/bin/python -m tools.yt_rotate            # 今の枠（data/broadcast/youtube_broadcast_id）から次の Part へ
手順（12/18 の実測に合わせた）:
 0. fuji-live を再起動して送出が戻るのを待つ（MUSE_TASK:036-2。--no-restart で省く）。失敗したら前の枠は live のまま中止
 1. 次の Part の公開枠を作る（自動開始・自動終了は切る）→ 同じストリーム（Default stream key）に結び付ける
 2. FFmpeg を 1 回つなぎ直す（結び付けた後につなぎ直さないと testStarting から進まなかった）。監督が数秒で起こし直す
 3. testing → live。公開の視聴ページで確認
 4. 前の枠を complete にし、タイトルの年を実際の範囲にする
記録: data/broadcast/yt_parts.json。秘密は出力しない。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from broadcast import yt_meta as M
from tools.yt_start import API, broadcast, call, token

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/broadcast"
CUR = OUT / "youtube_broadcast_id"
PARTS = OUT / "yt_parts.json"
PREP = OUT / "yt_prepared.json"          # 事前に作った枠（MUSE_TASK:005。Studio で縦型を設定してもらうため）

def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} 枠の切替: {msg}"
    print(line, flush=True)
    with open(OUT / "longrun.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def world():
    s = json.loads((OUT / "live/seed4/state.json").read_text(encoding="utf-8"))
    return int(s["season"]), int(s["year"])


def send(tok, method, path, body):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), method=method,
                                 headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=30).read())
    except urllib.error.HTTPError as ex:
        raise SystemExit(f"{path} の失敗 {ex.code}: {json.loads(ex.read() or b'{}').get('error', {}).get('message', '')[:200]}")


def wait(tok, bid, want, limit_s):
    st = None
    for _ in range(limit_s // 5):
        st = broadcast(tok, bid)["status"]["lifeCycleStatus"]
        if st == want:
            return st
        time.sleep(5)
    return st


def snapshot() -> dict:
    """切替の時点の統計（博物館の放送の記録用・GPT_TASK:030）。本体の公開ファイルを読むだけ。"""
    st = json.loads((OUT / "live/seed4/state.json").read_text(encoding="utf-8"))
    stats = json.loads((OUT / "live/seed4/stats.json").read_text(encoding="utf-8"))
    viewer = 0
    ev = OUT / "live/seed4/events.jsonl"
    if ev.exists():
        viewer = sum(1 for ln in ev.read_text(encoding="utf-8").splitlines() if '"name_source": "コメント"' in ln and '"type": "出生"' in ln)
    return {"t": int(st["t"]), "wall": time.time(), "pop": int(st["pop"]), "nations": len(stats.get("nations") or []),
            "settlements": len(st.get("settlements") or []),
            "births": int(stats.get("births_fuji", 0)) + int(stats.get("births_natural", 0)) + viewer}


def save_map(video_id: str):
    """終了時の地図（地形＋勢力）を博物館の画像にする。"""
    d = OUT / "museum/img/broadcast"
    d.mkdir(parents=True, exist_ok=True)
    live = OUT / "live/seed4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(live / "terrain.png"), "-i", str(live / "territory.png"),
                    "-filter_complex", "overlay,scale=1024:1024:flags=neighbor", str(d / f"{video_id}.png")], check=False)


def reconnect_ffmpeg():
    pids = subprocess.run(["pgrep", "-x", "ffmpeg", "-a"], capture_output=True, text=True).stdout.splitlines()
    for ln in pids:
        if str(OUT / "voice.fifo") in ln:
            os.kill(int(ln.split()[0]), signal.SIGINT)
            log(f"FFmpeg をつなぎ直した（pid {ln.split()[0]}）")
            return True
    return False


RESTART_WAIT_S = 240                     # 再起動後、送出（FFmpeg + 1935 番）が戻るまで待つ上限


def live_ready() -> bool:
    """fuji-live が動いていて、YouTube への送出（1935 番）がつながっているか。"""
    if subprocess.run(["systemctl", "--user", "is-active", "-q", "fuji-live"]).returncode != 0:
        return False
    out = subprocess.run(["ss", "-tn", "state", "established", "( dport = :1935 )"], capture_output=True, text=True).stdout
    return len(out.strip().splitlines()) > 1


def restart_live(wait_s: int = RESTART_WAIT_S) -> bool:
    """Part 切替と同時に fuji-live を綺麗に再起動する（MUSE_TASK:036-2。11.9 時間ごとの再起動の代わり）。
    新しい枠を作る前に行う: 失敗しても前の枠は live のまま（呼び出し側が中止して 15 分後にやり直す）。"""
    t0 = time.time()
    r = subprocess.run(["systemctl", "--user", "restart", "fuji-live"], capture_output=True, text=True)
    if r.returncode != 0:
        log(f"fuji-live の再起動に失敗: {r.stderr.strip()[:150]}")
        return False
    time.sleep(20)
    while time.time() - t0 < wait_s:
        if live_ready():
            log(f"fuji-live を再起動した（送出が戻るまで {int(time.time() - t0)} 秒）")
            return True
        time.sleep(5)
    log(f"fuji-live の再起動後、{wait_s} 秒たっても送出が戻らない")
    return False


def create(tok, title: str, desc: str, when_iso: str) -> dict:
    return send(tok, "POST", "liveBroadcasts?part=snippet,status,contentDetails", {
        "snippet": {"title": title, "description": desc, "scheduledStartTime": when_iso},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
        "contentDetails": {"enableAutoStart": False, "enableAutoStop": False, "recordFromStart": True, "enableDvr": True,
                           "latencyPreference": "low", "monitorStream": {"enableMonitorStream": True, "broadcastStreamDelayMs": 0}}})


def take_prepared(tok, part: int) -> dict | None:
    """事前に作った枠のうち、この Part 用でまだ使える（created/ready）ものを返す。使ったら印を付ける。"""
    if not PREP.exists():
        return None
    d = json.loads(PREP.read_text(encoding="utf-8"))
    for r in d["parts"]:
        if r.get("used") or r["part"] != part:
            continue
        try:
            b = broadcast(tok, r["id"])
        except Exception as ex:                                  # 消された枠などは飛ばす
            log(f"事前の枠 {r['id']} を読めない（{type(ex).__name__}）→ 使わない")
            r["used"] = "読めない"
            continue
        if b.get("status", {}).get("lifeCycleStatus") not in ("created", "ready"):
            r["used"] = f"状態 {b.get('status', {}).get('lifeCycleStatus')}"
            continue
        r["used"] = dt.datetime.now(dt.timezone.utc).isoformat()
        PREP.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        return b
    PREP.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return None


def prepare(n: int, every_h: float, first_iso: str):
    """今の枠の次から n 枠を前もって作る（タイトル・説明・サムネイル・横のキーの紐付けは切替と同じ）。"""
    parts = json.loads(PARTS.read_text(encoding="utf-8"))
    cur = parts["parts"][-1]
    tok = token()
    sid = broadcast(tok, cur["id"])["contentDetails"]["boundStreamId"]
    season, year = world()
    d = json.loads(PREP.read_text(encoding="utf-8")) if PREP.exists() else {"parts": []}
    have = {r["part"] for r in d["parts"] if not r.get("used")}
    t0 = dt.datetime.fromisoformat(first_iso)
    for k in range(n):
        part = cur["part"] + 1 + k
        if part in have:
            continue
        when = (t0 + dt.timedelta(hours=every_h * k)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        t = M.title(part, season)
        b = create(tok, t, M.description([{"season": season, "y0": year, "y1": year}], True, prev_id=cur["id"]), when)
        thumb = M.set_thumbnail(tok, b["id"])
        call(tok, "POST", "liveBroadcasts/bind", id=b["id"], part="id,contentDetails", streamId=sid)
        d["parts"].append({"part": part, "id": b["id"], "scheduled": when, "title": t, "thumbnail": bool(thumb)})
        PREP.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"事前に Part{part:02d} の枠を作った {b['id']}（予定 {when}・サムネイル {'あり' if thumb else 'なし'}）")


NEXT_AFTER_H = 11.5                      # 次の切替まで（YouTube の 12 時間の上限の前・12/23 プロデューサー「切り替え忘れないで」）


def schedule_next(hours: float | None = None):
    """切替が終わったら、次の切替を自動で予約する（systemd のユーザーのタイマー。前の自動予約は置き換える）。"""
    when = dt.datetime.now() + dt.timedelta(hours=NEXT_AFTER_H if hours is None else hours)
    unit = f"fuji-yt-rotate-auto-{when.strftime('%m%d%H%M')}"
    timers = subprocess.run(["systemctl", "--user", "list-timers", "--all", "--plain", "--no-legend"], capture_output=True, text=True).stdout
    for name in {w for w in timers.split() if w.startswith("fuji-yt-rotate-auto-") and w.endswith(".timer")}:
        subprocess.run(["systemctl", "--user", "stop", name], capture_output=True)   # 前の自動予約（まだ来ていない分）は置き換える
    r = subprocess.run(["systemd-run", "--user", f"--unit={unit}", f"--on-calendar={when.strftime('%Y-%m-%d %H:%M:%S')}",
                        "--timer-property=AccuracySec=1s", f"--working-directory={ROOT}", "-E", f"PYTHONPATH={ROOT}",
                        str(ROOT / ".venv/bin/python"), "-m", "tools.yt_rotate"], capture_output=True, text=True)
    log(f"次の切替を自動で予約した: {when.strftime('%m/%d %H:%M')}" if r.returncode == 0 else f"次の切替の自動予約に失敗: {r.stderr.strip()[:200]}")


def main(restart: bool = True):
    parts = json.loads(PARTS.read_text(encoding="utf-8")) if PARTS.exists() else {"parts": []}
    if not parts["parts"]:                                       # 最初の枠（12/18 19:36 開始・創世 0 年から）
        parts["parts"].append({"part": 1, "id": CUR.read_text().strip(), "season": 1, "y0": 0})
    cur = parts["parts"][-1]
    tok = token()
    old = broadcast(tok, cur["id"])
    if restart and not restart_live():
        raise SystemExit(f"fuji-live の再起動が済まない。前の枠 {cur['id']} は live のまま（次の切替で再度試す）")
    sid = old["contentDetails"]["boundStreamId"]
    season, year = world()
    snap = snapshot()
    nxt = {"part": cur["part"] + 1, "season": season, "y0": year, "snap_start": snap, "title": None}
    t = M.title(nxt["part"], season)
    prev_id = parts["parts"][-2]["id"] if len(parts["parts"]) >= 2 else None
    now_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    desc = M.description([{"season": season, "y0": year, "y1": year}], True, prev_id=cur["id"])
    b = take_prepared(tok, nxt["part"])
    if b:                                                        # 事前に作った枠を使う（Studio の縦型の設定が付いている）
        send(tok, "PUT", "liveBroadcasts?part=snippet", {"id": b["id"], "snippet": {"title": t, "description": desc, "scheduledStartTime": now_iso}})
        log(f"Part{nxt['part']:02d} は事前に作った枠 {b['id']} を使う（タイトル・説明を今の年で更新）")
    else:                                                        # 無ければ従来どおりその場で作る（縦型の設定は付かない）
        b = create(tok, t, desc, now_iso)
        log(f"Part{nxt['part']:02d} の枠を作った {b['id']}「{t}」")
        log(f"サムネイル（GPT 制作）: {'設定した' if M.set_thumbnail(tok, b['id']) else '設定できなかった（Studio で設定が必要）'}")
    nxt["id"] = b["id"]
    nxt["title"] = t
    call(tok, "POST", "liveBroadcasts/bind", id=b["id"], part="id,contentDetails", streamId=sid)
    time.sleep(5)
    call(tok, "POST", "liveBroadcasts/transition", broadcastStatus="testing", id=b["id"], part="status")
    time.sleep(10)
    reconnect_ffmpeg()
    st = wait(tok, b["id"], "testing", 300)
    if st != "testing":
        raise SystemExit(f"testing にならない（{st}）。前の枠 {cur['id']} は live のまま")
    call(tok, "POST", "liveBroadcasts/transition", broadcastStatus="live", id=b["id"], part="status")
    st = wait(tok, b["id"], "live", 300)
    if st != "live":
        raise SystemExit(f"live にならない（{st}）。前の枠 {cur['id']} は live のまま")
    log(f"Part{nxt['part']:02d} を開始 https://www.youtube.com/watch?v={b['id']}")
    time.sleep(20)
    reconnect_ffmpeg()                                           # ライブ中にもう 1 回つなぎ直す（しないと再生枠が黒帯になった。12/18・12/19 の実測）
    nxt["start_wall"] = broadcast(tok, b["id"])["snippet"].get("actualStartTime")
    cur["snap_end"] = snap
    save_map(cur["id"])
    CUR.write_text(b["id"])
    parts["parts"].append(nxt)
    PARTS.write_text(json.dumps(parts, ensure_ascii=False, indent=1), encoding="utf-8")
    # 前の枠: タイトルを実際の年の範囲にして終える
    sn = old["snippet"]
    spans = ([{"season": cur["season"], "y0": cur["y0"], "y1": year}] if cur["season"] == season else
             [{"season": cur["season"], "y0": cur["y0"], "y1": cur.get("y1_last", year)}, {"season": season, "y0": 0, "y1": year}])
    send(tok, "PUT", "liveBroadcasts?part=snippet", {"id": cur["id"], "snippet": {
        "title": M.title(cur["part"], cur["season"]),
        "description": M.description(spans, False, prev_id=prev_id, next_id=b["id"]),
        "scheduledStartTime": sn["scheduledStartTime"]}})
    call(tok, "POST", "liveBroadcasts/transition", broadcastStatus="complete", id=cur["id"], part="status")
    log(f"Part{cur['part']:02d}（{cur['id']}）を終えた: {wait(tok, cur['id'], 'complete', 120)}")
    cur["end_wall"] = broadcast(tok, cur["id"])["snippet"].get("actualEndTime") or dt.datetime.now(dt.timezone.utc).isoformat()
    cur["title"] = M.title(cur["part"], cur["season"])
    PARTS.write_text(json.dumps(parts, ensure_ascii=False, indent=1), encoding="utf-8")
    from tools import broadcast_archive
    broadcast_archive.write()                                    # 博物館の放送の記録を作り直す（GPT_TASK:030）
    log(f"博物館の放送の記録を更新した（Part{cur['part']:02d}）")
    schedule_next()


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 2 and sys.argv[1] == "--prepare":       # 例: --prepare 4 11.75 2026-12-21T22:10:00+09:00
        prepare(int(sys.argv[2]), float(sys.argv[3]), sys.argv[4])
    else:
        try:
            main(restart="--no-restart" not in sys.argv)
        except BaseException as ex:                              # 切替に失敗: 15 分後にやり直す予約を入れて、予約が途切れないようにする
            log(f"切替に失敗（{type(ex).__name__}: {str(ex)[:150]}）→ 15 分後にやり直す")
            schedule_next(0.25)
            raise
