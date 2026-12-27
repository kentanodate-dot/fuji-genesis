"""ショートのひまりの声（MUSE_TASK:027・12/28 プロデューサー決定）: 切り抜く → 台本 → 声を作り直す → BGM と混ぜる。

台本（script）は 2 つを合わせる:
- その場面で実際に話した実況（tools/line_log.py の lines_log.jsonl。話した時刻のまま置く → 録画の字幕と合う）
- 新しく作った文（事件の文・きっかけ・その後・場所の事実だけから、ひまりの話し方で）。実況の隙間を埋めて、ほぼ途切れずに話す
新しい文は実況と同じ LLM（himari.commentator.openai_llm）を使い、ショート用に別の予算（月 SHORT_MONTH_YEN 円）で数える。
鍵は ~/.config/td-stream/secret.env から読むだけ（出力しない）。作れない時は実況だけ・それも無ければ None（録画の音のまま）。
声は AivisSpeech（実況と同じ声）。48kHz ステレオの wav を返す。
"""
from __future__ import annotations

import json
import os
import re
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SR = 48000
GAP_S = 0.35                     # 文と文の間
START_S = 2.6                    # 冒頭の大きな見出し（2.5 秒）の後から話す
SHORT_MONTH_YEN = 150            # ショートの台本の予算（実況の月 3,000 円とは別に数える）
EST_YEN = 0.05                   # 1 本あたりの見積もり（実際は 0.01 円前後）
BUDGET = ROOT / "data/broadcast/himari/shorts_budget.json"
SECRET = Path.home() / ".config/td-stream/secret.env"

ASK = """これは配信「富士創世記」の名場面ショート（約 40 秒）の台本です。あなたはひまり。下の事実だけを使って、視聴者に話しかけるように、
短い文を {n} 個、1 行に 1 つずつ書いてください。1 文は 18〜32 字。合計で 190〜230 字。
事実にない人名・数字・出来事は足さない。「同じころ」の出来事は、この事件の原因や結果だとは言わない（「同じころ、〜もあったよ」のように別の話として）。最初の文で何が起きたかを言い、最後の文は「コメントすると、あなたもこの世界に生まれるよ」のような参加の呼びかけ。
番号や記号は付けない。

見出し: {head}
事件: {text}
場所: {place}
同じころ（前）の近くの出来事: {before}
同じころ（後）の近くの出来事: {after}
この場面で実際に話した実況: {live}"""


def _env_key() -> str:
    try:
        for ln in SECRET.read_text(encoding="utf-8").splitlines():
            if ln.startswith("OPENAI_API_KEY="):
                return ln.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return ""


def live_lines(start: float, dur: float) -> list[dict]:
    from tools.line_log import read_lines
    out = []
    for r in read_lines(start - 90):
        d = float(r.get("dur") or len(r.get("text", "")) * 0.15)
        if r["t"] < start + dur and r["t"] + d > start:
            out.append({"at": round(r["t"] - start, 2), "text": r["text"], "kind": "実況"})
    return out


def new_lines(head: str, e: dict, place: str, before: str | None, after: str | None, live: list[dict], n: int) -> list[str]:
    """新しい台本の文（LLM）。予算が無い・鍵が無い・失敗した時は空。"""
    from himari.commentator import Budget, PERSONA, openai_llm, yen
    key = _env_key()
    if not key or n <= 0:
        return []
    os.environ.setdefault("OPENAI_API_KEY", key)
    os.environ["FG_HIMARI_REAL"] = "1"
    b = Budget(BUDGET, month_yen=SHORT_MONTH_YEN)
    if not b.reserve(EST_YEN):
        return []
    actual = 0.0
    try:
        persona = PERSONA.read_text(encoding="utf-8") if PERSONA.exists() else "あなたは「ひまり」。"
        prompt = ASK.format(n=n, head=head, text=e.get("text", ""), place=place or "不明", before=before or "なし", after=after or "なし",
                            live=" / ".join(x["text"] for x in live) or "なし")
        from himari import commentator as C
        C.MODEL["max_output_tokens"] = 400
        text, usage = openai_llm()(persona, prompt, 40)
        actual = yen(usage)
    except Exception:                                            # 生成に失敗してもショートは作る（実況だけ）
        return []
    finally:
        b.settle(EST_YEN, actual)
    rows = [re.sub(r"^[\s\d\.\-・「」]+", "", x).strip() for x in text.splitlines()]
    return [x for x in rows if 4 <= len(x) <= 60][:n]


def _mono48(pcm: bytes, sr: int) -> np.ndarray:
    x = np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16).astype(np.float32) / 32768
    if sr != SR and len(x):
        x = np.interp(np.arange(int(len(x) * SR / sr)) * sr / SR, np.arange(len(x)), x).astype(np.float32)
    return x


def place_lines(live: list[dict], extra: list[str], voices: dict, dur: float) -> list[dict]:
    """実況は話した時刻のまま、新しい文は空いている所へ順に（重ならない・最後の 4 秒の案内の前まで）。"""
    busy = sorted((max(0.0, x["at"]), x["at"] + len(voices[x["text"]]) / SR) for x in live)
    placed = [dict(x, at=x["at"]) for x in live]
    t = START_S
    for s in extra:
        d = len(voices[s]) / SR
        while True:
            hit = [b for b in busy if t < b[1] + GAP_S and t + d + GAP_S > b[0]]
            if not hit:
                break
            t = max(b[1] for b in hit) + GAP_S
        if t + d > dur - 0.3:
            break
        placed.append({"at": round(t, 2), "text": s, "kind": "台本"})
        busy.append((t, t + d))
        t += d + GAP_S
    return sorted(placed, key=lambda x: x["at"])


def build(c: dict, head: str, place: str, before: str | None, after: str | None, pre_s: float, dur: float, out_wav: Path) -> list[dict] | None:
    """声の wav を作り、台本（置いた時刻つき）を返す。声が 1 つも無ければ None。"""
    from himari.commentator import aivis_voice
    start = c["wall"] - pre_s
    live = live_lines(start, dur)
    spoken = sum(len(x["text"]) for x in live)
    n = max(0, min(8, round((220 - spoken) / 27)))               # 実況が少ないほど新しい文を多く
    extra = new_lines(head, c["event"], place, before, after, live, n)
    voices = {}
    for s in [x["text"] for x in live] + extra:
        if s not in voices:
            pcm, sr = aivis_voice(s)
            voices[s] = _mono48(pcm, sr)
    script = place_lines(live, extra, voices, dur)
    if not script:
        return None
    buf = np.zeros(int(SR * dur), np.float32)
    for x in script:
        v, i = voices[x["text"]], int(x["at"] * SR)
        if i < 0:
            v, i = v[-i:], 0
        n_ = min(len(v), len(buf) - i)
        if n_ > 0:
            buf[i:i + n_] += v[:n_]
    st = (np.clip(np.stack([buf, buf], 1), -1, 1) * 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(st.tobytes())
    for x in script:
        x["dur"] = round(len(voices[x["text"]]) / SR, 2)
    return script
