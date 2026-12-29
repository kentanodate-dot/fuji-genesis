"""配信のチャットを読み、コメントした人を富士山から生まれさせる依頼を本体へ渡す（ユーザー指示 2026-12-18）。

- 読むのは公式 YouTube Data API の liveChatMessages.list（読み取りだけ。書き込みはしない）
- 割当量（1 日 10000 単位）を守るため、配信用の API キー（~/.config/openttd-stream/yt_api.env）と書き込み認証（tools/yt_auth.py）の
  2 つの枠を交互に使い、POLL_S 秒ごとに読む（1 回 約 5 単位 → 各枠 1 日 約 5400 単位）
- 依頼は live の viewer_requests.jsonl に 1 行ずつ: {"author": 鍵, "name": 表示名}。投稿者はチャンネル ID の HMAC で区別し、ID は残さない
- 名前: 表示名の先頭の @ を外し、制御文字・URL を除いて 12 字まで。危ない語を含む時は「視聴者」
- 配信者（チャンネルの持ち主）のコメントも対象（12/19 ユーザー指示: tenten も参加できるように）。読んだメッセージ ID は chat_seen.json に保存（再起動しても二重にしない）
秘密（鍵・トークン）は出力しない。
"""
from __future__ import annotations

from himari import guard as G
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from himari.commentator import UNSAFE

API = "https://www.googleapis.com/youtube/v3/"
KEYFILE = Path.home() / ".config/openttd-stream/yt_api.env"
POLL_S = 25                                # 043: 40 → 25 秒（1 日の割当量の中・下の上限つき）
POLL_ACTIVE_S, ACTIVE_FOR_S = 12, 300      # 042: コメントが来たら 5 分間は 12 秒ごとに読む（誕生までの待ちを短く）
POLL_DAY_MAX = 3800                        # 1 日の読み取りの回数の上限（1 回 5 単位・2 枠で約 19000 単位・割当量 2 万の内）。超えたら POLL_S に戻す
SEEN_MAX = 3000
URLISH = re.compile(r"https?://|www\.|\.(com|jp|net|org)\b", re.I)


def api_key() -> str | None:
    try:
        m = re.search(r"^YT_API_KEY=(.*)$", KEYFILE.read_text(), re.M)
        return m.group(1).strip() if m else None
    except OSError:
        return None


def clean_name(display: str) -> str:
    n = "".join(ch for ch in (display or "").lstrip("@").strip() if ch.isprintable())[:12].strip()
    if not n or URLISH.search(n) or UNSAFE.search(n) or "「" in n or "」" in n:
        return "視聴者"
    return n


CAM_WORDS = {"ダンジョン": "ダンジョン", "迷宮": "地下", "地下迷宮": "地下", "地下": "地下", "塔": "塔", "戦闘": "戦闘", "戦い": "戦闘",
             "英雄": "英雄", "賢者": "賢者", "国": "国", "富士山": "富士山", "富士": "富士山", "全体": "全体", "世界": "全体", "世界全体": "全体",
             "自分": "自分", "わたし": "自分", "私": "自分", "俺": "自分", "僕": "自分"}
CAM_RE = re.compile(r"^[!！]\s*カメラ\s*(.+)$|^(?:今の|現在の)?(.{1,16}?)(?:を|が)?(?:見せて|みせて|見たい|みたい|映して|うつして)")


ROLES = {"剣": "剣士", "剣士": "剣士", "盾": "盾役", "盾役": "盾役", "魔": "魔法使い", "魔法": "魔法使い", "魔法使い": "魔法使い",
         "弓": "弓使い", "弓使い": "弓使い", "盗": "盗賊", "盗賊": "盗賊", "癒": "治癒師", "治癒": "治癒師", "治癒師": "治癒師", "回復": "治癒師"}
VOTE_WORDS = {"ダンジョン": "ダンジョン", "迷宮": "ダンジョン", "塔": "ダンジョン", "英雄": "英雄", "国": "国", "国家": "国", "恋愛": "恋愛", "結婚": "恋愛",
              "参加者": "参加者", "コメント": "参加者", "戦闘": "戦闘", "戦い": "戦闘"}
VOTE_RE = re.compile(r"^[!！]\s*投票\s*(\S+)\s*$")


def vote_choice(text: str) -> str | None:
    """視聴者投票（043-E）: 「!投票 ダンジョン」などの決まった言葉か、候補の番号（1〜6）。それ以外は投票として扱わない。"""
    m = VOTE_RE.match((text or "").replace("\u3000", " ").strip())
    if not m:
        return None
    w = m.group(1).translate(str.maketrans("１２３４５６", "123456"))
    if w.isdigit() and 1 <= int(w) <= 6:
        return "#" + w
    return VOTE_WORDS.get(w)


