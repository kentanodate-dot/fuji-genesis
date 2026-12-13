"""ひまりの実況（GPT_TASK:012-4・013-2。ローカルのみ・配信しない・追加課金なし）。

既存の「ひまり」をそのまま使う: 人格は td-stream/memory/himari.md、声は AivisSpeech のコハクを少し低め（boei3/ctl/voice.py と同じ値）。
どちらも読むだけで変更しない。文章生成と声の合成は差し込み式（既定はモック。モックと実接続は mode で区別する）。
- 材料は実際の事件だけ（live の events.jsonl）。重要度 2 以上を、重要度の高い順・新しい順に話す。数字や事実を作らない
- 重複を抑える: 同じ種類・同じ場所の事件は 60 秒の間に 1 回だけ。普通の事件の待ち行列は 20 件まで。転生速報・重要度 3 はあふれさせない
- 状態の永続化（013-2）: 読んだ所（cursor）・待ち行列・最近話した場所・監査・処理した投稿 ID を himari_state.json に原子的に保存し、
  再起動しても重複も欠落もしない
- 予算（013-2）: 月はその都度の暦で決める（月が替われば 0 から）。予算の記録が壊れていたら有料の生成を止める（0 円として続けない）。
  呼ぶ前に見積もりを予約として計上し、終わったら実際のトークン数 × 単価（ドル）× 為替で精算する。失敗・時間切れは予約を戻して定型文に
- 音声: 合成した音声を voice/ に保存し、その長さだけ字幕を出す（commentary.json に音声のファイルと長さ）
- 命名（013-2）: 「!名前 <期>-<番号> <名前>」だけを受け付ける（その期の名簿を魂 ID の順に固定した番号。番号が変わらない）。
  同じ投稿 ID は 1 回だけ処理する。投稿者は秘密の鍵の HMAC で区別し（名前を残さない・鍵は公開しない）、監査はファイルに残す。
  それ以外の文は命令として扱わない
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path

PERSONA = Path.home() / "services/td-stream/memory/himari.md"     # 既存の人格（読むだけ）
VOICE = {"engine": "aivis", "speaker": 1878365376, "pitch": -0.15}   # 既存の声（コハク・少し低め。boei3 と同じ）
MONTH_YEN = 3000.0
STOP_AT = 0.95
# 文章の生成のモデル（GPT_DECISION:014-COMMENTARY-MODEL: 防衛王3の実況で実際に使っていたモデルをそのまま使う）
# 確認元（読み取りのみ）: boei3/ctl/gpt.py の CHEAP = "gpt-6-luna"（OpenAI の Responses API・reasoning の effort は none）。
#   12/10〜12/12 の配信で実況の文（雑談の候補・コメント返し）を作った呼び出しが data/learn.sqlite の api の記録にある（最後 12/12 05:47）。
#   12/09 の版（ctl/host.py）は gpt-6.1-terra で実況の文を作っていた（報告に記載）。声（AivisSpeech）とは別
MODEL = {"provider": "openai", "api": "responses", "model": "gpt-6-luna", "reasoning_effort": "none", "max_output_tokens": 120}
# 単価は防衛王3の設定（ctl/common.py の PRICES、100 万トークンあたり 入力 0.05・出力 0.25・キャッシュ 0.005 ドル）を 1000 あたりに直した値。
# 公式の料金とは照合していない（暫定）。為替も暫定
PRICE = {"in_usd_per_1k": 0.00005, "out_usd_per_1k": 0.00025, "cache_usd_per_1k": 0.000005, "fx_yen_per_usd": 160.0}
RESERVE_TOKENS = (600, 80)          # 呼ぶ前の見積もり（入力・出力のトークン数）
CALL_TIMEOUT_S = 10.0
DEDUPE_S = 60
QUEUE_MAX = 20
NAME_CMD = re.compile(r"^!名前\s+(\d+)-(\d+)\s+(.{1,40})$")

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


def _atomic(path: Path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def yen(usage: dict) -> float:
    return (usage.get("in", 0) / 1000 * PRICE["in_usd_per_1k"] + usage.get("cached", 0) / 1000 * PRICE.get("cache_usd_per_1k", 0.0)
            + usage.get("out", 0) / 1000 * PRICE["out_usd_per_1k"]) * PRICE["fx_yen_per_usd"]


class Budget:
    """月ごとの費用（ファイル）。予約 → 精算。記録が壊れていれば有料を止める。"""
    def __init__(self, path: Path, month_yen=MONTH_YEN, clock=time.time):
        self.path, self.cap, self.clock = Path(path), month_yen, clock
        self.broken = False
        self.data = {}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(self.data, dict):
                    raise ValueError("形が違う")
            except (json.JSONDecodeError, ValueError):
                self.broken = True                      # 0 円として続けない（有料の生成を止める）
        self.pending = 0.0

    def month(self) -> str:
        return time.strftime("%Y-%m", time.localtime(self.clock()))

    def spent(self) -> float:
        return float(self.data.get(self.month(), 0.0))

    def reserve(self, y) -> bool:
        if self.broken or self.spent() + self.pending + y > self.cap * STOP_AT:
            return False
        self.pending += y
        return True

    def settle(self, reserved, actual):
        self.pending -= reserved
        if actual > 0:
            m = self.month()
            self.data[m] = round(self.data.get(m, 0.0) + actual, 4)
            _atomic(self.path, self.data)


def openai_llm(client=None):
    """実接続の文章の生成（MODEL の設定で呼ぶ）。プロデューサーの承認と FG_HIMARI_REAL=1 が揃うまで実際には呼ばない。
    鍵は環境変数で渡す（リポジトリ・報告には書かない）。client は試験用の模擬（Responses API と同じ形）。"""
    def call(system: str, user: str, timeout: float) -> tuple[str, dict]:
        c = client if client is not None else _real_client()
        r = c.responses.create(model=MODEL["model"], instructions=system, input=user, max_output_tokens=MODEL["max_output_tokens"],
                               reasoning={"effort": MODEL["reasoning_effort"]}, timeout=timeout)
        u = r.usage
        cached = getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0
        return (r.output_text or "").strip(), {"in": u.input_tokens - cached, "cached": cached, "out": u.output_tokens}
    return call


def _real_client():
    if os.environ.get("FG_HIMARI_REAL") != "1":
        raise RuntimeError("実接続は承認まで使わない（FG_HIMARI_REAL=1 が必要）")
    from openai import OpenAI                                             # 承認後に入れる（今の環境には入っていない）
    return OpenAI()


def mock_llm(system: str, user: str, timeout: float) -> tuple[str, dict]:
    """文章生成のモック（外部 API を呼ばない）。事件の文を短く言い換えるだけ（事実を足さない）。"""
    fact = user.split("事件: ", 1)[-1].split("\n", 1)[0]
    return f"{fact[:28]}…って、まじか", {"in": len(system) // 2 + len(user) // 2, "out": 20}


def mock_voice(text: str) -> tuple[bytes, int]:
    sr = 24000
    return b"\x00\x00" * int(sr * max(1.0, len(text) * 0.12)), sr     # 無音（長さだけ本物らしく）


class Himari:
    def __init__(self, out: Path, llm=None, voice=None, budget_path: Path | None = None, rosters_fn=None, name_fn=None, clock=time.time):
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.llm = llm or mock_llm
        self.voice = voice or mock_voice
        self.mode = "モック" if llm is None else "実接続"
        self.budget = Budget(budget_path or (self.out / "himari_budget.json"), clock=clock)
        self.rosters_fn = rosters_fn                   # 期 → その期の名簿（[{soul, ...}]）
        self.name_fn = name_fn                         # (期, 魂, 名前, 投稿者) → (ok, why)
        self.clock = clock
        self.persona = PERSONA.read_text(encoding="utf-8") if PERSONA.exists() else "あなたは「ひまり」。"
        self.key = self._key()
        st = self._load()
        self.cursor = st.get("cursor", 0)
        self.queue = st.get("queue", [])
        self.recent = {tuple(json.loads(k)): v for k, v in st.get("recent", {}).items()}
        self.seen_posts = set(st.get("seen_posts", []))
        self.lines_n = st.get("lines_n", 0)
        self.lines: list[dict] = []

    # ---------- 永続化 ----------
    def _key(self) -> bytes:
        kp = self.out / ".himari_key"                  # 投稿者の識別に使う秘密の鍵（公開しない）
        if not kp.exists():
            kp.write_bytes(secrets.token_bytes(32))
            os.chmod(kp, 0o600)
        return kp.read_bytes()

    def _load(self) -> dict:
        p = self.out / "himari_state.json"
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return {}
        return {}

    def save(self):
        _atomic(self.out / "himari_state.json", {"cursor": self.cursor, "queue": self.queue,
                                                 "recent": {json.dumps(list(k), ensure_ascii=False): v for k, v in self.recent.items()},
                                                 "seen_posts": sorted(self.seen_posts)[-5000:], "lines_n": self.lines_n})

    def _audit(self, rec):
        with open(self.out / "himari_audit.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # ---------- 事件の取り込み ----------
    def feed(self, events: list[dict], now: float | None = None):
        now = self.clock() if now is None else now
        for e in events:
            if e.get("eseq", 0) <= self.cursor:
                continue                               # すでに読んだ（再起動しても重複しない）
            self.cursor = max(self.cursor, e.get("eseq", 0))
            flash = "【転生速報】" in e.get("text", "")
            if e.get("level", 1) < 2 and not flash:
                continue
            key = (e.get("type"), e.get("settlement") or e.get("nation") or e.get("person"))
            if not flash and now - self.recent.get(key, -1e9) < DEDUPE_S:
                continue
            self.recent[key] = now
            self.queue.append({**e, "_flash": flash, "_t": now})
        self.queue.sort(key=lambda e: (not e["_flash"], -e.get("level", 1), -e["_t"]))
        top = [e for e in self.queue if e["_flash"] or e.get("level", 1) >= 3]          # 重要な速報はあふれさせない
        rest = [e for e in self.queue if not (e["_flash"] or e.get("level", 1) >= 3)]
        self.queue = top + rest[: max(0, QUEUE_MAX - len(top))]
        self.save()

    # ---------- 話す ----------
    def speak(self) -> dict | None:
        if not self.queue:
            return None
        e = self.queue.pop(0)
        how, usage, cost = "", {}, 0.0
        if e["_flash"]:
            text, how = TEMPLATES["転生"].format(text=e["text"]), "速報（定型）"
        else:
            est = yen({"in": RESERVE_TOKENS[0], "out": RESERVE_TOKENS[1]})
            if self.budget.reserve(est):
                try:
                    text, usage = self.llm(self.persona, f"事件: {e['text']}\n（この事件の文にある事実だけを使い、1 文で反応して）", CALL_TIMEOUT_S)
                    cost = yen(usage)
                    self.budget.settle(est, cost)        # 実際のトークン数で精算
                    how = "生成"
                except Exception as ex:                  # 失敗・時間切れ: 予約を戻して定型文
                    self.budget.settle(est, 0.0)
                    text, how = TEMPLATES.get(e.get("type"), "{text}").format(text=e["text"]), f"定型（生成に失敗: {type(ex).__name__}）"
            else:
                why = "予算の記録が壊れている" if self.budget.broken else "予算の上限の手前"
                text, how = TEMPLATES.get(e.get("type"), "{text}").format(text=e["text"]), f"定型（{why}）"
        pcm, sr = self.voice(text)
        self.lines_n += 1
        vdir = self.out / "voice"
        vdir.mkdir(exist_ok=True)
        vp = vdir / f"line{self.lines_n:06d}.pcm"
        vp.write_bytes(pcm)
        for old in sorted(vdir.glob("line*.pcm"))[:-20]:
            old.unlink()                                 # 音声は最近の 20 本だけ残す
        dur = round(len(pcm) / 2 / sr, 2) if sr else 0.0
        line = {"t": self.clock(), "eseq": e.get("eseq"), "text": text, "how": how, "mode": self.mode, "source": e["text"],
                "audio": str(vp.relative_to(self.out)), "duration_s": dur, "cost_yen": round(cost, 4), "usage": usage,
                "focus": {"x": e.get("x"), "y": e.get("y")} if e.get("x") is not None else None}
        self.lines.append(line)
        _atomic(self.out / "commentary.json", {"line": line, "budget_spent_yen": round(self.budget.spent(), 4), "month": self.budget.month(),
                                               "budget_broken": self.budget.broken})
        self.save()
        return line

    # ---------- 視聴者のコメント（模擬の入力） ----------
    def who(self, author: str) -> str:
        return "viewer-" + hmac.new(self.key, author.encode("utf-8"), hashlib.sha256).hexdigest()[:12]

    def comment(self, post_id: str, author: str, text: str) -> dict:
        """コメントは命令として扱わない。命名の書式だけ。同じ投稿 ID は 1 回だけ。"""
        if post_id in self.seen_posts:
            return {"post": post_id, "kind": "重複", "ok": False, "why": "同じ投稿はもう処理した"}
        self.seen_posts.add(post_id)
        m = NAME_CMD.match((text or "").strip())
        rec = {"t": self.clock(), "post": post_id, "who": self.who(author), "kind": "命名" if m else "発言", "ok": False, "why": ""}
        if m and self.rosters_fn and self.name_fn:
            season, k, name = int(m.group(1)), int(m.group(2)) - 1, m.group(3)
            roster = sorted(self.rosters_fn(season) or [], key=lambda r: r["soul"])   # 番号は魂 ID の順に固定
            if 0 <= k < len(roster):
                ok, why = self.name_fn(season, roster[k]["soul"], name, rec["who"])
                rec.update(ok=ok, why=why, season=season, soul=roster[k]["soul"])
            else:
                rec["why"] = "名簿にない番号"
        elif m:
            rec["why"] = "いまは命名を受け付けていない"
        else:
            rec["why"] = "命令としては扱わない"
        self._audit(rec)
        self.save()
        return rec
