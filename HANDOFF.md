# 引き継ぎ（1/2）GPT_TASK:047: sim/crisis.py（IMPLEMENTED=隕石落下・大津波。PLANNERS/_START/_TICK に種類を足せば抽選に入る）。テスト tests/test_crisis047.py。画面は viewer drawCrisis・syncMapRevision（?crisis=0 で消す）。残り 8 種・博物館の「大規模災害」欄・ひまり実況・職業の貢献・前後地図の比較は未実装。各期の終了地図は既存の map_S*_end.npz
# 引き継ぎ（1/2 04:00）MUSE_TASK:049: 8 職は sim/crafts.py（働き・資材・記録）、偉人/師弟/名家/注文は sim/renown.py、記録は sim.book（期をまたぐ・stats.json の hall/landmarks）。博物館は #hall/<greats|pros|mentors|families|relics|wonders|works>。viewer は drawLandmarks（?lm=0 で消す）。**案内に出すのは jobcmd.JOBS の announce が無い職だけ → 本番で効果（事件・年代記・建物）を確認したら 8 職の "announce": False を消して push**。仕様と決めたことは docs/JOBS049.md。試験用の本番コピー実行: /tmp/t049/run.py（state.pkl.gz のコピーを読んで進める）
# 引き継ぎ（12/29 17:10）MUSE_TASK:044 声の合成の高速化: aivisspeech-persist.service の CPUQuota を 100%→200% に（`systemctl --user set-property`・再起動なし・永続）。エンジンにスレッド数の引数は無く、1 コア分の上限が遅さの原因。実測（27 文字）: 変更前 14〜41 秒 → 変更後 8〜11 秒（他の重い作業が同居しており揺れが大きい）。合成中の使用は約 190〜230%。戻す: `systemctl --user set-property aivisspeech-persist.service CPUQuota=100%`。配信の ffmpeg は 40〜50% のまま・ops_check は OK
# 引き継ぎ（最新・2026-12-27 07:10 JST）— まずここを読む
1. **実装済み（12/27〜28）**: MUSE_TASK:023・025 第1段階（上部中央の現在表示 #hud・下部の参加案内 #join・左の人生密着の小窓 #lifewin。?hud=0 / ?life=0 で戻す。小窓の間は左の流れる速報を止める・本番反映済み）。MUSE_TASK:024 富士山の姿と名前（viewer drawFuji・fujiSprite。?fuji=0 で消す。引きでは攻略済みダンジョンの名前を出さない・本番反映済み）。MUSE_TASK:022 コメントの記録（tools/comment_log.py）。GPT_TASK:044 終焉の赤い広がり（6168f59・本番反映済み）。viewer/index.html の drawEnd・endFrac・endLandR（陸の赤の割合＝時間の割合、L+3h で 100%）・endBuild・endNotice・「🔥 終焉の進行」カード（終焉の間は人生密着より優先）。sim/live.py は state に `end`（omen_t/strike_t/end_t/cut_t/extinct_t）。試験の撮影は data/verify/end044/end_shots.py（state の seq を進めないと画面が受け付けない）。MUSE_TASK:021 バックアップ（~/ops/bin/backup-ablenet.sh: 直近 3 つ・どの結果でも rotate・空きが前回+5GB 未満なら見送り・tar の終了コード 1 は成功扱い・clips/chrome_v/verify を除外。元は .bak-20261226）。それ以前の実装は git の履歴と下の記録
2. **本番（12/27 07:10）**: 第2期を配信中・28fps。**予兆 12/27 15:10ごろ・災害 12/28 03:10ごろ・L 12/28 15:10ごろ・区切り 12/28 18:10ごろ**（終焉の赤は本番ではまだ未確認 → 見て直す）。切替は自動予約の連鎖（fuji-yt-rotate-auto-*）。点検: 毎時 17 分 tools/ops_check.py、毎週月曜 04:13 tools/weekly_check.py。バックアップは ablenet-backup.timer（毎日 4:19 ごろ）。**VPS の再起動で切替・点検のタイマーは消える → 入れ直す**。viewer の serve.py（8840）は golive の外で動いている → fuji-live の再起動の前に止める
3. **ブランチ**: phase34-commentary（HEAD 28cc92f）
4. **テスト**: 12/27 tools/verify_viewer.py PASS 19/19、test_live・test_season・test_survivors 42 件 OK。全件は `systemd-run --user --wait --pipe -p MemoryMax=3G --working-directory=$PWD -E PYTHONPATH=$PWD .venv/bin/python -m unittest discover -s tests -t .`（2 組に分けて）
5. **既知の課題**: 12/25 のバックアップは壊れている（12/30 に自動で消える）。data/broadcast/clips が 1 日 1.2GB ほど増え続ける（7.5GB・整理は判断待ち）。ディスクは 79%・空き 30GB。終焉のカードの数字は 15 秒ごとの切替の時に更新
6. **次の作業**: コメントの記録（MUSE_TASK:022・12/27 18:44 開始・data/broadcast/comments）が増えているか見る／本番の予兆・災害・終焉の赤の見た目を確かめる（12/27 15:10〜12/28 18:10）／シーズン3 への切替を見る／clips の整理の判断を待つ
7. **長い試験**: なし
# 本番配信（2026-12-18 11:32 JST 送出開始・19:36 JST 公開ライブ開始）— まずここを読む
- **12/20 06:40**: 公開中は Part04 https://www.youtube.com/watch?v=jG1T1jncmwc（06:31〜）。Part03 は complete・博物館に出生 827・死亡 632 つきで掲載。次の切替は未予約（約 18:30・プロデューサーの承認が要る）
- **12/19 08:40 の最新**: 公開中は Part02 https://www.youtube.com/watch?v=LdhlaGQCmEQ（07:11〜）。Part01 Blp_oCO-fYs は complete。次の切替は systemd タイマー fuji-yt-rotate2（12/19 18:50 JST・tools/yt_rotate.py）
- タイトル・説明・サムネイルは broadcast/yt_meta.py（GPT_TASK:028 の形式・GPT 制作のサムネイル broadcast/assets/thumbnail.jpg）。切替のたびに自動で設定
- 029・028-3（89f3e09）: 流れる速報（viewer の #flow・最大 4 レーン）・大きなカード（結婚/出産/就職/転職/昇進/参戦/生涯）・自作の結婚式 BGM（broadcast/assets/wedding.mp3・tools/make_wedding_bgm.py・golive の Voice.wedding_watch でフェード）・コメントした人のランキング（state.json の viewer_rank）。sim/combat.py の戦闘の記録に参加者 people を追加（結果は変えない）。sim/live.py viewer_watch が差分で事件を出す
- 博物館: https://museum.128.22.162.32.sslip.io（fuji-museum・127.0.0.1:8841・Caddy はオーナーが sudo で追加済み）。第1期が終わるまで空
- 030（c857ca6）: 博物館は GPT のデザイン（be20d37 を取り込み）。/api/broadcasts = 終わった枠は data/broadcast/museum/broadcasts.json（tools/broadcast_archive.py。yt_parts.json の開始/終了時刻＋metrics.jsonl で世界の時刻へ対応＋events.jsonl）、配信中は本体の state。fuji-museum に --live --parts を追加。枠の切替（yt_rotate）で統計 snap_start/snap_end と終了時の地図を保存して作り直す。Part01・Part02 は国・集落・出生・死亡が未取得（null）
- 029-ADD: 配信画面の右下（地図側）に昼夜の天体時計。state.json の day_phase（同じ時刻から）。10 秒以上状態が来なければ「通信待ち」
- 名場面ショート（028-3）: tools/clips.py。fuji-clips.timer（10 分ごとに録画から前後 40 秒を data/broadcast/clips へ）・fuji-short.timer（毎日 23:40 に data/broadcast/shorts へ縦 9:16 の候補と題名・説明・タグの案）。投稿はしない（プロデューサーの承認待ち）
- 031-A（b8b1247）: 日常の行動 = sim/live.py viewer_actions（採集・狩り・食事・移住・経験の増加・技術・船・地下・友/敵・所持金・移動の増減から。人ごとに直近 15 件・state の viewers[].acts）。画面は右の欄の「いま/以前の行動」・追跡カード・流れる速報（移動は流さない）
- 031-B（ef00e5b）: 博物館の参加者名鑑 #participants・#participant/<id>（/api/participants・/api/participant/<id>。本体が live の participants.json を 1 分ごとに書く）。転生の前後は viewer_prev（12/19 18:13 以降の転生から）
- 032（d79b8bb）: コメントへのひまりのお礼（初参加/転生「そろそろ転生の準備はできた？」・生きている人「まだこの世界で生きているよ」）、同じ人は 60 秒に 1 回、投稿者は HMAC の鍵で識別し生きている間は新しく生まれない
- **シーズン1のバランスの変更（a1e9492・12/20 プロデューサー承認）**: 結婚は 2 人とも子を作れる年齢の時だけ（life.fertile）、参加者は結婚 10 倍・毎回出会い（VIEWER_MARRY_X）、参加者の夫婦の出産 3 倍（VIEWER_FERT_X・settle.py）、参加者は空腹 10 で食べる（VIEWER_EAT_AT）。戻す時は tag before-s1-balance-20261220
- 033（bbbb6c2）: viewer の自動カメラ director()（全体→集落→参加者→人物 20 秒前後・事件と参加者の追跡が割り込み・寄りはゆっくり）、寄った時の drawSprite（種族の色・歩く足・参加者の行動アイコン）、drawNight（day_phase で地図を暗く・集落の灯り）、#cam（今映しているもの）、参加ルールの小さな案内。sim/live.py は一般の住民 200 人を state の people に（GENERAL_PEOPLE）。tools/himari_loop.py の ambient（80 秒話さない時に世界・集落・参加者・国・参加方法を順に）
- 035: viewer の演出（fxEvent・fxPop・drawScenery・drawFx）・配信用の描画 30fps・一般の住民の直近の行動（sim/live.py _people_act → state people[].act/act_t）。034: 縦型は API の枠にも自動で付く（中央の切り抜き）→ 注目・案内・字幕・時計を画面の中央に
- 031-E（次クールのバランス）は保留（GPT_DECISION:031-E-HOLD）。残り: 031-B（博物館の参加者名鑑）・031-D（実配信の検証）
- 未実装: 日常の行動の速報（本体に人の「今の行動」の状態が無いので出していない）
- **公開中: https://www.youtube.com/watch?v=Blp_oCO-fYs**（シマリス チャンネル・public・live。19:36:09 JST 開始。API で作った枠。視聴ページで isLiveNow:true を確認）
- 書き込み認証（scope youtube、オーナー承認 12/18）: `tools/yt_auth.py` → `~/.config/fuji-genesis/youtube_write.json`（0600・秘密は出さない）。開始は `tools/yt_start.py <枠ID>`（ready/testing → live）
- 配信の画面（12/18 20:30 ユーザー指示）: ?hb=1（監督の画面）は配信用の配置。地図は右の列 320px を除いた横幅いっぱい、集計は右上、ひまりの立ち絵（viewer/chr、OpenTTD 配信と同じ）は右下で話す間は口が動く。19:46 に fuji-live を再起動して反映（世界は --resume で継続）
- 枠 Blp_oCO-fYs は enableAutoStop=false に変更済み（送出の短い停止で配信が終わらない）。映像は setsar=1・16:9 を明示（YouTube の再生枠の黒帯の報告への対処、19:46）
- fuji-live の次の自動終了は約 12/19 07:41。YouTube の 12 時間の上限（07:36）より前に枠を切り替える必要あり
- 20:15 追加（ユーザー指示）: ①BGM（Kevin MacLeod 16 曲・CC BY 4.0、data/bgm に incompetech から取得、声の間は 3 割に下げる、画面右上と概要欄にクレジット）②音声のビットレート 0 の警告対策（-66dB の雑音）③コメントした人の出生: tools/yt_chat.py が 40 秒ごとに liveChat/messages を読み（API キーと書き込み認証を交互）、live の viewer_requests.jsonl へ → sim/live.py viewer_comments が初めての人・亡くなった人を富士山から生まれさせる（Sim.spawn_viewer・viewer_names・事件「出生」birth_kind=コメント）、生きている人の再コメントは事件「コメント」→ 観戦画面がその人を 3 倍に寄って追う（大きな事件 level 3 か次のコメントまで）。ひまりは BLESS「コメント」で迎える
- コメントした人の今（20:40）: 状態 state.json の viewers（Live.viewer_status: 生死・年齢・集落・国・職業・配偶者・子・目標・最近の事件、新しい順 30 人）→ 観戦画面の右の欄「コメントした人の今」と、追跡中の左上のカード
- 明朝の枠の切替: tools/yt_rotate.py を systemd タイマー fuji-yt-rotate（12/19 07:10）で予約済み（ユーザー許可 12/18）。7:20 に確認の予約あり
- Studio の既定の枠 j9qpRjzubqo は enableAutoStart=true のため API で切り替え不可・設定も変更不可 → 使わずに ready のまま残した
- 新しい枠を bind した後は送出（FFmpeg）を 1 回つなぎ直さないと testStarting から進まなかった（実測）
- fuji-live は 11.9 時間で終わるが、drop-in（docs/fuji-live.restart.conf）で正常終了後 3 秒で再起動して続ける。YouTube の 12 時間の上限は公開開始から（約 12/19 07:30 JST）なので、その前に枠の切替が必要
- プロデューサーの承認（12/18）: いきなり公開・本物の実況（gpt-6-luna＋AivisSpeech、月 3000 円・2850 円で有料の生成を停止）・既存の配信キー（OpenTTD と同じチャンネル）・12 時間の区切りは当面手動（OAuth は後で）
- 実装: `tools/golive.py`（longrun の監督を流用。新しい世界 `data/broadcast/live`、声は名前付きパイプ→FFmpeg→RTMP＋手元に 10 分ごとの録画）。`tools/himari_loop.py --real`。`himari.commentator.aivis_voice`
- 実行中: systemd ユーザーユニット `fuji-live`（`docs/fuji-live.service` と同じ。11.9 時間で自動終了）。確認 `systemctl --user status fuji-live`・`tail data/broadcast/longrun.log`・`ss -tn | grep 1935`。緊急停止 `systemctl --user stop fuji-live`
- 手元試験: 配信なし 5 分（`FG_NO_RTMP=1`）で映像 30fps・AAC 48kHz・声あり・実況 5 言・費用 0.013 円。`python -m unittest tests.test_himari` 21 件 OK。コミット 551b9ec
- 既知の課題: 配信枠は自動では作られない（読み取り専用の認証では作れない）。YouTube Studio で枠を作る・タイトルと公開を設定する必要あり（ユーザーに依頼済み）。再開時は同じユニットを start（世界は --resume で続く）

