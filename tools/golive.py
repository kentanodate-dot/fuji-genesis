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
import queue
import stat
import subprocess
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
SE_GAIN = 0.16                                          # 効果音の大きさ（声は最大 1・BGM は MUSIC_GAIN）
SE_GAP = 4.0                                            # 効果音の最短の間隔（秒）
ASPECT_FIX_S = (60, 300)   # 起動から何秒後に送出をつなぎ直すか（黒帯の対策）
RTMP_LOST_S = 20           # YouTube への接続がこの秒数切れていたら送出をつなぎ直す
BGM_DIR = Path(__file__).resolve().parent.parent / "data/bgm"   # Kevin MacLeod（incompetech.com・CC BY 4.0。以前の配信と同じ曲）
MUSIC_GAIN = 0.16          # BGM の大きさ（声の間はさらに 3 割に下げる）
WEDDING = Path(__file__).resolve().parent.parent / "broadcast/assets/wedding.mp3"   # 自作の結婚式の曲（tools/make_wedding_bgm.py）
NOISE = 0.0005             # 約 -66dBFS。YouTube の「音声のビットレート 0」の警告への対処（実測で AAC 128kbps を保つ）


def read_env(path: Path) -> dict:
    if not path.exists():
        return {}
    return {k.strip(): v.strip() for k, v in (ln.split("=", 1) for ln in path.read_text().splitlines()
                                              if "=" in ln and not ln.lstrip().startswith("#"))}


def rtmp_url() -> str | None:
    env = read_env(KEY_FILE)
    key = env.get("STREAM_KEY") or env.get("YOUTUBE_STREAM_KEY") or ""
    return (env.get("YOUTUBE_RTMP_URL", RTMP_BASE).rstrip("/") + "/" + key) if key else None


V_DISP, V_DEBUG, V_W, V_H = ":96", 9231, 720, 1280   # 縦型（MUSE_TASK:003・デュアルストリームの 2 本目）
V_FPS, V_KBPS = 24, 3000                               # 縦は 24fps（12/21 CPU が足りずカクついたため。MUSE_TASK:003 で許可の範囲）
X264_PRESET = "superfast"                              # 12/21: veryfast → superfast（2 本の送出で CPU が足りずカクついた）


