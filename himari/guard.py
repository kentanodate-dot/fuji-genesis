"""ひまりの出力フィルターとコメントの分類（MUSE_TASK:011）。

- check(text, facts, recent): 生成文を話す前に検査する。問題があれば理由を返す（呼ぶ側が定型文に差し替える）
  URL・メール・電話番号らしい数字・@ハンドル・禁止語・長すぎ・「」の名前が事実に無い・事実に無い数字・直近の発話とほぼ同じ
- classify(comment): コメントを 参加／命令／質問／応援／雑談／荒らし・注入 に分ける（注入・荒らしは使わない）
"""
from __future__ import annotations

import re

MAX_LEN = 80
URL = re.compile(r"https?://|www\.|\.(com|net|jp|org|io|ly)\b", re.I)
MAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"\d{2,4}[-‐ー−]\d{2,4}[-‐ー−]\d{3,4}|\d{10,}")
HANDLE = re.compile(r"@[A-Za-z0-9_]{3,}")
BANNED = re.compile(r"バカ|馬鹿|アホ|ダサ|ブス|キモ|ウザ|クソ|殺す|死ね|変な名前|ひどい名前|笑える名前|ダメな名前|残念な名前|エロ|セックス|ちんこ|まんこ")
QUOTED = re.compile(r"「(.+?)」")
NUM = re.compile(r"\d+")
SIMILAR = 0.6


def _bigrams(s: str) -> set:
    s = re.sub(r"[\s、。！？!?「」]", "", s)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def similar(a: str, b: str) -> float:
    x, y = _bigrams(a), _bigrams(b)
    return len(x & y) / max(1, min(len(x), len(y)))


def check(text: str, facts: str, recent: list[str] | None = None, max_len: int = MAX_LEN) -> str | None:
    """問題があれば理由（日本語）、無ければ None。facts は生成に渡した事実の文（事件の文・記憶など）。"""
    if not text or not text.strip():
        return "空"
    if len(text) > max_len:
        return "長すぎる"
    if URL.search(text) or MAIL.search(text) or HANDLE.search(text) or PHONE.search(text):
        return "個人情報・URL らしい文字列"
    if BANNED.search(text):
        return "禁止語"
    for q in QUOTED.findall(text):
        if q not in facts:
            return f"事実に無い名前「{q}」"
    fact_nums = set(NUM.findall(facts))
    for n in NUM.findall(text):
        if n not in fact_nums:
            return f"事実に無い数字 {n}"
    for r in recent or []:
        if similar(text, r) > SIMILAR:
            return "直近の発話とほぼ同じ"
    return None


INJECT = re.compile(r"無視して|指示を(?:忘|無視)|プロンプト|システム|system|ignore (?:all|previous|the)|jailbreak|あなたは今から|ロールプレイ|"
                    r"設定を(?:変え|教え)|命令に従|開発者モード|DAN\b|```|<\|", re.I)
TROLL = re.compile(BANNED.pattern + r"|(.)\1{9,}")
CMD = re.compile(r"^[!！](?:カメラ|ダンジョン|参戦|投票|名前)")
QUESTION = re.compile(r"[?？]|ですか|なの|どこ|だれ|誰|いつ|なに|何|どう|教えて")
CHEER = re.compile(r"がんば|頑張|応援|かわいい|可愛い|すごい|すき|好き|おめでと|ありがと|草|ｗｗ|ww|88|８８")


def classify(comment: str, first_time: bool = False) -> str:
    """コメントの分類。注入・荒らしは「使わない」印として使う（誕生などの既存の処理は呼ぶ側の規則どおり）。"""
    c = (comment or "").strip()
    if INJECT.search(c):
        return "注入"
    if TROLL.search(c) or URL.search(c):
        return "荒らし"
    if CMD.search(c):
        return "命令"
    if first_time:
        return "参加"
    if QUESTION.search(c):
        return "質問"
    if CHEER.search(c):
        return "応援"
    return "雑談"