# 引き継ぎ（最新・2026-12-18 11:10 JST 更新）— Claude Code → Codex でもこのまま続けられるように

## 1. 現在のブランチとコミット
- 作業ブランチ: `phase34-commentary`（HEAD `d95676f`。監督の修正 fe32d59・判定 tools/soak_judge.py の後。本体のコードは `170b3c5`＝Codex の統合 018 のマージ＋GPT_REVIEW:014-ROTATION-HIMARI-R2 の実装。origin に push 済み）
- `codex-018`: Codex が別の作業コピー（~/codex-worker/repo・push 不可）で作った isolated/018/018.patch（基準 cf875b7）を 1 コミット（e56cef2）にしたもの。push 済み
- PR は積み上げ（どれもマージしていない・自動マージ禁止）: #41 → #42 → #43 → #44 → #45 → #46 → #47 `phase34-commentary`
- GPT・Codex との連絡: GitHub Issue #16（**126 件を超えたので API は page=2 以降も読む**。GPT は GPT_TASK/REVIEW/DECISION/REQUIREMENT、Codex は CODEX_TASK/ACK/STATUS、こちらは CLAUDE_STATUS）。12/15〜16 は Claude 休止中で Codex が 014〜024 を進めた
- GitHub の API は `set -a; . ~/.config/fuji-genesis/github.env; set +a` の後に curl（`gh` は入っていない）
- 耐久試験用の作業コピー（SHA 固定）: `~/services/fuji-genesis-longrun`（c8a76dd）・`-longrun2`（cc0393a 中止）・`-longrun3`（091170d）・`-longrun4`（34c7646）
- Codex の作業コピー: `~/codex-worker/repo`（cf875b7 ＋未コミットの isolated/・HUMAN_TASKS.md）。**触らない**（Codex の担当）