def rtmp_url_vertical() -> str | None:
    """縦用のストリームキー（env の STREAM_KEY_VERTICAL）。無ければ縦の系統は起動しない。"""
    env = read_env(KEY_FILE)
    key = env.get("STREAM_KEY_VERTICAL") or ""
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

    def __init__(self, himari_dir: Path, fifo: Path, note, song_dir: Path | None = None):
        self.taps: list[queue.Queue] = []
        self.dir, self.fifo, self.note = himari_dir, fifo, note
        self.song_dir = song_dir or himari_dir           # 曲名（観戦画面のクレジット）を書く所
        self.buf = np.zeros((0, 2), np.float32)
        self.last_n = self._current_n()                 # 起動前の 1 言は流さない
        self.stop = threading.Event()
        self.music = np.zeros((0, 2), np.float32)
        self.special = np.zeros((0, 2), np.float32)         # 結婚式の曲（流している間は通常の BGM を止めておく）
        self.sfx = np.zeros((0, 2), np.float32)             # 効果音（MUSE_TASK:009）
        self.ngain = 1.0                                     # 通常の BGM のフェード（結婚式の曲の前後）
        self.gain = MUSIC_GAIN
        self.music_gain, self.duck, self.release = MUSIC_GAIN, 0.3, 0.15   # 従来の BGM の音量・発話中の倍率・戻す速さ（20 曲ループは bgm20 が設定）
        self.song = None
        self.lock = threading.Lock()

    def wedding_watch(self, events: Path):
        """本体の events.jsonl を末尾から追い、結婚の事件で結婚式の曲を 1 回流す（流している間の結婚は重ねない。起動前の事件は流さない）。"""
        import subprocess
        pos = events.stat().st_size if events.exists() else 0
        while not self.stop.is_set():
            time.sleep(2)
            try:
                size = events.stat().st_size
                if size < pos:
                    pos = 0
                with open(events, "rb") as f:
                    f.seek(pos)
                    chunk = f.read()
                pos += chunk.rfind(b"\n") + 1 if b"\n" in chunk else 0
                lines = chunk[: chunk.rfind(b"\n") + 1].decode("utf-8", "replace").splitlines() if b"\n" in chunk else []
            except OSError:
                continue
            if not any('"type": "結婚"' in ln for ln in lines) or len(self.special) or not WEDDING.exists():
                continue
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(WEDDING), "-af", "loudnorm=I=-18:TP=-2", "-f", "s16le", "-ar", str(OUT_SR),
                                  "-ac", "2", "-"], capture_output=True).stdout
            x = np.frombuffer(raw[: len(raw) // 4 * 4], np.int16).astype(np.float32).reshape(-1, 2) / 32768
            pre = np.zeros((int(OUT_SR * 1.0), 2), np.float32)          # 通常の BGM が消えるのを待つ 1 秒
            with self.lock:
                self.special = np.concatenate([pre, x])
            self.note("結婚式の曲を流す（結婚の事件）")

    def sfx_watch(self, events: Path):
        """実際の事件に合わせて効果音を鳴らす（MUSE_TASK:009）。同時に起きたら 1 つだけ・前の効果音から SE_GAP 秒は鳴らさない。起動前の事件は鳴らさない。"""
        from tools import sfx as SFX
        bank = SFX.build()
        pos = events.stat().st_size if events.exists() else 0
        last = 0.0
        while not self.stop.is_set():
            time.sleep(1)
            try:
                size = events.stat().st_size
                if size < pos:
                    pos = 0
                with open(events, "rb") as f:
                    f.seek(pos)
                    chunk = f.read()
                cut = chunk.rfind(b"\n") + 1
                pos += cut
                lines = chunk[:cut].decode("utf-8", "replace").splitlines()
            except OSError:
                continue
            k = SFX.pick(lines)
            if not k or time.monotonic() - last < SE_GAP:
                continue
            if k == "marry" and len(self.special):              # 結婚式の曲が流れている間は鐘を重ねない
                continue
            with self.lock:
                if len(self.sfx) == 0:
                    self.sfx = bank[k].copy()
                    last = time.monotonic()
                    self.se_count = getattr(self, "se_count", 0) + 1
                    self.note(f"効果音: {k}")

    def scene_now(self) -> str:
        """BGM の場面（世界の局面は state.json の phase・夜は実時刻）。state が読めない時は平時とみなす。"""
        from tools import bgm20
        try:
            phase = json.loads((self.song_dir / "state.json").read_text(encoding="utf-8")).get("phase")
        except (OSError, ValueError):
            phase = None
        return bgm20.pick_scene(phase, time.localtime().tm_hour)

    def music_player(self):
        """data/bgm の曲をシャッフルで流す（全曲が一巡するまで同じ曲を流さない）。曲名は song.json（クレジット用）。"""
        import random
        import subprocess
        from tools import bgm20
        order = []
        while not self.stop.is_set():
            if not bgm20.legacy_requested() and bgm20.available() and time.time() >= getattr(self, "legacy_until", 0):     # MUSE_TASK:035 20 曲ループ（戻す: FG_BGM_LEGACY=1 か bgm_legacy.flag）
                self.music_gain, self.duck, self.release = bgm20.GAIN, bgm20.DUCK, bgm20.DUCK_RELEASE
                self.note("BGM: 20 曲ループ")
                try:
                    bgm20.run_player(self, self.scene_now)
                except Exception as ex:                                 # 失敗しても配信は止めず、従来の BGM へ
                    self.note(f"BGM 20 曲が失敗（{type(ex).__name__}: {ex}）→ 従来の BGM")
                    self.legacy_until = time.time() + 600
                self.music_gain, self.duck, self.release = MUSIC_GAIN, 0.3, 0.15
                self.note("BGM: 従来の曲に戻す")
                continue
            songs = sorted(BGM_DIR.glob("*.mp3")) if BGM_DIR.exists() else []
            if not songs:
                time.sleep(30)
                continue
            if not order:
                order = random.sample(songs, len(songs))
            path = order.pop()
            self.song = path.stem
            try:
                (self.song_dir / "song.json").write_text(json.dumps({"title": path.stem, "by": "Kevin MacLeod", "t": time.time()},
                                                                                  ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
            dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(path), "-af", "loudnorm=I=-20:TP=-2,afade=t=in:d=2", "-f", "s16le",
                                    "-ar", str(OUT_SR), "-ac", "2", "-"], stdout=subprocess.PIPE)
            while not self.stop.is_set():
                if len(self.music) > OUT_SR * 4:
                    time.sleep(0.2)
                    continue
                raw = dec.stdout.read(OUT_SR * 4)
                if not raw:
                    break
                x = np.frombuffer(raw[: len(raw) // 4 * 4], np.int16).astype(np.float32).reshape(-1, 2) / 32768
                with self.lock:
                    self.music = np.concatenate([self.music, x])
            dec.kill()
            with self.lock:
                self.music = np.concatenate([self.music, np.zeros((OUT_SR * 2, 2), np.float32)])   # 曲間 2 秒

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
        rng = np.random.default_rng()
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
                        with self.lock:
                            wed = len(self.special) > 0
                            if wed:
                                sp_, self.special = self.special[:n], self.special[n:]
                            if not wed or self.ngain > 0.02 or len(self.special) < OUT_SR * 1.5:      # 結婚式の曲の間は通常の BGM を進めない（フェードの間だけ進める）
                                m, self.music = self.music[:n], self.music[n:]
                            else:
                                m = np.zeros((0, 2), np.float32)
                        if len(m) < n:
                            m = np.concatenate([m, np.zeros((n - len(m), 2), np.float32)])
                        ending = wed and len(self.special) < OUT_SR * 1.5        # 結婚式の曲の最後の 1.5 秒で通常の BGM を戻し始める（無音を作らない）
                        self.ngain += ((0.0 if wed and not ending else 1.0) - self.ngain) * 0.04   # 約 0.5 秒でフェード
                        m = m * self.ngain
                        if wed:
                            if len(sp_) < n:
                                sp_ = np.concatenate([sp_, np.zeros((n - len(sp_), 2), np.float32)])
                            m = m + sp_ * 1.6 * (MUSIC_GAIN / self.music_gain)                                # 結婚式の曲は通常の BGM より少し大きく（声の間は下の 3 割に下がる）
                        talking = np.abs(out).max() > 0.01
                        target = self.music_gain * (self.duck if talking else 1.0)   # 声の間は BGM を下げる（従来 3 割・20 曲は -5dB）
                        self.gain += (target - self.gain) * (0.15 if talking else self.release)
                        out = out + m * self.gain
                        with self.lock:
                            se, self.sfx = self.sfx[:n], self.sfx[n:]
                        if len(se):
                            out[: len(se)] += se * SE_GAIN                  # 効果音（声と BGM の邪魔をしない大きさ）
                        out = out + rng.normal(0.0, NOISE, out.shape).astype(np.float32)   # 聞こえない雑音（無音で音声のビットレートが 0 にならないように）
                        pcm = (np.clip(out, -1, 1) * 32767).astype(np.int16).tobytes()
                        f.write(pcm)
                        for q in self.taps:                              # 縦型にも同じ音（詰まったら古い分を捨てる。横は待たせない）
                            try:
                                q.put_nowait(pcm)
                            except queue.Full:
                                try:
                                    q.get_nowait(); q.put_nowait(pcm)
                                except (queue.Empty, queue.Full):
                                    pass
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
        no_v = os.environ.get("FG_NO_VERTICAL") == "1" or os.environ.get("FG_VERTICAL") != "1"   # 12/21 プロデューサー決定: 縦は YouTube の自動クリップ。エンコーダの縦は FG_VERTICAL=1 の時だけ
        self.v_rtmp = None if os.environ.get("FG_NO_RTMP") == "1" else rtmp_url_vertical()
        self.v_on = (not no_v and self.v_rtmp is not None) or os.environ.get("FG_VERTICAL_REC") == "1"   # 試験: 縦を手元に録画だけ
        self.v_fifo = self.out / "voice_v.fifo"
        self.v_next = 0.0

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
                              "-c:v", "libx264", "-preset", X264_PRESET, "-tune", "zerolatency", "-pix_fmt", "yuv420p",
                              "-b:v", "3000k", "-maxrate", "3000k", "-bufsize", "6000k", "-g", "60",
                              "-c:a", "aac", "-b:a", "128k", "-ar", str(OUT_SR), "-f", "tee", dest])

    def start(self, name, cmd, **kw):
        if name == "himari":                                   # 本番の実況（鍵はこのプロセスの環境にだけ渡す）
            key = read_env(OPENAI_FILE).get("OPENAI_API_KEY", "")
            i = cmd.index("--out")
            cmd = cmd[: i + 2] + ["--real"]                    # 時計はずらさない（--clock-offset を外す）
            kw["env"] = {**os.environ, "FG_HIMARI_REAL": "1", "OPENAI_API_KEY": key}
            subprocess.run(["systemctl", "--user", "stop", "fuji-himari-*"], capture_output=True)   # 12/29: 手で入れ替えたひまり（tools/himari_swap.sh）が残っていれば止める（二重に話さない）
        super().start(name, cmd, **kw)

    def watch(self):
        """監督の 5 秒ごとの監視に、YouTube（RTMP）の接続の確認を足す（12/20 04:02 に接続だけ切れて 18 分止まった対策）。
        FFmpeg は接続が切れても録画を続ける（tee の onfail=ignore）ので、プロセスの生死では気づけない。20 秒以上 1935 番の接続が無ければつなぎ直す。"""
        super().watch()
        try:
            self.watch_vertical()
        except Exception as ex:                                  # 縦の監視の不具合で横を止めない
            self.note(f"縦型: 監視の例外 {type(ex).__name__}: {ex}")
        if not self.rtmp or not self.alive("ffmpeg"):
            return
        n_fix = getattr(self, "_aspect_n", 0)
        if n_fix < len(ASPECT_FIX_S) and time.time() - self.t0 > ASPECT_FIX_S[n_fix]:   # 起動の約 60 秒後と 5 分後につなぎ直す（YouTube の再生枠の黒帯の対策・実測。60 秒後だけでは直らないことがあった）
            self._aspect_n = n_fix + 1
            self.note(f"黒帯の対策: 送出をつなぎ直す（{self._aspect_n} 回目）")
            self.restart_ffmpeg()
            return
        try:
            out = subprocess.run(["ss", "-tn", "state", "established", "( dport = :1935 )"], capture_output=True, text=True, timeout=5).stdout
            ok = len(out.strip().splitlines()) > 1
        except (OSError, subprocess.SubprocessError):
            return
        now = time.time()
        if ok:
            self._rtmp_lost = None
            return
        if getattr(self, "_rtmp_lost", None) is None:
            self._rtmp_lost = now
        elif now - self._rtmp_lost >= RTMP_LOST_S:
            self.alert(f"YouTube への接続が {int(now - self._rtmp_lost)} 秒切れていた → 送出をつなぎ直す")
            self._rtmp_lost = None
            self.restart_ffmpeg()

    def start_rotation(self):
        self.rot = _NoRotation()
        if not self.fifo.exists():
            os.mkfifo(self.fifo)
        elif not stat.S_ISFIFO(self.fifo.stat().st_mode):
            raise SystemExit(f"{self.fifo} が名前付きパイプではない")
        self.voice = Voice(self.out / "himari", self.fifo, self.note, song_dir=self.live_dir)
        threading.Thread(target=self.voice.run, daemon=True).start()
        threading.Thread(target=self.voice.music_player, daemon=True).start()
        threading.Thread(target=self.voice.wedding_watch, args=(self.live_dir / "events.jsonl",), daemon=True).start()
        threading.Thread(target=self.voice.sfx_watch, args=(self.live_dir / "events.jsonl",), daemon=True).start()
        from tools.yt_chat import Chat
        if (self.out / "youtube_broadcast_id").exists() and self.rtmp:
            self.chat = Chat(self.out, self.live_dir, self.note)
            threading.Thread(target=self.chat.run, args=(self.voice.stop,), daemon=True).start()
        self.note(f"送出先: {'YouTube（RTMP）＋手元の録画' if self.rtmp else '手元の録画だけ（配信キーが無い）'}")
        try:
            self.start_vertical()
        except Exception as ex:                                # 縦の失敗で横の配信は止めない
            self.note(f"縦型: 起動できなかった（{type(ex).__name__}: {ex}）")

    # ---------- 縦型（MUSE_TASK:003） ----------
    def start_vertical(self):
        if not self.v_on:
            self.note("縦型: 起動しない（既定は YouTube の自動クリップ。エンコーダの縦は FG_VERTICAL=1 と STREAM_KEY_VERTICAL が要る）")
            return
        if not self.v_fifo.exists():
            os.mkfifo(self.v_fifo)
        self.v_q = queue.Queue(maxsize=50)                     # 約 1 秒分
        self.voice.taps.append(self.v_q)
        threading.Thread(target=self._v_audio, daemon=True).start()
        self._v_xvfb()
        self._v_chrome()
        time.sleep(5)
        self._v_ffmpeg()
        self.note(f"縦型: {'YouTube（2 本目のキー）へ送出' if self.v_rtmp else '手元に録画だけ（試験）'}")

    def _v_audio(self):
        while not self.voice.stop.is_set():
            try:
                with open(self.v_fifo, "wb", buffering=0) as f:   # 縦の FFmpeg が開くまで待つ（横には影響しない）
                    while True:                                   # 開いた時は溜まった古い音を捨てる
                        try:
                            self.v_q.get_nowait()
                        except queue.Empty:
                            break
                    while not self.voice.stop.is_set():
                        try:
                            f.write(self.v_q.get(timeout=1.0))
                        except queue.Empty:
                            continue
            except (BrokenPipeError, OSError):
                time.sleep(0.5)

    def _v_xvfb(self):
        self.procs["xvfb_v"] = subprocess.Popen(["Xvfb", V_DISP, "-screen", "0", f"{V_W}x{V_H}x24", "-nolisten", "tcp"], stdout=subprocess.DEVNULL,
                                                stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(1)

    def _v_chrome(self):
        url = f"http://127.0.0.1:{self.port}/?hb=1&vertical=1"
        self.start("chrome_v", [self.a.chrome or str(LR.CHROME[-1]), "--no-sandbox", "--kiosk", f"--window-size={V_W},{V_H}", "--window-position=0,0",
                                f"--user-data-dir={self.out / 'chrome_v'}", "--disable-dev-shm-usage", "--no-first-run", "--enable-unsafe-swiftshader",
                                "--test-type", "--disable-infobars", "--lang=ja", "--disable-translate", "--disable-features=Translate,TranslateUI",
                                "--autoplay-policy=no-user-gesture-required",
                                f"--remote-debugging-port={V_DEBUG}", "--remote-debugging-address=127.0.0.1", url], env={**os.environ, "DISPLAY": V_DISP})

    def _v_ffmpeg(self):
        if self.v_rtmp:
            dest = ["-f", "flv", self.v_rtmp]
        else:
            rec = self.out / "rec_v"
            rec.mkdir(exist_ok=True)
            dest = ["-f", "segment", "-segment_time", str(LR.SEG_S), "-reset_timestamps", "1", str(rec / "seg_%04d.mp4")]
        self.start("ffmpeg_v", ["ffmpeg", "-v", "error", "-y",
                                "-thread_queue_size", "1024", "-f", "s16le", "-ar", str(OUT_SR), "-ac", "2", "-i", str(self.v_fifo),
                                "-thread_queue_size", "1024", "-f", "x11grab", "-draw_mouse", "0", "-framerate", str(V_FPS), "-video_size", f"{V_W}x{V_H}",
                                "-i", V_DISP, "-map", "1:v", "-map", "0:a", "-fps_mode", "cfr", "-r", str(V_FPS),
                                "-vf", "setsar=1", "-aspect", "9:16",
                                "-c:v", "libx264", "-preset", X264_PRESET, "-tune", "zerolatency", "-pix_fmt", "yuv420p",
                                "-b:v", f"{V_KBPS}k", "-maxrate", f"{V_KBPS}k", "-bufsize", f"{V_KBPS * 2}k", "-g", str(V_FPS * 2),
                                "-c:a", "aac", "-b:a", "128k", "-ar", str(OUT_SR)] + dest)

    def watch_vertical(self):
        """縦の系統だけを見て、止まっていたら起こし直す（60 秒に 1 回まで。横には触らない）。"""
        if not self.v_on or not hasattr(self, "v_q") or time.time() < self.v_next:
            return
        for name, fn in (("xvfb_v", self._v_xvfb), ("chrome_v", self._v_chrome), ("ffmpeg_v", self._v_ffmpeg)):
            if not self.alive(name):
                self.v_next = time.time() + 60
                self.note(f"縦型: {name} が止まっていた → 起こし直す")
                if name == "xvfb_v":
                    self.stop("chrome_v"); self.stop("ffmpeg_v")
                    fn(); self._v_chrome(); time.sleep(5); self._v_ffmpeg()
                elif name == "chrome_v":
                    fn()
                else:
                    fn()
                return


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
