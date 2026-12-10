# 能力と権限（2026-12-10 調査。実際に確かめたものだけ「可能」）

凡例: 可能 / 条件付き / 不可 / 未確認

## Claude（Claude Code・リモート実行環境・VPS 上で作業）
| 項目 | 判定 | 根拠・条件 |
|---|---|---|
| ローカルファイルの読み書き | 可能 | VPS のホーム配下で実施済み |
| VPS へのアクセス・コマンド実行 | 可能 | このセッション自体が VPS 上（sudo は不可） |
| GitHub リポジトリの作成 | 不可 | 作成する手段がない（作成はプロデューサー） |
| GitHub の読み書き・Issue・PR | 可能 | このリポジトリ専用トークン（VPS の ~/.config/fuji-genesis/github.env、2027-03-10 期限）で push・Issue 作成 |
| GitHub Actions の設定 | 条件付き | リポジトリ連携後、ファイルとして追加は可能。実行の確認は Actions の権限次第 |
| Cloudflare へのアクセス・デプロイ | 不可（現状） | API トークン・wrangler なし。トークンを VPS のファイルに置けば可能 |
| 既存 YouTube 配信設定の参照 | 可能 | ~/.config/openttd-stream/youtube.env（中身は表示しない）。今は防衛王3の配信が使用中 |
| 音声合成 | 可能 | AivisSpeech（ローカル・無料）稼働中 |
| ブラウザでの動作確認 | 可能 | Chromium + Playwright 導入済み |
| 自動テスト | 可能 | Python unittest（tests/）実行済み |
| 負荷試験 | 可能 | 高速シミュレーション（sim/run.py）で計測 |
| 定期実行・常駐 | 可能 | systemd --user（sudo なし） |
| Codex との連携 | 未確認 | この環境に Codex の接続は見当たらない |
| GPT との情報共有 | 可能 | GitHub（kentanodate-dot/fuji-genesis）経由 |
| ユーザー承認が必要な操作 | — | 既存配信の切り替え・停止、課金、認証権限の拡大、削除 |
| API 料金・制限 | 可能 | OpenAI キーは既存（月の上限を設定して管理） |

## GPT（プロデューサー申告。対象リポジトリ・Cloudflare の実際の権限は未確認）
企画・仕様・コード作成 / 問題分析・テスト評価 / GitHub 読み書き・Issue・PR（接続機能）/ Cloudflare API（接続機能）。
VPS への SSH・Claude のセッション操作・常駐の開発はできない。

## Codex
未確認（必要になった時に確認）。
