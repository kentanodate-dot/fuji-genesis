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
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/broadcast"
LIVE = OUT / "live/seed4"
CLIPS = OUT / "clips"
BGM = ROOT / "broadcast/assets/shorts_bgm_oudou.mp3"                 # 王道進行の BGM（tools/make_shorts_bgm.py・MUSE_TASK:027）
SHORTS = OUT / "shorts"
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
PRE_S, POST_S = 8.0, 32.0
SCORE = {"結婚": 6, "訃報": 5, "参戦": 5, "出産": 4, "昇進": 4, "出生": 3, "就職": 2, "転職": 2}
JST = dt.timezone(dt.timedelta(hours=9))


BIG = [("戦争", re.compile(r"宣戦|戦争が始まった"), 7), ("建国", re.compile(r"が建国された"), 7), ("攻略", re.compile(r"完全に攻略された"), 7),
       ("英雄", re.compile(r"英雄と認められた"), 5), ("英雄の死", re.compile(r"英雄.*亡くな|亡くな.*英雄"), 7)]   # MUSE_TASK:008: 実際の事件の文から


def kind_of(e) -> str | None:
    for k, rx, _ in BIG:
        if rx.search(e.get("text", "")):
            return k
    return None


def is_scene(e) -> bool:
    if e.get("type") == "出生":
        return e.get("name_source") == "コメント"
    return e.get("type") in SCORE or e.get("level", 1) >= 3 or kind_of(e) is not None


def score(e) -> int:
    k = kind_of(e)
    return max(SCORE.get(e.get("type"), 0), next((v for kk, _, v in BIG if kk == k), 0)) + (3 if e.get("level", 1) >= 3 else 0)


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


LIVE_URL = "https://www.youtube.com/channel/UCsB7wgC2-pz9oeS9RDENz6A/live"
BAND_FROM = dt.datetime(2026, 12, 21, 17, 58, tzinfo=JST).timestamp()   # この時刻からの録画は中央帯（x=437〜843）にひまり・字幕・参加案内がある（MUSE_TASK:007）
HEADS = {"結婚": "コメントした人が結婚！", "訃報": "コメントした人の生涯", "参戦": "コメントした人が戦った！", "出産": "コメントした人に子ども！",
         "昇進": "コメントした人が昇進！", "出生": "コメントで異世界に誕生！", "戦争": "戦争が始まった！", "建国": "新しい国ができた！",
         "攻略": "ダンジョン完全攻略！", "英雄": "英雄が生まれた！", "英雄の死": "英雄が亡くなった…", "転職": "コメントした人が転職！", "就職": "コメントした人が就職！"}


NPC_HEADS = {"結婚": "結婚！", "出産": "子どもが生まれた！", "訃報": "生涯を終えた", "昇進": "昇進！", "参戦": "戦いへ！"}


def head_of(e) -> str:
    """見出し: コメントした人の出来事（文に「〜」さん）だけ「コメントした人が…」。それ以外は事件の種類から。"""
    k = kind_of(e)
    if k:
        return HEADS[k]
    viewer = "さん" in e.get("text", "") and "「" in e.get("text", "") or e.get("name_source") == "コメント"
    return HEADS.get(e["type"], "富士創世記の名場面") if viewer else NPC_HEADS.get(e["type"], "富士創世記の名場面")


NAT_RX = re.compile(r"[ァ-ヴー]{1,8}国")
SET_RX = re.compile(r"集落\d+")


def nation_colors() -> dict:
    """国名 → 地図の色（配信画面・sim/png.py と同じ式。hsl(hue, 85%, 60%) を 16 進に）。"""
    import colorsys
    try:
        nats = json.loads((LIVE / "stats.json").read_text(encoding="utf-8")).get("nations", [])
    except (OSError, ValueError):
        return {}
    out = {}
    for n in nats:
        try:
            hue = ((int(str(n["id"]).split("-N")[1]) + 7) * 137.508) % 360
        except (ValueError, IndexError):
            continue
        r, g, b = colorsys.hls_to_rgb(hue / 360, 0.6, 0.85)
        out[n["name"]] = "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))
    return out