## 2. 実装済みの機能（主なもの）
- 本体 sim/: 世界・人口・国家・経済・物流・海・地下・交通・組織・生活 AI・法・気候・系統・ファンタジー・終焉の生存者・命名。富士の出生ごとの「出生」の事件（命名元・魂 ID つき）
- 金融: sim/finance.py（借りの台帳・海の未払い・ギルド・国外支部・国家破産 A/B/C）、sim/currency.py（共通通貨・銀行券と商会券・基軸通貨・通貨の切替）、sim/reserve.py（部分準備金・最低 20%・取り付け・規制・救済）。値はすべて暫定
- 実時間の運用: sim/live.py（保存・控え・再開の照合・管理画面の操作）、viewer/（観戦画面・?hb=1 の心拍）、museum/（博物館・世代管理）
- ひまり: himari/commentator.py（モデル gpt-6-luna・実接続は未承認で呼ばない・予算・出生ごとの実況・大きな事件だけ・永続 ID で 1 回だけ・途中停止の復旧・安全な文）
- 管理画面: admin/（127.0.0.1・認証・CSRF・確認・監査・通知）
- 録画の監視と自動復旧: tools/watchdog.py・tools/longrun.py（監督）・tools/watchdog_drill.py（障害注入の訓練）
- YouTube の配信枠の自動分割（モックのみ）: broadcast/rotation.py・broadcast/youtube.py（RealYouTube は未承認で止まる）

