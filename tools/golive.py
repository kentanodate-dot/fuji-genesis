"""本番の YouTube Live（プロデューサーの承認 12/18: いきなり公開・本物の実況・既存の配信キー・枠の区切りは手動）。

tools/longrun.py の監督（本体の自動再開・録画の監視と自動復旧・博物館の同期・監視の記録）をそのまま使い、次だけ差し替える:
- 本体: 新しい世界（data/broadcast/live）。止まったら --resume で再開
- 送出: FFmpeg が Xvfb の画面と、ひまりの声（名前付きパイプ・48kHz ステレオ）を YouTube（RTMP）へ送り、手元にも 10 分ごとに録画を残す
- ひまり: 本番（文章は OpenAI gpt-6-luna、声は AivisSpeech）。予算は月 3000 円・2850 円で有料の生成を止める（commentator.Budget）
- 障害注入・配信枠の分割（モック）はしない

配信キーは ~/.config/openttd-stream/youtube.env の STREAM_KEY、OpenAI の鍵は ~/.config/td-stream/secret.env の OPENAI_API_KEY。
どちらもファイルから読んで子のプロセスに渡すだけで、出力・記録しない。
  .venv/bin/python -m tools.golive --out data/broadcast --hours 11.9
緊急停止: systemctl --user stop fuji-live
"""
from __future__ import annotations

import json
import os
import stat
import threading
import time
from pathlib import Path

import numpy as np

from tools import longrun as LR

KEY_FILE = Path.home() / ".config/openttd-stream/youtube.env"
OPENAI_FILE = Path.home() / ".config/td-stream/secret.env"
RTMP_BASE = "rtmp://a.rtmp.youtube.com/live2"
OUT_SR = 48000
CHUNK_S = 0.02


def read_env(path: Path) -> dict:
    if not path.exists():
        return {}
    return {k.strip(): v.strip() for k, v in (ln.split("=", 1) for ln in path.read_text().splitlines()
                                              if "=" in ln and not ln.lstrip().startswith("#"))}


def rtmp_url() -> str | None:
    env = read_env(KEY_FILE)
    key = env.get("STREAM_KEY") or env.get("YOUTUBE_STREAM_KEY") or ""
    return (env.get("YOUTUBE_RTMP_URL", RTMP_BASE).rstrip("/") + "/" + key) if key else None


def to_stereo48(pcm: bytes, sr: int) -> np.ndarray:
    """16bit モノラルの声を 48kHz ステレオ（float）にする。"""
    x = np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16).astype(np.float32) / 32768
    if sr and sr != OUT_SR and len(x):
        x = np.interp(np.linspace(0, len(x) - 1, int(len(x) * OUT_SR / sr)), np.arange(len(x)), x).astype(np.float32)
    return np.repeat(x[:, None], 2, axis=1)


class Voice:
    """ひまりの commentary.json を見て、新しい 1 言の声を名前付きパイプへ実時間で流す（話していない間は無音）。
    FFmpeg が起こし直されても（パイプが切れても）開き直して続ける。"""

    def __init__(self, himari_dir: Path, fifo: Path, note):
        self.dir, self.fifo, self.note = himari_dir, fifo, note
        self.buf = np.zeros((0, 2), np.float32)
        self.last_n = self._current_n()                 # 起動前の 1 言は流さない
        self.stop = threading.Event()

    def _current_n(self):
        try:
            return json.loads((self.dir / "commentary.json").read_text(encoding="utf-8"))["line"]["n"]
        except (OSError, ValueError, KeyError, TypeError):
            return 0

    def _poll(self):
        try:
            line = json.loads((self.dir / "commentary.json").read_text(encoding="utf-8"))["line"]
        except (OSError, ValueError, KeyError, TypeError):
            return
        if line.get("n", 0) <= self.last_n:
            return
        self.last_n = line["n"]
        try:
            pcm = (self.dir / line["audio"]).read_bytes()
        except (OSError, KeyError):
            return
        self.buf = np.concatenate([self.buf, to_stereo48(pcm, line.get("sample_rate", 24000)),
                                   np.zeros((int(OUT_SR * 0.4), 2), np.float32)])

    def run(self):
        n = int(OUT_SR * CHUNK_S)
        while not self.stop.is_set():
            try:
                with open(self.fifo, "wb", buffering=0) as f:   # FFmpeg が開くまで待つ
                    t = time.monotonic()
                    k = 0
                    while not self.stop.is_set():
                        if k % 10 == 0:
                            self._poll()
                        k += 1
                        out, self.buf = self.buf[:n], self.buf[n:]
                        if len(out) < n:
                            out = np.concatenate([out, np.zeros((n - len(out), 2), np.float32)])
                        f.write((np.clip(out, -1, 1) * 32767).astype(np.int16).tobytes())
                        t += CHUNK_S
                        time.sleep(max(0.0, t - time.monotonic()))
            except (BrokenPipeError, OSError) as ex:
                self.note(f"声のパイプが切れた（{type(ex).__name__}）→ 開き直す")
                time.sleep(0.5)


