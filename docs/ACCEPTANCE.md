# 富士創世記 受入マトリクス（SPEC.md の全項目）— GPT_TASK:013-6

状態の意味:
- **済**: 実装し、自動テストで確認した
- **一部**: 一部を実装した（残りは右の欄）
- **未**: 実装していない
- **判断**: 値・方式がプロデューサーの判断待ち

「本番」の欄は、本番の環境（VPS・配信・公開・実際の API）で確かめたかどうか。**どの項目も本番では未確認**（本番の起動はしていない）。
値の多くは暫定（sim/config.py の PARAMS）。

## 確定（変更禁止）
| 項目 | 状態 | テスト | 残り・判断 |
|---|---|---|---|
| ジャンル（自律型の文明・戦争） | 済 | test_sim ほか | — |
| 1 期 = 現実 120 時間＋終焉（全滅まで） | 済 | test_season・test_live | 本番の 120 時間は統合試験（24 時間）のみ |
| 富士の出生（1 分 1 体・7200/期） | 済 | test_sim | — |
| 自律行動（移動・狩猟・採集・農業・建築） | 済 | test_sim・test_ecology | — |
| 個人ごとの能力・性格・才能・所属 | 済 | test_sim・test_life | 値は暫定 |
| 自然出生（出生率 0.06・条件付き） | 済 | test_sim | — |
| 地形 | 済 | test_sim | — |
| 文明の発展（科学・魔法） | 済 | test_science・test_modern | — |
| 国家（集団→集落→村→国家） | 済 | test_sim | — |
| 歴史の保存（期の後も消さない） | 済 | test_season・test_museum | 容量計画は統合試験の結果で |
| 1 人ずつに LLM を使わない | 済 | （設計） | — |
| 生態系・異種族 | 済 | test_ecology・test_peoples | — |
| 異種族間の繁殖 | 済 | test_peoples | — |
| 個体の成長 | 済 | test_sim | — |
| 戦闘（個体戦闘） | 済 | test_sim・test_world011 | — |
| 視聴者参加（B+D+F） | 一部 | test_himari（命名のモック） | 実際のコメントの接続は承認後 |
| 英雄の神格化・転生 | 済 | test_legends・test_survivors | — |
| 転生者の能力の継承 | 済 | test_season | — |
| 神の存続・戦争 | 済 | test_legends | — |
| 信仰の選択 | 済 | test_legends | — |
| 災害と文明の盛衰 | 済 | test_season | — |
| 文明の上限 | 済 | test_modern | — |
| 資源の有限性と継承 | 済 | test_season・test_underground | — |
| 地形・遺跡の継承 | 済 | test_season | — |
| 言語・文字 | 済 | test_info | — |
| 勇者・魔王 | 済 | test_world011（条件の fixture） | 自然な発生は強制しない |
| 期の終焉 | 済 | test_season・test_survivors | 生存者の判定 3 時間は暫定（判断） |
| 才能の遺伝 | 済 | test_sim | — |
| 職業・転職 | 済 | test_life | — |
| 生態系・食物連鎖 | 済 | test_ecology | — |
| 政治体制・政権交代 | 済 | test_life・test_law | — |
| 国家間の外交 | 済 | test_sim | — |
| 情報伝達 | 済 | test_info | 伝達の速さ・誤報率は暫定 |
| AI の学習・失敗からの改善 | 一部 | test_life | 管理画面の「AI の改善案」は未（承認なく適用しない方針） |
| AI 実況・配信 | 一部 | test_himari（モック） | 実際の API・声・配信は承認後 |
| 世界の大きさ・地図 | 済 | test_sim | — |
| 海陸比・土地造成 | 済 | test_ocean | — |
| 富士出生の種族割合 | 済 | test_peoples | — |
| 人口・人口密度 | 一部 | bench_load（持続負荷の fixture） | 3 万人は自然には保てない（世界の収容力）。目標ではない |
| 建築・都市の発展 | 済 | test_sim | — |
| 交通・物流 | 済 | test_transport・test_ocean | — |
| 企業・組織 | 一部 | test_orgs | 国外支部の独立した経営・冒険者ギルドの会計（判断） |
| 処理・負荷軽減 | 一部 | test_runtime・bench_load | 処理別の更新間隔の細分は負荷に余裕があり未 |
| 開発フェーズ | 済 | — | — |
| 正式名称・配信・公開デザイン | 一部 | test_live（観戦画面のデータ） | 配信・公開は承認後 |
| 終焉の生存者の命名・確定転生 | 済 | test_survivors・test_himari | 視聴者のコメントからの命名はモック |
| 死刑 | 済 | test_law | — |

## 採用方針・詳細未確定
| 項目 | 状態 | テスト | 残り・判断 |
|---|---|---|---|
| ダンジョン | 済 | test_sim | — |
| 神・宗教 | 済 | test_legends | — |
| 期の間の継承 | 済 | test_season | — |
| 災害の種類 | 済 | test_season | — |
| 経済・貨幣 | 一部 | test_economy | 国際共通通貨・国家破産の後始末（判断） |
| 性格・欲望・人間関係 | 済 | test_life | 値は暫定 |
| 法律・犯罪 | 済 | test_law | 値は暫定 |
| 教育・知識の継承 | 済 | test_science | — |
| 装備・アイテム | 済 | test_world011 | 付与の種類の追加（判断） |
| 魔物の成長・文明化 | 一部 | test_world011 | 魔物の国・人との交易 |
| 歴史的称号 | 済 | test_world011 | — |
| 種族別の寿命 | 済 | test_peoples | — |
| 才能・個体差 | 済 | test_sim | — |
| 魔法体系 | 済 | test_science | — |
| 魔力の発生・循環 | 済 | test_fixes011 | — |
| 種族別の食料 | 済 | test_peoples | — |
| 配信画面・UI | 一部 | test_live・録画の測定 | 1080p60 は未決定（約 3 コア） |
| 博物館・公開 Web | 一部 | test_museum | 公開（Cloudflare など）は承認後 |
| 富士出生者の初期状態 | 済 | test_sim | — |
| セーブ・障害復旧 | 済 | test_live・統合試験の障害注入 | VPS 再起動後の自動稼働・通知は本番で未確認 |
| 運営者専用の管理画面 | 一部 | test_admin | 認証方式・閾値・通知・AI の改善案は判断 |
| 実況 API の費用（月 3000 円） | 一部 | test_himari | 実際の単価・為替・税は接続時に確認 |