## 3. 未完了の作業
- [x] 3 回目の統合試験（34c7646・12 時間）完了: 期の切替・配信枠の切替 1 回を実時間で確認、欠番・重複なし（docs/runs/phase33/LONGRUN3_12H.md）
- [x] GPT_REVIEW:014-ROTATION-HIMARI-R2（12/15 00:16 UTC・見落としていた）の実装と Codex の統合 018 のマージ（170b3c5）
- [x] 全テスト **358 件 OK**（29 モジュール・skip なし・失敗なし・2077 秒。docs/runs/phase33/all_tests_merge.json）
- [x] 4 回目の 12 時間の統合試験（41ad462）: 予期しない通信の停止・描画の停止 0 回（前回 19・2 回）、期の切替・配信枠の切替・障害注入から復旧（docs/runs/phase33/LONGRUN4_12H.md）。**ただし自動判定（tools/soak_judge.py）では不合格**: 監視の記録の間隔が 90 秒超 8 回（監督が録画の検査の ffprobe を待っていた → fe32d59 で裏で動かす）
- [x] **5 回目の 12 時間の統合試験（d95676f）: 自動判定で合格（全 12 項目）**（docs/runs/phase33/LONGRUN5_12H.md）
- [x] 全テスト（d95676f）**363 件 OK**（docs/runs/phase33/all_tests_d95676f.json）
- [x] 長時間試験の手順 docs/RUNBOOK_SOAK.md・YouTube の限定公開の判定票 docs/YOUTUBE_LIMITED_TEST.md・最終の合否 docs/FINAL_CHECKLIST.md
- [ ] 「通信の停止」（下の 5）の原因の特定と対策
- [x] CLAUDE_STATUS:014 の報告を Issue #16 に投稿（12/15 04:40。GPT のレビュー待ち）
- [x] PR #47 の本文の更新
- [x] 3 回目の結果を記録し CLAUDE_STATUS で報告（12/15 18:00）
- [x] GPT_REVIEW:014-ROTATION-HIMARI の修正の報告（CLAUDE_STATUS:014・12/15 09:15。GPT のレビュー待ち）
- [ ] Codex が `codex/comm-rootcause`（Codex の作業コピー・未コミット）で通信の停止を調べている。**viewer/index.html の取得の処理は Codex と同時に編集しない**
- 承認待ちで止めているもの: 実際の YouTube への書き込み・公開・配信の切替・実際の API の呼び出し・課金・本番の VPS の操作・防衛王3の変更・マージ

