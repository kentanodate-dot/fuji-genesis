# 長時間の統合試験の手順と合否（tools/longrun.py ＋ tools/soak_judge.py）

Codex の isolated/018/RUNBOOK.md の基準を、この VPS で実際に使っている経路（tools/longrun.py）に合わせたもの。

## 起動の条件
- 版を固定する: `git worktree add ~/services/fuji-genesis-longrunN <SHA>; ln -s ~/services/fuji-genesis/.venv ~/services/fuji-genesis-longrunN/.venv`
- 空き 30GB 以上（監督が開始の前に確かめ、足りなければ起動しない）。日次バックアップ（04:17 頃・1 本 約 11GB）で一時的に減る
- メモリ: これまでの実測で本体＋Chromium＋FFmpeg の合計の最大 約 2GB（7.8GiB の VPS で 24 時間・12 時間を 4 回）。systemd の MemoryMax=6G で上限をかける
- 画面番号・ポートは他と重ならないもの（既定 :94・8831・9223）
- 出発点: 期の切替を含めるなら終焉期間の状態（例 /tmp/fg_s1_end_fin.pkl.gz）。作り方は docs/runs/phase33 の記録を参照

## 起動（12 時間の例）
```bash
cd ~/services/fuji-genesis-longrunN
systemd-run --user --unit fg-longrunN -p MemoryMax=6G --working-directory=$PWD $PWD/.venv/bin/python -m tools.longrun \
  --seed 1 --checkpoint /tmp/fg_s1_end_fin.pkl.gz --out /tmp/fg_longN --hours 12.05 --kill-after-h 6 --page-crash-at-h 3 9 \
  --month-cross-h 2 --min-free-gb 30
```
- 意図した障害注入: 本体の SIGKILL（--kill-after-h）・ページの強制終了（--page-crash-at-h）。記録では意図した注入とそれ以外を分ける
- 配信枠の分割はモック（--slot-h、既定 11 時間 55 分）。実際の YouTube には書き込まない

## 見る場所
- `systemctl --user is-active fg-longrunN`・`tail /tmp/fg_longN/longrun.log`・`tail -1 /tmp/fg_longN/metrics.jsonl`
- 監視 `watchdog.jsonl`・通知 `alerts.jsonl`・配信の分割 `rotation.json`・模擬の YouTube `youtube_mock.json`・静止画 `samples/`

## 合否（終わった後）
```bash
.venv/bin/python -m tools.soak_judge --out /tmp/fg_longN --hours 12 --kills 1 --page-crashes 2 --season-switch --rotation-switches 1 --json <記録先>
```
- 判定は 合格・不合格・保留（記録が足りない時は推測で埋めず保留）。基準は tools/soak_judge.py の冒頭（時間・監視の記録の間隔 90 秒以下・事件の欠番と重複 0・障害注入と再開の数・ページの復帰 60 秒以内・予期しない異常 0・録画の fps と大きさ・博物館の同期・期の切替・配信枠（within・final・案内・重複なし）・ディスク）
- 短い時間の結果や分割した実行の合算で 12 時間（24 時間）の代わりにしない

## 緊急停止と復元
- 止める: `systemctl --user stop fg-longrunN`（監督と子のプロセスがまとめて止まる。本体は 60 秒ごとの保存から --resume で再開できる）
- 復元は出力のコピーで行い、元の保存を上書きしない（docs/OPERATIONS.md 4・docs/runs/phase33/CHECKS.md の復元の確認）
