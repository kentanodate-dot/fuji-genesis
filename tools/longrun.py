"""統合の長時間試験の監督（GPT_TASK:013-5。隔離した作業コピーで動かす。VPS のサービス・配信・公開には触れない）。

同時に動かすもの（どれも 127.0.0.1・ファイルだけ）:
- 本体（sim.live、実時間）… 落ちたら --resume で自動で再開（障害注入: 決めた時刻に SIGKILL）
- 観戦画面のサーバー（viewer/serve.py）と録画（Xvfb＋Chromium＋FFmpeg、720p30、10 分ごとに区切り、最近の 3 本だけ残す）
- 博物館の同期（30 分ごと museum.build）
- ひまり（モック。15 秒ごとに事件を読んで話す。時計をずらして月跨ぎを起こす）
- 監視（60 秒ごと: 各プロセスの CPU・メモリ、ディスク、状態の新しさ、seq・eseq の進み、事件の重複・欠落、エラーの数）→ metrics.jsonl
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

ROOT = Path(__file__).resolve().parent.parent
PY = str(ROOT / ".venv/bin/python")
CHROME = sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome"))
PORT = 8831
DISP = ":94"
SEG_S = 600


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


class Run:
    def __init__(self, a):
        self.a = a
        self.out = Path(a.out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.live_dir = self.out / "live" / f"seed{a.seed}"
        self.procs: dict[str, subprocess.Popen] = {}
        self.t0 = time.time()
        self.kills = []
        self.restarts = 0
        self.log = open(self.out / "longrun.log", "a", encoding="utf-8")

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

    def start_live(self, resume=False):
        if resume:
            cmd = [PY, "-m", "sim.live", "--seed", str(self.a.seed), "--out", str(self.out / "live"), "--resume", str(self.live_dir / "state.pkl.gz")]
        else:
            cmd = [PY, "-m", "sim.live", "--seed", str(self.a.seed), "--out", str(self.out / "live"), "--from-checkpoint", self.a.checkpoint]
        self.start("live", cmd)

    def start_record(self):
        subprocess.Popen(["Xvfb", DISP, "-screen", "0", "1280x720x24", "-nolisten", "tcp"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        time.sleep(1)
        prof = self.out / "chrome"
        env = {**os.environ, "DISPLAY": DISP}
        self.start("chrome", [str(CHROME[-1]), "--no-sandbox", "--kiosk", "--window-size=1280,720", "--window-position=0,0",
                              f"--user-data-dir={prof}", "--disable-dev-shm-usage", "--no-first-run", "--enable-unsafe-swiftshader", "--test-type",
                              "--disable-infobars", "--lang=ja", "--disable-translate", "--disable-features=Translate,TranslateUI",
                              f"http://127.0.0.1:{PORT}/"], env=env)
        time.sleep(5)
        rec = self.out / "rec"
        rec.mkdir(exist_ok=True)
        self.start("ffmpeg", ["ffmpeg", "-v", "error", "-y", "-f", "x11grab", "-draw_mouse", "0", "-framerate", "30", "-video_size", "1280x720",
                              "-i", DISP, "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30", "-f", "segment",
                              "-segment_time", str(SEG_S), "-reset_timestamps", "1", str(rec / "seg_%04d.mp4")])

    def segments(self):
        """区切った録画のフレーム数（fps）を測り、最近の 3 本だけ残す（ディスクを守る）。"""
        rec = self.out / "rec"
        segs = sorted(rec.glob("seg_*.mp4"))
        done = segs[:-1]                                   # 最後の 1 本は書きかけ
        res = []
        for p in done:
            meta = p.with_suffix(".json")
            if not meta.exists():
                r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                                    "stream=nb_read_frames", "-of", "csv=p=0", str(p)], capture_output=True, text=True)
                try:
                    frames = int(r.stdout.strip() or 0)
                except ValueError:
                    frames = 0
                meta.write_text(json.dumps({"frames": frames, "fps": round(frames / SEG_S, 2), "bytes": p.stat().st_size}), encoding="utf-8")
            res.append(json.loads(meta.read_text(encoding="utf-8")))
        for p in done[:-3]:
            p.unlink(missing_ok=True)
        return res[-1] if res else None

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
        m = {"t": round(time.time() - self.t0), "wall": time.strftime("%Y-%m-%d %H:%M:%S"), "live_cpu": live_cpu, "live_rss_mb": live_rss,
             "chrome": tree_cpu(str(self.out / "chrome")), "ffmpeg": tree_cpu("x11grab"), "disk_mb": int(du[0]) // 1024 if du else None,
             "free_gb": round(os.statvfs(str(self.out)).f_bavail * os.statvfs(str(self.out)).f_frsize / 1e9, 1),
             "restarts": self.restarts, "kills": self.kills, **st, **self.check_events(), "record": self.segments()}
        hp = self.out / "himari" / "commentary.json"
        if hp.exists():
            try:
                c = json.loads(hp.read_text(encoding="utf-8"))
                m["himari"] = {"month": c.get("month"), "spent_yen": c.get("budget_spent_yen"), "how": c["line"]["how"]}
            except (json.JSONDecodeError, KeyError):
                pass
        mp = self.out / "museum" / "current.json"
        if mp.exists():
            m["museum_gen"] = json.loads(mp.read_text(encoding="utf-8")).get("gen")
        with open(self.out / "metrics.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
        return m

    def run(self):
        a = self.a
        self.start_live(resume=(self.live_dir / "state.pkl.gz").exists())
        time.sleep(20)
        self.start("viewer", [PY, "viewer/serve.py", "--data", str(self.live_dir), "--port", str(PORT)])
        time.sleep(2)
        self.start_record()
        month_end = time.mktime((2026, 12, 31, 23, 59, 0, 0, 0, -1))
        offset = month_end - (time.time() + a.month_cross_h * 3600)        # ひまりの時計をずらして、a.month_cross_h 時間後に月が替わる
        self.start("himari", [PY, "-m", "tools.himari_loop", "--live", str(self.live_dir), "--port", str(PORT), "--out", str(self.out / "himari"),
                              "--clock-offset", str(offset)])
        next_museum = time.time() + 60
        end = self.t0 + a.hours * 3600
        kill_at = self.t0 + a.kill_after_h * 3600
        while time.time() < end:
            p = self.procs["live"]
            if time.time() >= kill_at and not self.kills:
                os.killpg(p.pid, signal.SIGKILL)                           # 障害注入: 本体を強制終了
                self.kills.append(round(time.time() - self.t0))
                self.note("障害注入: 本体を SIGKILL")
                time.sleep(2)
            if p.poll() is not None:
                self.restarts += 1
                self.note(f"本体が止まった（code={p.returncode}）→ --resume で再開")
                self.start_live(resume=True)
            if time.time() >= next_museum:
                r = subprocess.run([PY, "-m", "museum.build", "--src", str(self.live_dir), "--out", str(self.out / "museum")], cwd=ROOT,
                                   capture_output=True, text=True)
                self.note(f"博物館の同期 code={r.returncode} {r.stdout.strip()[:120]} {r.stderr.strip()[-200:]}")
                next_museum = time.time() + 1800
            try:
                self.metric()
            except OSError as ex:                                          # ディスク満杯などでも監督は止まらない（記録して続ける）
                self.disk_errors = getattr(self, "disk_errors", 0) + 1
                try:
                    self.note(f"監視の記録に失敗（{ex.strerror}）。続ける")
                except OSError:
                    pass
            time.sleep(60)
        self.note("終了")
        for name, p in self.procs.items():
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        subprocess.run(["pkill", "-f", f"Xvfb {DISP}"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=4)
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--kill-after-h", type=float, default=6.0)
    ap.add_argument("--month-cross-h", type=float, default=2.0)
    a = ap.parse_args()
    Run(a).run()


if __name__ == "__main__":
    main()
