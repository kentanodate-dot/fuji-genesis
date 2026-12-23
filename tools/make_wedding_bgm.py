"""結婚式の短い BGM（約 18 秒）をその場で合成する（GPT_TASK:029-4。自作・オリジナル。既存曲や外部の音源は使わない）。

ピアノ風の分散和音（減衰する倍音）＋弦のパッド（ゆっくり立ち上がる和音）＋鐘（非整数倍音）を numpy で作る。
コード進行 C - G - Am - F - C - F - G - C（ありふれた進行。旋律は持たない）。
  .venv/bin/python -m tools.make_wedding_bgm      → broadcast/assets/wedding.mp3（48kHz ステレオ）
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

SR = 48000
BAR = 2.25
OUT = Path(__file__).resolve().parent.parent / "broadcast" / "assets" / "wedding.mp3"
CHORDS = [("C", [60, 64, 67]), ("G", [55, 59, 62]), ("Am", [57, 60, 64]), ("F", [53, 57, 60]),
          ("C", [60, 64, 67]), ("F", [53, 57, 60]), ("G", [55, 59, 62]), ("C", [60, 64, 67, 72])]


def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def piano(f, dur):
    t = np.arange(int(SR * dur)) / SR
    env = np.exp(-t * 2.2) * np.minimum(1, t / 0.005)
    w = sum(a * np.sin(2 * np.pi * f * k * t) for k, a in ((1, 1.0), (2, 0.45), (3, 0.2), (4, 0.1)))
    return w * env


def pad(fs, dur):
    t = np.arange(int(SR * dur)) / SR
    env = np.minimum(1, t / 0.6) * np.minimum(1, (dur - t) / 0.6)
    w = sum(np.sin(2 * np.pi * f * t) + 0.5 * np.sin(2 * np.pi * f * 1.003 * t) + 0.3 * np.sin(2 * np.pi * f * 2 * t) for f in fs)
    return w * env / len(fs)


def bell(f, dur=2.5):
    t = np.arange(int(SR * dur)) / SR
    w = sum(a * np.sin(2 * np.pi * f * r * t) * np.exp(-t * d) for r, a, d in ((1, 1, 1.6), (2.76, 0.5, 2.5), (5.4, 0.25, 4), (8.9, 0.12, 6)))
    return w * np.minimum(1, t / 0.002)


def render() -> np.ndarray:
    total = len(CHORDS) * BAR + 2.5
    L = np.zeros(int(SR * total))
    R = np.zeros_like(L)

    def add(buf, x, at, gain):
        i = int(at * SR)
        n = min(len(x), len(buf) - i)
        buf[i:i + n] += x[:n] * gain

    for b, (_, notes) in enumerate(CHORDS):
        t0 = b * BAR
        p = pad([hz(m - 12) for m in notes[:3]], BAR + 0.3)
        add(L, p, t0, 0.18)
        add(R, p, t0, 0.18)
        arp = notes[:3] + [notes[0] + 12, notes[2], notes[1]]
        for k, m in enumerate(arp):
            x = piano(hz(m), 1.6)
            pan = 0.35 + 0.3 * (k % 2)
            add(L, x, t0 + k * BAR / 6, 0.22 * (1 - pan))
            add(R, x, t0 + k * BAR / 6, 0.22 * pan)
        if b % 2 == 0 or b == len(CHORDS) - 1:
            bl = bell(hz(notes[0] + 24))
            add(L, bl, t0, 0.10)
            add(R, bl, t0 + 0.012, 0.10)
    x = np.stack([L, R], 1)
    fade = np.minimum(1, np.arange(len(x)) / (SR * 0.3))[:, None] * np.minimum(1, (len(x) - np.arange(len(x))) / (SR * 1.5))[:, None]
    x *= fade
    return x / max(1e-9, np.abs(x).max()) * 0.8


def main():
    x = render()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pcm = (x * 32767).astype(np.int16).tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "-", "-c:a", "libmp3lame", "-b:a", "160k",
                    str(OUT)], input=pcm, check=True)
    print(OUT, f"{len(x) / SR:.1f} 秒")


if __name__ == "__main__":
    main()