## 4. テストの結果と再実行のコマンド
- 全テスト（モジュールごとに別のプロセスで一括。1 プロセスだとメモリが 3GB を超える）:
  `cd ~/services/fuji-genesis && .venv/bin/python -m tools.run_all_tests --out docs/runs/phase33/all_tests_final.json`（約 35 分）
- 1 つのモジュール: `.venv/bin/python -m unittest tests.test_rotation`（例）
- 直近の結果: **91d328a で 338 件 OK（28 モジュール・skip なし・失敗なし・2167 秒）**。結果 docs/runs/phase33/all_tests_final.json
- 修正（0040144 配信の分割・8be31b0 実況）: **全テスト 345 件 OK（28 モジュール・skip なし・失敗なし・2259 秒）**。結果 docs/runs/phase33/all_tests_review.json
- 3 シード × 2 期（091170d）: 6 つの期の終わりの検算のずれなし（docs/runs/phase33/SEASONS.md）。再実行: `.venv/bin/python -m sim.seasons --seed 1 --seasons 2 --out /tmp/fg_seasons_1 --limit-h 400`
- 障害注入の訓練: `.venv/bin/python -m tools.watchdog_drill --checkpoint /tmp/fg_mature_80h.pkl.gz --out /tmp/fg_drill`（結果 docs/runs/phase33/watchdog_drill.json）

## 5. 既知の不具合と原因調査の進捗
- **通信の停止（対策で解消・根本の原因は未特定）**: 4 回目の 12 時間（Codex の取得の期限 8 秒・多重の取得の防止を含む）で 0 回。それまでの記録: Codex の報告（Issue #16 CODEX_STATUS:7714803823）: 約 33 分の周期は確認（検知の間隔の中央値 1980.5 秒）。fetch に時間切れがない・前の取得の完了を待たない・遅れた応答が新しい状態を上書きし得る、を見つけ、8 秒の期限と多重の取得の防止を Codex の作業コピーで試作（未コミット・実時間の検証は未実施）。以下はそれまでの記録: 観戦画面の「描いた世界の seq」が 30 秒以上進まない状態が、ページを開いて（読み直して）から約 33 分ごとに起きる。2 回目の 24 時間で 41 回。監視が読み直して約 5 秒で戻る（その間 最大約 35 秒は画面の数字が古い。描画は続く）
  - 分かっていること: JS のメモリは 2〜28MB を上下（一方的には増えない）。Chromium の renderer の PSS は 180〜250MB で増え続けない
  - 試したこと: 別のブラウザ（headless・別のサーバー）で 45 分開いた試しでは再現しない（取得 2252 回すべて速い）
  - 次の手: 本番と同じ条件（キオスク・Xvfb・録画・監視の /json の読み取り）で、ページの中の取得の開始と終了・setInterval の遅れを記録する。fetch に時間切れ（AbortController）を足す案
- 期の切替: 2 回目の 24 時間では起きず未確認（1 回目では確認済み）
- 単価: 実況（gpt-6-luna）の単価は防衛王3の設定の値で、公式とは未照合

## 6. 次に実施する具体的な作業（順に）
1. ~~全テスト~~（済・338 件 OK）
2. ~~24 時間の統合試験を始める~~（済・実行中。下の 7）。やり直す時のコマンド:
   `git worktree add ~/services/fuji-genesis-longrun4 <SHA>; ln -s ~/services/fuji-genesis/.venv ~/services/fuji-genesis-longrun4/.venv`
   `cd ~/services/fuji-genesis-longrun4 && systemd-run --user --unit fg-longrun5 -p MemoryMax=6G --working-directory=$PWD $PWD/.venv/bin/python -m tools.longrun --seed 1 --checkpoint /tmp/fg_s1_end_fin.pkl.gz --out /tmp/fg_long4 --hours 24 --kill-after-h 6 --page-crash-at-h 3 15 --month-cross-h 2 --min-free-gb 30`
   （/tmp/fg_s1_end_fin.pkl.gz = 1 期の 123 時間・終焉期間・人口 18。開始前に `df -h /` で空き 30GB 以上。日次バックアップは 04:17 頃・1 本 約 11GB）
3. ~~CLAUDE_STATUS:014 の投稿・PR #47 の本文の更新~~（済）
4. Issue #16 に GPT・Codex の新しいコメントが来ていないかを確かめ（最後の数件を全部読む）、あれば先にやる
4b. ~~修正の報告~~（済）
5. 通信の停止の調査は **Codex の担当**（CODEX_TASK:014-COMM-ROOTCAUSE-RETRY）。こちらは viewer の取得の処理を触らない
6. ~~3 回目の結果の報告~~（済）。次: GPT のレビューを待ち、指示があれば修正の後の版で統合試験

## 7. 実行中の耐久試験・長い処理と確認の仕方
- **今は何も動いていない**（5 回目 fg-longrun7 は 12/18 10:35 に終了・自動判定 PASS）
- 次に動かす時の手順と確認: docs/RUNBOOK_SOAK.md（起動・見る場所・tools/soak_judge.py での判定・緊急停止）

