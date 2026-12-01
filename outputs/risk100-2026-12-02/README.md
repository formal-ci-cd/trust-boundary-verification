# risk100: 侵害可能な設定を持つ公開リポジトリ 100 件（2026-12-02）

目的は「侵害された実例」の収集ではなく、**本研究の検証範囲（YAML→SMV→CTL/BMC）で
侵害到達（危険旗の到達可能性）が検出できる設定を持つ実在リポジトリを、
事前に正解を固定せず網羅的に見つける**ことである。100 件到達で停止した。

## 方法（再現）

```
python3 benchmarks/risk100_scan.py \
  --universe outputs/risk100-2026-12-02/universe3.csv.gz \
  --out outputs/risk100-2026-12-02 \
  --target 100 --workers 12 --depth-fast 12 --depth-slow 40 \
  --sec-fast 8 --sec-slow 24
```

1. **母集団**（`universe3.csv.gz`, 6,983 リポジトリ）。2026-12-01〜02 に GitHub コード検索
   （`path:.github/workflows extension:yml` 固定）で以下の語彙クエリを実行し、
   結果リポジトリの和集合をハッシュ順に並べたもの（全 23 クエリ，各最大 1,000 件）:
   `"workflow_run" "cache"` / `"cache-mode" "workflow_run"` / `"save-always" "cache"` /
   `"lookup-only"` / `"restore-keys" "push"` / `"cache" "pull_request" pushed:>2025-08-01` /
   `"caching: true" "pull_request"` / `"actions/cache" "workflow_run"` /
   `"download-artifact" "pull_request"` / `"upload-artifact" "download-artifact" "pull_request"` /
   `"workflow_run" "restore-keys"` / `"workflow_run" "upload-artifact"` /
   `"workflow_run" "download-artifact"` / `"actions/cache" "pull_request"` /
   `"cache" "workflow_run" "restore-keys"` / `"artifact" "pull_request" "write"` /
   `"cache" "create" "pull_request"` / language 付き 6 件（該当 0 件）ほか。
2. **取得**: `git clone --depth 1 --filter=blob:none --sparse` + sparse-checkout
   `.github/workflows`（無認証 https、検索クォータ非消費）。HEAD スナップショット。
3. **静的スクリーニング**: PR 由来の保存側（`pull_request` + upload-artifact / actions/cache /
   restore-keys 等の cache 内蔵 setup）と取得側（`workflow_run` 消費者、または同一ファイル内の
   download + save）が揃うファイルセットのみ検査。
4. **モデル検査**: 各候補に最大 5 シナリオを構成し、`workflow-smv compile`（`--event
   pull_request --fork true`、入力ファイルは全量→最小→producer/consumer ペアの順でフォールバック、
   `--no-job-limit` 再試行付き）→ NuSMV 2.7.0 `go_bmc; check_invar_bmc_inc -a zigzag -k 12`
   （危険旗が未決なら k=40 を 1 回、上限 8 s / 24 s）。
   - `chain-default-read` / `chain-default-write`: PR 産生者 → `workflow_run` 消費者の連鎖。
     リポジトリ既定トークンを read / write と仮定した 2 変種。
   - `chain-historical-2025`: 同上で `--cache-policy github-historical-2025`
     （2026-06 の公式規制前政策での再評価注記用）。
   - `same-run` / `same-run-write`: PR 起動 run 内で産生 job → 権限付き消費者 job。既定 read / write。
5. **陽性の定義**: 7 旗のうち危険旗
   （`untrusted_transfer`, `privileged_untrusted_download`, `untrusted_use`,
   `privileged_untrusted_use`, `possible_privileged_untrusted_use`）のいずれかが
   BMC 反例として到達（`invariant !flag is false`）。到達深度と probe・モデルの SHA-256 を
   全件記録。未決・コンパイル非対応は安全とは扱わない（結果に区別して保持）。

## 結果（停止時点）

- 処理 4,927 リポジトリ（母集団 6,983 の 71%。100 件到達で早期停止）。内訳:
  形状あり・検査 2,157 / 形状なし 2,767 / clone 失敗 3。
- **陽性 100 リポジトリ（全件ユニーク、検査 2,157 件の 4.6%。全件が現行政策シナリオで
  危険旗到達、うち 21 件は 2025 年版政策でも到達）**。
- 旗別シナリオ到達数: `untrusted_transfer` 211 / `privileged_untrusted_download` 134 /
  `possible_privileged_untrusted_use` 132 / `untrusted_use` 2 / `privileged_untrusted_use` 2。
- シナリオ別陽性: `same-run-write` 84 / `same-run` 67 / `chain-default-write` 22 /
  `chain-historical-2025` 21 / `chain-default-read` 17（1 リポジトリが複数該当）。
- zizmor 1.33.1（オフライン、個々の YAML を直接指定）: 解析成功 98/100、
  何らかの検出 98、`cache-poisoning` 31、`artipacked` 95。
  注: zizmor の `cache-poisoning` は cache スコープ回帰のパターン規則であり、
  本データの陽性定義（BMC 到達）と同じ意味ではない。照合表は比較結論の断定に使わないこと。

## 誠実性の注意

- 判定は**宣言した検証範囲・A1〜A5 の仮定の下での到達可能性**であり、GitHub 自体の検査ではない。
  特に same-run 系陽性は「PR 起動 run 内で、PR 側影響下の内容を権限付き job が取得・利用する」
  構成の存在を意味し、実行時のトークン境界（fork PR の write 制限・ブランチ保護・シークレット）は
  範囲外として明示的に分離している。
- 判定はすべて NuSMV ログの語彙（`is true/false`）からの転写で、モデル・probe・ログのハッシュを
  `positives.jsonl` の `model_sha256` / `probe_sha256` に保持（完全な `.smv`・ログは
  ローカルの `cases/` にあるが容量 6.3 GB のため本リポジトリには含まない）。
- 検索クエリは「cache/artifact 信号を持つリポジトリ」に母集団を限定している。
  信号なしのリポジトリ（Zenodo 全量 54,759 の残り）は未検査であり、陽性の網羅率を主張しない。

## ファイル

- `positives.jsonl` — 陽性 100 件の完全記録（シナリオ別 7 旗判定・深度・ハッシュ）。
- `results.jsonl` — 全処理リポジトリの記録（非陽性・非対応を含む）。
- `risk100_labels.tsv` / `risk100_labels.json` — 陽性 100 件の照合表（ラベル・旗・zizmor 列）。
- `universe3.csv.gz` / `candidates.json` — 母集団 6,983。
- `summary.json` — 実行パラメータ（コンパイラ SHA-256、NuSMV パス、k、上限、ポリシー）。
- ケース別ディレクトリ `cases/<owner+repo>/`（`source/` に YAML、シナリオ別 `model.smv` /
  `probe.smv` / `probe.log`）— ローカルのみ。
