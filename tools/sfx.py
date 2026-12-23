"""配信の効果音（MUSE_TASK:009）: 実際の事件に合わせて短い合成音を鳴らす（音源は使わない・著作権の心配なし）。

- 誕生（コメント参加）: きらきらの上がる 3 音 / 結婚: 鐘 2 つ / 戦争の始まり: 低い太鼓とホルン / 参加者・英雄の死: 低く静かな鐘
  建国: ファンファーレ 3 音 / ダンジョンの完全攻略: 勝利の上がる 4 音
- どの事件で鳴らすかは events.jsonl の 1 行（JSON の文字列）だけから決める（match）。演出だけで鳴らすことはない
"""
from __future__ import annotations

import json
import re

import numpy as np

SR = 48000
PRIORITY = ["clear", "found", "war", "death", "marry", "birth"]          # 同時に起きたら左ほど優先（1 つだけ鳴らす）


def _tone(f: float, dur: float, kind: str = "sine", decay: float = 4.0, vol: float = 1.0) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    if kind == "bell":
        w = np.sin(2 * np.pi * f * t) + 0.5 * np.sin(2 * np.pi * f * 2.76 * t) * np.exp(-t * 6) + 0.25 * np.sin(2 * np.pi * f * 5.4 * t) * np.exp(-t * 10)
    elif kind == "brass":
        w = sum(np.sin(2 * np.pi * f * k * t) / k for k in range(1, 6)) * 0.6
    else:
        w = np.sin(2 * np.pi * f * t)
    env = np.exp(-t * decay) * np.minimum(1.0, t / 0.008)               # 立ち上がり 8ms（プチッと鳴らない）
    return (w * env * vol).astype(np.float32)


def _seq(notes, gap: float, **kw) -> np.ndarray:
    parts = [(int(SR * gap * i), _tone(f, **kw)) for i, f in enumerate(notes)]
    out = np.zeros(max(o + len(x) for o, x in parts), np.float32)
    for o, x in parts:
        out[o:o + len(x)] += x
    return out


def _noise_hit(dur: float, decay: float) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    rng = np.random.default_rng(7)
    n = rng.normal(0, 1, t.size).astype(np.float32)
    n = np.convolve(n, np.ones(40) / 40, mode="same")                     # 低い音だけ残す（太鼓の胴鳴り）
    return (n * np.exp(-t * decay) * 3).astype(np.float32)


def build() -> dict[str, np.ndarray]:
    s = {
        "birth": _seq([1046.5, 1318.5, 1568.0, 2093.0], 0.07, dur=0.6, decay=7, vol=0.5),
        "marry": _seq([880.0, 659.3], 0.32, dur=1.4, kind="bell", decay=2.5, vol=0.55),
        "found": _seq([392.0, 523.3, 659.3], 0.16, dur=0.9, kind="brass", decay=2.0, vol=0.35),
        "clear": _seq([523.3, 659.3, 784.0, 1046.5], 0.11, dur=0.9, kind="brass", decay=2.2, vol=0.35),
        "death": _tone(220.0, 2.5, kind="bell", decay=1.6, vol=0.5),
    }
    drum = _noise_hit(0.7, 6)
    war = np.zeros(int(SR * 1.6), np.float32)
    war[: drum.size] += drum
    war[int(SR * 0.35): int(SR * 0.35) + drum.size] += drum * 0.8
    horn = _tone(146.8, 1.1, kind="brass", decay=1.5, vol=0.3)
    war[int(SR * 0.5): int(SR * 0.5) + horn.size] += horn
    s["war"] = war
    out = {}
    for k, x in s.items():
        x = x / max(1e-6, float(np.abs(x).max()))                         # 種類ごとに最大を揃える（全体の音量は golive の SE_GAIN）
        out[k] = np.stack([x, x], axis=1)
    return out


_WAR = re.compile(r"宣戦|戦争が始まった")
_FOUND = re.compile(r"が建国された")
_CLEAR = re.compile(r"完全に攻略された")
_HERO_DEATH = re.compile(r"英雄.*亡くな")


def match(line: str) -> str | None:
    """events.jsonl の 1 行 → 効果音の種類（無ければ None）。"""
    try:
        e = json.loads(line)
    except ValueError:
        return None
    t, txt = e.get("type"), e.get("text", "")
    if _CLEAR.search(txt):
        return "clear"
    if _FOUND.search(txt):
        return "found"
    if _WAR.search(txt):
        return "war"
    if t == "訃報" or _HERO_DEATH.search(txt):
        return "death"
    if t == "結婚":
        return "marry"
    if t == "出生" and e.get("name_source") == "コメント":
        return "birth"
    return None


def pick(lines) -> str | None:
    kinds = {k for k in (match(ln) for ln in lines) if k}
    return next((k for k in PRIORITY if k in kinds), None)
