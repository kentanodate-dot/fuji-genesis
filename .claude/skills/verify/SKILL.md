---
name: verify
description: "富士創世記の変更を、実際に動かして壊そうとして確かめる。シム・ひまり・監督・切替ツールの振る舞いを変えた時、本番に反映する前に使う（文書やテストだけの変更には使わない）。"
user-invocable: true
---

すべてリポジトリの直下（~/services/fuji-genesis）で実行する。本番の配信には触らない。

1. 変更したところに近いテストを先に（例: シム → tests.test_sim・test_season、ひまり → test_himari・test_himari_memory、配信 → test_live・test_contract・test_vertical・test_sfx、切替 → test_rotation）。最後に全部:
   `systemd-run --user --wait --pipe -p MemoryMax=2500M --working-directory=$PWD -E PYTHONPATH=$PWD $PWD/.venv/bin/python -m unittest discover -s tests -t .`（約 1 時間。2 組に分けて並べてもよい）
2. シムを変えた時は、本番の保存のコピー（data/broadcast/live/seed4 を作業用のフォルダへ）で `sim.live.resume` して数十〜数百歩進め、例外が出ないこと・事件と出力（state.json・participants.json）が壊れていないことを見る。シーズンの区切りや保存の形を変えた時は、次の期の準備（make_legacy）まで通す
3. わざと壊す: 空・巨大な入力、同じ処理を 2 回、再起動（保存から再開）、途中で止める、機能の切り替え（URL の ?talk=0・?rig=1 など）を外した状態
4. ひまりの文を変えた時は、実際の事件で数件だけ本物の LLM に話させる（1 件 0.002 円前後・本番には出さない）
5. 配信画面を変えた時は viewer/.claude/skills/verify を使う
6. 何を実行して何が出たかをそのまま報告する。動かなかった時は、エラーの文をそのまま書く
