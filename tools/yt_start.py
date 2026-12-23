"""公式 YouTube Data API（liveBroadcasts.transition）で配信枠を公開のライブにする（オーナー承認 2026-12-18）。

  .venv/bin/python -m tools.yt_start j9qpRjzubqo
手順: ストリームが active（映像が届いている）を確認 → 枠が ready なら testing（監視の映像が有効な時）→ live。
すでに live なら何もしない。秘密は出力しない。認証は tools/yt_auth.py が作った ~/.config/fuji-genesis/youtube_write.json。
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from tools.yt_auth import OUT

API = "https://www.googleapis.com/youtube/v3/"


def token() -> str:
    c = json.loads(OUT.read_text("utf-8"))
    data = urllib.parse.urlencode({"client_id": c["client_id"], "client_secret": c["client_secret"],
                                   "refresh_token": c["refresh_token"], "grant_type": "refresh_token"}).encode()
    return json.loads(urllib.request.urlopen("https://oauth2.googleapis.com/token", data=data, timeout=30).read())["access_token"]


def call(tok, method, path, **params):
    req = urllib.request.Request(API + path + "?" + urllib.parse.urlencode(params), method=method,
                                 headers={"Authorization": "Bearer " + tok}, data=b"" if method == "POST" else None)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=30).read() or b"{}")
    except urllib.error.HTTPError as ex:
        body = json.loads(ex.read() or b"{}").get("error", {})
        raise SystemExit(f"API の失敗 {ex.code}: {body.get('message', '')[:200]}")


def broadcast(tok, bid):
    items = call(tok, "GET", "liveBroadcasts", part="snippet,status,contentDetails", id=bid).get("items", [])
    if not items:
        raise SystemExit(f"枠 {bid} が見つからない")
    return items[0]


def wait_state(tok, bid, want, limit=120):
    for _ in range(limit // 5):
        b = broadcast(tok, bid)
        if b["status"]["lifeCycleStatus"] == want:
            return b
        time.sleep(5)
    return broadcast(tok, bid)


def main():
    bid = sys.argv[1]
    tok = token()
    b = broadcast(tok, bid)
    st = b["status"]["lifeCycleStatus"]
    print("枠:", bid, st, b["status"]["privacyStatus"], b["snippet"]["title"])
    sid = b["contentDetails"].get("boundStreamId")
    s = call(tok, "GET", "liveStreams", part="status", id=sid).get("items", [{}])[0].get("status", {})
    print("ストリーム:", s.get("streamStatus"), s.get("healthStatus", {}).get("status"))
    if st == "live":
        print("すでに live")
        return
    if s.get("streamStatus") != "active":
        raise SystemExit("映像が届いていない（streamStatus が active でない）")
    if st == "ready" and b["contentDetails"].get("monitorStream", {}).get("enableMonitorStream"):
        call(tok, "POST", "liveBroadcasts/transition", broadcastStatus="testing", id=bid, part="status")
        b = wait_state(tok, bid, "testing")
        print("testing へ:", b["status"]["lifeCycleStatus"])
    call(tok, "POST", "liveBroadcasts/transition", broadcastStatus="live", id=bid, part="status")
    b = wait_state(tok, bid, "live")
    print("結果:", b["status"]["lifeCycleStatus"], b["status"]["privacyStatus"], b["snippet"].get("actualStartTime"))
    print("視聴 URL: https://www.youtube.com/watch?v=" + bid)


if __name__ == "__main__":
    main()
