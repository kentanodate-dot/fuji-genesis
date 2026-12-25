---
name: verify
description: "配信画面（viewer/index.html・serve.py）を変えた時に、本番に反映する前に、画面の崩れ・重なり・ひまりの二重表示・エラー・fps を実際に開いて確かめる。"
user-invocable: true
---

1. 自動の確かめ（本番と同じデータ・試験用サーバー 8838・本番には触らない）:
   `~/services/td-stream/.venv/bin/python -I tools/verify_viewer.py`（ひまりの方式を変えた時は `?hb=1&talk=0`・`?hb=1&rig=1` でも）
   JS のエラー無し・ひまりが 1 人・中央の帯（x=437〜843）の表示が帯に収まり重ならない・右の欄に操作の部品が無い・fps。1 つでも FAIL なら直してからやり直す
2. 自分の目でも見る: 出力された画像（data/verify/viewer_*.png）を開き、docs/DESIGN.md と比べる。わざと崩す: 長い NEWS・速報の帯と大きなカードが同時・参加者が 5 人以上・話している最中
3. 動き（ひまり・テロップ）を変えた時は、試験用の画面を Playwright で録画して数コマ並べて見る（必要ならプロデューサー確認用の GIF/MP4 を docs/img に）
4. 本番への反映は画面の再読み込み（`.venv/bin/python -c "from tools import watchdog as WD; WD.cdp_reload(9230,'http://127.0.0.1:8840/?hb=1')"`）。serve.py を変えた時は配信用サーバー（8840）の入れ替えも要る。反映後に本番の画面を x11grab（:95）で撮って確かめ、fps を測る
5. 何を実行して何が出たか（PASS/FAIL の一覧）をそのまま報告する
