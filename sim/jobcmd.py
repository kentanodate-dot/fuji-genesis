"""職業コマンドの共通の登録（GPT_TASK:046-ADD）。新しい職業は JOBS に 1 件足すだけで、コマンド・受付・案内に出る。

- 依存はこのファイルだけ（numpy などを読み込まない）。tools/yt_chat.py・broadcast/yt_meta.py・博物館・ひまりが同じ表を使う
- impl=False の職業は「準備中」: コマンドは認識するが、就職の受付はしない（受付可能と偽らない）。ゲーム内の機能を足して impl=True にする
- コマンドは厳密な一致だけ（部分一致にしない）。全角/半角・前後の空白・記号のあとの空白は normalize で揃える
"""
from __future__ import annotations

import re
import unicodedata

# name: 職業名 / short: 短縮コマンド / formal: 正式名コマンド / alias: 互換・表記ゆれ / impl: ゲーム内の実機能があるか / effect: 効果の説明（案内に出る）
JOBS: dict[str, dict] = {
    "遺跡調査員": {"short": "遺跡", "formal": "遺跡調査員", "alias": ("調査員", "遺跡調査", "調査"), "impl": True,
                "effect": "遺跡を調べて、知識と材料を集落へ持ち帰る"},
    "鍛冶師": {"short": "鍛冶", "formal": "鍛冶師", "alias": ("鍛冶職人", "鍛治", "鍛治師", "かじ", "カジ"), "impl": True,
              "effect": "武具を打つ。名品には銘が付いて名前が残る。鍛冶師のあいだは英雄にならない"},
    "錬金術師": {"short": "錬金", "formal": "錬金術師", "alias": (), "impl": False, "effect": "素材から薬や金属を作る"},
    "魔道具師": {"short": "魔道具", "formal": "魔道具師", "alias": (), "impl": False, "effect": "魔力の道具を作る"},
    "医師": {"short": "医師", "formal": "医者", "alias": (), "impl": False, "effect": "病や怪我を治す"},
    "歴史家": {"short": "歴史", "formal": "歴史家", "alias": (), "impl": False, "effect": "世界の出来事を記録する"},
    "建築家": {"short": "建築", "formal": "建築家", "alias": (), "impl": False, "effect": "大きな建物を設計する"},
    "芸術家": {"short": "芸術", "formal": "芸術家", "alias": (), "impl": False, "effect": "芸術で人々の心を動かす"},
    "魔物使い": {"short": "魔物", "formal": "魔物使い", "alias": (), "impl": False, "effect": "魔物と心を通わせる"},
    "教師": {"short": "教師", "formal": "先生", "alias": (), "impl": False, "effect": "知識を次の世代へ教える"},
}

PREFIXES = ("職業", "ジョブ", "参加")                       # 「！職業 鍛冶」「！参加 鍛冶師」の形（互換）
_RE = re.compile(r"^!\s*(?:(?:" + "|".join(PREFIXES) + r")\s*)?(\S+?)[。.!~〜]*$")


def _words() -> dict[str, str]:
    table: dict[str, str] = {}
    for name, j in JOBS.items():
        for w in (name, j["short"], j["formal"], *j["alias"]):
            if table.setdefault(w, name) != name:
                raise ValueError(f"職業コマンドが衝突: {w}")
    return table


WORDS = _words()


def normalize(text: str) -> str:
    """全角の「！」・全角スペース・前後の空白を揃える（NFKC）。"""
    return unicodedata.normalize("NFKC", text or "").replace("　", " ").strip()


def job_choice(text: str) -> str | None:
    """「!鍛冶」「！　鍛冶師」「!参加 医者」など、決まった言葉の時だけ職業名。それ以外は None（部分一致はしない）。"""
    m = _RE.match(normalize(text))
    return WORDS.get(m.group(1)) if m else None


def ready_jobs() -> list[str]:
    return [n for n, j in JOBS.items() if j["impl"]]


def guide_lines() -> list[str]:
    """画面・概要欄・博物館の参加案内の行（職業ごとの短縮コマンドと効果。準備中は明示）。"""
    out = []
    for n, j in JOBS.items():
        cmds = "・".join(f"「！{w}」" for w in dict.fromkeys((j["short"], j["formal"])))
        out.append(f"{n}: {cmds}（{j['effect']}）" if j["impl"] else f"{n}: {cmds}（準備中・導入までは受け付けません）")
    return out
