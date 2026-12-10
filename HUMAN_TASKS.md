# プロデューサーにしかできない作業

| # | 作業 | なぜ AI ではできないか | 操作 | スマホ | 必須 | 優先 | 完了条件 |
|---|---|---|---|---|---|---|---|
| 1 | GitHub の連携と空のリポジトリ作成（例: fuji-genesis、非公開） | 本人の GitHub ログインが必要。この環境に GitHub アカウントがつながっていない | claude.ai の設定 → コネクタで GitHub を連携 → GitHub で新しいリポジトリ（非公開・空）を作る → リポジトリ名を Claude に伝える | 可 | 必須 | 高 | Claude が add_repo で追加して push できる |
| 2 | Cloudflare API トークン（このプロジェクト用・最小権限: Pages の編集のみ）を VPS のファイルに保存 | 本人のアカウントでの発行が必要。秘密情報はチャットに貼らない | Cloudflare ダッシュボードでトークン発行 → Termius で `nano ~/.config/fuji-genesis/cloudflare.env` に `CLOUDFLARE_API_TOKEN=…` と `CLOUDFLARE_ACCOUNT_ID=…` | 可（Termius） | 公開時に必須 | 中 | Claude が読み取り専用の確認 API で成功 |
| 3 | 配信の切り替え承認（防衛王3 → 富士創世記） | 既存の公開配信を止める判断 | 承認の返事だけ | 可 | 配信開始時 | 低（ゲームが動いてから） | 承認の記録 |
