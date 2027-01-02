"""個体成長（SPEC: 個体成長・才能・個体差・才能の遺伝・職業・転職）。

- 分野別の才能ランク F〜SSS（成長倍率と抽選率は SPEC の基準値案）。才能は「伸びやすさ」で、実際の能力とは別
- 行動で分野の経験値が増え、能力（ability）は 経験 × 才能の倍率 で伸びる。レベル = 経験から計算
- 職業は 本人の能力・才能・性格 と 集落の人材需要 で選ぶ。転職しても職業ごとの経験は残る
- 自然出生の才能は 両親（6 割）・祖父母（隔世 1.5 割）・突然変異（2.5 割）。優秀な両親から才能の低い子も生まれる
"""
from __future__ import annotations

import numpy as np

FIELDS = ["戦闘", "魔法", "研究", "生産", "商業", "政治", "統率", "教育", "繁殖", "環境適応"]
F_COMBAT, F_MAGIC, F_RESEARCH, F_PROD, F_TRADE, F_POLITICS, F_LEAD, F_EDU, F_FERT, F_ADAPT = range(10)
RANKS = ["F", "E", "D", "C", "B", "A", "S", "SS", "SSS"]
RANK_MULT = np.array([0.5, 0.8, 1.0, 1.2, 1.5, 2.0, 3.0, 5.0, 10.0], np.float32)
RANK_P = np.array([0.10, 0.20, 0.35, 0.20, 0.10, 0.04, 0.009, 0.0009, 0.0001])
RANK_P = RANK_P / RANK_P.sum()

JOBS = ["なし", "狩人", "採集者", "農民", "大工", "研究者", "長", "商人", "鉱夫", "冒険者", "漁師", "遺跡調査員", "鍛冶師",
        "錬金術師", "魔道具師", "医師", "歴史家", "建築家", "芸術家", "魔物使い", "教師", "吟遊詩人", "音楽家"]   # 13〜: MUSE_TASK:049・21〜: 1/2 吟遊詩人・音楽家（既存の ID は動かさない）
J_NONE, J_HUNTER, J_GATHER, J_FARMER, J_BUILDER, J_RESEARCH, J_LEADER, J_MERCHANT, J_MINER, J_ADVENTURER, J_FISHER, J_RUINS, J_SMITH = range(13)
J_ALCH, J_ARTIF, J_DOCTOR, J_HIST, J_ARCH, J_ARTIST, J_TAMER, J_TEACHER = range(13, 21)
J_BARD, J_MUSIC = 21, 22
SPECIAL_JOBS = frozenset([J_ADVENTURER, J_RUINS, J_SMITH, *range(13, 23)])   # 集落の職の割り振りで動かさない職   # J_SMITH（GPT_TASK:045 鍛冶師）も JOB_FIELD に入れない   # J_RUINS は JOB_FIELD に入れない（古い保存の job_exp の幅を変えない）
JOB_FIELD = {J_HUNTER: F_COMBAT, J_GATHER: F_PROD, J_FARMER: F_PROD, J_BUILDER: F_PROD, J_RESEARCH: F_RESEARCH, J_LEADER: F_LEAD,
             J_MERCHANT: F_TRADE, J_MINER: F_PROD, J_ADVENTURER: F_COMBAT, J_FISHER: F_PROD}


def draw_ranks(rng: np.random.Generator, n: int) -> np.ndarray:
    return rng.choice(len(RANKS), size=(n, len(FIELDS)), p=RANK_P).astype(np.int8)


def inherit_ranks(rng: np.random.Generator, mother: np.ndarray, father: np.ndarray, grand: np.ndarray | None) -> np.ndarray:
    """子の才能（分野ごと）: 両親の平均 ±1（6 割）／祖父母から隔世（1.5 割）／突然変異で新しく抽選（2.5 割）。"""
    k = len(FIELDS)
    u = rng.random(k)
    base = np.rint((mother.astype(np.float32) + father) / 2 + rng.integers(-1, 2, k)).astype(np.int8)
    out = np.where(u < 0.6, base, draw_ranks(rng, 1)[0])
    if grand is not None:
        out = np.where((u >= 0.6) & (u < 0.75), grand, out)
    return np.clip(out, 0, len(RANKS) - 1).astype(np.int8)


def level_of(exp: np.ndarray) -> np.ndarray:
    return np.floor(np.sqrt(np.maximum(exp, 0) / 10)).astype(np.int16)
