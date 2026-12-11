"""知的種族（SPEC: 富士山から全知的種族がランダムに誕生・種族別寿命・種族別の食料と生存条件・混血と新種族）。

基本の 7 種族（寿命は SPEC の基準値案。不死族は老衰なし）。成人年齢・繁殖・需要などは暫定値。
- 不死族: 老衰で死なない。食べ物ではなく魔力で生きる（毎回 1 の魔力。自分の魔力か土地の魔力。足りなければ弱って死ぬ）。子は産まない
混血: 子を産める 6 種族のうち 2 つの組み合わせ（15 通り）を最初から用意（ID が世界で一定になるように）。
  能力値は両親の種族の平均、繁殖はやや下がる（混血が常に有利にならないように）。血の割合は一人ひとりが持つ（sim.blood）
  一方の血が 8 割を超えれば、その種族に戻る（先祖返り）。3 世代以上・50 人以上で安定した混血は「新種族」として認められる（シミュレーションごと）
富士出生の抽選の重み: SPEC の初期案（人間40・獣人20・エルフ15・ドワーフ15・魔族8・龍族1・不死族1%）。前の期の繁栄で変わる（peoples.py）
"""
from __future__ import annotations

BASE = [
    # 寿命(年)・成人年齢(年・暫定)・食料の必要量(人間=1・暫定)・繁殖能力・繁殖の終わり・出産間隔・魔力（暫定）
    {"name": "人間", "life": 80, "adult": 15, "food": 1.0, "fert": 1.0, "fert_end": 45, "interval": 2, "mana": 1.0},
    {"name": "獣人", "life": 100, "adult": 15, "food": 1.2, "fert": 1.2, "fert_end": 50, "interval": 1.5, "mana": 1.2},
    {"name": "ドワーフ", "life": 200, "adult": 30, "food": 1.1, "fert": 0.4, "fert_end": 120, "interval": 5, "mana": 0.6},
    {"name": "魔族", "life": 400, "adult": 50, "food": 0.8, "fert": 0.2, "fert_end": 250, "interval": 10, "mana": 2.0},
    {"name": "エルフ", "life": 600, "adult": 60, "food": 0.7, "fert": 0.12, "fert_end": 350, "interval": 20, "mana": 2.5},
    {"name": "龍族", "life": 1500, "adult": 100, "food": 2.0, "fert": 0.03, "fert_end": 800, "interval": 50, "mana": 3.0},
    {"name": "不死族", "life": 1e9, "adult": 20, "food": 0.0, "fert": 0.0, "fert_end": 0, "interval": 1, "mana": 2.0, "undead": True},
]
UNDEAD = 6
BREEDING = list(range(6))
PAIRS = [(a, b) for a in BREEDING for b in BREEDING if a < b]


def _hybrid(a, b):
    A, B = BASE[a], BASE[b]
    avg = lambda k: (A[k] + B[k]) / 2
    return {"name": f"{A['name']}と{B['name']}の混血", "life": avg("life"), "adult": avg("adult"), "food": avg("food"),
            "fert": avg("fert") * 0.6, "fert_end": avg("fert_end"), "interval": avg("interval"), "mana": avg("mana"),
            "pair": (a, b), "hybrid": True}


SPECIES = BASE + [_hybrid(a, b) for a, b in PAIRS]
PAIR_ID = {p: len(BASE) + k for k, p in enumerate(PAIRS)}
N_BASE = len(BASE)

# 富士出生の初期の重み（SPEC の初期案。混血・新種族は 0 から。peoples.py がシーズンごとに更新する）
FUJI_INIT = {"人間": 0.40, "獣人": 0.20, "エルフ": 0.15, "ドワーフ": 0.15, "魔族": 0.08, "龍族": 0.01, "不死族": 0.01}
PROVISIONAL_FUJI_WEIGHTS = [FUJI_INIT.get(s["name"], 0.0) for s in SPECIES]
