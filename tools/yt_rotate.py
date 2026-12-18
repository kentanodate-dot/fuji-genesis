"""YouTube の 12 時間の上限の前に、次の Part の公開枠へ切り替える（公式 API・オーナー承認の書き込み認証）。

  .venv/bin/python -m tools.yt_rotate            # 今の枠（data/broadcast/youtube_broadcast_id）から次の Part へ
手順（12/18 の実測に合わせた）:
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

from broadcast.rotation import title
from tools.yt_start import API, broadcast, call, token

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/broadcast"
CUR = OUT / "youtube_broadcast_id"
PARTS = OUT / "yt_parts.json"
DESC = ("AI が動かす自作の世界ゲーム「富士創世記」の 24 時間ライブです。富士山から生まれた人々が村をつくり、国をつくり、戦い、神を信じ、"
        "やがて終焉を迎えます。実況は AI のひまり。\n※ 世界も人物もすべて AI による自動生成です。"
        "\n\nコメントすると、あなたの名前の人が富士山から生まれます。ひまりがしばらく追いかけます。"
        "\n\nBGM: Kevin MacLeod (incompetech.com)\nLicensed under Creative Commons: By Attribution 4.0 License\nhttp://creativecommons.org/licenses/by/4.0/")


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


def reconnect_ffmpeg():
    pids = subprocess.run(["pgrep", "-x", "ffmpeg", "-a"], capture_output=True, text=True).stdout.splitlines()
    for ln in pids:
        if str(OUT / "voice.fifo") in ln:
            os.kill(int(ln.split()[0]), signal.SIGINT)
            log(f"FFmpeg をつなぎ直した（pid {ln.split()[0]}）")
            return True
    return False


def main():
    parts = json.loads(PARTS.read_text(encoding="utf-8")) if PARTS.exists() else {"parts": []}
    if not parts["parts"]:                                       # 最初の枠（12/18 19:36 開始・創世 0 年から）
        parts["parts"].append({"part": 1, "id": CUR.read_text().strip(), "season": 1, "y0": 0})
    cur = parts["parts"][-1]
    tok = token()
    old = broadcast(tok, cur["id"])
    sid = old["contentDetails"]["boundStreamId"]
    season, year = world()
    nxt = {"part": cur["part"] + 1, "season": season, "y0": year}
    t = title(nxt["part"], [{"season": season, "y0": year, "y1": year}])
    b = send(tok, "POST", "liveBroadcasts?part=snippet,status,contentDetails", {
        "snippet": {"title": t, "description": DESC + f"\n前の Part: https://www.youtube.com/watch?v={cur['id']}",
                    "scheduledStartTime": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
        "contentDetails": {"enableAutoStart": False, "enableAutoStop": False, "recordFromStart": True, "enableDvr": True,
                           "latencyPreference": "low", "monitorStream": {"enableMonitorStream": True, "broadcastStreamDelayMs": 0}}})
    nxt["id"] = b["id"]
    log(f"Part{nxt['part']:02d} の枠を作った {b['id']}「{t}」")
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
    CUR.write_text(b["id"])
    parts["parts"].append(nxt)
    PARTS.write_text(json.dumps(parts, ensure_ascii=False, indent=1), encoding="utf-8")
    # 前の枠: タイトルを実際の年の範囲にして終える
    sn = old["snippet"]
    send(tok, "PUT", "liveBroadcasts?part=snippet", {"id": cur["id"], "snippet": {
        "title": title(cur["part"], [{"season": cur["season"], "y0": cur["y0"], "y1": year}] if cur["season"] == season else
                       [{"season": cur["season"], "y0": cur["y0"], "y1": cur.get("y1_last", year)}, {"season": season, "y0": 0, "y1": year}]),
        "description": (sn.get("description") or DESC) + f"\n続き: https://www.youtube.com/watch?v={b['id']}",
        "scheduledStartTime": sn["scheduledStartTime"]}})
    call(tok, "POST", "liveBroadcasts/transition", broadcastStatus="complete", id=cur["id"], part="status")
    log(f"Part{cur['part']:02d}（{cur['id']}）を終えた: {wait(tok, cur['id'], 'complete', 120)}")


if __name__ == "__main__":
    main()
