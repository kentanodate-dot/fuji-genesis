"""シーズンのまとめ＋ハイライト集の横動画（MUSE_TASK:036-1・026-4。横 16:9・1280x720。縦ショートではない）。

  .venv/bin/python -m tools.season_recap [--season N] [--dry]

- 素材は tools/season_keep.py が残した録画（data/broadcast/season_rec/S<期>/）。終焉の場面（予兆・災害・L・区切り）ごとに
  前後の短い場面を切り出し、見出し（実際の時刻・場面名）を付けてつなぎ、王道進行の BGM を下に敷く（-14 LUFS 目安）
- 出力: data/broadcast/season_recaps/S<期>.mp4 と S<期>.json（題名・説明の案）。投稿はしない（公開はプロデューサーの承認）
- 録画に無い場面は飛ばす。素材が 1 つも無ければ何も作らない
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path

from tools import season_keep as K

ROOT = K.ROOT
OUT = ROOT / "data/broadcast/season_recaps"
BGM = ROOT / "broadcast/assets/shorts_bgm_oudou.mp3"
FONT = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"
SCENES = {"omen_t": ("予兆", -20, 40), "strike_t": ("災害", -30, 90), "end_t": ("誕生が止まる時", -30, 60), "cut_t": ("区切り", -60, 60)}
CARD_S = 3


def find_clip(files: list[tuple[float, Path]], when: float, before: int, after: int):
    """現実の時刻 when の前後の窓を含む録画と、その中の開始秒を返す（録画をまたぐ窓は前半だけ）。"""
    for start, p in files:
        if start <= when + before < start + K.SEG_S:
            ss = when + before - start
            return p, ss, min(after - before, K.SEG_S - ss)
    return None


def build(season: int, dry: bool = False) -> dict | None:
    s, marks = K.marks()
    if season and s != season:
        marks = {}                                                # 期が替わった後は state の印が使えない（次の期のため）
    d = K.KEEP / f"S{season or s}"
    files = sorted(((p.stat().st_mtime - K.SEG_S, p) for p in d.glob("*.mp4")), key=lambda x: x[0]) if d.exists() else []
    plan = []
    for k, (name, b, a) in SCENES.items():
        if k in marks and (c := find_clip(files, marks[k], b, a)):
            plan.append((name, marks[k], *c))
    if not plan:
        return None
    meta = {"season": season or s, "scenes": [{"name": n, "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(w))} for n, w, *_ in plan],
            "title": f"【富士創世記】シーズン{season or s}のまとめ＋ハイライト", "orientation": "landscape 1280x720"}
    if dry:
        return meta
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        parts = []
        for i, (name, w, p, ss, dur) in enumerate(plan):
            q = Path(tmp) / f"{i}.mp4"
            label = f"{name}  {time.strftime('%m/%d %H:%M', time.localtime(w))}".replace(":", "\\:")
            vf = f"drawtext=fontfile={FONT}:text='{label}':x=24:y=h-60:fontsize=36:fontcolor=white:box=1:boxcolor=black@0.5:boxborderw=8:enable='lt(t,{CARD_S})'"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{ss:.1f}", "-t", f"{dur:.1f}", "-i", str(p), "-vf", vf + ",scale=1280:720,setsar=1,fps=30",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(q)], check=True)
            parts.append(q)
        lst = Path(tmp) / "list.txt"
        lst.write_text("".join(f"file '{q}'\n" for q in parts), encoding="utf-8")
        dest = OUT / f"S{meta['season']}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-stream_loop", "-1", "-i", str(BGM),
                        "-filter_complex", "[1:a]volume=0.25[b];[0:a][b]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[a]",
                        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", str(dest)], check=True)
    (OUT / f"S{meta['season']}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    meta["file"] = str(dest)
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=0)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    print(json.dumps(build(a.season, a.dry), ensure_ascii=False, indent=1))
