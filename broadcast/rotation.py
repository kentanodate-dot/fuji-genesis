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
        """再起動の時: 保存した枠の状態を YouTube と照合する（落ちる前に切り替わっていた・終わっていた場合に合わせる）。"""
        for s in self.st["slots"]:
            if s["state"] in ("配信中", "準備済み") and s.get("bid"):
                try:
                    b = self.api.get(s["bid"])
                except YouTubeError:
                    continue
                if b and b["status"] == "complete" and s["state"] == "配信中":
                    s["state"], s["end_wall"] = "終了", b.get("end") or self.clock()
                    self._finalize(s)
                elif b and b["status"] == "live" and s["state"] == "準備済み":
                    s["state"], s["start_wall"] = "配信中", b.get("start") or self.clock()
                    self.st["next"] = None
        self.save()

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
        s["title"] = title(s["part"], s["spans"])          # 終わった後に実際の年で確定
        s["final"] = True
        self._try("update", lambda: self.api.update(s["bid"], title=s["title"]))

    # ---------- API の呼び出し（待ち時間・通知） ----------
    def _try(self, what, fn):
        w = self.st["wait"].get(what)
        if w and self.clock() < w["until"]:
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
            key = f"{what}:{ex.kind}"
            if key not in self.st["alerted"]:
                self.st["alerted"].append(key)
                self.notify(f"{msg}（{what}）。{int(back)} 秒後にやり直す")
            self.log.append({"t": self.clock(), "kind": "失敗", "what": what, "error": ex.kind, "retry_s": back})
            self.save()
            return None

    def _new_slot(self, part):
        """枠を作る（同じ印の枠がすでにあれば、それを使う。落ちる前に作っていた枠を二重に作らない）。"""
        tag = self.tag(part)
        found = self._try(f"find:{part}", lambda: self.api.find(tag))
        if found is None:
            return None
        if found is not True and found:
            b = found[0]
            return {"part": part, "bid": b["id"], "url": b["url"], "tag": tag, "state": "準備済み", "spans": [], "reused": True}
        w = self.world()
        sp = [{"season": w["season"], "y0": w["year"], "y1": w["year"]}]
        t = title(part, sp)
        bid = self._try(f"insert:{part}", lambda: self.api.insert(t, "富士創世記のライブ配信（AI が動かす世界）。", tag))
        if not bid or bid is True:
            return None
        url = f"https://youtu.be/{bid}"
        if not self._try(f"bind:{part}", lambda: self.api.bind(bid, self.stream_id)):
            return {"part": part, "bid": bid, "url": url, "tag": tag, "state": "作成済み", "spans": []}
        return {"part": part, "bid": bid, "url": url, "tag": tag, "state": "準備済み", "spans": []}

    # ---------- 毎回（数秒ごと） ----------
    def step(self):
        now = self.clock()
        for s in self.st["slots"]:                          # 終了の操作が失敗した枠: もう一度終える（YouTube 側を確かめてから）
            if s["state"] == "終了（確認待ち）":
                b = self._try(f"get:{s['part']}", lambda s=s: self.api.get(s["bid"]))
                if b and b is not True and b["status"] == "complete":
                    s["state"] = "終了"
                    self._finalize(s)
                elif b and b is not True and self._try(f"complete:{s['part']}", lambda s=s: self.api.transition(s["bid"], "complete")):
                    s["state"] = "終了"
                    self._finalize(s)
        cur = self.cur()
        if cur is None:
            return self._start_first()
        self._span_update(cur)
        el = now - cur["start_wall"]
        nxt = self.st.get("next")
        if el >= self.slot_s - self.prepare_s and (nxt is None or nxt["state"] == "作成済み"):
            if nxt is not None and nxt["state"] == "作成済み":
                if self._try(f"bind:{nxt['part']}", lambda: self.api.bind(nxt["bid"], self.stream_id)):
                    nxt["state"] = "準備済み"
            else:
                n = self._new_slot(cur["part"] + 1)
                if n:
                    self.st["next"] = n
                    self.log.append({"t": now, "kind": "次の枠の準備", "part": n["part"], "state": n["state"]})
            self.save()
        if el >= self.slot_s - self.announce_s and not cur.get("announced"):
            self._announce(cur)
        if el >= self.slot_s:
            self._switch(cur, force=el >= self.hard_s)
        elif self.clock() - cur.get("title_t", 0) >= TITLE_EVERY_S:   # 1 時間ごとに暫定のタイトルを更新（割当量を守る）
            if self._try("update:title", lambda: self.api.update(cur["bid"], title=self._provisional(cur))):
                cur["title_t"] = self.clock()
            self.save()

    def _start_first(self):
        last = self.st["slots"][-1]["part"] if self.st["slots"] else 0
        n = self.st.get("next") or self._new_slot(last + 1)
        if not n:
            return
        self.st["next"] = n
        if n["state"] == "準備済み" and self._try(f"live:{n['part']}", lambda: self.api.transition(n["bid"], "live")):
            self._went_live(n)
        self.save()

    def _went_live(self, n):
        n["state"], n["start_wall"] = "配信中", self.clock()
        w = self.world()
        n["spans"] = [{"season": w["season"], "y0": w["year"], "y1": w["year"]}]
        n["title"] = self._provisional(n)
        self._try("update:title", lambda: self.api.update(n["bid"], title=n["title"]))
        self.st["slots"].append(n)
        self.st["next"] = None
        self.log.append({"t": self.clock(), "kind": "配信開始", "part": n["part"], "bid": n["bid"]})

    def _announce(self, cur):
        nxt = self.st.get("next")
        url = nxt["url"] if nxt and nxt["state"] == "準備済み" else None
        sp = cur["spans"]
        look = "、".join(f"シーズン{x['season']}の創世{int(x['y0'])}年から{int(x['y1'])}年" for x in sp)
        text = f"この配信はそろそろ区切ります。{look}まで見てくれてありがとう。" + ("続きは次の配信で、世界はそのまま続きます。" if url else "次の配信の準備をしています。")
        self.announce(text)                                  # ひまりが話す（振り返り）
        if url:
            self._try("chat", lambda: self.api.chat(cur["bid"], f"続きはこちら: {url}"))
            self._try("update:desc", lambda: self.api.update(cur["bid"], description=f"富士創世記のライブ配信。続き: {url}"))
        cur["announced"] = True
        self.log.append({"t": self.clock(), "kind": "案内", "part": cur["part"], "next_url": url})
        self.save()

    def _switch(self, cur, force=False):
        """次の枠を配信中にしてから、今の枠を終える。次の準備ができず 11 時間 59 分を過ぎたら、今の枠だけでも終える（12 時間を超えない）。"""
        nxt = self.st.get("next")
        if nxt and nxt["state"] == "準備済み":
            if not self._try(f"live:{nxt['part']}", lambda: self.api.transition(nxt["bid"], "live")):
                if not force:
                    return
            else:
                self._end(cur)
                self._went_live(nxt)
                self.save()
                return
        if not force:
            return
        self._end(cur)
        self.notify(f"Part{cur['part']:02d} を 12 時間の手前で終えた（次の枠の準備ができなかった）。次の枠はやり直して始める")
        self.log.append({"t": self.clock(), "kind": "強制終了", "part": cur["part"]})
        self.save()

    def _end(self, cur):
        self._span_update(cur)
        if self._try(f"complete:{cur['part']}", lambda: self.api.transition(cur["bid"], "complete")):
            cur["state"], cur["end_wall"] = "終了", self.clock()
            self._finalize(cur)
            self.log.append({"t": self.clock(), "kind": "配信終了", "part": cur["part"], "length_s": round(cur["end_wall"] - cur["start_wall"]),
                             "title": cur["title"]})
        else:
            cur["state"], cur["end_wall"] = "終了（確認待ち）", self.clock()   # 終了の操作が失敗: 照合でもう一度確かめる
            self.notify(f"Part{cur['part']:02d} の終了の操作が失敗。YouTube 側の状態を確かめる必要がある")
