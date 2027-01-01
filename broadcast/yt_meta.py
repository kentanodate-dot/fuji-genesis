"""YouTube の配信枠のタイトル・説明欄・サムネイル（GPT_TASK:028。各 Part で同じ形式を使う）。

- タイトル: 『【コメント参加型】あなたが異世界に誕生するAI文明シミュレーション｜富士創世記 Part01【シーズン1】』（Part・期は実際の枠）
- 説明欄: GPT とプロデューサーが Part01 に保存した文（冒頭の参加案内・時間の換算・BGM のクレジット・ハッシュタグ）に、
  この枠の創世暦の範囲（実測）と前後の Part へのリンクを足す
- サムネイル: GPT 制作の画像（broadcast/assets/thumbnail.jpg。Part01 の公式サムネイルを取得して保管）。描き直さない
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from sim.jobcmd import guide_lines

THUMB = Path(__file__).resolve().parent / "assets" / "thumbnail.jpg"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"

HEAD = ("ライブチャットにコメントすると、あなたの名前のキャラクターが富士山から誕生！\n"
        "AIが自律的に暮らし、文明を作る視聴者参加型の世界シミュレーションです。\n"
        "生存・結婚・転生など、自分のキャラクターの歴史を見守ろう。\n\n"
        "自作の世界ゲーム「富士創世記」長時間ライブ。富士山から生まれた人々が村をつくり、国をつくり、戦い、神を信じ、やがて終焉を迎えます。実況はAIのひまり。\n"
        "コメントで参加すると、ひまりがあなたのキャラクターをしばらく追いかけます。\n\n"
        "富士からは現実の1分間につき1人が誕生し、自然繁殖もします。\n"
        "1分＝約61日 / 6分＝1年 / 1時間＝10年\n"
        "12時間＝120年 / 24時間＝240年 / 5日＝1200年\n\n"
        "※ 世界も人物もすべてAIによる自動生成です。")
SHORT_FORM_READY = True           # 「！剣」の短い形（031）は fuji-live の再起動の後から効く。再起動したら True に
ROLE_KEYS = ["剣", "盾", "魔", "弓", "盗", "癒"]   # tools/yt_chat.py の ROLES の 1 字の形（剣士・盾役・魔法使い・弓使い・盗賊・治癒師）


def commands() -> str:
    """コメントのコマンドの一覧（MUSE_TASK:032）。全角の「！」と全角スペースでも通る。"""
    dg = "".join(f"「！ダンジョン　{k}」" for k in ROLE_KEYS)
    return ("■ コメントのコマンド（全角の「！」・全角スペースでもOK）\n"
            "・参加: 何かコメントすると、あなたの名前のキャラクターが富士山から誕生／亡くなったら、もう一度コメントで転生\n"
            f"・ダンジョンに挑む: {dg}\n"
            "　（剣＝剣士・盾＝盾役・魔＝魔法使い・弓＝弓使い・盗＝盗賊・癒＝治癒師）\n"
            + ("　短く「！剣」「！　盾」でもOK\n" if SHORT_FORM_READY else "　※「！剣」のような短い形は、次の配信の再起動の後から使えます\n")
            + "・職業（「！鍛冶」のように短く。「！参加　医者」でもOK）:\n" + "".join(f"　{ln}\n" for ln in guide_lines())
            + "・カメラ: 「！カメラ　富士山」「！カメラ　英雄」「！カメラ　ダンジョン」「！カメラ　自分」「！カメラ　全体」／「富士山を見せて」でも\n"
            "・投票: 「！投票　ダンジョン」「！投票　英雄」「！投票　国」「！投票　２」など（画面に投票が出ている間だけ効きます）")


CREDIT = "BGM: 富士創世記オリジナル（Muse 生成・全 30 曲）\n"  \
          "※ 12/28 06:38 の配信の再起動から、BGM は全曲オリジナルです（以前の Kevin MacLeod の曲は使っていません）"
TAGS = "#富士創世記 #視聴者参加型 #AIシミュレーション"


def title(part: int, season: int) -> str:
    return f"【コメント参加型】あなたが異世界に誕生するAI文明シミュレーション｜富士創世記 Part{part:02d}【シーズン{season}】"


def span_text(spans: list[dict], live: bool) -> str:
    """この枠の創世暦の範囲（実測）。spans = [{season, y0, y1}]。配信中は終わりを「配信中」にする。"""
    out = []
    for k, s in enumerate(spans):
        end = "（配信中）" if live and k == len(spans) - 1 else f"{int(s['y1'])}年"
        out.append(f"シーズン{s['season']} 創世{int(s['y0'])}年〜{end}")
    return "この枠: " + " → ".join(out)


def description(spans: list[dict], live: bool, prev_id: str | None = None, next_id: str | None = None) -> str:
    links = []
    if prev_id:
        links.append(f"前の Part: https://www.youtube.com/watch?v={prev_id}")
    if next_id:
        links.append(f"続き: https://www.youtube.com/watch?v={next_id}")
    return "\n\n".join([HEAD, commands(), span_text(spans, live)] + (["\n".join(links)] if links else []) + [CREDIT, TAGS])


def set_thumbnail(tok: str, video_id: str) -> bool:
    """GPT 制作のサムネイルをその枠に設定する（thumbnails.set）。画像が無い・失敗は False（配信は止めない）。"""
    if not THUMB.exists():
        return False
    req = urllib.request.Request(f"{UPLOAD}?videoId={video_id}", data=THUMB.read_bytes(), method="POST",
                                 headers={"Authorization": "Bearer " + tok, "Content-Type": "image/jpeg"})
    try:
        json.loads(urllib.request.urlopen(req, timeout=60).read())
        return True
    except (urllib.error.URLError, ValueError):
        return False
