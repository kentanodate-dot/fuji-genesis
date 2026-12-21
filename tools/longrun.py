"""統合の長時間試験の監督（GPT_TASK:013-5・014。隔離した作業コピーで動かす。VPS のサービス・配信・公開には触れない）。

同時に動かすもの（どれも 127.0.0.1・ファイルだけ）:
- 本体（sim.live、実時間）… 落ちたら --resume で自動で再開（障害注入: 決めた時刻に SIGKILL）
- 観戦画面のサーバーと録画（Xvfb＋Chromium＋FFmpeg、720p30、10 分ごとに区切り、最近の 3 本と 1 時間ごとの静止画を残す）
- 録画の監視と自動復旧（tools/watchdog.py、5 秒ごと。ページの心拍・Chromium・FFmpeg・世界の新しさ・ディスク）
- 博物館の同期（30 分ごと）・ひまり（モック。時計をずらして月跨ぎ）
- 監視の記録（60 秒ごと）→ metrics.jsonl（本体・Chromium のプロセスごとの RSS/PSS・JS のメモリ・DOM・システムのメモリ・
  ディスク・状態の新しさ・事件の重複と欠落・録画・監視の状態）
障害注入（意図したもの）は kills / page_crashes に記録し、予期しない停止（restarts・監視の検知）と分けて数える。
  .venv/bin/python -m tools.longrun --checkpoint /tmp/fg_s1_119h.pkl.gz --out /tmp/fg_long --hours 24
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from broadcast import rotation as RT
from broadcast.youtube import MockYouTube
from tools import watchdog as WD

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
CHROME = sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome"))
SEG_S = 600
WATCH_S = 5


def ps(pid):
    try:
        out = subprocess.run(["ps", "-o", "%cpu=,rss=", "-p", str(pid)], capture_output=True, text=True).stdout.split()
        return float(out[0]), int(out[1]) // 1024
    except (IndexError, ValueError):
        return None, None


def tree_cpu(pattern):
    out = subprocess.run(["ps", "-eo", "%cpu=,rss=,args="], capture_output=True, text=True).stdout.splitlines()
    c = r = 0.0
    for ln in out:
        if pattern in ln and "grep" not in ln:
            a = ln.split(None, 2)
            c += float(a[0]); r += int(a[1]) / 1024
    return round(c, 1), round(r)


def mem_avail_mb():
    for ln in Path("/proc/meminfo").read_text().splitlines():
        if ln.startswith("MemAvailable"):
            return int(ln.split()[1]) // 1024
    return None


class Run:
    def __init__(self, a):
        self.a = a
        self.out = Path(a.out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.live_dir = self.out / "live" / f"seed{a.seed}"
        self.procs: dict[str, subprocess.Popen] = {}
        self.t0 = time.time()
        self.kills, self.page_crashes = [], []
        self.restarts = 0
        self.disp, self.port, self.dbg = a.display, a.port, a.debug_port
        self.url = f"http://127.0.0.1:{self.port}/?hb=1"
        self.log = open(self.out / "longrun.log", "a", encoding="utf-8")
        self.alerts = self.out / "alerts.jsonl"
        self.recording = True
        self.judge = WD.Judge()
        self.rec = WD.Recovery(self)
        self.last_view = None
        self.last_hb = None
        self.rot = None                                    # YouTube の配信枠の分割（モック。run の中で作る）

    def progress(self, finished=False, code=None):
        """隔離試験の監督だけの観測時刻。工程の終了と受入合格は別判定。"""
        if not getattr(self.a, "trial_progress", False):
            return
        now = int(time.time())
        row = dict(start=int(self.t0), last=now)
        if hasattr(self, "deadline"):
            row["deadline"] = self.deadline
        if finished:
            row.update(end=now, result="OK" if code == 0 else "ERROR")
        path = self.out / "progress.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"progress_v1": {"at": now, "rows": {"soak": row}}}))
        tmp.replace(path)

    def note(self, msg):
        try:
            self.log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
            self.log.flush()
        except OSError:
            pass                                                           # 書けなくても監督は止めない

    def start(self, name, cmd, **kw):
        self.procs[name] = subprocess.Popen(cmd, cwd=ROOT, stdout=open(self.out / f"{name}.out", "a"), stderr=subprocess.STDOUT,
                                            start_new_session=True, **kw)
        self.note(f"起動 {name} pid={self.procs[name].pid}")

    def stop(self, name):
        p = self.procs.get(name)
        if p is None:
            return
        if (name == "live" or name.startswith("ffmpeg")) and p.poll() is None:
            p.send_signal(signal.SIGINT if name.startswith("ffmpeg") else signal.SIGTERM)
            try:
                p.wait(timeout=30)
                return
            except subprocess.TimeoutExpired:
                self.note(f"{name} 停止期限超過")
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass

    def alive(self, name):
        p = self.procs.get(name)
        return p is not None and p.poll() is None

    def start_live(self, resume=False):
        if resume:
            cmd = [PY, "-m", "sim.live", "--seed", str(self.a.seed), "--out", str(self.out / "live"), "--resume", str(self.live_dir / "state.pkl.gz")]
        else:
            cmd = [PY, "-m", "sim.live", "--seed", str(self.a.seed), "--out", str(self.out / "live"), "--from-checkpoint", self.a.checkpoint]
        self.start("live", cmd)

    # ---------- 録画（Xvfb・Chromium・FFmpeg） ----------
    def start_xvfb(self):
        self.procs["xvfb"] = subprocess.Popen(["Xvfb", self.disp, "-screen", "0", "1280x720x24", "-nolisten", "tcp"], stdout=subprocess.DEVNULL,
                                              stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(1)

    def start_chrome(self):
        env = {**os.environ, "DISPLAY": self.disp}
        self.start("chrome", [self.a.chrome or str(CHROME[-1]), "--no-sandbox", "--kiosk", "--window-size=1280,720", "--window-position=0,0",
                              f"--user-data-dir={self.out / 'chrome'}", "--disable-dev-shm-usage", "--no-first-run", "--enable-unsafe-swiftshader",
                              "--test-type", "--disable-infobars", "--lang=ja", "--disable-translate", "--disable-features=Translate,TranslateUI",
                              f"--remote-debugging-port={self.dbg}", "--remote-debugging-address=127.0.0.1", self.url], env=env)

    def start_ffmpeg(self):
        rec = self.out / "rec"
        rec.mkdir(exist_ok=True)
        nums = [int(p.stem.split("_")[1]) for p in rec.glob("seg_*.*") if p.stem.split("_")[1].isdigit()]
        start = max(nums) + 1 if nums else 0                               # 起こし直しても番号を上書きしない
        self.start("ffmpeg", ["ffmpeg", "-v", "error", "-y", "-f", "x11grab", "-draw_mouse", "0", "-framerate", "30", "-video_size", "1280x720",
                              "-i", self.disp, "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30", "-f", "segment",
                              "-segment_time", str(SEG_S), "-segment_start_number", str(start), "-reset_timestamps", "1", str(rec / "seg_%04d.mp4")])

    # 復旧の操作（watchdog.Recovery から呼ばれる）
    def reload(self):
        ok = WD.cdp_reload(self.dbg, self.url)
        self.note(f"監視: ページを読み直した（{'成功' if ok else '失敗'}）")
        return ok

    def restart_chrome(self):
        self.stop("chrome")
        self.start_chrome()
        self.note("監視: Chromium を起こし直した")
        return True

    def restart_ffmpeg(self):
        if not self.recording:
            return False
        self.stop("ffmpeg")
        self.start_ffmpeg()
        self.note("監視: 録画（FFmpeg）を起こし直した")
        return True

    def stop_recording(self):
        if self.recording:
            self.recording = False
            self.stop("ffmpeg")
            self.note("監視: ディスクの空きが危険なので録画を止めた")
        return True

    def alert(self, msg):
        WD.write_alert(self.alerts, msg)
        self.note(f"通知: {msg}")

    def free_gb(self):
        if self.a.fake_free_gb is not None:
            return self.a.fake_free_gb
        st = os.statvfs(str(self.out))
        return st.f_bavail * st.f_frsize / 1e9

    def watch(self):
        """5 秒ごと: 心拍・プロセス・世界の新しさ・ディスクを見て、必要なら復旧する。"""
        pages = WD.cdp_pages(self.dbg, timeout=2.0)
        hb = None
        for t in pages or []:
            hb = WD.parse_title(t.get("title", "")) or hb
        self.last_hb = hb or self.last_hb
        live_seq = None
        try:
            live_seq = json.loads((self.live_dir / "state.json").read_text(encoding="utf-8"))["seq"]
        except (OSError, ValueError, KeyError):
            pass
        v = self.judge.observe(hb, live_seq, chrome_alive=self.alive("chrome"), ffmpeg_alive=self.alive("ffmpeg") or not self.recording,
                               free_gb=self.free_gb())
        n0 = len(self.rec.events)
        self.rec.step(v)
        self.last_view = v
        for ev in self.rec.events[n0:]:
            try:
                with open(self.out / "watchdog.jsonl", "a", encoding="utf-8") as f:
                    f.write(json.dumps({**ev, "wall": time.strftime("%Y-%m-%d %H:%M:%S"), "intended": self.intended(ev["t"])}, ensure_ascii=False) + "\n")
            except OSError:
                pass

    def world_now(self):
        try:
            s = json.loads((self.live_dir / "state.json").read_text(encoding="utf-8"))
            return {"season": s["season"], "year": s["year"]}
        except (OSError, ValueError, KeyError):
            return None

    def start_rotation(self):
        """YouTube の配信枠の分割（モック）。案内はひまりの受け口に、通知は alerts.jsonl に。"""
        inbox = self.out / "himari" / "himari_inbox.jsonl"
        inbox.parent.mkdir(parents=True, exist_ok=True)

        def announce(text):
            with open(inbox, "a", encoding="utf-8") as f:
                f.write(json.dumps({"key": f"rot-{self.rot.cur()['part']}", "text": text}, ensure_ascii=False) + "\n")
        identity = self.out / "rotation_id"
        if not identity.exists():
            identity.write_text(f"longrun-{int(self.t0)}")
        self.rot = RT.Rotation(MockYouTube(self.out / "youtube_mock.json"), self.out / "rotation.json", self.world_now,
                               notify=lambda m: (WD.write_alert(self.alerts, m, source="配信の分割"), self.note(f"通知: {m}")),
                               announce=announce, run_id=identity.read_text(), slot_s=self.a.slot_h * 3600,
                               hard_s=min(RT.HARD_S, self.a.slot_h * 3600 + 240),
                               prepare_s=min(RT.PREPARE_S, self.a.slot_h * 3600 * 0.3), announce_s=min(RT.ANNOUNCE_S, self.a.slot_h * 3600 * 0.15))

    def intended(self, t):
        """意図した障害注入（本体の SIGKILL・ページの強制終了）の直後 120 秒の出来事か。"""
        return any(0 <= t - (self.t0 + k) <= 120 for k in self.kills + self.page_crashes)

    def crash_page(self):
        """意図した障害注入: 描画しているプロセス（renderer）を強制終了する。"""
        for pid in WD.pids_matching(str(self.out / "chrome")):
            try:
                if "--type=renderer" in Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace"):
                    os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self.page_crashes.append(round(time.time() - self.t0))
        self.note("障害注入: ページ（renderer）を強制終了")

    # ---------- 記録 ----------
    def segments(self):
        """区切った録画のフレーム数（fps）と大きさを、裏の ffprobe で測る（監視を止めない）。1 時間ごとに静止画、最近の 3 本だけ残す。
        フレームを数えるには 10 分の録画を全部読む（約 30 秒）ので、監督の巡回（5 秒）と監視の記録（60 秒）を待たせないよう裏で動かす。"""
        rec = self.out / "rec"
        pend = self.__dict__.setdefault("_probes", {})
        for path, (proc, t0) in list(pend.items()):        # 終わった検査を結果にする
            if proc.poll() is None:
                continue
            out = proc.stdout.read() if proc.stdout else ""
            try:
                frames = int((out or "").strip() or 0)
            except ValueError:
                frames = 0
            pth = Path(path)
            pth.with_suffix(".json").write_text(json.dumps({"frames": frames, "fps": round(frames / SEG_S, 2), "bytes": pth.stat().st_size,
                                                            "probe_s": round(time.time() - t0, 1)}), encoding="utf-8")
            if int(pth.stem.split("_")[1]) % max(1, 3600 // SEG_S) == 0:   # 1 時間ごとに静止画（録画の見本）
                (self.out / "samples").mkdir(exist_ok=True)
                subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-ss", "300", "-i", str(pth), "-frames:v", "1", "-vf", "scale=640:-1",
                                  str(self.out / "samples" / f"{time.strftime('%m%d_%H%M')}_{pth.stem}.jpg")],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            del pend[path]
        segs = sorted(rec.glob("seg_*.mp4"))
        done = segs[:-1]                                   # 最後の 1 本は書きかけ
        for p in done:
            if not p.with_suffix(".json").exists() and str(p) not in pend and len(pend) < 2:
                pend[str(p)] = (subprocess.Popen(["nice", "-n", "10", "ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
                                                  "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(p)],
                                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True), time.time())
        res = [json.loads(p.with_suffix(".json").read_text(encoding="utf-8")) for p in done if p.with_suffix(".json").exists()]
        for p in done[:-3]:
            if p.with_suffix(".json").exists():            # 検査が済んだものだけ消す
                p.unlink(missing_ok=True)
        return res[-1] if res else None

    def museum_sync(self):
        """博物館の同期を裏で動かし、終わったら記録する（監督の巡回を止めない）。"""
        m = getattr(self, "_museum", None)
        if m is not None:
            proc, t0 = m
            if proc.poll() is None:
                return False
            out, err = proc.communicate()
            self.note(f"博物館の同期 code={proc.returncode} {round(time.time() - t0, 1)} 秒 {(out or '').strip()[:120]} {(err or '').strip()[-200:]}")
            self._museum = None
            return True
        self._museum = (subprocess.Popen([PY, "-m", "museum.build", "--src", str(self.live_dir), "--out", str(self.out / "museum")], cwd=ROOT,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True), time.time())
        return False

    def check_events(self):
        """事件の重複・欠落: eseq が 1 から 1 ずつ・ID が重複しない。"""
        p = self.live_dir / "events.jsonl"
        if not p.exists():
            return {"events": 0}
        prev, ids, dup, gap, n = 0, set(), 0, 0, 0
        with open(p, encoding="utf-8") as f:
            for ln in f:
                if not ln.endswith("\n"):
                    break
                e = json.loads(ln)
                n += 1
                gap += int(e["eseq"] != prev + 1)
                prev = e["eseq"]
                k = (e["season"], e["id"])
                dup += int(k in ids)
                ids.add(k)
        return {"events": n, "eseq_gaps": gap, "duplicate_ids": dup}

    def chrome_mem(self):
        by = {}
        for x in WD.proc_mem(WD.pids_matching(str(self.out / "chrome"))):
            t = by.setdefault(x["type"], {"n": 0, "rss_mb": 0.0, "pss_mb": 0.0})
            t["n"] += 1
            t["rss_mb"] = round(t["rss_mb"] + x["rss_mb"], 1)
            t["pss_mb"] = round(t["pss_mb"] + x["pss_mb"], 1)
        return by

    def metric(self):
        st = {}
        sp = self.live_dir / "state.json"
        if sp.exists():
            try:
                s = json.loads(sp.read_text(encoding="utf-8"))
                st = {"seq": s["seq"], "season": s["season"], "phase": s["phase"], "pop": s["pop"], "t": s["t"], "age_s": round(time.time() - s["wall"], 1)}
            except (json.JSONDecodeError, KeyError):
                st = {"state": "読めない"}
        du = subprocess.run(["du", "-sk", str(self.out)], capture_output=True, text=True).stdout.split()
        live_cpu, live_rss = ps(self.procs["live"].pid) if "live" in self.procs else (None, None)
        m = {"run_s": round(time.time() - self.t0), "wall": time.strftime("%Y-%m-%d %H:%M:%S"), "live_cpu": live_cpu, "live_rss_mb": live_rss,
             "chrome": tree_cpu(str(self.out / "chrome")), "chrome_mem": self.chrome_mem(), "ffmpeg": tree_cpu(f"-i {self.disp}"),
             "mem_avail_mb": mem_avail_mb(), "disk_mb": int(du[0]) // 1024 if du else None, "free_gb": round(self.free_gb(), 1),
             "restarts": self.restarts, "kills": self.kills, "page_crashes": self.page_crashes, **st, **self.check_events(), "record": self.segments(),
             "hb": self.last_hb, "view": {k: self.last_view[k] for k in ("state", "problems")} if self.last_view else None,
             "recoveries": sum(1 for e in self.rec.events if e["kind"] == "操作"), "detections": sum(1 for e in self.rec.events if e["kind"] == "検知"),
             "gave_up": self.rec.gave_up, "recording": self.recording,
             "rotation": {"part": (self.rot.cur() or {}).get("part"), "slots": [(x["part"], x["state"], round(x.get("end_wall", time.time()) - x["start_wall"])
                                                                             if "end_wall" in x or x["state"] == "配信中" else None)
                                                                             for x in self.rot.st["slots"]]} if self.rot else None}
        hp = self.out / "himari" / "commentary.json"
        if hp.exists():
            try:
                c = json.loads(hp.read_text(encoding="utf-8"))
                m["himari"] = {"month": c.get("month"), "spent_yen": c.get("budget_spent_yen"), "how": c["line"]["how"]}
            except (json.JSONDecodeError, KeyError):
                pass
        mp = self.out / "museum" / "current.json"
        if mp.exists():
            try:
                m["museum_gen"] = json.loads(mp.read_text(encoding="utf-8")).get("gen")
            except (OSError, ValueError):
                pass
        with open(self.out / "metrics.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
        return m

    # ---------- 全体 ----------
    def run(self):
        a = self.a
        if self.free_gb() < a.min_free_gb:
            self.note(f"開始しない: ディスクの空き {self.free_gb():.1f}GB が {a.min_free_gb}GB 未満")
            return 2
        self.progress()
        self.start_live(resume=(self.live_dir / "state.pkl.gz").exists())
        time.sleep(20)
        self.start("viewer", [PY, "viewer/serve.py", "--data", str(self.live_dir), "--port", str(self.port),
                              "--commentary", str(self.out / "himari/commentary.json")])
        time.sleep(2)
        self.start_xvfb()
        self.start_chrome()
        time.sleep(5)
        self.start_ffmpeg()
        month_end = time.mktime((2026, 12, 31, 23, 59, 0, 0, 0, -1))
        offset = month_end - (time.time() + a.month_cross_h * 3600)        # ひまりの時計をずらして、a.month_cross_h 時間後に月が替わる
        self.start("himari", [PY, "-m", "tools.himari_loop", "--live", str(self.live_dir), "--port", str(self.port), "--out", str(self.out / "himari"),
                              "--clock-offset", str(offset)])
        self.start_rotation()
        next_museum, next_metric = time.time() + 60, time.time() + 60
        # 録画・実況の準備時間を連続観測に含めない。
        end = time.monotonic() + a.hours * 3600
        self.deadline = int(time.time() + a.hours * 3600)
        self.note(f"連続観測開始 {a.hours * 3600}秒")
        kill_at = self.t0 + a.kill_after_h * 3600
        crash_at = sorted(self.t0 + h * 3600 for h in a.page_crash_at_h)
        while time.monotonic() < end:
            p = self.procs["live"]
            if time.time() >= kill_at and not self.kills:
                os.killpg(p.pid, signal.SIGKILL)                           # 障害注入: 本体を強制終了
                self.kills.append(round(time.time() - self.t0))
                self.note("障害注入: 本体を SIGKILL")
                time.sleep(2)
            if crash_at and time.time() >= crash_at[0]:
                crash_at.pop(0)
                self.crash_page()
            if p.poll() is not None:
                self.restarts += 1
                self.note(f"本体が止まった（code={p.returncode}）→ --resume で再開")
                self.start_live(resume=True)
            try:
                self.watch()
                self.progress()
            except Exception as ex:                                        # 監視の不具合で監督は止めない（記録する）
                self.note(f"監視の例外: {type(ex).__name__}: {ex}")
            try:
                n0 = len(self.rot.log)
                self.rot.step()
                for ev in self.rot.log[n0:]:
                    self.note(f"配信の分割: {json.dumps(ev, ensure_ascii=False)}")
            except Exception as ex:
                self.note(f"配信の分割の例外: {type(ex).__name__}: {ex}")
            if getattr(self, "_museum", None) is not None:
                if self.museum_sync():                                    # 裏の同期が終わった
                    next_museum = time.time() + 1800
            elif time.time() >= next_museum:
                self.museum_sync()
            if time.time() >= next_metric:
                try:
                    self.metric()
                except OSError as ex:                                      # ディスク満杯などでも監督は止まらない（記録して続ける）
                    self.note(f"監視の記録に失敗（{ex.strerror}）。続ける")
                next_metric = time.time() + 60
            time.sleep(WATCH_S)
        self.note("終了")

        return 0


def main(run_class=Run):
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=4)
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--kill-after-h", type=float, default=6.0)
    ap.add_argument("--page-crash-at-h", type=float, nargs="*", default=[])
    ap.add_argument("--month-cross-h", type=float, default=2.0)
    ap.add_argument("--min-free-gb", type=float, default=30.0)
    ap.add_argument("--slot-h", type=float, default=RT.SLOT_S / 3600, help="YouTube の 1 枠の長さ（時間。モック）")
    ap.add_argument("--display", default=":94")
    ap.add_argument("--port", type=int, default=8831)
    ap.add_argument("--debug-port", type=int, default=9223)
    ap.add_argument("--chrome", default=None, help="試験用: Chromium の実行ファイル（復旧の失敗の注入に使う）")
    ap.add_argument("--fake-free-gb", type=float, default=None, help="試験用: ディスクの空きをこの値として監視する")
    ap.add_argument("--trial-progress", action="store_true")
    a = ap.parse_args()
    run = run_class(a)
    code = None
    def terminate(*_):
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, terminate)
    try:
        code = run.run()
        sys.exit(code)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        for name in reversed(list(run.procs)):
            run.stop(name)
            run.note(f"停止 {name} code={run.procs[name].returncode}")
        run.progress(finished=True, code=code)


if __name__ == "__main__":
    main()
