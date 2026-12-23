"""YouTube Data API（ライブ配信）の窓口（GPT_DECISION:014-YOUTUBE-ROTATION）。

- MockYouTube: 模擬。配信枠（liveBroadcasts）の作成・配信の流れへの結び付け・状態の切替・タイトルと概要欄の更新・一覧、
  チャットへの書き込み（liveChatMessages）を、ファイルに状態を持って真似る（再起動の照合の試験に使う）。
  割当量（1 日 10000 単位。作成・切替・更新・チャットは 50、一覧は 1）と障害（時間切れ・割当量・認証の失効）を注入できる。
- RealYouTube: 実際の YouTube。プロデューサーの承認までは使わない（作ると止まる）。秘密（鍵・トークン）は出力しない。
"""
from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path

COST = {"insert": 50, "bind": 50, "transition": 50, "update": 50, "list": 1, "chat": 50, "chat_list": 5}
DAILY_QUOTA = 10000


class YouTubeError(Exception):
    def __init__(self, kind: str, msg: str = ""):
        super().__init__(f"{kind}: {msg}")
        self.kind = kind                                # timeout / quota / auth / other


class MockYouTube:
    def __init__(self, path: Path, clock=time.time, quota=DAILY_QUOTA, faults: dict | None = None):
        self.path, self.clock, self.quota = Path(path), clock, quota
        self.faults = faults if faults is not None else {}      # 操作 → 起こす障害の種類の並び（先頭から 1 つずつ使う）
        # "lost" は「YouTube 側では成功したのに、応答が届かず時間切れになった」（成功した後に timeout を投げる）
        self.d = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {"broadcasts": {}, "used": {}, "chat": []}

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def _call(self, op):
        """障害の注入と割当量。"lost" の時は操作を続けさせて、最後に _lost() で時間切れにする。"""
        self._pending_lost = False
        f = self.faults.get(op)
        if f:
            kind = f.pop(0)
            if kind == "lost":
                self._pending_lost = True
            elif kind:
                raise YouTubeError(kind, f"模擬の障害（{op}）")
        day = time.strftime("%Y-%m-%d", time.gmtime(self.clock() - 8 * 3600))   # 割当量は太平洋時間の 0 時で戻る（模擬）
        used = self.d["used"].get(day, 0) + COST[op]
        if used > self.quota:
            raise YouTubeError("quota", "1 日の割当量を超えた")
        self.d["used"][day] = used

    def _lost(self):
        if getattr(self, "_pending_lost", False):
            self._pending_lost = False
            raise YouTubeError("timeout", "模擬: 成功したが応答が届かない")

    def insert(self, title: str, description: str, tag: str) -> str:
        self._call("insert")
        bid = "mock-" + secrets.token_hex(5)
        self.d["broadcasts"][bid] = {"id": bid, "title": title, "description": description, "tag": tag, "status": "created",
                                     "created": self.clock(), "start": None, "end": None, "stream": None, "url": f"https://youtu.be/{bid}"}
        self._save()
        self._lost()
        return bid

    def bind(self, bid: str, stream_id: str):
        self._call("bind")
        self.d["broadcasts"][bid]["stream"] = stream_id
        self._save()
        self._lost()

    def transition(self, bid: str, status: str):
        self._call("transition")
        b = self.d["broadcasts"][bid]
        order = {"created": 0, "testing": 1, "live": 2, "complete": 3}
        if order[status] <= order[b["status"]]:
            raise YouTubeError("other", f"{b['status']} から {status} へは切り替えられない")
        if status == "live" and b["stream"] is None:
            raise YouTubeError("other", "配信の流れに結び付いていない")
        b["status"] = status
        b["start" if status == "live" else "end" if status == "complete" else "testing_t"] = self.clock()
        self._save()
        self._lost()

    def update(self, bid: str, title: str | None = None, description: str | None = None):
        self._call("update")
        b = self.d["broadcasts"][bid]
        if title is not None:
            b["title"] = title
        if description is not None:
            b["description"] = description
        self._save()
        self._lost()

    def find(self, tag: str) -> list[dict]:
        self._call("list")
        return [b for b in self.d["broadcasts"].values() if b["tag"] == tag]

    def get(self, bid: str) -> dict | None:
        self._call("list")
        return self.d["broadcasts"].get(bid)

    def has_chat(self, bid, text):
        """その枠に同じ書き込みがあるか（Codex 018 の互換）。"""
        self._call("list")
        return any(m["bid"] == bid and m["text"] == text for m in self.d["chat"])

    def chat_list(self, bid: str) -> list[str]:
        """その枠のチャットの書き込み（自分の書き込みの重複を防ぐために見る）。"""
        self._call("chat_list")
        return [m["text"] for m in self.d["chat"] if m["bid"] == bid]

    def chat(self, bid: str, text: str):
        self._call("chat")
        self.d["chat"].append({"t": self.clock(), "bid": bid, "text": text})
        self._save()
        self._lost()


class RealYouTube:
    """実際の YouTube Data API。プロデューサーの承認（実際の書き込み・配信の切替）までは使わない。"""

    def __init__(self, *a, **k):
        raise RuntimeError("実際の YouTube への書き込みは未承認（GPT_DECISION:014-YOUTUBE-ROTATION）。MockYouTube を使う")