DG_RE = re.compile(r"^[!！]\s*(?:ダンジョン|参戦)\s*(\S*)\s*$")
DG_BARE_RE = re.compile(r"^[!！]\s*(\S+)\s*$")          # 「！剣」「！　剣」など職だけ（031・職の言葉の時だけ）


def dungeon_role(text: str) -> str | None:
    """「!ダンジョン 剣」など（038-B）。職が無い・分からない時は "?"（ひまりが一覧を案内）。ダンジョンの命令でなければ None。"""
    t = (text or "").replace("\u3000", " ").strip()
    m = DG_RE.match(t)
    if not m:
        b = DG_BARE_RE.match(t)
        return ROLES[b.group(1)] if b and b.group(1) in ROLES else None
    return ROLES.get(m.group(1), "?")


JOB_WORDS = {"遺跡調査員": "遺跡調査員", "遺跡調査": "遺跡調査員", "遺跡": "遺跡調査員", "調査員": "遺跡調査員", "調査": "遺跡調査員"}
JOB_RE = re.compile(r"^[!！]\s*(?:職業|ジョブ)?\s*(\S+)\s*$")


def job_choice(text: str) -> str | None:
    """「！遺跡調査員」「！遺跡」「！調査員」「！職業　遺跡調査員」など（MUSE_TASK:041）。決まった言葉の時だけ職業の希望。それ以外は None。"""
    m = JOB_RE.match((text or "").replace("\u3000", " ").strip())
    return JOB_WORDS.get(m.group(1)) if m else None


def camera_target(text: str) -> str | None:
    """観戦の依頼の対象（許可した言葉か、それ以外は名前として 16 字まで）。それ以外の文は依頼として扱わない（042）。"""
    t = (text or "").replace("\u3000", " ").strip()
    m = CAM_RE.search(t)
    if not m:
        return None
    w = (m.group(1) or m.group(2) or "").strip().removeprefix("今の").removeprefix("現在の").strip()
    if not w or URLISH.search(w):
        return None
    return CAM_WORDS.get(w, "名前:" + clean_name(w)[:16])


