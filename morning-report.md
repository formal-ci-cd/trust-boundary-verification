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
3. **「ローカル遅化」説は誤診でした（03:30 訂正）**: 同一環境・同一リモートで、昨日 16:44 ビルドの analytics モデル（52 KB）CTL が **1.3 秒完走**、現 HEAD の同一 YAML からのモデル（53 KB）CTL は **600・150・5100 秒すべてタイムアウト**（原生 x86_64・BMC は k=19 で秒速閉局）。差分は unknown-local 効果の**ステップ粒度化リファイン**（旧: job あたり write/may_read 各 1、新: job×step で各 3 値選択。`diff` 実測: 3+3 変数 → 10+10 変数）。各ステップ選択が自由入力として TRANS に効くため CTL 不動点の状態空間が組合せ爆発。Docker Desktop の設定確認は不要。帰結: (a) 深夜の 840 秒失敗は遅化でなく正当なモデルコスト、(b) **CTL 単独では実用破綻、zigzag BMC が主判定**という方法論がデータ付きで確立、(c) エンジニアリング改善余地あり — ステップ選択の初期凍結化または該当 pc 外での定数化で CTL が戻る可能性（次の作業候補）
4. `ghsa-f67f`（Zen-Ai-Pentest）pre/post はコンパイル拒否: 「run2: workflow_run の上流を一意的に決定できません」。複数候補がある workflow_run 接続は現フラグメント外の宣言。Limitations の実例として記録

## 深夜後半の追記（01:45–02:05）

1. **基準の欠落を補充**: hazmat 2 構成の Zizmor/CodeQL、`oss-analytics-agent-full` の Zizmor（`cache-poisoning High×3` を再取得、前回 0 バイト事故）と CodeQL（9 結果 = hygiene 級のみ）。変異 5 構成の CodeQL も完走 — **POS（Cacheract 級陽性）に CodeQL の cache-poisoning 系クエリは不発、`missing-workflow-permissions`（衛生級）のみ**。Zizmor も変異 5 構成で 0 件（単一 workflow のパターン集合では cross-workflow 連鎖を表現できないことの直接証拠）
2. **リモート 3 レーン健全稼働を確認**（CTL 96 GiB / oss4 / mut。`docker ps` の Image 列で照合 — Command 列 grep は偽阴性になる）
3. **予期しない発見: 変異モデルの CTL が重い**。BASE-publish-alone（53 KB モデル）がリモート原生 x86_64 でも 25 分超。原因の候補は unknown-local の非決定性による CTL 不動点の状態空間拡大。**保険として BMC レーンを追加展開**（`run_mut_bmc.sh`、zigzag k=40、7 性質の per-bound 判定 + コンパイル済みモデルを `mut-bmc/` に保存）。CTL 不達でも BMC で部分裁定が出る二重化
4. **自己検証ループが設計欠陥を検出した（02:10 頃）**: BMC 最初の実行で POS-reroute-unity の `transfer` が不達。原因はコーパス側のキー不一致 — 中継workflowは `unity-cache-shared-v1` で保存していたが、実 unity-mac の restore は `Library-v2-<matrix…>`（restore-keys なしの完全一致設計）。**当初の POS は経路が実在しなかった**。中継の保存キーを mac の matrix 実値 1 組合せに修正して再生成・再実行中（コミット `0ac01c4`）。併走する発見として、NEG-keymismatch の当初ラベル（transfer=reachable）は run 跨ぎ自己循環（run N save→run N+1 restore）を想定したもので、単一 run 断片では成立しない。ラベル訂正 + 理論稿に gap **G7（run 反復の時間軸展开）** を追加、verification-scope.md のスコープ外 6 項に明記

## 事故と再走（02:44 記録）

- mut-bmc の v3 再展開で自爆2件: (1) 再実行前に `*.smv` を消さなかったため、コンパイラの出力先上書き拒否で 5 構成とも `compile-failed`。(2) v2 レーンを殺さずに再展開したため、書きかけの probe.log をクリーンアップで削除し失った。修正: スクリプトに `rm -f $id.smv` を追加、全削除後に単一レーンで再出発（02:5x〜）。教訓: レーン再展開は「プロセス確認→全成果物削除→単一起動」、上書き拒否は安全装置として正しい
- 変異 CTL の BASE 構成が原生 x86_64・12 GiB で **3300 秒タイムアウト**（53 KB モデル）。CTL のみでの裁定が実際に破綻する実例であり、BMC zigzag 併用の方法論（comparison §4.5）の主要データ
- Q6 深堀 BMC（`untrusted_transfer`・`untrusted_saved` のみ k=120）は 03:30 期限で継続中

## 第 2 の訂正（03:45）— dev イメージのバイナリが古かった（真因）

03:30 の訂正も半分誤りだった。docker イメージ内の `/tmp/target/debug/workflow-smv` の mtime は **11/24 14:02**、すなわち job 粒度リファイン `0a5cb50`（11/25 10:29「perf: reuse opaque step inputs」）**より前**のビルド。`docker compose build dev` は cargo レイヤーのキャッシュを再生しただけで、イメージは更新されていなかった。

- 「step 粒度で CTL 爆発」は HEAD の話ではなく **11/24 バイナリの話**。HEAD（job 粒度再利用）は 1.3 秒側の高速版を既に実装済み
- 今夜の主结果（固定 68 スイート、corpus run_ours、BMC 全レーン、Q6 一次判定、変異自己検証 v3）は **11/24 意味論で出た数値**。意味論差分は 3 コミット（不透明入力の再利用・同一 job 復元の枝刈り・named download の step outputs 解決）で、判定に効く可能性がある
- 対応中: リポジトリを iisec-ml へ rsync、原生ビルド（HEAD 322a56f）を再取得し、analytics 単独 CTL（1.3 秒期待の sanity）、Q6 full、変異 BMC、Windows CTL を **HEAD 意味論で再実行**。古い数値は legacy としてラベルを付け直す
- 教訓（運用）: レーン起動時にバイナリ来歴（`sha256 + git rev`）を結果 JSON に記録する。イメージのデフォルトバイナリを信用しない

## 次の一手（朝のあなた向け）

1. **HEAD 再実行の結果確認**（03:30 以降に remote レーン稼働）: `ctl-head/`（Q6 full + 変異 CTL 5 件）、`mut-bmc-head/`（変異 BMC）、Windows CTL（HEAD バイナリで再走、`win-ctl/done-head.txt`）。揃ったら summary/self-check/Q6 の legacy マークを外して確定
2. 固定 68 スイートの HEAD 再検証（legacy 数値との差分チェック。モデルは再コンパイル必要。1 レーン 30 分程度）
3. 運用の再発防止: 検証結果 JSON に `bin_sha256 + git_rev` を記録（run ラッパに 10 行程度の追加）。イメージのデフォルトバイナリを信用しない運用を README 化
4. Windows 原本 7 性質が揃ったら理論稿 §1 動機 1・G3 の更新（BMC 帰納 5 + CTL 残り 2 の表）
5. コーパス第 2 弾の設計判断: GHSA 経路級の公開広告が少ないため、mutation 生成（実 OSS workflow に既知の陽性パターンを注入）を主供給源にするか