def context(e: dict) -> tuple[str | None, str | None]:
    """きっかけ（前の関係する事件）と、その後（後の関係する事件）。同じ国・集落・人の名前が出る重要度 2 以上の実際の事件だけ。"""
    names = set(NAT_RX.findall(e.get("text", ""))) | set(SET_RX.findall(e.get("text", ""))) | set(re.findall(r"「(.+?)」", e.get("text", "")))
    if not names:
        return None, None
    before = after = None
    t0 = e["t"]
    try:
        with open(LIVE / "events.jsonl", encoding="utf-8") as f:
            for ln in f:
                if '"level": 1' in ln and "「" not in ln:
                    continue
                x = json.loads(ln)
                if x.get("id") == e.get("id") or x.get("season") != e.get("season"):
                    continue
                if not any(nm in x.get("text", "") for nm in names) or x.get("type") in ("出生", "コメント", "カメラ"):
                    continue
                if t0 - 3600 <= x["t"] < t0:
                    before = x["text"]
                elif t0 < x["t"] <= t0 + 3600 and after is None:
                    after = x["text"]
    except (OSError, ValueError):
        return None, None
    return before, after


def place_of(e: dict) -> str:
    """どこで・誰が: 文の中の国・集落の名前（戦争は「A国 → B国」）。"""
    nats = list(dict.fromkeys(NAT_RX.findall(e.get("text", ""))))
    sets = list(dict.fromkeys(SET_RX.findall(e.get("text", ""))))
    if len(nats) >= 2 and re.search(r"宣戦|攻め", e.get("text", "")):
        return f"{nats[0]} → {nats[1]}"
    return "・".join((nats + sets)[:2])


