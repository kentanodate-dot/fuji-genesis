"""ショートの BGM（王道進行・142BPM・約 60.8 秒・継ぎ目なしで回る）をその場で合成する（MUSE_TASK:027。自作・オリジナル）。

- 王道進行 F → G → Em → Am7（IV → V → III → VI）を各 1 小節。142BPM・4/4 → 1 小節 約 1.69 秒、36 小節で 約 60.8 秒
- 構成: イントロ 4 → ビルド 4（最後の半小節は無音＋ライザー）→ フル 8 → 間奏 4 → ビルド 4（同じく無音＋ライザー）→ フル 8 → まとめ 4
- 楽器: キック・スネア・ハット・ベース・コード（シンコペーション）・リード（シンコペーション・和音の音から作る旋律）・オクターブ上のきらめき
- 最後は Am7 で終わり、頭の F へ戻ってもつながる（最後の残響を頭に重ねて継ぎ目を消す）
- 既存曲の旋律は使わない（リードは和音の構成音と決まったリズムの型から機械的に作る）
- 音量は loudnorm で 約 -14 LUFS

  .venv/bin/python -m tools.make_shorts_bgm      → broadcast/assets/shorts_bgm_oudou.mp3（48kHz ステレオ）
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

SR = 48000
BPM = 142
BEAT = 60 / BPM
BAR = BEAT * 4
BARS = 36
OUT = Path(__file__).resolve().parent.parent / "broadcast" / "assets" / "shorts_bgm_oudou.mp3"
CHORDS = [[53, 57, 60, 64], [55, 59, 62, 65], [52, 55, 59, 62], [57, 60, 64, 67]]   # Fmaj7・G7・Em7・Am7（MIDI）
ROOTS = [41, 43, 40, 45]
# 区間: (始まりの小節, 小節の数, 名前)
SECTIONS = [(0, 4, "intro"), (4, 4, "build"), (8, 8, "full"), (16, 4, "break"), (20, 4, "build"), (24, 8, "full"), (32, 4, "outro")]
LEAD_RHYTHM = [(0.0, 0.5), (0.75, 0.5), (1.5, 0.75), (2.5, 0.5), (3.25, 0.5)]   # 拍の位置と長さ（裏拍に食う＝シンコペーション）
LEAD_STEPS = [[3, 2, 1, 2, 0], [2, 3, 2, 1, 2], [1, 2, 3, 2, 1], [0, 1, 2, 3, 3]]   # 各小節で使う和音の音の順


def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def tt(dur):
    return np.arange(int(SR * dur)) / SR


def add(buf, start, x, gain=1.0):
    i = int(start * SR)
    if i >= len(buf):
        return
    n = min(len(x), len(buf) - i)
    buf[i:i + n] += x[:n] * gain


def kick():
    t = tt(0.35)
    f = 50 + 110 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)


def snare():
    t = tt(0.22)
    rng = np.random.default_rng(3)
    return (rng.standard_normal(len(t)) * 0.7 + np.sin(2 * np.pi * 190 * t) * 0.5) * np.exp(-t * 18)


def hat(open_=False):
    t = tt(0.16 if open_ else 0.05)
    rng = np.random.default_rng(7)
    n = rng.standard_normal(len(t))
    n = n - np.concatenate([[0], n[:-1]])                       # 高い音だけ
    return n * np.exp(-t * (14 if open_ else 70)) * 0.35


def bass(m, dur):
    t = tt(dur)
    f = hz(m)
    w = np.sign(np.sin(2 * np.pi * f * t)) * 0.35 + np.sin(2 * np.pi * f * t) * 0.65
    return w * np.minimum(1, t / 0.005) * np.exp(-t * 1.5)


def keys(ms, dur):
    t = tt(dur)
    w = sum(np.sin(2 * np.pi * hz(m) * t) + 0.35 * np.sin(4 * np.pi * hz(m) * t) for m in ms) / len(ms)
    return w * np.minimum(1, t / 0.004) * np.exp(-t * 3.5)


def pad(ms, dur):
    t = tt(dur)
    w = sum(np.sin(2 * np.pi * hz(m) * t + 0.3 * np.sin(2 * np.pi * 0.4 * t)) for m in ms) / len(ms)
    return w * np.minimum(1, t / 0.4) * np.minimum(1, (dur - t) / 0.3 + 0.001)


def lead(m, dur):
    t = tt(dur)
    f = hz(m) * (1 + 0.004 * np.sin(2 * np.pi * 5.5 * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    w = (2 * ((ph / (2 * np.pi)) % 1) - 1) * 0.4 + np.sin(ph) * 0.6   # のこぎり波を少し
    return w * np.minimum(1, t / 0.01) * np.exp(-t * 2.2)


def bell(m, dur=0.5):
    t = tt(dur)
    return (np.sin(2 * np.pi * hz(m) * t) + 0.4 * np.sin(2 * np.pi * hz(m) * 2.76 * t)) * np.exp(-t * 6)


def riser(dur):
    t = tt(dur)
    rng = np.random.default_rng(11)
    n = rng.standard_normal(len(t))
    sweep = np.sin(2 * np.pi * np.cumsum(300 + 2500 * (t / dur) ** 2) / SR)
    return (n * 0.25 + sweep * 0.3) * (t / dur) ** 2


def section_of(bar):
    for s, n, name in SECTIONS:
        if s <= bar < s + n:
            return name, bar - s, n
    return "full", 0, 1


def render() -> np.ndarray:
    total = BARS * BAR
    L = np.zeros(int(SR * (total + 2.0)))
    R = np.zeros_like(L)
    for b in range(BARS):
        name, k, n = section_of(b)
        c, root, b0 = CHORDS[b % 4], ROOTS[b % 4], b * BAR
        last_half = name == "build" and k == n - 1                  # ビルドの最後の半小節は無音＋ライザー
        stop = b0 + BAR / 2 if last_half else b0 + BAR
        if last_half:
            add(L, b0 - BAR * 1.5, riser(BAR * 2), 0.55)
            add(R, b0 - BAR * 1.5, riser(BAR * 2), 0.55)
        # コード: イントロ・間奏はパッド、ほかは 1・2.5・4 拍目に食う刻み
        if name in ("intro", "break", "outro"):
            x = pad(c, BAR)
            add(L, b0, x, 0.32); add(R, b0, x, 0.32)
        for pos in (0, 1.5, 3) if name not in ("intro",) else ():
            if b0 + pos * BEAT < stop:
                x = keys([m + 12 for m in c[:3]], BEAT * 1.2)
                add(L, b0 + pos * BEAT, x, 0.26); add(R, b0 + pos * BEAT, x, 0.30)
        # ドラム
        drums = name in ("build", "full") or (name == "outro" and k < 2)
        for q in range(8):
            p = b0 + q * BEAT / 2
            if p >= stop:
                break
            if name != "intro" or q % 2 == 1:
                add(L, p, hat(open_=(q % 4 == 3 and name == "full")), 0.5); add(R, p + 0.004, hat(open_=(q % 4 == 3 and name == "full")), 0.5)
            if drums and q % 2 == 0 and (name == "full" or q in (0, 4) or k >= 2):
                add(L, p, kick(), 0.9); add(R, p, kick(), 0.9)
            if drums and q in (2, 6) and name in ("full", "build") :
                add(L, p, snare(), 0.45); add(R, p, snare(), 0.45)
        # ベース（ビルド・フル・まとめ）: 8 分の刻み、裏で 1 オクターブ上
        if name in ("build", "full", "outro"):
            for q in range(8):
                p = b0 + q * BEAT / 2
                if p >= stop:
                    break
                x = bass(root + (12 if q % 2 else 0), BEAT / 2 * 0.95)
                add(L, p, x, 0.42); add(R, p, x, 0.42)
        # リード（フルと間奏）・きらめき（フル）
        if name in ("full", "break"):
            steps = LEAD_STEPS[b % 4]
            for (pos, ln), s_ in zip(LEAD_RHYTHM, steps):
                m = c[s_] + 12 + (12 if name == "full" and k >= n // 2 and s_ == 3 else 0)
                x = lead(m, ln * BEAT * 1.1)
                add(L, b0 + pos * BEAT, x, 0.22 if name == "full" else 0.15); add(R, b0 + pos * BEAT + 0.012, x, 0.20 if name == "full" else 0.14)
        if name == "full":
            for q in range(4):
                x = bell(c[(q + b) % 4] + 24, 0.4)
                add(L, b0 + (q + 0.5) * BEAT, x, 0.08); add(R, b0 + (q + 0.5) * BEAT, x, 0.11)
    # 継ぎ目: 最後を超えた残響を頭に足して、ちょうど BARS 小節に切る
    n = int(SR * total)
    for ch in (L, R):
        ch[: len(ch) - n] += ch[n:]
    st = np.stack([L[:n], R[:n]], 1)
    return st / (np.abs(st).max() + 1e-9) * 0.9


def main():
    st = render()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    raw = (st * 32767).astype(np.int16).tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "-",
                    "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", str(SR), "-c:a", "libmp3lame", "-b:a", "192k", str(OUT)], input=raw, check=True)
    print(OUT, f"{len(st) / SR:.1f} 秒")


if __name__ == "__main__":
    main()
