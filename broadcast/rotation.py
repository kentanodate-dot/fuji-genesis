"""YouTube の配信枠の自動分割（GPT_DECISION:014-YOUTUBE-ROTATION・014-YOUTUBE-TITLE）。今はモックでだけ動かす。

- 1 枠は 11 時間 55 分を目安（SLOT_S）。12 時間未満で必ず終える（HARD_S = 11 時間 59 分を過ぎたら、次の枠の準備ができていなくても終える）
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
                if b and b["status"] == "complete":
                    s["state"], s["end_wall"] = "終了", b.get("end") or s.get("end_wall") or self.clock()
                if b and b.get("start"):
                    s["start_wall"] = b["start"]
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
        order = {"created": 0, "testing": 1, "live": 2, "complete": 3}
        if b and order.get(b["status"], -1) >= order[status]:
            self.st["wait"].pop(what, None)
            return True
        return False

    def _new_slot(self, part):
        """枠を作る（同じ印の枠がすでにあれば、それを使う。落ちる前に作っていた枠を二重に作らない）。"""
        tag = self.tag(part)
        found = self._try(f"find:{part}", lambda: self.api.find(tag))
        if found is None:
            return None
        if found is not True and found:
            b = found[0]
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
                if self._ensure(s["bid"], "complete", f"complete:{s['part']}", urgent=True):
                    b = self._get(s["bid"])
                    s["state"], s["end_wall"] = "終了", (b or {}).get("end") or now
                    self._finalize(s)
                    self.notify(f"Part{s['part']:02d} の終了を確かめた（{round(s['end_wall'] - s['start_wall'])} 秒）")
            if s["state"] == "終了" and not s.get("final"):
                self._finalize(s)                           # タイトルの確定のやり直し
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
        if n["state"] == "準備済み" and self._ensure(n["bid"], "live", f"live:{n['part']}"):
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
            if seen is not None and seen is not True and msg in seen:
                a["chat"] = True
            elif seen is not None and self._try(f"chat:{cur['part']}", lambda: self.api.chat(cur["bid"], msg)):
                a["chat"] = True
        if url and not a["desc"]:
            if self._try(f"desc:{cur['part']}", lambda: self.api.update(cur["bid"], description=f"富士創世記のライブ配信。続き: {url}")):
                a["desc"] = True
        cur["announced"] = all(a.values())

    def _switch(self, cur, force=False):
        """次の枠を配信中にしてから、今の枠を終える。次の準備ができず 11 時間 59 分を過ぎたら、今の枠だけでも終える。
        終了は YouTube 側で確かめられた時だけ「終えた」とする。API が使えず終えられない時は、12 時間を超えるおそれを通知する（人の対応が必要）。"""
        nxt = self.st.get("next")
        if nxt and nxt["state"] == "準備済み" and self._ensure(nxt["bid"], "live", f"live:{nxt['part']}", urgent=True):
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
        if self._end(cur):
            self.notify(f"Part{cur['part']:02d} を 12 時間の手前で終えた（次の枠の準備ができなかった）。次の枠はやり直して始める")
            self.log.append({"t": self.clock(), "kind": "強制終了", "part": cur["part"]})
        elif "over12" not in self.st["alerted"]:
            self.st["alerted"].append("over12")
            self.notify(f"Part{cur['part']:02d} を終える操作が YouTube で失敗し続けている。12 時間を超えるおそれ（人の対応が必要）")

    def _end(self, cur) -> bool:
        """今の枠を終える。YouTube 側で終了を確かめた時だけ True（終了の時刻は YouTube 側の値）。失敗は確認待ちにして毎回やり直す。"""
        self._span_update(cur)
        if self._ensure(cur["bid"], "complete", f"complete:{cur['part']}", urgent=True):
            b = self._get(cur["bid"])
            cur["state"], cur["end_wall"] = "終了", (b or {}).get("end") or self.clock()
            self._finalize(cur)
            self.log.append({"t": self.clock(), "kind": "配信終了", "part": cur["part"], "length_s": round(cur["end_wall"] - cur["start_wall"]),
                             "title": cur["title"]})
            return True
        cur["state"] = "終了（確認待ち）"
        cur.setdefault("end_try_t", self.clock())
        return False
