"""YouTube の書き込み認証（scope: youtube）を作る（オーナー承認 2026-12-18）。

既存の Google クライアント（~/.config/ragu-video/youtube.json の client_id / client_secret）を使い、
富士専用のトークンを ~/.config/fuji-genesis/youtube_write.json（0600）に保存する。既存の認証ファイルは変更しない。
秘密（client_secret・refresh_token・access_token）は出力しない。

  .venv/bin/python -m tools.yt_auth url              # 認証 URL を出す（スマホで開いて許可）
  .venv/bin/python -m tools.yt_auth code '<URL>'     # 許可後に開いたページの URL（http://127.0.0.1:8799/?code=... ）を渡す
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import urllib.parse
import urllib.request
from pathlib import Path

CLIENT = Path.home() / ".config/ragu-video/youtube.json"
OUT = Path.home() / ".config/fuji-genesis/youtube_write.json"
PENDING = Path.home() / ".config/fuji-genesis/youtube_write_pending.json"
REDIRECT = "http://127.0.0.1:8799/"
SCOPE = "https://www.googleapis.com/auth/youtube"


def _write_private(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def auth_url() -> str:
    c = json.loads(CLIENT.read_text("utf-8"))
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(16)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    _write_private(PENDING, {"verifier": verifier, "state": state})
    q = {"client_id": c["client_id"], "redirect_uri": REDIRECT, "response_type": "code", "scope": SCOPE,
         "access_type": "offline", "prompt": "consent", "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(q)


def exchange(pasted: str) -> str:
    c = json.loads(CLIENT.read_text("utf-8"))
    p = json.loads(PENDING.read_text("utf-8"))
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(pasted.strip()).query) if "?" in pasted else {"code": [pasted.strip()], "state": [p["state"]]}
    if qs.get("state", [""])[0] != p["state"]:
        raise SystemExit("state が一致しない（古い URL かもしれない。url からやり直す）")
    if "error" in qs:
        raise SystemExit(f"認証が拒否された: {qs['error'][0]}")
    data = urllib.parse.urlencode({"code": qs["code"][0], "client_id": c["client_id"], "client_secret": c["client_secret"],
                                   "redirect_uri": REDIRECT, "grant_type": "authorization_code", "code_verifier": p["verifier"]}).encode()
    try:
        r = json.loads(urllib.request.urlopen("https://oauth2.googleapis.com/token", data=data, timeout=30).read())
    except urllib.error.HTTPError as ex:
        raise SystemExit(f"トークンの交換に失敗: {ex.code} {json.loads(ex.read() or b'{}').get('error', '')}")
    if "refresh_token" not in r:
        raise SystemExit("refresh_token が返らなかった（url からやり直す）")
    _write_private(OUT, {"client_id": c["client_id"], "client_secret": c["client_secret"], "refresh_token": r["refresh_token"], "scope": r.get("scope")})
    PENDING.unlink(missing_ok=True)
    return r.get("scope", "")


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "url":
        print(auth_url())
    elif len(sys.argv) >= 3 and sys.argv[1] == "code":
        print("保存した。scope:", exchange(sys.argv[2]))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
