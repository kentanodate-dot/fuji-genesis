"""名場面ショートの自動投稿（12/21 プロデューサー承認: 確認なしで投稿してよい・削除や指示はプロデューサーが適時行う）。

  .venv/bin/python -m tools.shorts_upload            # data/broadcast/shorts の未投稿の候補を投稿（1 日 DAY_MAX 本まで）

- 動画・タイトル・説明・タグは tools/clips.py が作った .mp4 と .json のまま（実際の事件だけ・BGM のクレジットつき）
- 公開・ゲーム カテゴリ・子ども向けではない。投稿したら .json の status を「公開済み」にし、動画 ID と URL を記録（同じものを二度上げない）
- 割当の不足・通信の失敗は記録して次の回に回す（配信には影響しない）
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from tools.yt_start import token

ROOT = Path(__file__).resolve().parent.parent
SHORTS = ROOT / "data/broadcast/shorts"
LOG = SHORTS / "upload_log.jsonl"
DAY_MAX = 3
JST = dt.timezone(dt.timedelta(hours=9))
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"


def _log(rec: dict):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"wall": dt.datetime.now(JST).isoformat(timespec="seconds"), **rec}, ensure_ascii=False) + "\n")


def _metas():
    """動画のメタ（.json）だけを (パス, dict) で返す。*.script.json などリスト形式の補助ファイルは除く。"""
    for j in sorted(SHORTS.glob("*.json")):
        if j.name.endswith(".script.json"):
            continue
        try:
            m = json.loads(j.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(m, dict):
            yield j, m


def uploaded_today() -> int:
    day = dt.datetime.now(JST).strftime("%Y-%m-%d")
    n = 0
    for _, m in _metas():
        if m.get("uploaded_at", "").startswith(day):
            n += 1
    return n


def upload_one(tok: str, meta: dict) -> str:
    """1 本を投稿して動画 ID を返す（再開可能なアップロード）。"""
    video = Path(meta["video"])
    body = {"snippet": {"title": meta["title"][:100], "description": meta["description"][:4900], "tags": meta.get("tags", [])[:15],
                        "categoryId": "20", "defaultLanguage": "ja", "defaultAudioLanguage": "ja"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "embeddable": True}}
    data = video.read_bytes()
    req = urllib.request.Request(UPLOAD, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json; charset=UTF-8",
                                          "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(len(data))})
    loc = urllib.request.urlopen(req, timeout=60).headers["Location"]
    put = urllib.request.Request(loc, data=data, method="PUT", headers={"Content-Type": "video/mp4", "Content-Length": str(len(data))})
    r = json.loads(urllib.request.urlopen(put, timeout=600).read())
    return r["id"]


def run(limit: int = DAY_MAX) -> list[str]:
    done = []
    left = limit - uploaded_today()
    if left <= 0:
        print("今日の上限に達している")
        return done
    cands = []
    for j, m in _metas():
        if m.get("video") and m.get("status", "").startswith("候補") and not m.get("video_id") and Path(m["video"]).exists():
            cands.append((j, m))
    if not cands:
        print("未投稿の候補がない")
        return done
    tok = token()
    for j, m in cands[-left:]:                                 # 新しい順に、今日の残りの本数まで
        try:
            vid = upload_one(tok, m)
        except urllib.error.HTTPError as ex:
            why = ex.read().decode("utf-8", "replace")[:300]
            _log({"event_id": m.get("event_id"), "ok": False, "why": f"HTTP {ex.code}: {why}"})
            print("投稿に失敗", m.get("event_id"), ex.code)
            if ex.code in (403, 429):                          # 割当の不足など: 次の回に回す
                break
            continue
        except (urllib.error.URLError, OSError, KeyError, ValueError) as ex:
            _log({"event_id": m.get("event_id"), "ok": False, "why": type(ex).__name__})
            print("投稿に失敗", m.get("event_id"), type(ex).__name__)
            continue
        m.update({"status": "公開済み（自動投稿）", "video_id": vid, "url": f"https://youtube.com/shorts/{vid}",
                  "uploaded_at": dt.datetime.now(JST).isoformat(timespec="seconds")})
        j.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
        _log({"event_id": m.get("event_id"), "ok": True, "video_id": vid, "title": m["title"]})
        print("投稿した", m["url"], m["title"])
        done.append(vid)
    return done


if __name__ == "__main__":
    run(int(sys.argv[1]) if len(sys.argv) > 1 else DAY_MAX)
