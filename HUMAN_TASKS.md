# プロデューサーにしかできない作業

| # | 作業 | なぜ AI ではできないか | 操作 | スマホ | 必須 | 優先 | 完了条件 |
|---|---|---|---|---|---|---|---|
| 1 | ✅済（2026-12-10）GitHub の連携と空のリポジトリ作成（例: fuji-genesis、非公開） | 本人の GitHub ログインが必要。この環境に GitHub アカウントがつながっていない | claude.ai の設定 → コネクタで GitHub を連携 → GitHub で新しいリポジトリ（非公開・空）を作る → リポジトリ名を Claude に伝える | 可 | 必須 | 高 | Claude が add_repo で追加して push できる |
| 2 | Cloudflare API トークン（このプロジェクト用・最小権限: Pages の編集のみ）を VPS のファイルに保存 | 本人のアカウントでの発行が必要。秘密情報はチャットに貼らない | Cloudflare ダッシュボードでトークン発行 → Termius で `nano ~/.config/fuji-genesis/cloudflare.env` に `CLOUDFLARE_API_TOKEN=…` と `CLOUDFLARE_ACCOUNT_ID=…` | 可（Termius） | 公開時に必須 | 中 | Claude が読み取り専用の確認 API で成功 |
| 3 | 配信の切り替え承認（防衛王3 → 富士創世記） | 既存の公開配信を止める判断 | 承認の返事だけ | 可 | 配信開始時 | 低（ゲームが動いてから） | 承認の記録 |

| 4 | GitHub トークンの更新（2027-03-10 に期限切れ） | 本人のアカウントでの操作が必要 | 期限の前に Claude が知らせる → 同じ設定で再発行して VPS のファイルを差し替え | 可 | 必須 | 低 | push が通る |
| 5 | 縦型配信（デュアルストリーム）の準備（MUSE_TASK:003） | YouTube Studio の操作と配信キーは本人だけが扱える | 配信開始前に YouTube Studio のライブ管理画面で ①デュアルストリームを有効化（開始後の追加は不可）②縦プレビューを「自動」→「エンコーダ」にし RTMP(S) を選ぶ ③縦用の 2 つ目のストリームキーを作り、VPS の `~/.config/openttd-stream/youtube.env` に `STREAM_KEY_VERTICAL=<キー>` の 1 行を足す（チャット・Issue に貼らない）④次の fuji-live の起動（枠の切替・再起動）から縦も送出される。止める時は `FG_NO_VERTICAL=1` | 可 | 縦型の視聴者に届けるなら必須 | 中 | 監督のログ（data/broadcast/longrun.log）に「縦型: YouTube（2 本目のキー）へ送出」が出て、Studio の縦プレビューに映像が出る |

> **12/21 16:20 変更（プロデューサー決定）: 縦型は YouTube の自動クリップにする。** 下の「エンコーダ＋tate」の設定は不要（各枠の縦プレビューは「自動」のまま）。エンコーダの縦の送出は既定で止め、`FG_VERTICAL=1` を付けた時だけ動く。事前作成の Part07〜10 はそのまま切替に使う。

### 縦型の一括設定（MUSE_TASK:005・12/21 10:48 に事前作成）
シーズン1は 12/23 11:30 ごろ終わる見込み（開始 12/18 11:32 から 120 時間）。それまでの切替用に Part07〜Part10 を前もって作った。各枠を YouTube Studio で開き、**縦プレビュー →「エンコーダ」→ ストリームキー「tate」（10:36 に作った方）** を選んで保存する（開始前にしか設定できない）。切替（tools/yt_rotate.py）はこの枠を順に使い、無くなったら従来どおりその場で作る（その枠には縦が付かない）。

| Part | 予定（JST） | Studio で開く |
|---|---|---|
| 07 | 12/21 22:10 | https://studio.youtube.com/video/Lg1DG9vVc70/livestreaming |
| 08 | 12/22 09:55 | https://studio.youtube.com/video/TnfPIp2cPw4/livestreaming |
| 09 | 12/22 21:40 | https://studio.youtube.com/video/-YO2MoefKdU/livestreaming |
| 10 | 12/23 09:25 | https://studio.youtube.com/video/1KjjbYm--Q8/livestreaming |

予定の時刻は目安（切替の実行時に開始時刻・タイトル・説明を今の年で書き直す）。今の Part06（3NRDyl0RO1s）は Studio で縦の設定が無ければ縦は映らない。