class _NoRotation:
    """配信枠の分割はしない（監督の呼び出しを空で受ける）。"""
    log: list = []
    st = {"slots": []}

    def step(self):
        return None

    def cur(self):
        return None


class Live(LR.Run):
    def __init__(self, a):
        super().__init__(a)
        self.rtmp = None if os.environ.get("FG_NO_RTMP") == "1" else rtmp_url()   # 試験: 手元の録画だけ
        self.fifo = self.out / "voice.fifo"

    def start_live(self, resume=False):
        cmd = [LR.PY, "-m", "sim.live", "--seed", str(self.a.seed), "--out", str(self.out / "live")]
        if resume or (self.live_dir / "state.pkl.gz").exists():
            cmd += ["--resume", str(self.live_dir / "state.pkl.gz")]
        self.start("live", cmd)

    def start_ffmpeg(self):
        rec = self.out / "rec"
        rec.mkdir(exist_ok=True)
        nums = [int(p.stem.split("_")[1]) for p in rec.glob("seg_*.*") if p.stem.split("_")[1].isdigit()]
        start = max(nums) + 1 if nums else 0
        segs = f"[f=segment:segment_time={LR.SEG_S}:segment_start_number={start}:reset_timestamps=1]{rec / 'seg_%04d.mp4'}"
        dest = f"[f=flv:onfail=ignore]{self.rtmp}|{segs}" if self.rtmp else segs
        self.start("ffmpeg", ["ffmpeg", "-v", "error", "-y",
                              "-thread_queue_size", "1024", "-f", "s16le", "-ar", str(OUT_SR), "-ac", "2", "-i", str(self.fifo),
                              "-thread_queue_size", "1024", "-f", "x11grab", "-draw_mouse", "0", "-framerate", "30", "-video_size", "1280x720",
                              "-i", self.disp, "-map", "1:v", "-map", "0:a", "-fps_mode", "cfr", "-r", "30",
                              "-vf", "setsar=1", "-aspect", "16:9",                      # 16:9・画素 1:1 を明示（YouTube の比率の誤認を防ぐ）
                              "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-pix_fmt", "yuv420p",
                              "-b:v", "3000k", "-maxrate", "3000k", "-bufsize", "6000k", "-g", "60",
                              "-c:a", "aac", "-b:a", "128k", "-ar", str(OUT_SR), "-f", "tee", dest])

    def start(self, name, cmd, **kw):
        if name == "himari":                                   # 本番の実況（鍵はこのプロセスの環境にだけ渡す）
            key = read_env(OPENAI_FILE).get("OPENAI_API_KEY", "")
            i = cmd.index("--out")
            cmd = cmd[: i + 2] + ["--real"]                    # 時計はずらさない（--clock-offset を外す）
            kw["env"] = {**os.environ, "FG_HIMARI_REAL": "1", "OPENAI_API_KEY": key}
        super().start(name, cmd, **kw)

    def start_rotation(self):
        self.rot = _NoRotation()
        if not self.fifo.exists():
            os.mkfifo(self.fifo)
        elif not stat.S_ISFIFO(self.fifo.stat().st_mode):
            raise SystemExit(f"{self.fifo} が名前付きパイプではない")
        self.voice = Voice(self.out / "himari", self.fifo, self.note)
        threading.Thread(target=self.voice.run, daemon=True).start()
        self.note(f"送出先: {'YouTube（RTMP）＋手元の録画' if self.rtmp else '手元の録画だけ（配信キーが無い）'}")


def main():
    import sys
    args = sys.argv[1:]
    if "--checkpoint" not in args:
        args += ["--checkpoint", "-"]                          # 新しい世界から始める（longrun の必須の引数を埋めるだけ）
    if "--kill-after-h" not in args:
        args += ["--kill-after-h", "100000"]                   # 障害注入はしない
    if "--min-free-gb" not in args:
        args += ["--min-free-gb", "8"]
    for opt, val in (("--display", ":95"), ("--port", "8840"), ("--debug-port", "9230")):
        if opt not in args:
            args += [opt, val]
    sys.argv[1:] = args
    LR.main(run_class=Live)


if __name__ == "__main__":
    main()
