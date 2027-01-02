"""職業コマンドの共通の登録（GPT_TASK:046-ADD）。新しい職業は JOBS に 1 件足すだけで、コマンド・受付・案内に出る。

- 依存はこのファイルだけ（numpy などを読み込まない）。tools/yt_chat.py・broadcast/yt_meta.py・博物館・ひまりが同じ表を使う
- impl=False の職業は「準備中」: コマンドは認識するが、就職の受付はしない（受付可能と偽らない）。ゲーム内の機能を足して impl=True にする
- コマンドは厳密な一致だけ（部分一致にしない）。全角/半角・前後の空白・記号のあとの空白は normalize で揃える
"""
from __future__ import annotations

import re
import unicodedata

# announce=False: コマンドは受け付けるが、画面・概要欄の案内にはまだ出さない（実際の配信で効果を確認してから案内する）
# name: 職業名 / short: 短縮コマンド / formal: 正式名コマンド / alias: 互換・表記ゆれ / impl: ゲーム内の実機能があるか / effect: 効果の説明（案内に出る）
JOBS: dict[str, dict] = {
    "遺跡調査員": {"short": "遺跡", "formal": "遺跡調査員", "alias": ("調査員", "遺跡調査", "調査"), "impl": True,
                "effect": "遺跡を調べて、知識と材料を集落へ持ち帰る"},
    "鍛冶師": {"short": "鍛冶", "formal": "鍛冶師", "alias": ("鍛冶職人", "鍛治", "鍛治師", "かじ", "カジ"), "impl": True,
              "effect": "武具を打つ。名品には銘が付いて名前が残る。鍛冶師のあいだは英雄にならない"},
    "錬金術師": {"short": "錬金", "formal": "錬金術師", "alias": (), "impl": True, "effect": "薬を調合して病人を救い、金属を精錬する。希少な処方に名が残る"},
    "魔道具師": {"short": "魔道具", "formal": "魔道具師", "alias": (), "impl": True, "effect": "魔力で灯火や護符などの道具を作り、集落を守る"},
    "医師": {"short": "医師", "formal": "医者", "alias": (), "impl": True, "effect": "病人とけが人を診て治す。疫病の時は手当てで死亡を減らす"},
    "歴史家": {"short": "歴史", "formal": "歴史家", "alias": (), "impl": True, "effect": "実際の出来事を年代記にまとめ、後の世に残す"},
    "建築家": {"short": "建築", "formal": "建築家", "alias": (), "impl": True, "effect": "神殿・図書館・闘技場・城を建てる。大きなものは世界遺産に"},
    "芸術家": {"short": "芸術", "formal": "芸術家", "alias": (), "impl": True, "effect": "楽曲・文学・彫刻・絵画を創り、集落の文化と幸福を高める"},
    "魔物使い": {"short": "魔物", "formal": "魔物使い", "alias": (), "impl": True, "effect": "魔物を手なずけて番や掃除をさせ、襲撃を退ける"},
    "教師": {"short": "教師", "formal": "先生", "alias": (), "impl": True, "effect": "子どもと大人に教える。教え子が育てば名が残る"},
    "吟遊詩人": {"short": "吟遊", "formal": "吟遊詩人", "alias": ("詩人", "バード"), "impl": True, "effect": "ほかの集落を回って、本当の出来事や英雄の歌を歌う。歌は作品として残る"},
    "音楽家": {"short": "音楽", "formal": "音楽家", "alias": ("演奏家", "ミュージシャン"), "impl": True, "effect": "曲を作って演奏会を開き、集落の幸福と文化を高める。名曲に名が残る"},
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
        if not j.get("announce", True):                       # 実機能はあるが、配信で効果を確かめるまで案内に出さない（MUSE_TASK:049。確認後に announce を消す）
            continue
        cmds = "・".join(f"「！{w}」" for w in dict.fromkeys((j["short"], j["formal"])))
        out.append(f"{n}: {cmds}（{j['effect']}）" if j["impl"] else f"{n}: {cmds}（準備中・導入までは受け付けません）")
    return out
