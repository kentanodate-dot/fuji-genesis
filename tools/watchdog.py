"""録画の監視と自動復旧（GPT_REVIEW:014-LONGRUN P0）。隔離した試験・配信の前段で使う。127.0.0.1 だけ。

判定（Judge、外に触れない）: 次を合わせて見る。FPS だけ・画面の差分だけには頼らない。
- ページの心拍（観戦画面を ?hb=1 で開くと、描いた回数・描いた世界の seq・JS のメモリ・DOM の数をタイトルに出す）
- Chromium のデバッグ用の窓口（/json）でページがあるか、Chromium と FFmpeg のプロセスが生きているか
- 世界の新しさ（本体の state.json の seq と書かれた時刻）、ディスクの空き
状態:
- 正常: 描いた回数が増えていて、描いた seq が世界の seq に追いついている
- 正常な静止: 世界が進んでいない（一時停止・本体の停止）が、ページは描き続けている（何もしない）
- ページなし: 心拍が STALE_S 秒来ない（ページが落ちた・エラーの画面・Chromium が応答しない）
- 描画の停止: 心拍は来るが描いた回数が STALE_S 秒増えない
- 通信の停止: 世界は進んでいるのに、ページが描いた seq が DATA_LAG_S 秒変わらない
- 録画の停止: FFmpeg が止まった / Chromium の停止 / ディスクの空きが少ない
復旧（Recovery）: ページの読み直し → まだ悪ければ Chromium の起こし直し（録画は同じ画面を撮り続ける。FFmpeg が止まれば起こし直す）。
1 時間の回数に上限・待ち時間は倍々・上限を超えたら「復旧の失敗」を通知して自動の操作を止める（正常が 5 分続いたら戻す）。
通知は alerts.jsonl（管理画面が読む）。暫定の目標: 異常の検知 30 秒以内・正常な描画への復帰 60 秒以内。
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

STALE_S = 20.0          # 心拍・描いた回数がこの秒数変わらなければ異常
DATA_LAG_S = 30.0       # 世界が進んでいるのに描いた seq がこの秒数変わらなければ通信の停止
RETRY_S = 30.0          # 読み直しの後、まだ悪ければ Chromium を起こし直すまで
MAX_PER_HOUR = 6        # 1 時間の自動の復旧の上限
BACKOFF0 = 30.0         # 復旧の間の待ち時間（倍々・上限 600 秒）
HEALTHY_RESET_S = 300.0
DISK_WARN_GB = 5.0
DISK_STOP_GB = 1.0


def parse_title(title: str):
    """'hb|描いた回数|seq|JSのMB|DOM|ページの時刻' → dict。心拍でなければ None。"""
    if not title or not title.startswith("hb|"):
        return None
    try:
        _, drawn, seq, heap, nodes, t = title.split("|")[:6]
        return {"drawn": int(drawn), "seq": int(seq), "heap_mb": float(heap), "nodes": int(nodes), "page_t": int(t) / 1000}
    except ValueError:
        return None


class Judge:
    def __init__(self, clock=time.time, stale_s=STALE_S, data_lag_s=DATA_LAG_S):
        self.clock, self.stale_s, self.data_lag_s = clock, stale_s, data_lag_s
        self.last_hb_t = None          # 最後に心拍を受けた時刻
        self.last_drawn = None
        self.drawn_moved_t = None      # 描いた回数が最後に増えた時刻
        self.page_seq = None
        self.page_seq_t = None         # 描いた seq が最後に変わった時刻
        self.live_seq = None
        self.live_moved_t = None       # 世界の seq が最後に変わった時刻
        self.started = clock()

    def observe(self, hb, live_seq, chrome_alive=True, ffmpeg_alive=True, free_gb=99.0) -> dict:
        now = self.clock()
        if live_seq is not None and live_seq != self.live_seq:
            self.live_seq, self.live_moved_t = live_seq, now
        if hb is not None:
            self.last_hb_t = now
            if hb["drawn"] != self.last_drawn:
                self.last_drawn, self.drawn_moved_t = hb["drawn"], now
            if hb["seq"] != self.page_seq:
                self.page_seq, self.page_seq_t = hb["seq"], now
        base = self.started
        problems = []
        if free_gb < DISK_STOP_GB:
            problems.append("ディスクの空きが危険")
        elif free_gb < DISK_WARN_GB:
            problems.append("ディスクの空きが少ない")
        if not chrome_alive:
            problems.append("Chromium の停止")
        elif now - (self.last_hb_t or base) > self.stale_s:
            problems.append("ページなし")
        elif now - (self.drawn_moved_t or base) > self.stale_s:
            problems.append("描画の停止")
        else:
            world_moving = self.live_moved_t is not None and now - self.live_moved_t < self.data_lag_s
            behind = self.live_seq is not None and self.page_seq is not None and self.page_seq < self.live_seq
            if world_moving and behind and now - (self.page_seq_t or base) > self.data_lag_s:
                problems.append("通信の停止")
        if not ffmpeg_alive:
            problems.append("録画の停止")
        page = [p for p in problems if p in ("Chromium の停止", "ページなし", "描画の停止", "通信の停止")]
        static = not page and (self.live_moved_t is None or now - self.live_moved_t >= self.data_lag_s)
        return {"t": now, "problems": problems, "page_ok": not page, "state": page[0] if page else ("正常な静止" if static else "正常"),
                "since_good_s": round(now - max(self.drawn_moved_t or base, base), 1)}


class Recovery:
    """異常に応じて操作を選ぶ（上限・倍々の待ち時間・失敗の通知）。actions は reload/restart_chrome/restart_ffmpeg/stop_recording/alert。"""

    def __init__(self, actions, clock=time.time, max_per_hour=MAX_PER_HOUR, backoff0=BACKOFF0, retry_s=RETRY_S):
        self.a, self.clock = actions, clock
        self.max_per_hour, self.backoff0, self.retry_s = max_per_hour, backoff0, retry_s
        self.attempts: list[float] = []
        self.next_ok = 0.0
        self.backoff = backoff0
        self.last_action = None
        self.bad_since = None
        self.good_since = None
        self.gave_up = False
        self.events: list[dict] = []
        self.alerted: set[str] = set()
        self.last_t = 0.0

    def _log(self, kind, **kw):
        ev = {"t": round(self.clock(), 1), "kind": kind, **kw}
        self.events.append(ev)
        return ev

    def _alert(self, msg, key=None):
        if key and key in self.alerted:
            return
        if key:
            self.alerted.add(key)
        self.a.alert(msg)
        self._log("通知", msg=msg)

    def step(self, v: dict):
        now = self.clock()
        if "ディスクの空きが危険" in v["problems"]:
            self._alert("ディスクの空きが 1GB 未満。録画を止めた", "disk_stop")
            self.a.stop_recording()
        elif "ディスクの空きが少ない" in v["problems"]:
            self._alert("ディスクの空きが 5GB 未満", "disk_warn")
        if "録画の停止" in v["problems"] and "ディスクの空きが危険" not in v["problems"]:
            self._act("restart_ffmpeg", now, "録画の停止")
        if v["page_ok"]:
            if self.bad_since is not None:
                self._log("復帰", after_s=round(now - self.bad_since, 1), state=v["state"])
                self.bad_since = None
            self.good_since = self.good_since or now
            if now - self.good_since >= HEALTHY_RESET_S:
                self.backoff, self.gave_up, self.last_action = self.backoff0, False, None
                self.alerted.discard("gave_up")
            return
        self.good_since = None
        if self.bad_since is None:
            self.bad_since = now
            self._log("検知", state=v["state"], since_good_s=v["since_good_s"])
            self._alert(f"録画の画面の異常: {v['state']}")
        if self.gave_up:
            return
        if v["state"] == "Chromium の停止" or (self.last_action == "reload" and now - self.last_t >= self.retry_s):
            self._act("restart_chrome", now, v["state"])
        elif self.last_action is None or now - self.last_t >= self.retry_s:
            self._act("reload", now, v["state"])

    def _act(self, what, now, why):
        self.attempts = [t for t in self.attempts if now - t < 3600]
        if now < self.next_ok:
            return
        if len(self.attempts) >= self.max_per_hour:
            self.gave_up = True
            self._alert(f"自動の復旧に失敗（1 時間に {self.max_per_hour} 回を超えた）。人の確認が必要", "gave_up")
            return
        self.attempts.append(now)
        self.last_action, self.last_t = what, now
        ok = getattr(self.a, what)()
        self._log("操作", what=what, why=why, ok=bool(ok))
        if what != "reload":
            self.next_ok = now + self.backoff
            self.backoff = min(600.0, self.backoff * 2)


# ---------- 実際の Chromium・FFmpeg への操作（127.0.0.1 のデバッグ用の窓口） ----------
def cdp_pages(port: int, timeout=2.0):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=timeout) as r:
            return [t for t in json.loads(r.read()) if t.get("type") == "page"]
    except (OSError, ValueError):
        return None


def cdp_reload(port: int, url: str) -> bool:
    """新しいタブで開き直してから古いタブを閉じる（落ちたページも読み直せる）。"""
    old = cdp_pages(port) or []
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new?{urllib.parse.quote(url, safe=':/?=')}", method="PUT")   # & を含む URL（縦型）も切れないように
        urllib.request.urlopen(req, timeout=5).read()
        for t in old:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json/close/{t['id']}", timeout=5).read()
        return True
    except OSError:
        return False


def proc_mem(pids):
    """プロセスごとの RSS・PSS（MB）。"""
    out = []
    for pid in pids:
        try:
            roll = Path(f"/proc/{pid}/smaps_rollup").read_text()
            args = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        kv = {ln.split(":")[0]: int(ln.split()[1]) for ln in roll.splitlines()[1:] if ln.split()[1:2] and ln.split()[1].isdigit()}
        full = " ".join(args)                                  # Chromium は自分の引数を 1 つの文字列に書き換えるので、全体から探す
        kind = full.split("--type=", 1)[1].split()[0] if "--type=" in full else "browser"
        out.append({"pid": pid, "type": kind, "rss_mb": round(kv.get("Rss", 0) / 1024, 1), "pss_mb": round(kv.get("Pss", 0) / 1024, 1)})
    return out


def pids_matching(pattern: str):
    res = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                if pattern in (d / "cmdline").read_bytes().decode(errors="replace"):
                    res.append(int(d.name))
            except OSError:
                pass
    return res


def write_alert(path: Path, msg: str, source="録画の監視"):
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": round(time.time(), 1), "source": source, "msg": msg}, ensure_ascii=False) + "\n")
    except OSError:
        pass
