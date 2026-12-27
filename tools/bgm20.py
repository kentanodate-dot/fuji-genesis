"""放送内 BGM 20 曲ループ（MUSE_TASK:035）。素材は data/broadcast/bgm（Git に入れない）。tracks.json の scene で場面ごとに曲を選ぶ。

- 場面: 平和（平時の昼＝平和＋汎用）／夜（平時の夜）／予兆／崩壊（崩壊・終焉期間・全滅）
- 各場面は tracks.json の番号順に流し、最後まで行ったら最初へ戻る（場面ごとに「次の曲」を覚えている）
- 曲の切り替え・場面の切り替えは XFADE_S 秒のクロスフェード（場面が変わった時は曲の途中からでも）
- 音量（ひまりの声は -15.5dBFS 前後・実測）: 素材は約 -21.5dBFS → GAIN で声に対して約 -19dB、発話中は DUCK でさらに -5dB（約 -24dB）
- 戻し方: 環境変数 FG_BGM_LEGACY=1 か ~/.config/fuji-genesis/bgm_legacy.flag があれば従来の BGM（data/bgm・Kevin MacLeod）。フラグは配信を止めずに効く
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
BGM20_DIR = ROOT / "data/broadcast/bgm"
LEGACY_FLAG = Path.home() / ".config/fuji-genesis/bgm_legacy.flag"
OUT_SR = 48000
XFADE_S = 2.5               # クロスフェード（指示: 2〜3 秒）
GAIN = 0.224                # -13dB。素材 -21.5dBFS → 約 -34.5dBFS（声 -15.5 に対して約 -19dB）
DUCK = 0.56                 # 発話中は -5dB（声に対して約 -24dB）
DUCK_RELEASE = 0.04         # 声が止んだ後に戻す速さ（20ms ごとの係数。約 0.5 秒。ポンピング防止）
NIGHT_FROM_H, NIGHT_TO_H = 22, 6    # 夜の曲を流す時間帯（JST の実時刻）。世界の昼夜は 2 分で一回りするので曲の切り替えには使わない
SCENE_GROUPS = {"平和": ("平和", "汎用"), "夜": ("夜",), "予兆": ("予兆",), "崩壊": ("崩壊",)}


def legacy_requested() -> bool:
    return os.environ.get("FG_BGM_LEGACY") == "1" or LEGACY_FLAG.exists()


def available(d: Path = BGM20_DIR) -> bool:
    return (d / "tracks.json").exists()


def load_tracks(d: Path = BGM20_DIR) -> dict[str, list[dict]]:
    """場面グループ → 曲（番号順）。ファイルが無い曲は除く。"""
    data = json.loads((d / "tracks.json").read_text(encoding="utf-8"))["tracks"]
    out: dict[str, list[dict]] = {}
    for g, scenes in SCENE_GROUPS.items():
        out[g] = [t for t in sorted(data, key=lambda t: t["no"]) if t["scene"] in scenes and (d / t["file"]).exists()]
    return out


def pick_scene(phase: str | None, hour_jst: int) -> str:
    """世界の局面（state.json の phase）と実時刻から場面を決める。"""
    if phase == "予兆":
        return "予兆"
    if phase in ("崩壊", "終焉期間", "全滅"):
        return "崩壊"
    return "夜" if (hour_jst >= NIGHT_FROM_H or hour_jst < NIGHT_TO_H) else "平和"


def decode(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ar", str(OUT_SR), "-ac", "2", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw[: len(raw) // 4 * 4], np.int16).reshape(-1, 2)


class Bgm20:
    """曲を n サンプルずつ取り出せる再生機（クロスフェード込み）。render() だけが音を進める。"""

    def __init__(self, tracks: dict[str, list[dict]], d: Path = BGM20_DIR, loader=decode):
        self.tracks, self.dir, self.loader = tracks, d, loader
        self.next_idx = {g: 0 for g in tracks}
        self.scene: str | None = None
        self.cur = self.cur_pos = None            # 流している曲（int16）とその位置
        self.old = self.old_pos = None            # クロスフェードで消えていく曲
        self.fade = 0                             # クロスフェードの残りサンプル
        self.title = None
        self.on_start = lambda title, track: None

    def _start(self, scene: str):
        lst = self.tracks[scene]
        t = lst[self.next_idx[scene] % len(lst)]
        self.next_idx[scene] = (self.next_idx[scene] + 1) % len(lst)
        audio = self.loader(self.dir / t["file"])
        if self.cur is not None:
            self.old, self.old_pos = self.cur, self.cur_pos
            self.fade = int(XFADE_S * OUT_SR)
        self.cur, self.cur_pos, self.title = audio, 0, t["title"]
        self.on_start(t["title"], t)

    def set_scene(self, scene: str):
        if scene == self.scene or not self.tracks.get(scene):
            return
        self.scene = scene
        self._start(scene)                       # 場面が変わったら曲の途中でもすぐクロスフェードで切り替える

    @staticmethod
    def _take(a: np.ndarray, pos: int, n: int) -> np.ndarray:
        x = a[pos: pos + n].astype(np.float32) / 32768
        return x if len(x) == n else np.concatenate([x, np.zeros((n - len(x), 2), np.float32)])

    def render(self, n: int) -> np.ndarray:
        if self.cur is None:
            return np.zeros((n, 2), np.float32)
        if self.fade == 0 and len(self.cur) - self.cur_pos <= int(XFADE_S * OUT_SR) + n and self.scene:
            self._start(self.scene)              # 曲の終わり: 次の曲を XFADE_S 前から重ねる（最後の曲の次は最初の曲）
        out = self._take(self.cur, self.cur_pos, n)
        if self.old is not None:
            k = min(n, self.fade)
            w = np.zeros(n, np.float32)           # 新しい曲の重み（0→1）。消える曲は √(1-w) 側ではなく線形で足して一定の音量にする
            w[:k] = (1 - (self.fade - np.arange(k)) / (XFADE_S * OUT_SR)).astype(np.float32)
            w[k:] = 1.0
            old = self._take(self.old, self.old_pos, n)
            out = out * w[:, None] + old * (1 - w)[:, None]
            self.old_pos += n
            self.fade -= k
            if self.fade == 0:
                self.old = self.old_pos = None
        self.cur_pos += n
        return out


def run_player(voice, scene_fn=None, poll_s: float = 0.5):
    """Voice.music_player から呼ばれる。バッファ（voice.music）に先読みして入れる。フラグが付いたら戻る。"""
    tracks = load_tracks()
    player = Bgm20(tracks)

    def on_start(title, t):
        voice.song = title
        try:
            (voice.song_dir / "song.json").write_text(json.dumps(
                {"title": title, "by": "富士創世記オリジナル", "voice": t.get("voice", "なし"), "t": time.time()}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        voice.note(f"BGM: {t['no']:02d} {title}（{t['scene']}・声: {t.get('voice', 'なし')}）")
    player.on_start = on_start
    voice.music_gain, voice.duck, voice.release = GAIN, DUCK, DUCK_RELEASE
    step = OUT_SR // 2
    while not voice.stop.is_set() and not legacy_requested():
        player.set_scene((scene_fn or (lambda: pick_scene(None, time.localtime().tm_hour)))())
        if len(voice.music) > OUT_SR * 4:
            time.sleep(poll_s)
            continue
        x = player.render(step)
        with voice.lock:
            voice.music = np.concatenate([voice.music, x])