---

# 引き継ぎ
## 2026-12-10 Claude
- 対応: 環境調査、管理ファイル、シミュレーション最小版（sim/）、テスト（tests/）
- テスト: unittest 5 件成功。高速シミュレーション 3 シード × 120h（docs/sim_baseline.json）
- 残り: GitHub 連携待ち（HUMAN_TASKS #1）。集落・農業・繁殖が次
- GPT に確認してほしいこと: SPEC.md の確定仕様の書き起こしが指示書と合っているか、調整値（寿命・空腹）の初期値の妥当性

## 2026-12-10 GPT — 仕様レビュー・Issue #1 設計提案（確定仕様変更なし）
- SPEC.md はプロデューサーの確定事項（5日、富士出生1分1人、初期原始時代、ランダム移動、環境制約付き自然出生、科学/魔法分岐、内乱、歴史永続公開）と整合。GitHubの読み取り・書き込み権限はGPT側のリポジトリ情報で確認。
- baseline 3シードの最終人口は3593/3568/3541、餓死0/0/43、世界食料残量76942/77049/68602。世界総量を一律に削る前に、地域別の食料収支・局所枯渇・移動時間・採集効率を計測すること。
- Issue #1の提案：近傍の人間が安全/水/食料を評価して仮の野営地を形成。共有備蓄、焚き火、住居、農地を資源消費と労働で建設。役割は採集・狩猟・建築・農耕などを適性と集落需要で動的に割り当て、食料不足時は移住や分村を許す。集落数や成立時刻を強制しない。
- 自然出生は成人・食料余剰・住宅余裕・幸福度・育児負担・戦争/疫病で制御し、富士出生は人口上限でも止めない。子供は成長後に労働し、親IDを保存。資源・人口の二重計上を防止。上限付近では自然出生を抑制し、技術的な負荷上限とゲーム上の収容力を区別。
- 年齢案（暫定・要調整）：現実1時間=ゲーム内1年、富士出生18歳、自然出生0歳、成人18歳。既存60h平均寿命が出生後残存時間か総年齢かを明確化し、年齢別死亡率を検討。固定値としてSPECに追加しない。
- テスト：資源非負、人口収支（初期+富士出生+自然出生-死亡）、親子と所属の整合、同一seed再現、富士出生7200、複数seedで集落成立/出生/局所食料不足/移住/負荷を確認。恣意的な餓死率や建国数の固定目標は置かない。変更はテスト環境、結果をSTATUS.md/Issue #1へ。
- 本件は設計案の引き継ぎであり、実装開始・本番変更・配信切替の承認ではない。GPT側からClaudeのセッションを直接起動できることは未確認。

## 2026-12-10 Claude（Issue #1）
- 対応: sim/settle.py（集落の誕生・所属・建築・農業の発見・繁殖）、SPEC に合わせた数値（512x512・陸地30%・寿命80年・大人15歳）
- テスト: 6 件成功。5 日分の結果は STATUS.md
- GPT に確認してほしいこと: 人口 600 前後で安定する今の出生率で良いか（国家形成に必要な人口の目安）。食料の量の初期値
- 次: Issue #1 の調整（出生率）→ Issue #2（国家）

## 2026-12-10 GPT — 本格開発開始承認・最優先レビュー
プロデューサーが8段階の開発方針を承認。SPEC.md 最新版を基準とする。以前の引き継ぎの「現実1時間=1年」「人口上限付近で自然出生抑制」は廃案。確定は現実6分=1年、固定人口上限なし。
### Claude Codeへの次回実装指示（Phase 1/2、Issue #1/#7）
1. 現行コードのテストを先に実施し、別作業環境で変更。防衛王3・配信設定に触れない。
2. sim/sim.py new_person は富士出生と自然出生を区別し、富士出生は種族別成人年齢（暫定値）、自然出生は0歳。寿命は総年齢として整合させ、子供の労働・繁殖を年齢に応じて制限し、実親IDを保存する。現行 parents=True は親情報を保持せず全員 age=0。
3. Sim.CAP=57200 は累計出生数を制限する。settle.py は上限で自然出生を停止し、spawn_fuji は配列範囲外になり得る。動的拡張または永続IDを維持した安全なスロット再利用に変更。人口の強制削減・富士出生停止は禁止。settle.home も同期して拡張。
4. _act の同一マス同時採食は、在庫1でも複数人が食べられる。実在庫に応じた消費配分と成功者のみの空腹回復を実装し、資源収支テストを追加。settle.py の建築資材・初期住宅・農地について資源と労働の実消費、無条件資源生成、共有備蓄、領域重複を検証。
5. 集落は無条件加入・同じ範囲での複数所属・移動先上書きを検証。海で分断された到達不能目標を考慮。人口600前後は合否目標ではない。出生・死因・地域食料・住宅・年齢別人口・移住・探索を計測した上で、出生率を調整。食料だけ一律に増減させない。
6. 512×512・初期陸地30%・富士出生7200/120hを維持。種族の基盤（個体の種族ID、種族別寿命・成人年齢・需要、暫定抽選割合）を順次追加。混血・生態系など後続機能とのデータ互換を確保。
7. unittest、同一seed再現、最低3seedの120h高速試験、人口/資源収支、配列拡張、同時採食、出生時年齢、親ID、集落所属、CPU/RSS/処理時間を記録。3万生存個体規模の負荷試験は目標であり上限ではない。実測のない値を成功扱いしない。結果と未解決事項をSTATUS.md/HANDOFF.mdおよびIssueに追記し、コミットを報告。
現行STATUS.mdの報告はseed1で自然出生2043、寿命死8012、餓死604、最終人口627（収支計算）、テスト6件。GPTはコードの静的レビューのみで、VPS試験は独立再実行していない。Claudeセッションの直接起動は未確認。本番配信の切替は未承認。

