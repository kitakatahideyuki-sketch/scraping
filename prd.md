## PRD: Gyosei Members 取得（単一CSV + レジューム）

### 背景 / 目的
- 行政書士会の会員APIを、指定ID範囲で順次叩き、有効データのみを単一CSVに追記保存する。
- 中断やネットワーク断があっても、状態JSONを用いて続きから安全に再開できること。

### スコープ（今回の本番要件）
- **ID範囲**: 188676 〜 367599
- **出力**: 単一CSVファイル `members_all.csv`（追記）
- **状態管理**: `members_state.json` に常時進捗を書き込み、同一コマンド（常に `--resume` 付き）で初回開始と再開の両方に対応（状態ファイルが無ければ `--start` から開始、あれば `next_id` から再開）
- **ログ**: `--verbose` により叩いているURLと結果を標準出力に表示
- **レート制御**: 2 RPS で安定稼働（適宜変更可）

### 非スコープ（今回やらない）
- 件数収集モード（`--collect-count`）
- 分割CSV（`--chunk-size`）
- 高度な冪等化（重複自動スキップのための既存CSV走査等）

### 実行コマンド（本番）
```bash
/Users/kitakata/project/scraping/.venv/bin/python /Users/kitakata/project/scraping/fetch_members.py \
  --start 188676 --end 367599 \
  --output /Users/kitakata/project/scraping/members_all.csv \
  --state-path /Users/kitakata/project/scraping/members_state.json \
  --single-csv \
  --resume \
  --rps 2 --browser-headers \
  --max-retries 5 --retry-backoff 1.0 --retry-jitter 0.5 \
  --verbose --yes
```
注記:
- 初回は状態ファイルが無ければ `--start` から開始
- 2回目以降は状態ファイルがあれば `next_id` から自動再開（同一コマンドでOK）

### 動作仕様（要点）
- **有効データ判定**: レスポンス配列の先頭要素が辞書で `name` キーを持つ場合のみCSVへ出力
- **CSV列**: `id,name,registration_id,prefectural_unit,attribute,date_registered,date_registered_original,office,address,tel,email,url`
- **状態保存**: 範囲モードでも各ID処理時に `members_state.json` を上書き（`{"mode":"range","next_id":...,"collected_total":...}`）
- **レジューム**: `--resume` は常時付与を推奨。状態ファイルがあれば `next_id` と `--start` の大きい方から再開、無ければ `--start` から新規開始
- **単一CSV**: `--single-csv` + `--output` 指定時、範囲モードでも単一CSVへ追記

### 運用手順（推奨）
1) 上記コマンドで開始（新規 or 再開）
2) 進捗確認
```bash
cat /Users/kitakata/project/scraping/members_state.json
wc -l /Users/kitakata/project/scraping/members_all.csv
```
3) 手動ネットワーク断テスト（任意）
   - Wi‑Fiを一時的にオフにして `--verbose` のリトライログを確認、復旧後に処理継続することを確認
4) 中断する場合
```bash
pkill -f fetch_members.py   # もしくは Ctrl+C
```
5) 開始/再開とも同一コマンド（常時 `--resume` を付ける運用）

### 冪等性と再実行ポリシー
- CSVは追記形式のため、同じ範囲を **先頭から** 再実行すると重複が増える可能性あり
- 原則として `members_state.json` の `next_id` 以降から再開（= 常に `--resume` を使う）
- どうしても重複が発生した場合の簡易重複除去（`id`基準、ヘッダー保持）:
```bash
awk -F, 'NR==1{print; next} !seen[$1]++' OFS=, members_all.csv > members_all_dedup.csv
```

### 失敗・リトライ
- `--max-retries 5` + バックオフで一定回数自動再試行
- 失敗してもプロセスを再実行すれば `--resume` で続きから

### 受け入れ基準（Acceptance Criteria）
- 指定範囲のIDに対し、**有効データのみ** が `members_all.csv` に追記される
- 実行中、`members_state.json` が逐次更新され、**再実行時は `next_id` から再開** する
- ネットワーク断発生時も、復旧後に処理が継続 or 再実行で続きから再開できる
- `--verbose` でAPI呼び出し状況（URL・成功/失敗・リトライ）が見える