class Chat:
    def __init__(self, out: Path, live_dir: Path, note=print):
        self.out, self.live_dir, self.note = Path(out), Path(live_dir), note
        kp = self.out / "chat_key"
        if not kp.exists():
            fd = os.open(kp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_hex(32))
        self.secret = kp.read_text().strip().encode()
        sp = self.out / "chat_seen.json"
        self.seen = json.loads(sp.read_text()) if sp.exists() else []
        self.chat_id, self.bid, self.turn = None, None, 0
        cp = self.out / "chat_class.json"
        self.cls_count = json.loads(cp.read_text()) if cp.exists() else {}
        from tools.comment_log import CommentLog
        self.log = CommentLog(self.out)                          # 全コメントのシーズン別記録（MUSE_TASK:022）

    def _get(self, path, **params):
        self.turn += 1
        headers = {}
        key = api_key()
        if self.turn % 2 == 0 or not key:                       # 交互に 2 つの枠を使う
            from tools.yt_start import token
            headers["Authorization"] = "Bearer " + token()
        else:
            params["key"] = key
        req = urllib.request.Request(API + path + "?" + urllib.parse.urlencode(params), headers=headers)
        return json.loads(urllib.request.urlopen(req, timeout=30).read())

    def _chat_id(self):
        bid = (self.out / "youtube_broadcast_id").read_text().strip()
        if bid != self.bid or not self.chat_id:
            items = self._get("videos", part="liveStreamingDetails", id=bid).get("items", [])
            self.chat_id = items[0].get("liveStreamingDetails", {}).get("activeLiveChatId") if items else None
            self.bid = bid
        return self.chat_id

    def author_key(self, channel_id: str) -> str:
        return hmac.new(self.secret, channel_id.encode(), hashlib.sha256).hexdigest()[:20]

    def poll(self) -> int:
        cid = self._chat_id()
        if not cid:
            return 0
        r = self._get("liveChat/messages", liveChatId=cid, part="snippet,authorDetails", maxResults=200)
        seen, n = set(self.seen), 0
        with open(self.live_dir / "viewer_requests.jsonl", "a", encoding="utf-8") as f:
            for m in r.get("items", []):
                if m["id"] in seen:
                    continue
                self.seen.append(m["id"])
                a, sn = m.get("authorDetails", {}), m.get("snippet", {})
                if sn.get("type") not in ("textMessageEvent", "superChatEvent", "superStickerEvent"):   # 配信者（持ち主）のコメントも参加できる（12/19 ユーザー指示）
                    continue
                self.last_msg = time.time()                      # 042: コメントが来た → しばらく短い間隔で読む
                key, name = self.author_key(a.get("channelId", "")), clean_name(a.get("displayName", ""))
                cls = G.classify(sn.get("displayMessage") or "")
                self.cls_count[cls] = self.cls_count.get(cls, 0) + 1
                text = sn.get("displayMessage") or ""
                if cls in ("注入", "荒らし"):
                    self._log(name, key, text, cls)                    # 指示の注入らしき文・荒らしは使わない（011。件数だけ記録・本文は残さない）
                    continue
                cam = camera_target(sn.get("displayMessage") or "")
                if cam:                                          # 観戦の依頼（042）: 誕生・転生・参戦は起こさない
                    with open(self.live_dir / "camera_requests.jsonl", "a", encoding="utf-8") as cf:
                        cf.write(json.dumps({"id": m["id"][-24:], "author": key, "name": name, "target": cam}, ensure_ascii=False) + "\n")
                    self._log(name, key, text, cls, "観戦")
                    continue
                vote = vote_choice(sn.get("displayMessage") or "")
                if vote:                                         # 視聴者投票（043-E）: 観戦先を選ぶだけ。誕生・転生・参戦は起こさない
                    with open(self.live_dir / "vote_requests.jsonl", "a", encoding="utf-8") as vf:
                        vf.write(json.dumps({"id": m["id"][-24:], "author": key, "target": vote}, ensure_ascii=False) + "\n")
                    self._log(name, key, text, cls, "投票")
                    continue
                self._log(name, key, text, cls)
                if cls in ("質問", "応援", "雑談"):              # ひまりの返事用（010 耳と目）: 本文は 80 字まで・直近 30 件だけ
                    self._inbox({"name": name, "author": key, "text": (sn.get("displayMessage") or "")[:80], "cls": cls, "wall": round(time.time(), 1)})
                role = dungeon_role(sn.get("displayMessage") or "")
                job = None if role else job_choice(sn.get("displayMessage") or "")
                f.write(json.dumps({"author": key, "name": name, **({"role": role} if role else {}), **({"job": job} if job else {})}, ensure_ascii=False) + "\n")
                n += 1
        self.seen = self.seen[-SEEN_MAX:]
        (self.out / "chat_seen.json").write_text(json.dumps(self.seen))
        (self.out / "chat_class.json").write_text(json.dumps(self.cls_count, ensure_ascii=False))
        return n

    def _log(self, name, key, text, cls, kind=None):
        try:
            self.log.record(name, key, text, cls, kind)
        except (OSError, ValueError) as ex:                     # 記録の失敗で参加の処理を止めない
            self.note(f"コメントの記録に失敗（{type(ex).__name__}）。続ける")

    def interval(self) -> float:
        """次に読むまでの秒数（042）。コメントが来てから 5 分は短く。1 日の回数が上限に近づいたら元の 40 秒。"""
        day = time.strftime("%Y-%m-%d")
        if getattr(self, "poll_day", None) != day:
            self.poll_day, self.polls = day, 0
        self.polls += 1
        active = time.time() - getattr(self, "last_msg", 0) < ACTIVE_FOR_S
        return POLL_ACTIVE_S if active and self.polls < POLL_DAY_MAX else POLL_S

    def _inbox(self, rec: dict):
        p = self.out / "himari" / "chat_inbox.jsonl"
        try:
            rows = p.read_text(encoding="utf-8").splitlines()[-29:] if p.exists() else []
            p.write_text("".join(r + "\n" for r in rows) + json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
        except OSError:
            pass

    def run(self, stop):
        while not stop.is_set():
            try:
                n = self.poll()
                if n:
                    self.note(f"チャット: 新しいコメント {n} 件を本体へ渡した")
            except urllib.error.HTTPError as ex:
                self.note(f"チャットの読み取りに失敗（HTTP {ex.code}）。続ける")
                if ex.code in (403, 404):
                    self.chat_id = None                          # 枠が替わった・チャットが閉じた: 次は探し直す
            except (OSError, ValueError, KeyError) as ex:
                self.note(f"チャットの読み取りに失敗（{type(ex).__name__}）。続ける")
            stop.wait(self.interval())