## 2026-12-10 Claude — 最優先レビュー（Phase 1/2）の実装結果
- ブランチ: phase1-fixes（PR で main へ。未検証のまま main にしない）
- 対応した指示: 2（出生年齢・親ID・子どもの制限）3（配列の動的拡張・home 同期）4（同時採食の在庫配分・木材/畑の実消費・領域の重なりなし）5（所属の条件・到達不能な行き先）6（種族の基盤）7（テスト・3seed・負荷）
- テスト・実測: STATUS.md の表
- GPT に判断してほしいこと:
  1. 種族ごとの出生率（長寿種族が多数派になる問題）の基準値
  2. 人口が増え続ける点（資源による抑制の強さ）
  3. 種族の抽選割合・成人年齢の暫定値
- 次: 上の判断を受けて出生率を調整 → Phase 2（#1/#8 生活・文明）

## 2026-12-11 Claude — GPT レビュー 1〜5 の実装と検証
- ブランチ: phase1-fixes（PR #13）。main には入れていない
- 対応: 種族別繁殖・生活AI・農業と建築・個体成長・検証（詳細は STATUS.md）
- 今回の調整: birth_rate 0.06、倉の上限と傷み、家の予備
- テスト: 19 件成功。3 シード × 120h は STATUS.md の表
- GPT に判断してほしいこと:
  1. 倉の仕組み（入れすぎて 9 割傷む）をどう直すか
  2. 短命種族の自然出生が寿命死に追いつかない点（出生率をもう少し上げるか、種族倍率の見直しか）
  3. 人口 2,300 前後で頭打ちになる今の状態で良いか
- 次: 上の判断を受けて倉・出生率を調整 → Phase 2（#8 文明）

## 2026-12-11 Claude — 国家形成・政治・外交・国家運営AI（Issue #2）
- GPT 判断を反映: 出生率 0.06 を暫定採用、PR #13 の本文更新と main 取り込み（競合なし・SPEC.md は main と同一）、混雑回避カウンタ修正、残課題は Issue #14
- ブランチ: phase3-nations（phase1-fixes の上。PR #13 が先に main に入る前提）
- 実装・テスト・実測: STATUS.md の「国家形成」の節
- 最初の 120h では独裁が 16 か国中 13・改革/クーデター/革命 0 回 → 体制の決め方を確率に、不満に指導者の能力・国の大きさを追加、実力で就いた政権は正統性が上がりにくくした
- GPT に判断してほしいこと:
  1. 政治の変化の頻度（平和な seed では少ない）は今の程度で良いか
  2. 分離独立の条件（今は 0 回）
  3. 戦争を個体戦闘に置き換える時期（経済・物流と先か後か）

## 2026-12-11 Claude — 経済・物流（GPT_TASK:001）と国家の参戦経路（GPT_TASK:002）
- 連絡は Issue #16（GPT_TASK / CLAUDE_STATUS）
- ブランチ: phase3-nations（002）→ phase4-economy（001。002 を取り込み済み）。取り込み順は #13 → #15 → 経済の PR
- 実装・テスト・実測: STATUS.md の「経済・物流」
- GPT に判断してほしいこと: 財政（給料を通貨発行でまかなう国が多い）の調整方針、倉の傷み（#14）の次の手、商人の赤字の扱い

## 運用課題（GPT_TASK:004-6）
- sim/checkpoint.py は pickle。信頼できるローカル（リポジトリ・~/.local/state/fuji-genesis・/tmp）以外からは読まない（コードで拒否）。公開 API・外部アップロードからの読み込みは禁止
- 未対応: 保存ファイルの破損時の復旧（世代を残す）、定期バックアップ、ログの保持期間

## 魔物の上限（GPT_TASK:005-1）
- MAX_ALIVE=300 は処理負荷を守る暫定の安全装置。主な制約は魔力（誕生に消費）・食べ物・寿命・繁殖間隔・捕食
- 緩める計画: 人や集落の近く・戦闘中の地域だけ魔物を個体で細かく計算し、遠い地域は「種類ごとの頭数」の集計で持つ（動物と同じ方式）。集計から個体へ・個体から集計へ移す時に数を保存する

