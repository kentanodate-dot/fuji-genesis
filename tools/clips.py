"""名場面の切り出しと、1 日 1 本のショートの候補（GPT_TASK:028-3。ローカルだけ・無料・投稿しない）。

  .venv/bin/python -m tools.clips save        # 10 分ごと: 新しい名場面の前後を録画から切り出して保存（録画は消さない・読むだけ）
  .venv/bin/python -m tools.clips short       # 1 日 1 本: 今日の切り出しから一番の場面で縦 9:16・字幕つきの候補を作る

- 名場面: コメントした人の出来事（結婚・出産・参戦・訃報・コメントからの誕生・昇進）と重要度 3 の事件。実際の事件だけ
- 事件の時刻（世界の時刻 t）→ 現実の時刻: 監視の記録（metrics.jsonl）の直前の 1 分の記録から（1 年 360 = 現実 6 分 → t 1 = 1 秒）
- 録画の区切り（rec/seg_*.mp4・10 分）の開始 = 更新時刻 − 長さ。書いている途中の最新の区切りは使わない（次の回に）
- 出力: data/broadcast/clips/<事件 ID>.mp4 と .json、data/broadcast/shorts/<日付>_<事件 ID>.mp4 と .json（タイトル・説明・タグの案）
- 素材: 配信の画面（自作のゲーム画面・ひまり）と配信の音（ひまりの声・BGM は Kevin MacLeod CC BY 4.0 → 説明にクレジット）
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/broadcast"
LIVE = OUT / "live/seed4"
CLIPS = OUT / "clips"
SHORTS = OUT / "shorts"
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
PRE_S, POST_S = 8.0, 32.0
SCORE = {"結婚": 6, "訃報": 5, "参戦": 5, "出産": 4, "昇進": 4, "出生": 3, "就職": 2, "転職": 2}
JST = dt.timezone(dt.timedelta(hours=9))


def is_scene(e) -> bool:
    if e.get("type") == "出生":
        return e.get("name_source") == "コメント"
    return e.get("type") in SCORE or e.get("level", 1) >= 3


def score(e) -> int:
    return SCORE.get(e.get("type"), 0) + (3 if e.get("level", 1) >= 3 else 0)


def metrics():
    rows = []
    for ln in (OUT / "metrics.jsonl").read_text(encoding="utf-8").splitlines()[-2000:]:
        try:
            r = json.loads(ln)
            rows.append((dt.datetime.strptime(r["wall"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=JST).timestamp(), int(r["t"])))
        except (ValueError, KeyError):
            continue
    return rows


def wall_of(rows, t):
    """世界の時刻 → 現実の時刻（直前の 1 分の記録から。範囲の外は None）。"""
    before = [r for r in rows if r[1] <= t]
    if not before:
        return None
    w, t0 = before[-1]
    return w + (t - t0) * 1.0 if t - t0 <= 180 else None


def segments():
    segs = []
    files = sorted((OUT / "rec").glob("seg_*.mp4"), key=lambda p: p.stat().st_mtime)
    for p in files[:-1]:                                   # 最新の区切りは書いている途中
        try:
            d = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                                              text=True, timeout=30).strip())
        except (subprocess.SubprocessError, ValueError):
            continue
        end = p.stat().st_mtime
        segs.append((end - d, end, p))
    return segs


def save():
    CLIPS.mkdir(parents=True, exist_ok=True)
    rows, segs = metrics(), segments()
    if not segs:
        return 0
    done = {p.stem for p in CLIPS.glob("*.json")}
    n = 0
    for ln in (LIVE / "events.jsonl").read_text(encoding="utf-8").splitlines()[-3000:]:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if not is_scene(e) or e.get("id") in done:
            continue
        w = wall_of(rows, e["t"])
        if w is None:
            continue
        a, b = w - PRE_S, w + POST_S
        cover = [s for s in segs if s[0] <= a and b <= s[1]]
        if not cover:
            continue                                       # まだ録画が閉じていない・もう消えた（次の回・または諦める）
        s0, _, p = cover[0]
        out = CLIPS / f"{e['id']}.mp4"
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a - s0:.2f}", "-i", str(p), "-t", f"{PRE_S + POST_S:.2f}",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k", str(out)])
        if r.returncode == 0:
            (CLIPS / f"{e['id']}.json").write_text(json.dumps({"event": e, "wall": w, "segment": p.name, "score": score(e)},
                                                              ensure_ascii=False), encoding="utf-8")
            n += 1
    return n


def esc_dt(s: str) -> str:
    return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "’").replace("%", "\\%")


def wrap(s: str, n: int) -> str:
    return "\n".join(s[k:k + n] for k in range(0, len(s), n))


def short(day: str | None = None):
    day = day or dt.datetime.now(JST).strftime("%Y-%m-%d")
    SHORTS.mkdir(parents=True, exist_ok=True)
    cands = []
    for j in CLIPS.glob("*.json"):
        c = json.loads(j.read_text(encoding="utf-8"))
        if dt.datetime.fromtimestamp(c["wall"], JST).strftime("%Y-%m-%d") == day:
            cands.append(c)
    if not cands:
        print("今日の名場面がまだない")
        return None
    c = max(cands, key=lambda c: (c["score"], c["wall"]))
    e = c["event"]
    src = CLIPS / f"{e['id']}.mp4"
    out = SHORTS / f"{day}_{e['id']}.mp4"
    head = {"結婚": "コメントした人が結婚！", "訃報": "コメントした人の生涯", "参戦": "コメントした人が戦った！", "出産": "コメントした人に子ども！",
            "昇進": "コメントした人が昇進！", "出生": "コメントで異世界に誕生！"}.get(e["type"], "富士創世記の名場面")
    year = int(e["t"] / 360)
    txt = SHORTS / f"{day}_{e['id']}.txt"
    txt.write_text(wrap(e["text"], 14), encoding="utf-8")
    vf = ("[0:v]crop=960:720:0:0,split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2,eq=brightness=-0.25[bg];"
          "[b]scale=1080:-2[fg];[bg][fg]overlay=0:(H-h)/2,"
          f"drawtext=fontfile={FONT}:text='{esc_dt(head)}':fontsize=76:fontcolor=#ffe27a:borderw=6:bordercolor=#0b1016:x=(w-tw)/2:y=170,"
          f"drawtext=fontfile={FONT}:text='{esc_dt(f'富士創世記・創世{year}年')}':fontsize=44:fontcolor=white:borderw=4:bordercolor=#0b1016:x=(w-tw)/2:y=280,"
          f"drawtext=fontfile={FONT}:textfile={txt}:fontsize=58:line_spacing=14:fontcolor=white:borderw=5:bordercolor=#0b1016:x=(w-tw)/2:y=1440,"
          f"drawtext=fontfile={FONT}:text='{esc_dt('ライブでコメントすると あなたも誕生！')}':fontsize=44:fontcolor=#ff9ccf:borderw=4:bordercolor=#0b1016:x=(w-tw)/2:y=1760")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-filter_complex", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-r", "30", str(out)])
    if r.returncode != 0:
        print("作成に失敗")
        return None
    parts = json.loads((OUT / "yt_parts.json").read_text(encoding="utf-8"))["parts"]
    live_url = f"https://www.youtube.com/watch?v={parts[-1]['id']}" if parts else ""
    meta = {"video": str(out), "event_id": e["id"], "event": e["text"], "wall": c["wall"], "status": "候補（未投稿・承認待ち）",
            "title": f"{head}｜{e['text'][:40]} #富士創世記 #Shorts",
            "description": (f"{e['text']}（創世{year}年）\nAIが動かす異世界のライブで、コメントするとあなたの名前のキャラクターが誕生します。\n"
                            f"ライブ: {live_url}\n\nBGM: Kevin MacLeod (incompetech.com)\nLicensed under Creative Commons: By Attribution 4.0 License\n"
                            "http://creativecommons.org/licenses/by/4.0/"),
            "tags": ["富士創世記", "AIシミュレーション", "視聴者参加型", "異世界", "Shorts"]}
    (SHORTS / f"{day}_{e['id']}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(out)
    return meta


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "save"
    if cmd == "save":
        print("切り出した名場面", save())
    elif cmd == "short":
        short(sys.argv[2] if len(sys.argv) > 2 else None)
