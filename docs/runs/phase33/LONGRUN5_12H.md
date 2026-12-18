# 統合試験（5 回目・12 時間・SHA d95676f）【実測】— 自動判定: 合格
- 期間: 2026-12-17 22:32:15 連続観測の開始 → 12-18 10:35:16 終了（run_s 最大 43389 秒）。監督の終了コード 0。中断なし
- 版: 4 回目（41ad462）＋ 監督の修正（録画の検査の ffprobe と博物館の同期を裏で動かす・fe32d59）＋ 判定 tools/soak_judge.py。本体・実況・配信の分割のコードは 4 回目と同じ（170b3c5）
- 判定: `tools/soak_judge.py --hours 12 --kills 1 --page-crashes 2 --season-switch --rotation-switches 1` → **PASS（全 12 項目）**（longrun5_judge.json・longrun5_verdict.txt）
- 記録: longrun5_12h.log・longrun5_12h_metrics.jsonl.gz・longrun5_watchdog.jsonl・longrun5_rotation.json・longrun5_chrome_mem.jsonl.gz・samples5/

| 項目 | 結果 |
|---|---|
| 監視の記録の間隔 | 90 秒を超えた間隔 0 回（4 回目は 8 回 → 修正で解消） |
| 事件 | 2847 件・欠番 0・重複 0 |
| 期の切替 | 12/18 00:02 に 1 期 → 2 期。博物館の同期 24 回すべて成功 |
| 意図したページの障害 2 件 | 01:31:50・07:31:47 → 正常な描画への復帰まで 26.1 秒・25.9 秒 |
| 意図した本体の障害 1 件 | 04:31:49 SIGKILL → 2 秒で再開（再開の直後に状態の遅れ 53.7 秒・保存からのやり直しの間。ほかは 20 秒以下） |
| 予期しない異常 | 0 回（通信の停止・描画の停止とも） |
| 配信枠の切替（モック） | 10:27:19 に Part01 終了・Part02 開始。Part01 の実枠長 42904 秒（within・final・案内はひまり・チャット・概要欄 各 1 回） |
| 録画 | 29.79〜30.42fps・2MB 未満の区切り 0 |
| メモリ | 本体 93 → 90MB（最大 132MB）・空きのメモリの最小 5243MB・JS のメモリ 最大 3.2MB・Chromium の renderer の PSS 147 → 144MB（最大 177MB） |
| ディスク | 空きの最小 22.0GB（日次バックアップの間） |

- 全テスト（同じ版 d95676f）: **363 件 OK**（30 モジュール・skip なし・失敗なし・2782 秒。docs/runs/phase33/all_tests_d95676f.json）
- 未確認: 連続 24 時間（12 時間の指示）、配信枠の切替の 2 回目（12 時間の外）、実際の YouTube・実況の API・音声の同期（未承認）
