"""知的種族の基盤（SPEC: 富士山から全知的種族がランダムに誕生・種族別寿命の基準値案）。

PROVISIONAL_* は「テスト用の仮設定」。本番の確定値ではない（抽選割合・成人年齢は未確定。SPEC 参照）。
寿命は SPEC の基準値案（人間80・獣人100・ドワーフ200・魔族400・エルフ600・龍族1500 年）。
"""
from __future__ import annotations

SPECIES = [
    # name, 寿命(年), 成人年齢(年・暫定), 食料の必要量(人間=1・暫定)
    {"name": "人間", "life": 80, "adult": 15, "food": 1.0},
    {"name": "獣人", "life": 100, "adult": 15, "food": 1.2},
    {"name": "ドワーフ", "life": 200, "adult": 30, "food": 1.1},
    {"name": "魔族", "life": 400, "adult": 50, "food": 0.8},
    {"name": "エルフ", "life": 600, "adult": 60, "food": 0.7},
    {"name": "龍族", "life": 1500, "adult": 100, "food": 2.0},
]

# 富士出生の種族抽選（暫定・テスト用。SPEC で「種族別抽選比率は未決定」）
PROVISIONAL_FUJI_WEIGHTS = [0.40, 0.20, 0.15, 0.10, 0.10, 0.05]
