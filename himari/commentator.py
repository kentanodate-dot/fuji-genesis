"""ひまりの実況（GPT_TASK:012-4。ローカルのみ・配信しない・追加課金なし）。

既存の「ひまり」をそのまま使う: 人格は td-stream/memory/himari.md、声は AivisSpeech のコハクを少し低め（boei3/ctl/voice.py と同じ値）。
どちらも読むだけで変更しない。外部の文章生成 API と声の合成は差し込み式（既定はモック）。
- 実況の材料は実際の事件だけ（live の events.jsonl）。重要度 2 以上を、重要度の高い順・新しい順に話す。数字や事実を作らない
- 重複を抑える: 同じ種類・同じ場所の事件は 60 秒の間に 1 回だけ。待ち行列は 20 件まで（古い普通の事件から捨てる）
- 転生速報（終焉の生存者の転生）は最優先で、定型の速報文で話す
- 話す時は画面をその場所へ切り替える指示（commentary.json の focus）を出す。観戦画面はそれを読む
- 予算: 月 3000 円が目安。呼ぶたびに見積もりの費用を記録し、上限の 95% の手前で文章生成を止め、無料の定型文に切り替える
- 視聴者のコメント（模擬の入力）: 「!名前 <番号> <名前>」だけを命名の受付として読む（終焉の生存者の名簿の番号）。
  それ以外の文は命令として扱わない（文章生成に渡す時も「視聴者の発言」という引用のデータとして渡す）。
  投稿者は名前を保存せず、ハッシュで区別する（連投の対策・監査用。個人情報は公開しない）
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

PERSONA = Path.home() / "services/td-stream/memory/himari.md"     # 既存の人格（読むだけ）
VOICE = {"engine": "aivis", "speaker": 1878365376, "pitch": -0.15}   # 既存の声（コハク・少し低め。boei3 と同じ）
MONTH_YEN = 3000.0
STOP_AT = 0.95
YEN_PER_CALL = 0.6                  # 1 回の見積もり（短い入出力。暫定。実際の値段は API 次第）
DEDUPE_S = 60
QUEUE_MAX = 20
NAME_CMD = re.compile(r"^!名前\s+(\d+)\s+(.{1,40})$")

TEMPLATES = {
    "転生": "速報。終焉を生き延びた魂が、また生まれてきた。{text}",
    "終焉": "うわ、来た。{text}",
    "国家": "国の話。{text}",
    "戦闘": "戦いだ。{text}",
    "伝説": "これは歴史に残るやつ。{text}",
    "宗教": "神さま関係。{text}",
    "技術": "文明が一歩進んだ。{text}",
    "海": "海の話。{text}",
    "地下": "地下で何か起きた。{text}",
}


class Budget:
    """月ごとの見積もり費用の記録（ファイルに残す）。上限の手前で止める。"""
    def __init__(self, path: Path, month_yen=MONTH_YEN):
        self.path, self.cap = Path(path), month_yen
        self.month = time.strftime("%Y-%m")
        d = {}
        if self.path.exists():
            try:
                d = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                d = {}
        self.spent = float(d.get(self.month, 0.0))
        self.data = d

    def can_spend(self, yen) -> bool:
        return self.spent + yen <= self.cap * STOP_AT

    def add(self, yen):
        self.spent += yen
        self.data[self.month] = round(self.spent, 3)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)


def mock_llm(system: str, user: str) -> str:
    """文章生成のモック（外部 API を呼ばない）。事件の文を短く言い換えるだけ（事実を足さない）。"""
    fact = user.split("事件: ", 1)[-1].split("\n", 1)[0]
    return f"{fact[:28]}…って、まじか"


def mock_voice(text: str):
    return b"", 24000


class Himari:
    def __init__(self, out: Path, llm=None, voice=None, budget_path: Path | None = None, roster_fn=None, name_fn=None):
        self.out = Path(out)
        self.llm = llm or mock_llm
        self.voice = voice or mock_voice
        self.budget = Budget(budget_path or (self.out / "himari_budget.json"))
        self.cursor = 0
        self.queue: list[dict] = []
        self.recent: dict[tuple, float] = {}
        self.lines: list[dict] = []
        self.roster_fn = roster_fn                     # 今受け付けている名簿（[{soul, ...}]）
        self.name_fn = name_fn                         # 名前を付ける関数（soul, name, by）→ (ok, why)
        self.audit: list[dict] = []
        self.mode = "生成"
        self.persona = PERSONA.read_text(encoding="utf-8") if PERSONA.exists() else "あなたは「ひまり」。"

    # ---------- 事件の取り込み ----------
    def feed(self, events: list[dict], now: float | None = None):
        now = time.time() if now is None else now
        for e in events:
            if e.get("eseq", 0) <= self.cursor:
                continue                               # すでに読んだ（重複しない）
            self.cursor = max(self.cursor, e.get("eseq", 0))
            flash = "【転生速報】" in e.get("text", "")
            if e.get("level", 1) < 2 and not flash:
                continue
            key = (e.get("type"), e.get("settlement") or e.get("nation") or e.get("person"))
            if not flash and now - self.recent.get(key, -1e9) < DEDUPE_S:
                continue                               # 同じ種類・同じ場所は少しの間 1 回だけ
            self.recent[key] = now
            self.queue.append({**e, "_flash": flash, "_t": now})
        self.queue.sort(key=lambda e: (not e["_flash"], -e.get("level", 1), -e["_t"]))
        if len(self.queue) > QUEUE_MAX:
            keep = [e for e in self.queue if e["_flash"] or e.get("level", 1) >= 3]
            rest = [e for e in self.queue if e not in keep]
            self.queue = (keep + rest)[:QUEUE_MAX]

    # ---------- 話す ----------
    def speak(self) -> dict | None:
        if not self.queue:
            return None
        e = self.queue.pop(0)
        if e["_flash"]:
            text = TEMPLATES["転生"].format(text=e["text"])
            how = "速報（定型）"
        elif self.budget.can_spend(YEN_PER_CALL):
            text = self.llm(self.persona, f"事件: {e['text']}\n（この事件の文にある事実だけを使い、1 文で反応して）")
            self.budget.add(YEN_PER_CALL)
            how = "生成"
        else:
            self.mode = "定型"                         # 上限の手前: 無料の定型文へ
            text = TEMPLATES.get(e.get("type"), "{text}").format(text=e["text"])
            how = "定型（予算の上限の手前）"
        audio, sr = self.voice(text)
        line = {"t": time.time(), "eseq": e.get("eseq"), "text": text, "how": how, "source": e["text"],
                "focus": {"x": e.get("x"), "y": e.get("y")} if e.get("x") is not None else None}
        self.lines.append(line)
        self._publish(line)
        return line

    def _publish(self, line):
        tmp = self.out / "commentary.tmp"
        tmp.write_text(json.dumps({"line": line, "budget_spent_yen": round(self.budget.spent, 2), "mode": self.mode}, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, self.out / "commentary.json")

    # ---------- 視聴者のコメント（模擬の入力） ----------
    def comment(self, author: str, text: str) -> dict:
        """コメントは命令として扱わない。命名の書式だけを受け付ける。投稿者はハッシュで区別する（名前は残さない）。"""
        who = "viewer-" + hashlib.sha256(("fuji-salt:" + author).encode("utf-8")).hexdigest()[:10]
        m = NAME_CMD.match((text or "").strip())
        rec = {"t": time.time(), "who": who, "kind": "命名" if m else "発言", "ok": False, "why": ""}
        if m and self.roster_fn and self.name_fn:
            roster = self.roster_fn()
            k = int(m.group(1)) - 1
            if 0 <= k < len(roster):
                ok, why = self.name_fn(roster[k]["soul"], m.group(2), who)
                rec.update(ok=ok, why=why, soul=roster[k]["soul"])
            else:
                rec["why"] = "名簿にない番号"
        elif m:
            rec["why"] = "いまは命名を受け付けていない"
        else:
            rec["why"] = "命令としては扱わない（発言として記録しない）"
        self.audit.append(rec)
        return rec