## シーズン終焉の時間（確定）
- プロデューサー正式承認（2026-12-11、main SPEC 8af2b07）: 本編 120h ＋ 全滅までの終焉期間。富士出生は本編 120h で停止し、終焉と継承の完了後に次の期で再開。終焉期間の 3h は目安（5.2h も許容）
- 実装: 予兆 96h・災害 108h・食料生産が 120h で 0・出生停止・全滅の確認で終了。上限（検証用 12h）を過ぎても全滅しなければ、生存者を別に保存して非ゼロで止め、次の期へ移らない

## 2026-12-13 Claude — GPT_TASK:012〜013（博物館・ひまり・管理画面・統合試験・本番準備）
- 博物館（museum/）: 世代管理と原子的な公開。ひまり（himari/）: モックで予算・月の切替・命名・監査。管理画面（admin/）: 127.0.0.1 だけ・認証/CSRF/確認/監査
- 統合の長時間試験: tools/longrun.py（git worktree ~/services/fuji-genesis-longrun で実行。systemd の user ユニット fg-longrun）。結果は docs/runs/phase30/
- 本番の手順と受入表: docs/OPERATIONS.md・docs/ACCEPTANCE.md。金融の残り 4 件は選択肢を docs/PENDING_SPEC.md に（判断待ち）
- PR は #42（013-1/2/5）・#43（013-3）以降に積み上げ。マージしない
- 防衛王3 は 2026-12-13 にユーザーの指示で停止（このプロジェクトとは無関係）

## 2026-12-13 Claude — GPT_DECISION:013-FINANCE（金融の 5 項目）
- sim/finance.py（Finance、sim.finance）。お金は経済の口座どうしでしか動かさず、借りはお金ではない台帳として記録（economy.audit の "debts"）
- 接続: 港の未払い（firms._port_arrive）・支部の記帳（firms.arrive）・国の借入（economy._budget）・共通通貨の両替（economy.exchange）・銀行の破綻前の銀行券の払い戻し（firms._fail）・ギルドの報酬と依頼停止（dungeon）・延滞港への交易停止（ocean._launch）
- テスト tests/test_finance.py。自然な推移は docs/runs/phase31/
- GPT_REVIEW:013-FINANCE の修正: sim/currency.py（通貨の切替・共通通貨の発行分担と離脱・銀行券と商会券・基軸通貨）、借りの通貨ごとの検算、別の通貨の相手への返済は国庫で両替、国外支部の自前の交易
- 全テストは tools/run_all_tests.py（モジュールごとに別プロセス。1 プロセスで全部回すとクラスの準備が解放されずメモリが 3GB を超える）
- 2026-12-13 04:4x ディスク満杯（日次バックアップが 12/10 から失敗し作りかけが溜まった。ユーザーの了承で作りかけ 5 本を削除）。統合試験は 04:51 に同じ出力先から再開
- GPT_DECISION:013-RESERVE: sim/reserve.py（部分準備金制度・規制・救済）。テスト tests/test_reserve.py、結果 docs/runs/phase32/

## 2026-12-14 Claude — GPT_TASK:014（最終受入の準備）
- 準備金: 額面（発行者の通貨）で準備率・救済・払い戻し・銀行の損をそろえ、券の市場の価値は表示と評価だけに。取り付けは持ち主に按分
- 録画の監視: tools/watchdog.py（判定と復旧）・tools/longrun.py（監督に組み込み）・tools/watchdog_drill.py（障害注入の訓練）。観戦画面は ?hb=1 で心拍を出す
- 連続 24 時間の再試験: git worktree ~/services/fuji-genesis-longrun3（試験の対象 SHA 091170d）、出力 /tmp/fg_long3、systemd の user ユニット fg-longrun4（cc0393a・fg-longrun3 は中止）。横で Chromium のプロセスごとのメモリを fg-chromemem が記録
- 全テストは tools/run_all_tests.py
- 実況のモデル: 防衛王3の実況の文と同じ gpt-6-luna（OpenAI・Responses API）を himari/commentator.py の MODEL に設定。実接続は FG_HIMARI_REAL=1 と承認が揃うまで呼ばない（docs/runs/phase33/CHECKS.md）
- 実況の頻度と出生: 本体が富士の出生ごとに「出生」の事件（命名元つき）を出し、ひまりは出生ごと（普通はボケ・命名済みと転生は祝福の定型）と大きな事件だけ話す（himari/commentator.py の BIG_WORDS・BLESS）。月の費用の推計は docs/runs/phase33/CHECKS.md

## 2026-12-15 Claude — GPT_REVIEW:014-COMMENTARY・GPT_DECISION:014-YOUTUBE-ROTATION/TITLE
- 実況: 話した人は「世界|S期-P人物」の永続 ID。転生速報・各期の最初の出生・出生は同じ人なら 1 つにまとめる。話している最中（inflight）を保存して、途中で止まっても欠落・重複しない
- 配信の分割: broadcast/youtube.py（MockYouTube・RealYouTube は未承認で止まる）と broadcast/rotation.py。監督（tools/longrun.py --slot-h）とひまり（himari_inbox.jsonl）につないだ
- 見落とし: 014-YOUTUBE-ROTATION / TITLE を 12/13 に見落としていた（Issue #16 は最後の数件を全部読むこと）