def render(c: dict, out: Path, live_url: str) -> tuple[bool, float]:
    """縦 720x1280・約 40 秒のショート（MUSE_TASK:008）。冒頭 2.5 秒は大きな見出し、ずっと小さな見出しと事件の文、最後の 4 秒は参加の案内。
    中央帯の録画はそのまま縦に（ひまり・字幕入り）、それより前の録画はぼかした背景の上に横の画面全体。音はひまりの声と BGM（録画のまま）。"""
    e = c["event"]
    src = CLIPS / f"{e['id']}.mp4"
    head = head_of(e)
    year = int(e["t"] / 360)
    dur = PRE_S + POST_S
    txt = out.with_suffix(".txt")
    txt.write_text(wrap(e["text"], 15), encoding="utf-8")
    before, after = context(e)
    ctx_txt = out.with_suffix(".ctx.txt")
    ctx_lines = ([wrap(f"きっかけ: {before[:40]}", 21)] if before else []) + ([wrap(f"その後: {after[:40]}", 21)] if after else [])
    ctx_txt.write_text("\n".join(ctx_lines), encoding="utf-8")
    cols = nation_colors()
    nats = [n for n in dict.fromkeys(NAT_RX.findall(e.get("text", "")))][:3]
    place = place_of(e)
    if c["wall"] >= BAND_FROM:
        base = "[0:v]crop=405:720:437:0,scale=720:1280:flags=lanczos[v0];"
    else:
        base = ("[0:v]crop=960:720:0:0,split[a][b];[a]scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,boxblur=20:2,eq=brightness=-0.25[bg];"
                "[b]scale=720:-2[fg];[bg][fg]overlay=0:(H-h)/2[v0];")
    F = f"fontfile={FONT}"
    band = c["wall"] >= BAND_FROM
    if band:                                                     # 中央帯: 上の参加案内（y 82〜330）を見出しの帯で隠し、事件の文もそこに。下のひまり・字幕は見せる
        vf = (base + "[v0]"
              f"drawbox=x=0:y=0:w=iw:h=340:color=#0b1016@0.93:t=fill,"
              f"drawtext={F}:text='{esc_dt(head)}':fontsize=56:fontcolor=#ffe27a:borderw=5:bordercolor=#0b1016:x=(w-tw)/2:y=50,"
              f"drawtext={F}:text='{esc_dt(f'富士創世記・創世{year}年')}':fontsize=30:fontcolor=#c9d4e0:x=(w-tw)/2:y=128,"
              f"drawtext={F}:textfile={txt}:fontsize=36:line_spacing=10:fontcolor=white:x=(w-tw)/2:y=185,"
              f"drawbox=x=0:y=340:w=iw:h=ih-340:color=#0b1016@0.5:t=fill:enable='lt(t,2.5)',"
              f"drawtext={F}:text='{esc_dt(head)}':fontsize=72:fontcolor=#ffe27a:borderw=7:bordercolor=#0b1016:x=(w-tw)/2:y=(h/2)+20:enable='lt(t,2.5)',"
              + (f"drawtext={F}:text='{esc_dt('場所: ' + place)}':fontsize=40:fontcolor=white:borderw=5:bordercolor=#0b1016:x=(w-tw)/2:y=(h/2)+110:enable='lt(t,2.5)'," if place else ""))
    else:
        vf = (base + "[v0]"
          f"drawbox=x=0:y=0:w=iw:h=150:color=#0b1016@0.75:t=fill,"
          f"drawtext={F}:text='{esc_dt(head)}':fontsize=50:fontcolor=#ffe27a:borderw=4:bordercolor=#0b1016:x=(w-tw)/2:y=28:enable='gte(t,2.5)',"
          f"drawtext={F}:text='{esc_dt(f'富士創世記・創世{year}年')}':fontsize=30:fontcolor=white:borderw=3:bordercolor=#0b1016:x=(w-tw)/2:y=98:enable='gte(t,2.5)',"
          f"drawbox=x=0:y=0:w=iw:h=ih:color=#0b1016@0.55:t=fill:enable='lt(t,2.5)',"
          f"drawtext={F}:text='{esc_dt(head)}':fontsize=64:fontcolor=#ffe27a:borderw=6:bordercolor=#0b1016:x=(w-tw)/2:y=(h/2)-150:enable='lt(t,2.5)',"
          f"drawtext={F}:textfile={txt}:fontsize=40:line_spacing=10:fontcolor=white:borderw=4:bordercolor=#0b1016:x=(w-tw)/2:y=(h/2)-40:enable='lt(t,2.5)',"
          f"drawtext={F}:textfile={txt}:fontsize=34:line_spacing=8:fontcolor=white:borderw=4:bordercolor=#0b1016:box=1:boxcolor=#0b1016@0.6:boxborderw=12:"
          f"x=(w-tw)/2:y=h-250:enable='between(t,2.5,{dur - 4:.1f})',")
    leg_y = 350 if band else 160                                  # 当事国の凡例（地図の色と同じ・013）
    for k, n in enumerate(nats):
        col = cols.get(n)
        if not col:
            continue
        x0 = 20 + k * 235
        vf += (f"drawbox=x={x0}:y={leg_y}:w=225:h=48:color=#0b1016@0.8:t=fill:enable='between(t,2.5,{dur - 4:.1f})',"
               f"drawbox=x={x0 + 8}:y={leg_y + 10}:w=28:h=28:color={col}:t=fill:enable='between(t,2.5,{dur - 4:.1f})',"
               f"drawtext={F}:text='{esc_dt(n)}':fontsize=30:fontcolor={col}:x={x0 + 44}:y={leg_y + 8}:enable='between(t,2.5,{dur - 4:.1f})',")
    mk0, mk1 = PRE_S + 1.0, PRE_S + 7.0                            # 事件の場所の印（カメラが寄って画面の中央に来る間・円が広がる）
    vf += (f"drawbox=x=(iw/2)-60-20*sin((t-{mk0})*6):y=(ih/2)-60-20*sin((t-{mk0})*6):w=120+40*sin((t-{mk0})*6):h=120+40*sin((t-{mk0})*6):"
           f"color=#ffe27a@0.9:t=6:enable='between(t,{mk0},{mk1})',"
           f"drawtext={F}:text='{esc_dt('ここ！')}':fontsize=40:fontcolor=#ffe27a:borderw=5:bordercolor=#0b1016:x=(w/2)+70:y=(h/2)-110:enable='between(t,{mk0},{mk1})',")
    if ctx_lines:                                                   # きっかけと、その後（実際の事件・013）
        vf += (f"drawtext={F}:textfile={ctx_txt}:fontsize=28:line_spacing=8:fontcolor=#ffe9b0:box=1:boxcolor=#0b1016@0.75:boxborderw=10:"
               f"x=20:y={leg_y + 60}:enable='between(t,2.5,{dur - 4:.1f})',")
    vf += (f"drawbox=x=0:y=0:w=iw:h=ih:color=#0b1016@0.7:t=fill:enable='gte(t,{dur - 4:.1f})',"
          f"drawtext={F}:text='{esc_dt('ライブでコメントすると')}':fontsize=48:fontcolor=white:borderw=5:bordercolor=#0b1016:x=(w-tw)/2:y=(h/2)-130:enable='gte(t,{dur - 4:.1f})',"
          f"drawtext={F}:text='{esc_dt('あなたの名前の人が誕生！')}':fontsize=54:fontcolor=#ff9ccf:borderw=5:bordercolor=#0b1016:x=(w-tw)/2:y=(h/2)-60:enable='gte(t,{dur - 4:.1f})',"
          f"drawtext={F}:text='{esc_dt('富士創世記 24時間ライブ配信中')}':fontsize=38:fontcolor=#ffe27a:borderw=4:bordercolor=#0b1016:x=(w-tw)/2:y=(h/2)+40:enable='gte(t,{dur - 4:.1f})',"
          f"drawtext={F}:text='{esc_dt('チャンネルのライブへ ▶')}':fontsize=34:fontcolor=white:borderw=4:bordercolor=#0b1016:x=(w-tw)/2:y=(h/2)+100:enable='gte(t,{dur - 4:.1f})'")
    t0 = time.time()
    ins, maps = ["-i", str(src)], []
    script = None
    if BGM.exists():                                               # 台本の声（実況＋新しく作った文）＋王道進行の BGM（MUSE_TASK:027・12/28 決定）
        from tools.short_voice import build
        wav = out.with_suffix(".voice.wav")
        try:
            script = build(c, head, place, before, after, PRE_S, dur, wav)
        except Exception as ex:                                    # 声が作れなくてもショートは作る（録画の音＋BGM）
            print("台本の声を作れなかった", type(ex).__name__)
        ins += ["-stream_loop", "-1", "-i", str(BGM)]
        if script:
            ins += ["-i", str(wav)]
            cap = out.with_suffix(".cap")
            cap.mkdir(exist_ok=True)
            for i, x in enumerate(s for s in script if s["kind"] == "台本"):    # 新しい文には字幕（実況は録画の字幕のまま）
                f_ = cap / f"{i}.txt"
                f_.write_text(wrap(x["text"], 16), encoding="utf-8")
                vf += (f",drawtext={F}:textfile={f_}:fontsize=36:line_spacing=8:fontcolor=#ffe9f3:borderw=4:bordercolor=#0b1016:box=1:boxcolor=#3a1630@0.75:"
                       f"boxborderw=12:x=(w-tw)/2:y=h*0.60:enable='between(t,{x['at']:.2f},{x['at'] + x['dur'] + 0.2:.2f})'")
            vf += ("[vout];[1:a]volume=0.5,aformat=channel_layouts=stereo[bg];[2:a]aformat=channel_layouts=stereo,asplit[vo][sc];"
                   "[bg][sc]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=450[bgd];"
                   f"[vo][bgd]amix=inputs=2:normalize=0,afade=t=out:st={dur - 1.2:.1f}:d=1.2,loudnorm=I=-14:TP=-1.5[aout]")
        else:
            vf += ("[vout];[1:a]volume=0.55,aformat=channel_layouts=stereo[bg];[0:a]aformat=channel_layouts=stereo,asplit[rec][sc];"
                   "[bg][sc]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=450[bgd];"
                   f"[rec][bgd]amix=inputs=2:normalize=0,afade=t=out:st={dur - 1.2:.1f}:d=1.2,loudnorm=I=-14:TP=-1.5[aout]")
        maps = ["-map", "[vout]", "-map", "[aout]"]
    r = subprocess.run(["nice", "-n", "19", "ffmpeg", "-v", "error", "-y", *ins, "-filter_complex", vf, *maps, "-t", f"{dur:.1f}",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-threads", "1", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "160k", "-r", "30", "-movflags", "+faststart", str(out)])
    if script:
        out.with_suffix(".script.json").write_text(json.dumps(script, ensure_ascii=False, indent=1), encoding="utf-8")   # 台本（確認用）
    return r.returncode == 0, round(time.time() - t0, 1)


def short(day: str | None = None, n: int = 3):
    """その日の名場面から点数の高い順に n 本（同じ種類は 1 本まで）。投稿はしない（タイトル・説明・タグの案を .json に）。"""
    day = day or dt.datetime.now(JST).strftime("%Y-%m-%d")
    SHORTS.mkdir(parents=True, exist_ok=True)
    cands = []
    for j in CLIPS.glob("*.json"):
        c = json.loads(j.read_text(encoding="utf-8"))
        if dt.datetime.fromtimestamp(c["wall"], JST).strftime("%Y-%m-%d") == day:
            cands.append(c)
    if not cands:
        print("今日の名場面がまだない")
        return []
    live_url = LIVE_URL                                          # 枠が変わっても今のライブに飛ぶ（チャンネルの /live）
    done, kinds = [], set()
    for c in sorted(cands, key=lambda c: (-score(c["event"]), -c["wall"])):
        e = c["event"]
        k = kind_of(e) or e["type"]
        out = SHORTS / f"{day}_{e['id']}.mp4"
        if k in kinds or len(done) >= n:
            continue
        kinds.add(k)
        if out.exists() and out.with_suffix(".json").exists():
            done.append(json.loads(out.with_suffix(".json").read_text(encoding="utf-8")))
            continue
        ok, sec = render(c, out, live_url)
        if not ok:
            print("作成に失敗", e["id"])
            continue
        head = head_of(e)
        year = int(e["t"] / 360)
        meta = {"video": str(out), "event_id": e["id"], "event": e["text"], "kind": k, "wall": c["wall"], "status": "候補（未投稿・承認待ち）",
                "render_s": sec, "layout": "中央帯" if c["wall"] >= BAND_FROM else "全体＋ぼかし",
                "title": f"{head}｜{e['text'][:40]} #富士創世記 #Shorts",
                "description": (f"{e['text']}（創世{year}年・実際の記録）\nAIが動かす異世界のライブで、コメントするとあなたの名前のキャラクターが誕生します。\n"
                                f"ライブ: {live_url}\n\nBGM: Kevin MacLeod (incompetech.com)\nLicensed under Creative Commons: By Attribution 4.0 License\n"
                                "http://creativecommons.org/licenses/by/4.0/"),
                "tags": ["富士創世記", "AIシミュレーション", "視聴者参加型", "異世界", "Shorts", head.rstrip("！…")]}
        out.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        print(out, f"{sec} 秒")
        done.append(meta)
    return done


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "save"
    if cmd == "save":
        print("切り出した名場面", save())
    elif cmd == "short":
        short(sys.argv[2] if len(sys.argv) > 2 else None, int(sys.argv[3]) if len(sys.argv) > 3 else 3)
        from tools import shorts_upload                          # 作ったら自動で投稿（12/21 プロデューサー承認・1 日 3 本まで）
        shorts_upload.run()
