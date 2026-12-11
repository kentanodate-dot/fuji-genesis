# 富士創世記 データ契約（UI・博物館・実況のための整理）

GPT_TASK:008 の「次の段階に向けたデータ契約の整理」。シミュレーションが外へ出すデータの形・ID・単位・約束ごとをまとめる。
この文書は現状の記録で、**仕様の変更ではない**。変更の提案は最後の「次の段階への提案」に分けて書く（承認が出るまで実装しない）。

## 1. 時間と単位
- `t`: ゲーム内の秒。1 ティック = `PARAMS["tick_s"]`。集落・経済などの処理は 60 ティックごと（10 分 = 約 1.67 年）
- `t_h`: `t / 3600`（時間）。1 シーズン = 本編 120h ＋ 終焉期間（全滅まで）
- 量（食料・木材・道具・鉱石・魔力・魚・体積）はすべて float64。お金は通貨ごと（`cur` の id）

## 2. ファイル
| 場所 | 中身 | 書き方 |
|---|---|---|
| `data/seasons/{verify,live}/seed{S}/history_S{N}.jsonl` | 永続の歴史（公開用。1 行 1 記録） | 一時ファイル → 置き換え。消さない |
| `data/seasons/.../legacy_S{N}.pkl.gz`（と `.bak`） | 次の期への引き継ぎ（世界・遺跡・魂・神・言語など）。`checks` に seed・期・全滅・歴史の sha256 | 同上。読めなければ止まる |
| `data/seasons/.../state_S{N}_unfinished.pkl.gz` | 上限で止めた期の途中の状態（再開用） | 再開後は `.done` に改名 |
| `data/seasons/.../survivors_S{N}.json` | 上限で止めた時の生存者の記録 | |
| `docs/runs/seed{S}_S{N}_live.jsonl` | 6 時間ごとの要約（スナップショット） | 追記 |

`verify` と `live` は分ける（検証の結果を運用に混ぜない）。

## 3. 永続 ID（シーズンをまたいで一意・再利用しない）
| ID | もの |
|---|---|
| `S{N}-P{i}` | 人物（第 N 期の i 番目） |
| `soul-…` | 魂（転生をまたぐ。`soul-S{N}-P{i}` が最初の器） |
| `S{N}-E{i}` | 事件 |
| `S{N}-B{id}` | 戦い |
| `S{N}-ST{id}` | 集落 |
| `S{N}-N{id}` | 国 |
| `S{N}-R{id}` / `S{N}-U{ry}_{rx}` | 遺跡（地上の集落 / 地下都市・坑道跡） |
| `I{id}` / `M{id}` / `D{id}` | 装備 / 魔物 / ダンジョン（世界で通しの番号） |

元の番号は `local_` 付きの項目に残る（例: 戦いの `local_id`）。

## 4. 歴史ファイルの記録（`kind` ごと）
- `event`: `t`・`text`（日本語の文）＋ 関係する ID（`person`・`settlement`・`nation` など。永続 ID に直してある）
- `battle`: 戦いの内容 ＋ `kills`（[倒した側, 倒された側] の ID）・`defenders`
- `achievement`: `battle`・`t`・`by`・`victim`・`cause`
- `person`: `species`（名前）・`sex`・`born_t`・`fuji`（富士から生まれたか）・`died_t`（生きていれば -1）・`cause`（死因の名前）・
  `mother`・`father`・`settlement`・`nation`・`weapon`・`kills`・`hero`・`job`（番号）・`soul`
- `item`: `name`・`kind_of`・`mat`・`q`・`alive`・`where`・`history`
- `monster`: `kind_of`・`lv`・`alive`・`died`・`history`
- `settlement`: `name`・`x`・`y`・`peak`・`nation`
- `nation`: `name`・`gov_history`・`leaders`（[t, 人物 ID]）・`founded_t`・`alive`

## 5. 死因（`DEATH`）
0 生きている / 1 寿命 / 2 餓死 / 3 病死 / 4 戦死 / 5 魔物 / 6 魔法の事故 / 7 災害 / 8 魔力の枯渇 / 9 海難 / 10 落盤

人口の収支: 富士の出生 ＋ 自然の出生 = 死因 1〜10 の合計 ＋ 生きている人。

## 6. スナップショット（live.jsonl の 1 行）の主な項目
- 人口: `pop`・`children`・`age_dist`・`species`・`fuji_births`・`natural_births`・`deaths_*`
- 集落・国: `settlement_detail`・`settlements`・`nations`・`wars` など
- 経済: `economy`（通貨・物価・銀行）・輸送の `shipped_*`/`arrived_*`/`lost_*`
- 技術: `tech`（発明・伝播・病気）・`magic`
- 世界: `ecology`・`monsters`・`dungeons`・`ocean`・`underground`・`transport`・`religion`・`legends`・`language`・`peoples`
- 終焉: `season`・`endtimes`（段階・原因）・`inheritance`
- 検算: `audit_bad`（ずれのある項目だけ。空なら全部合っている）

項目は**足すだけ**にする（名前を変えたり消したりしない）。

## 7. 技術（`TECHS`、id: 名前・分野・前提・研究の手間・必要な物）
- 0〜22: 農業・保存・医療・交通・知識・建築・資源・魔法・融合（従来）
- 23〜24: 漁業・造船（海洋）
- 25〜26: 坑道・地下都市（地下）
- 27〜31: 橋梁・鉄道・内燃機関・飛行機・転移魔法（交通）
- 32〜41: 印刷・火薬・蒸気機関・電気・化学肥料・予防接種・抗生物質・電信・計算機・魔導通信（近代〜現代相当。**計算機が上限**）

知識は 1 人ずつのビット列（int64、id 62 まで）。集落の `known` は生きた所属者と文献から集計。

## 8. 公開の歴史と住民の知識の分離
- 歴史ファイルは「実際に起きたこと」（観測者の視点）。住民が知っていること（`know`・遺跡の解読・転生者の記憶）とは別に持つ
- UI・実況は歴史ファイルを使い、「その時代の人が知り得たか」は住民側の記録（`know`・`decoded`・`awakened`）で判断する

## 9. 次の段階への提案（未承認・未実装）
1. 事件に種類のコード（`type`: 誕生・死亡・発明・建国・戦争・災害・発見など）を足す。今は日本語の文だけで、絞り込みに向かない
2. 海洋・地下・交通の出来事（航海・沈没・坑道・落盤・鉄道の開通）を歴史ファイルの独立した記録にする（今は事件の文と要約の数だけ）
3. 期ごとの地図（地形・集落・道路・坑道）を博物館用に小さく書き出す（今は引き継ぎの中にだけある）
4. スナップショットの間隔（6 時間）を実況用に短くするかどうか（負荷とのかね合い）
