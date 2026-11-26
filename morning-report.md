# オーバーナイト研究ログ 2026-11-26 深夜 → 27 朝

最終更新: 2026-11-27 01:2x（未完了の節は結果届き次第更新する）

## 確定した結果

| # | 結果 | 場所 |
|---|---|---|
| 1 | 固定 68 構成が HEAD `e7811c5` で 68/68 合格・全構成 1 試行（約 7 分、6 並列） | `outputs/rust/overnight-20261126/report.md` |
| 2 | Windows 原本 BMC 帰納で 5/7 性質が不達証明（transfer 系すべて bound 0 で閉じた） | `outputs/rust/windows-bmc6-e7811c5/probe.log` |
| 3 | 同じく Windows 原本のフル CTL はローカルではメモリ不足（6→20 GiB で kill、総経過 1,809 秒で kill） | `outputs/rust/windows-ctl20g-e7811c5/` |
| 4 | 比較ツール確立: Zizmor 1.33.1（ホスト原生）・CodeQL 2.27.6+actions-queries 18 本（arm64コンテナ原生実行）。初期 corpus 8 構成の 3 ツール対照表 | `benchmarks/README.md`、`benchmarks/results/summary.md` |
| 5 | GHSA actions エコシステム 64 件取得、経路級 20 件分類、workflow YAML 級 pre/post 2 件確保、残りは action 実装級 | `benchmarks/results/ghsa_candidates.json`、`ghsa_corpus.tsv` |
| 6 | 理論章草案: T1 反例実現性 / T2 不達の相対性 / T3 必要条件規則 / 由来旗の帰納定義。gap は G1〜G6 | `docs/theory-soundness-draft.md` |
| 7 | Q6 裁定メモ: Zizmor cache-poisoning×3 と本検証器の不達は「命題が違う」。裁定実験（リポジトリ全 5 workflow を単一入力化）用意 | `benchmarks/q6-adjudication.md` |
| 8 | リモート検証機 iisec-ml（x86_64 28core/251GB）接続・画像配置完了 | `/mnt/1ssd/ito/tbv/` |
| 9 | 「保存・存在・取得・由来・利用」の 5 層で判定を文書化 | `docs/verification-scope.md` |

## 稼働中（朝に確認）

- **リモート フル CTL**: Windows 原本、上限 96 GiB・実質タイムアウトなし。**01:38 に経路バグ（ホスト側リダイレクト先をコンテナパスで書いていた）を修正して実起動確認済み**（`win-ctl/run.log` 成長中・CPU pinned）。見届けはローカル `bash-d28c06acfba242ae`、結果は `outputs/rust/windows-remote-ctl-*.{json,log}` に自動回収
- **リモート 変異コーパス検証**（x86_64 原生・12 GiB/4core）: 5 構成。`iisec-ml:/mnt/1ssd/ito/tbv/mut-results/` に DONE ファイルで完了合図
- **リモート OSS 4 構成検証**（16 GiB/4core、5100 秒上限）: analytics 単独・**analytics 全 5 workflow（Q6 裁定実験）**・unity mac/windows 単独。`iisec-ml:/mnt/1ssd/ito/tbv/oss-results/` に DONE
- ローカル 840 秒再検証: analytics 単独（`bash-600e0a20970b4969`）— 下記の遅化仮説の判定用

## コミット履歴（夜分の作業、すべて戻せる）

- `8f85264` 夜間評価オーケストレータ
- `63e1218` 比較ハーネス（Zizmor/CodeQL）
- `39ddbca` 初期基準計測
- `2d88406` 判定連鎖の scope 文書
- `caf8a02` リモート検証と GHSA 取得スクリプト
- `a1646fb` 理論草案・GHSA コーパス・hazmat・3 ツールランナー
- （以降: Q6 メモ、集計、朝レポート更新）

## 起きている問題と扱い

1. Windows 原本の 2 性質（`untrusted_saved`・`possible_privileged_untrusted_use`）は BMC k=200 目標未達（bound 81 でローカル kill）。リモート CTL の答えを主結果にする
2. `ghsa-phf6` の修正後 YAML は上流のファイル移動で取得不能（pre のみで運用）
3. **ローカル検証の遅化（01:37 確定）**: 同一バイナリ・同一入力の analytics 単独（53 KB モデル）CTL が、18:56 当時は 45 秒未満完了 → 深夜は **840 秒でタイムアウト（CPU pinned、約 19 倍以上の遅化）**。1 分間の user 時間 13 分 45 秒＝演算そのものが遅い。Docker のメモリ変更・再起動（00:20〜00:45）で amd64 のエミュレーション経路が悪化したとみられる。**朝のあなた向けチェック: Docker Desktop → Settings → General/Resource の「Use Rosetta for Linux」「VirtioFS」の有無。設定確認か Docker 再起動で戻る可能性が高い。私はユーザー環境の Docker を勝手に再起動していない**
4. `ghsa-f67f`（Zen-Ai-Pentest）pre/post はコンパイル拒否: 「run2: workflow_run の上流を一意的に決定できません」。複数候補がある workflow_run 接続は現フラグメント外の宣言。Limitations の実例として記録

## 次の一手（朝のあなた向け）

1. リモート CTL の結果を見て Windows 原本の 7 性質を確定 → 理論稿 §1 の動機 1 と gap G3 を更新
2. Q6 裁定実験（analytics-agent 全 5 workflow）の判定を `benchmarks/q6-adjudication.md` に追記
3. コーパス第 2 弾の設計判断: GHSA 経路級の公開広告が少ないため、mutation 生成（実 OSS workflow に既知の陽性パターンを注入）を主供給源にするか
