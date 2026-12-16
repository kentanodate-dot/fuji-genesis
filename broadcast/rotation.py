"""YouTube の配信枠の自動分割（GPT_DECISION:014-YOUTUBE-ROTATION・014-YOUTUBE-TITLE）。今はモックでだけ動かす。

- 1 枠は 11 時間 55 分を目安（SLOT_S）。12 時間未満での終了を目指す（HARD_S = 11 時間 59 分を過ぎたら、次の枠の準備ができていなくても終える）。
  YouTube の API が使えない間は終えられないので 12 時間未満は保証できない: 期限の警告（11 時間 59 分・12 時間）・実際の超過・終了時刻不明を区別して通知する
- 終わる 15 分前に次の枠を作って配信の流れに結び付けておく（PREPARE_S）。5 分前に振り返りと次の枠の案内（ひまり・チャット・概要欄。ANNOUNCE_S）
- 切替: 次の枠を配信中にしてから、今の枠を終える。世界（本体）・保存・ひまりの実況の履歴は止めない。期の境と枠の境は別に管理する
- タイトル: 『【AI】自作世界ゲーム富士創世記 Part01｜創世0〜119年【シーズン１】』。Part は 2 桁以上、シーズンは全角の数字、
  年代は実際の世界の年。配信中は終わりの年が暫定（予定の長さからの見込み）で、終わった後に実際の年で確定する（未来の年を断定しない）。
  期をまたいだ枠は両方の期と年を出す（『…｜創世1190〜1210年【シーズン１】→創世0〜95年【シーズン２】』）
- 枠の ID・状態・始まりの時刻を rotation.json に原子的に保存し、再起動の時に YouTube と照合する（印 tag で探して重複の枠を作らない）
- API の時間切れ・割当量・認証の失効・切替の失敗: 待ち時間を倍々（30 秒〜10 分）にして続け、種類ごとに 1 回通知する
- ローカルの録画の分割と保存は別（録画の側。承認なく消さない）。YouTube のアーカイブができることは保証しない（状態を見るだけ）
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from broadcast.youtube import YouTubeError

SLOT_S = 11 * 3600 + 55 * 60
HARD_S = 11 * 3600 + 59 * 60
PREPARE_S = 15 * 60
ANNOUNCE_S = 5 * 60
BACKOFF0, BACKOFF_MAX = 30.0, 600.0
LIMIT_S = 12 * 3600                                  # YouTube の 1 枠の上限（これを超えたかを実際の開始・終了の時刻で判定する）
TITLE_EVERY_S = 3600.0    # 暫定のタイトルの更新の間隔（更新 1 回 50 単位。1 日 24 回で 1200）
YEAR_S = 360.0                                      # 現実 6 分 = ゲームの 1 年（1 期 120 時間 = 1200 年）
ZEN = str.maketrans("0123456789", "０１２３４５６７８９")
BASE = "【AI】自作世界ゲーム富士創世記"


def title(part: int, spans: list[dict]) -> str:
    """spans: [{season, y0, y1}]（期ごとの年の範囲）。期をまたぐ時は → でつなぐ。"""
    body = "→".join(f"創世{int(s['y0'])}〜{int(s['y1'])}年【シーズン{str(s['season']).translate(ZEN)}】" for s in spans)
    return f"{BASE} Part{part:02d}｜{body}"


class Rotation:
    def __init__(self, api, state_path: Path, world_fn, clock=time.time, notify=None, announce=None, run_id="run",
                 slot_s=SLOT_S, hard_s=HARD_S, prepare_s=PREPARE_S, announce_s=ANNOUNCE_S, stream_id="stream-main",
                 backoff0=BACKOFF0, backoff_max=BACKOFF_MAX):
        self.api, self.path, self.world_fn, self.clock = api, Path(state_path), world_fn, clock
        self.notify = notify or (lambda msg: None)          # 管理画面などへの通知
        self.announce = announce or (lambda text: None)     # ひまりの案内（振り返り・次の枠）
        self.run_id, self.stream_id = run_id, stream_id
        self.slot_s, self.hard_s, self.prepare_s, self.announce_s = slot_s, hard_s, prepare_s, announce_s
        self.backoff0, self.backoff_max = backoff0, backoff_max
        self.st = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {"slots": [], "next": None, "wait": {}, "alerted": []}
        self.log: list[dict] = []
        self._reconcile()

    # ---------- 保存と照合 ----------
    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.st, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def tag(self, part):
        return f"{self.run_id}-P{part:02d}"

    def cur(self):
        return next((s for s in reversed(self.st["slots"]) if s["state"] == "配信中"), None)

    def _reconcile(self):
        """再起動の時: 保存した枠（今の枠・次の枠・終了の確認待ち）を YouTube と照合する。開始・終了の時刻は YouTube 側の実際の値を使う。
        例: 次の枠を配信中にした直後に止まった（応答が届かなかった）→ 次の枠を配信中として扱い、前の枠は終了の確認へ"""
        nxt = self.st.get("next")
        if nxt and nxt.get("bid"):
            b = self._get(nxt["bid"])
            if b and b["status"] in ("live", "complete"):
                cur = self.cur()
                if cur is not None:
                    cur["state"] = "終了（確認待ち）"
                self._went_live(nxt, start=b.get("start"))
            elif b and b.get("stream") and nxt["state"] == "作成済み":
                nxt["state"] = "準備済み"
        for s in self.st["slots"]:
            if s["state"] in ("配信中", "終了（確認待ち）") and s.get("bid"):
                b = self._get(s["bid"])
                if b and b.get("start"):
                    s["start_wall"] = b["start"]
                if b and b["status"] == "complete":
                    self._confirmed(s)                       # 止まっている間に終わっていた: YouTube の終了の時刻で判定
        self.save()

    def _get(self, bid):
        try:
            return self.api.get(bid)
        except YouTubeError:
            return None

    # ---------- 世界の年 ----------
    def world(self):
        w = self.world_fn() or {}
        return {"season": int(w.get("season", 1)), "year": float(w.get("year", 0.0))}

    def _span_update(self, s):
        """枠の中の期ごとの年の範囲を、今の世界の年で伸ばす（期が替わったら新しい範囲）。"""
        w = self.world()
        sp = s["spans"]
        if not sp or sp[-1]["season"] != w["season"]:
            sp.append({"season": w["season"], "y0": w["year"], "y1": w["year"]})
        else:
            sp[-1]["y1"] = max(sp[-1]["y1"], w["year"])

    def _provisional(self, s):
        """配信中のタイトル: 終わりの年は予定の長さからの見込み（暫定）。"""
        sp = [dict(x) for x in s["spans"]]
        left = max(0.0, self.slot_s - (self.clock() - s["start_wall"]))
        sp[-1]["y1"] = sp[-1]["y1"] + left / YEAR_S
        return title(s["part"], sp)

    def _finalize(self, s):
        """終わった枠のタイトルを実際の年で確定する。更新が成功した時だけ確定（final）。失敗したら次の回にやり直す。"""
        s["title"] = title(s["part"], s["spans"])
        if self._try(f"final:{s['part']}", lambda: self.api.update(s["bid"], title=s["title"])):
            s["final"] = True
        else:
            s["final"] = False

    # ---------- API の呼び出し（待ち時間・通知） ----------
    def _try(self, what, fn, urgent=False):
        """urgent: 枠の終わりの後の終了・切替の操作。待ち時間を守らず毎回試す（12 時間を超えないため）。"""
        w = self.st["wait"].get(what)
        if w and self.clock() < w["until"] and not urgent:
            return None
        try:
            r = fn()
            self.st["wait"].pop(what, None)
            return r if r is not None else True
        except YouTubeError as ex:
            back = min(self.backoff_max, (w["back"] * 2) if w else self.backoff0)
            self.st["wait"][what] = {"until": self.clock() + back, "back": back, "kind": ex.kind}
            msg = {"timeout": "YouTube の API が時間切れ", "quota": "YouTube の API の割当量が足りない", "auth": "YouTube の認証が切れた（人の対応が必要）"}.get(
                ex.kind, "YouTube の API の失敗")
            key = f"{what.split(':')[0]}:{ex.kind}"
            if key not in self.st["alerted"]:
                self.st["alerted"].append(key)
                self.notify(f"{msg}（{what}）。{'すぐに' if urgent else f'{int(back)} 秒後に'}やり直す")
            self.log.append({"t": self.clock(), "kind": "失敗", "what": what, "error": ex.kind, "retry_s": 0 if urgent else back})
            self.save()
            return None

    def _ensure(self, bid, status, what, urgent=False):
        """状態の切替（live・complete）。失敗しても YouTube 側がもうその状態なら成功とみなす（応答が届かなかった場合）。"""
        if self._try(what, lambda: self.api.transition(bid, status), urgent=urgent):
            return True
        b = self._get(bid)
        if b and b["status"] == status:                  # その状態になっていれば成功（live を求めて complete なら成功ではない）
            self.st["wait"].pop(what, None)
            return True
        if b and status == "live" and b["status"] == "complete":
            return "ended"                                # 次の枠がもう終わっている: 配信中にしない（呼ぶ側で捨てて次の Part へ）
        return False

    def _new_slot(self, part):
        """枠を作る（同じ印の枠がすでにあれば、それを使う。落ちる前に作っていた枠を二重に作らない）。"""
        part = max(part, self.st.get("next_part", 1))
        tag = self.tag(part)
        found = self._try(f"find:{part}", lambda: self.api.find(tag))
        if found is None:
            return None
        if found is not True and found:
            b = next((x for x in found if x["status"] != "complete"), None)
            if b is None:                                # その Part の枠はもう終わっている: 使わず次の Part へ
                self.st["next_part"] = part + 1
                return self._new_slot(part + 1)
            return {"part": part, "bid": b["id"], "url": b["url"], "tag": tag, "state": "準備済み" if b.get("stream") else "作成済み",
                    "spans": [], "reused": True}
        w = self.world()
        t = title(part, [{"season": w["season"], "y0": w["year"], "y1": w["year"]}])
        bid = self._try(f"insert:{part}", lambda: self.api.insert(t, "富士創世記のライブ配信（AI が動かす世界）。", tag))
        if not bid or bid is True:
            found = self._try(f"find:{part}", lambda: self.api.find(tag))      # 作れたのに応答が届かなかった場合
            if found and found is not True:
                return self._new_slot(part)
            return None
        n = {"part": part, "bid": bid, "url": f"https://youtu.be/{bid}", "tag": tag, "state": "作成済み", "spans": []}
        self._bind(n)
        return n

    def _bind(self, n):
        """配信の流れに結び付ける（失敗したら作成済みのまま。次の回にやり直す）。"""
        if self._try(f"bind:{n['part']}", lambda: self.api.bind(n["bid"], self.stream_id)):
            n["state"] = "準備済み"
        else:
            b = self._get(n["bid"])
            if b and b.get("stream"):
                n["state"] = "準備済み"

    # ---------- 毎回（数秒ごと） ----------
    def step(self):
        now = self.clock()
        for s in self.st["slots"]:                          # 終了の確認待ち: 終えられるまで毎回試す（12 時間を超えないため）
            if s["state"] == "終了（確認待ち）":
                if self._ensure(s["bid"], "complete", f"complete:{s['part']}", urgent=True) is True:
                    self._confirmed(s)
                else:
                    self._deadline(s)                       # 期限の警告（11 時間 59 分・12 時間。それぞれ 1 回）
            if s["state"] == "終了" and not s.get("final"):
                self._finalize(s)                           # タイトルの確定のやり直し
            if s["state"] == "終了" and s.get("ann") and not all(s["ann"].values()):
                self._after_end_announce(s)                 # 切替の時に終わらなかった案内
        cur = self.cur()
        if cur is None:
            self._start_first()
            self.save()
            return
        self._span_update(cur)
        el = now - cur["start_wall"]
        nxt = self.st.get("next")
        if el >= self.slot_s - self.prepare_s:
            if nxt is None:
                n = self._new_slot(cur["part"] + 1)
                if n:
                    self.st["next"] = n
                    self.log.append({"t": now, "kind": "次の枠の準備", "part": n["part"], "state": n["state"]})
            elif nxt["state"] == "作成済み":
                self._bind(nxt)
        if el >= self.slot_s - self.announce_s:
            self._announce(cur)
        if el >= self.slot_s:
            self._switch(cur, force=el >= self.hard_s)
        elif self.clock() - cur.get("title_t", 0) >= TITLE_EVERY_S:   # 1 時間ごとに暫定のタイトルを更新（割当量を守る）
            if self._try("update:title", lambda: self.api.update(cur["bid"], title=self._provisional(cur))):
                cur["title_t"] = self.clock()
        self.save()

    def _start_first(self):
        last = max([s["part"] for s in self.st["slots"]] + [0])
        n = self.st.get("next")
        if n is None:
            n = self._new_slot(last + 1)
            if not n:
                return
            self.st["next"] = n
        if n["state"] == "作成済み":
            self._bind(n)                                    # 結び付けに失敗した枠もやり直す（止まったままにしない）
        if n["state"] == "準備済み":
            r = self._ensure(n["bid"], "live", f"live:{n['part']}")
            if r == "ended":
                self._discard_next(n)
            elif r:
                self._went_live(n, start=(self._get(n["bid"]) or {}).get("start"))

    def _went_live(self, n, start=None):
        n["state"], n["start_wall"] = "配信中", start or self.clock()
        w = self.world()
        n["spans"] = [{"season": w["season"], "y0": w["year"], "y1": w["year"]}]
        n["title"] = self._provisional(n)
        if self._try("update:title", lambda: self.api.update(n["bid"], title=n["title"])):
            n["title_t"] = self.clock()
        if n not in self.st["slots"]:
            self.st["slots"].append(n)
        self.st["next"] = None
        self.log.append({"t": self.clock(), "kind": "配信開始", "part": n["part"], "bid": n["bid"]})

    def _announce(self, cur):
        """振り返りと次の枠の案内。ひまり・チャット・概要欄は別々に、成功したものだけ済みにして、失敗したものは次の回にやり直す。
        チャットは書き込む前に一覧を見て、同じ案内がもう出ていれば書かない（応答が届かなかった時の二重の書き込みを防ぐ）。"""
        nxt = self.st.get("next")
        url = nxt["url"] if nxt and nxt["state"] == "準備済み" else None
        a = cur.setdefault("ann", {"himari": False, "chat": False, "desc": False})
        if not a["himari"]:
            look = "、".join(f"シーズン{x['season']}の創世{int(x['y0'])}年から{int(x['y1'])}年" for x in cur["spans"])
            self.announce(f"この配信はそろそろ区切ります。{look}まで見てくれてありがとう。" +
                          ("続きは次の配信で、世界はそのまま続きます。" if url else "次の配信の準備をしています。"))
            a["himari"] = True
            self.log.append({"t": self.clock(), "kind": "案内", "part": cur["part"], "next_url": url})
        if url and not a["chat"]:
            msg = f"続きはこちら: {url}"
            seen = self._try(f"chat_list:{cur['part']}", lambda: self.api.chat_list(cur["bid"]))
            if isinstance(seen, list) and msg in seen:
                a["chat"] = True
            elif isinstance(seen, list) and self._try(f"chat:{cur['part']}", lambda: self.api.chat(cur["bid"], msg)):
                a["chat"] = True                         # 一覧で確かめられない時（失敗・不明）は書かない
        if url and not a["desc"] and self._set_desc(cur, url):
            a["desc"] = True
        cur["announced"] = all(a.values())

    def _switch(self, cur, force=False):
        """次の枠を配信中にしてから、今の枠を終える。次の準備ができず 11 時間 59 分を過ぎたら、今の枠だけでも終える。
        終了は YouTube 側で確かめられた時だけ「終えた」とする。成功の通知は実際の長さが 12 時間未満の時だけ。"""
        nxt = self.st.get("next")
        if nxt and nxt["state"] == "準備済み":
            r = self._ensure(nxt["bid"], "live", f"live:{nxt['part']}", urgent=True)
            if r == "ended":
                self._discard_next(nxt)                      # もう終わっている枠は配信中にしない
            elif r:
                ended = self._end(cur)
                self._went_live(nxt, start=(self._get(nxt["bid"]) or {}).get("start"))
                if not ended:
                    self.notify(f"Part{cur['part']:02d} の終了をまだ確かめられない（次の枠は始まった）。終えるまで毎回やり直す")
                return
        if not force:
            return
        if cur.get("forced_t") is None:
            cur["forced_t"] = self.clock()
            self.log.append({"t": self.clock(), "kind": "強制終了の開始", "part": cur["part"]})
        if self._end(cur) and cur.get("length_s") is not None and cur["length_s"] < LIMIT_S:
            self.notify(f"Part{cur['part']:02d} を 12 時間の手前で終えた（実際の長さ {cur['length_s']} 秒・次の枠の準備ができなかった）。次の枠はやり直して始める")
            self.log.append({"t": self.clock(), "kind": "強制終了", "part": cur["part"], "length_s": cur["length_s"]})
        elif cur["state"] != "終了":
            self._deadline(cur)

    def _discard_next(self, n):
        self.st["next_part"] = n["part"] + 1
        self.st["next"] = None
        self.log.append({"t": self.clock(), "kind": "次の枠を捨てた（もう終わっていた）", "part": n["part"]})
        cur = self.cur()
        if cur is not None and cur.get("ann"):
            cur["ann"]["chat"] = cur["ann"]["desc"] = False    # 新しい次の枠で案内し直す

    def _deadline(self, s):
        """終了を確かめられないまま 11 時間 59 分・12 時間を過ぎた: それぞれ 1 回だけ警告（実際の長さは不明）。"""
        el = self.clock() - s["start_wall"]
        for limit, key, label in ((self.hard_s, "warn_hard", "終了の期限（11 時間 59 分）"), (LIMIT_S, "warn_12h", "12 時間")):
            if el >= limit and not s.get(key):
                s[key] = True
                self.notify(f"Part{s['part']:02d} は{label}を過ぎたが、YouTube 側の終了を確かめられない（終了期限の警告・実測は不明・12 時間を超えるおそれ・人の対応が必要）")
                self.log.append({"t": self.clock(), "kind": "期限の警告", "part": s["part"], "limit_s": limit})

    def _confirmed(self, s):
        """YouTube 側で終了を確かめた: 実際の開始・終了の時刻で長さを出し、12 時間未満（within）・超過（over）・不明（unknown）を区別する。
        終了の時刻が無い・開始より前などおかしい時は不明（推測で埋めない）。"""
        b = self._get(s["bid"]) or {}
        s["state"] = "終了"
        if b.get("start"):
            s["start_wall"] = b["start"]
        end = b.get("end")
        if end is None or end < s["start_wall"]:
            s.pop("end_wall", None)
            s["length_s"], s["duration_status"] = None, "unknown"
            self.notify(f"Part{s['part']:02d} の終了は確かめたが、終了時刻不明（実際の長さは分からない）")
        else:
            s["end_wall"] = end
            s["length_s"] = round(end - s["start_wall"])
            s["duration_status"] = "over" if s["length_s"] >= LIMIT_S else "within"
            if s["duration_status"] == "over":
                self.notify(f"Part{s['part']:02d} は 12 時間を超えた（実測 {s['length_s']} 秒）。アーカイブを確かめる必要がある")
            elif s.get("warn_hard") or s.get("end_try_t"):
                self.notify(f"Part{s['part']:02d} の終了を確かめた（実測 {s['length_s']} 秒・12 時間未満）")
        self._finalize(s)
        self.log.append({"t": self.clock(), "kind": "配信終了", "part": s["part"], "length_s": s["length_s"], "status": s["duration_status"],
                         "title": s["title"]})

    def _set_desc(self, s, url):
        """概要欄に次の枠の URL。今の概要欄を見て、もう同じなら書かない（応答が届かなかった時の二重の更新を防ぐ）。"""
        want = f"富士創世記のライブ配信。続き: {url}"
        cur = self._try(f"get:desc:{s['part']}", lambda: self.api.get(s["bid"]))
        if not isinstance(cur, dict):
            return False
        if cur.get("description") == want:
            return True
        return bool(self._try(f"desc:{s['part']}", lambda: self.api.update(s["bid"], description=want)))

    def _after_end_announce(self, s):
        """切替の時に終わらなかった案内: 概要欄は終わった後も直せるのでやり直す。チャットは終わった枠には書けないので「不能」として通知。"""
        a = s["ann"]
        nxt = next((x for x in self.st["slots"] if x["part"] > s["part"]), None)
        if not a["desc"] and nxt and self._set_desc(s, nxt["url"]):
            a["desc"] = True
        if not a["chat"]:
            a["chat"] = "不能"
            self.notify(f"Part{s['part']:02d} のチャットの案内は、枠が終わったので書けなかった（概要欄で案内）")

    def _end(self, cur) -> bool:
        """今の枠を終える。YouTube 側で終了を確かめた時だけ True（時刻は YouTube 側の値）。失敗は確認待ちにして毎回やり直す。"""
        self._span_update(cur)
        if self._ensure(cur["bid"], "complete", f"complete:{cur['part']}", urgent=True) is True:
            self._confirmed(cur)
            return True
        cur["state"] = "終了（確認待ち）"
        cur.setdefault("end_try_t", self.clock())
        return False
