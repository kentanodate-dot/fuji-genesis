"""YouTube の配信枠の自動分割（GPT_DECISION:014-YOUTUBE-ROTATION・014-YOUTUBE-TITLE）。今はモックでだけ動かす。

- 1 枠は 11 時間 55 分を目安（SLOT_S）。12 時間未満での終了を目指す（HARD_S = 11 時間 59 分を過ぎたら、次の枠の準備ができていなくても終える）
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
                    self._confirmed(s, b)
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
        s["final"] = bool(self._try(f"final:{s['part']}", lambda: self.api.update(s["bid"], title=s["title"])))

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
            if what.startswith(("complete:", "get:")):
                pending = next((s for s in self.st["slots"] if s["state"] == "終了（確認待ち）"
                                and str(s["part"]) == what.split(":")[1]), None)
                if pending:
                    left = pending["start_wall"] + self.hard_s - self.clock()
                    back = min(back, left if left > 0 else self.backoff0)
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
        part = max(part, self.st.get("next_part", 1))
        tag = self.tag(part)
        found = self._try(f"find:{part}", lambda: self.api.find(tag))
        if not isinstance(found, list):
            return None
        if found:
            b = next((item for item in found if item["status"] != "complete"), None)
            if b is None:
                self.st["next_part"] = part + 1
                self.save()
                return None
            return {"part": part, "bid": b["id"], "url": b["url"], "tag": tag, "state": "準備済み" if b.get("stream") else "作成済み", "spans": [], "reused": True}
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
            if s["state"] == "終了" and s.get("final") is False:
                self._finalize(s)
                self.save()
            if s["state"] == "終了（確認待ち）":
                s.pop("end_wall", None)  # 旧版が保存した試行時刻は実測値に使わない
                self._check_end(s, retry=True)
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
        if el >= self.slot_s - self.announce_s and not (cur.get("desc_done") and cur.get("chat_done")):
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
        if n["state"] == "作成済み" and self._try(f"bind:{n['part']}", lambda: self.api.bind(n["bid"], self.stream_id)):
            n["state"] = "準備済み"
        if n["state"] == "準備済み" and self._activate(n):
            self._went_live(n)
        self.save()

    def _activate(self, n):
        key = f"live:{n['part']}"
        if self.clock() < self.st["wait"].get(key, {}).get("until", 0):
            return False
        b = self._try(f"get:{n['part']}", lambda: self.api.get(n["bid"]))
        if not isinstance(b, dict):
            return False
        if b["status"] == "complete":
            self._discard_next(n)
            return False
        if b["status"] == "live":
            n["start_wall"] = b.get("start")
            self.st["wait"].pop(key, None)
            return True
        if self._try(key, lambda: self.api.transition(n["bid"], "live")):
            n["start_wall"] = self.clock()
            return True
        return False

    def _discard_next(self, n):
        self.st["next_part"] = n["part"] + 1
        self.st["next"] = None
        cur = self.cur()
        if cur:
            cur["chat_done"] = cur["desc_done"] = False
        self.save()

    def _went_live(self, n):
        n["state"] = "配信中"
        if n.get("start_wall") is None:
            n["start_wall"] = self.clock()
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
        if url:
            b = self._try(f"get:{nxt['part']}", lambda: self.api.get(nxt["bid"]))
            if not isinstance(b, dict):
                url = None
            elif b["status"] == "complete":
                self._discard_next(nxt)
                url = None
        sp = cur["spans"]
        look = "、".join(f"シーズン{x['season']}の創世{int(x['y0'])}年から{int(x['y1'])}年" for x in sp)
        text = f"この配信はそろそろ区切ります。{look}まで見てくれてありがとう。" + ("続きは次の配信で、世界はそのまま続きます。" if url else "次の配信の準備をしています。")
        part = cur["part"]
        if not cur.get("announced"):
            self.announce(text)
            cur["announced"] = True
            self.log.append({"t": self.clock(), "kind": "案内", "part": part, "next_url": url})
            self.save()
        if not url:
            return
        text = f"続きはこちら: {url}"
        desc = f"富士創世記のライブ配信。続き: {url}"

        def chat():
            # 応答消失・保存前の中断にも対応。照合できない場合は投稿しない。
            found = self.api.has_chat(cur["bid"], text)
            if found is False:
                self.api.chat(cur["bid"], text)
                return True
            return found is True

        def update():
            current = self.api.get(cur["bid"])
            if not current or current["status"] != "live":
                return False
            if current["description"] != desc:
                self.api.update(cur["bid"], description=desc)
            return True

        for field, key, send in (("chat_done", "chat", chat), ("desc_done", "update:desc", update)):
            if not cur.get(field) and self._try(f"{key}:{part}", send):
                cur[field] = True
                self.save()

    def _switch(self, cur, force=False):
        """次の枠を配信中にしてから、今の枠を終える。次の準備ができず 11 時間 59 分を過ぎたら、今の枠だけでも終える（失敗時は照合を続ける）。"""
        nxt = self.st.get("next")
        if nxt and nxt["state"] == "準備済み":
            if not self._activate(nxt):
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
        if cur.get("duration_status") == "within":
            self.notify(f"Part{cur['part']:02d} を 12 時間の手前で終えた（次の枠の準備ができなかった）")
            self.log.append({"t": self.clock(), "kind": "強制終了", "part": cur["part"]})
        self.save()

    def _end(self, cur):
        self._span_update(cur)
        cur["state"] = "終了（確認待ち）"
        if self._try(f"complete:{cur['part']}", lambda: self.api.transition(cur["bid"], "complete")):
            self._check_end(cur)
        else:
            self.notify(f"Part{cur['part']:02d} の終了操作に失敗。照合を続けます")
            self._deadline(cur)
            self.save()

    def _deadline(self, s):
        elapsed = self.clock() - s["start_wall"]
        for limit, key, label in ((self.hard_s, "hard", "終了期限"), (43200, "limit", "12 時間")):
            if elapsed >= limit and not s.get(key + "_warned"):
                s[key + "_warned"] = True
                self.notify(f"Part{s['part']:02d} は{label}に到達、終了未確認（実測時間不明）")
                self.log.append({"t": self.clock(), "kind": "期限警告", "part": s["part"], "threshold_s": limit})
                self.save()

    def _check_end(self, s, retry=False):
        part = s["part"]
        if retry and self.clock() < self.st["wait"].get(f"complete:{part}", {}).get("until", 0):
            self._deadline(s)
            return
        b = self._try(f"get:{part}", lambda: self.api.get(s["bid"]))
        if isinstance(b, dict):
            if b["status"] == "complete":
                self._confirmed(s, b)
                return
            if retry and b["status"] == "live":
                self._deadline(s)
                self._span_update(s)
                if self._try(f"complete:{part}", lambda: self.api.transition(s["bid"], "complete")):
                    return self._check_end(s)
        self._deadline(s)

    def _confirmed(self, s, b):
        s["state"] = "終了"
        self.st["wait"].pop(f"complete:{s['part']}", None)
        end = b.get("end")
        length = None
        if end is None or b.get("start") is None or end < b["start"]:
            s.pop("end_wall", None)
            s["duration_status"] = "unknown"
            self.notify(f"Part{s['part']:02d} は終了確認済み、開始または終了時刻不明")
        else:
            s["end_wall"] = end
            if b.get("start") is not None:
                s["start_wall"] = b["start"]
            length = end - s["start_wall"]
            s["duration_status"] = "over" if length >= 43200 else "within"
            if length >= 43200:
                self.notify(f"Part{s['part']:02d} は実測 {length} 秒（12 時間以上）")
        self._finalize(s)
        self.log.append({"t": self.clock(), "kind": "配信終了", "part": s["part"], "length_s": length,
                         "duration_status": s["duration_status"], "title": s["title"]})
        self.save()
