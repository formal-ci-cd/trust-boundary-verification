# 公開修正例を新しいL2の評価に使えるか

**公開修正例5組と既知例1組は，全12入力版を現行の変換器でSMVにして階層展開できた．一方，指定した起点から権限付き利用までを独立に裏付けた正解は，まだ確定していない．** 公開報告の対象と今回の命題を混同しないため，確認できたことを分けて示す．

[方針](plan.md)・[台帳](../../public-cases/registry/README.md)・[22入力版の集計](results.json)・[評価者用の判定票](ballot-guide.md)．変換器は bc036e9 のrelease版．GitHub Actionsの実行，外部のビルド，実サービスに対する試験は行っていない．

## 変更前後を比較する

同じ行での数字は修正前 → 修正後の順．静的解析は当時の入力に対する保存済みSARIFの全警告件数を再集計した．警告の対象は個々の規則による．ゼロでも当該経路が遮断されたとは限らない．現行の変換結果に従来のL2とは異なる命題を当てはめたことにはしない．

|対象|現行の変換と，確かめられた範囲|CodeQL 既定|zizmor regular|出典と対象の変更|
|---|---|---:|---:|---|
|RSSHub|両版で保存候補1．旧版では追加仮定の下で対象の読取り候補が到達→不達．既定条件のL2は保留|1→1|18→18|[公開報告](https://securitylab.github.com/advisories/GHSL-2024-178_RSSHub/)．展開先を変更|
|SPIRE|両版で保存候補1．旧版では追加仮定の下で対象の読取り候補が到達→不達．既定条件のL2は保留|1→0|1→1|[公開報告](https://securitylab.github.com/advisories/GHSL-2026-204_spiffe_spire_repository/)．展開先を変更|
|actions/attest|両版で保存候補1．修正前のSMVが旧版と異なる．取得した値から権限操作までの判定は保留|4→0|8→4|[公開報告](https://securitylab.github.com/advisories/GHSL-2026-225_actions_attest/)．メタデータの取得元を変更|
|rustc_codegen_gcc|両版で保存候補0．外部での保存履歴がないのでL2を未表現とする|2→0|18→15|[公表資料](https://www.legitsecurity.com/blog/artifact-poisoning-vulnerability-discovered-in-rust)．選択条件の変更|
|Cilium|両版で保存候補0．対象とするCacheの受渡しは未確認|2→2|12→10|[上流の問題と変更](https://securitylab.github.com/advisories/GHSL-2024-226_GHSL-2024-227_Cilium/)．Cache経由の正例に数えない|
|TanStack Router（既知）|同じ仮定で再検査し，読取りの可能性あり→対象の復元がモデル内で遮断．明示利用によるL2の確認には含めない|1→1|16→15|[事後報告](https://tanstack.com/blog/npm-supply-chain-compromise-postmortem)．Cache共有範囲の対策|

1. RSSHubとSPIREの追加仮定は[過去の感度分析](../../public-cases/registry/evaluation/boundary.md)である．同じ変更方式の2例で，今回の主評価の検出成功2件とは数えない．
2. TanStackの[既知例の回帰検査](../../stage4/composite/README.md)は歴史的な設定と外部のセットアップに関する仮定を固定した．変更前は読取り候補を含む命題に到達，変更後は保存は可能でも対象の復元は不達．同じ入力の明示利用の命題は両方で不達．実際のコマンド内部で利用したかをこれだけでは確定できない．すべての問題の解消を示す判定ではない．
3. 残りの[Ultralytics](https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/)，[Cline](https://cline.ghost.io/post-mortem-unauthorized-cline-cli-npm/)，[Quarkus](https://securitylab.github.com/advisories/GHSL-2024-124_GHSL-2024-125_quarkus/)は報告資料のみ．この比較では同じ条件の前後ペアを固定していない．9件のうち残り3件を未検出や不達には加えない．

## 以前の結果をどこまで使えたか

[第3回の照合](../v3/archived.py)で，固定入力と直前の比較用実行物を使い直した．第3回の変換器と今回とでSMVが同じなのは22版中15版．比較用標本の5版とTanStackの前後が異なった．もう一つの基準は当時の保存済み検査モデルで，こちらは14版一致．以下の表で使うのはこちらの基準である．

|入力群|入力版数|変換・階層展開|当時の検査モデルと同一|実行意味に未確認範囲あり|
|---|---:|---:|---:|---:|
|公開修正の5組|10|10|9|10|
|既知のTanStack|2|2|0|2|
|比較用に固定した主対象10件|10|10|5|10|

[照合コード](panel.py)は，保存された主入力と対応するハッシュを検査した上で再変換し，NuSMVで階層展開と変数の読込みを確認する．CodeQLとzizmorについては保存されたレポートの完了記録とバージョンごとの警告数を調べた．古いスキャンと現在のGitHubの標準設定との一致は仮定していない．TanStackの回帰検査は新しいSMVとハッシュが一致し，過去と全8命題で同じ回答だった．

別に[第20回の合成例](../v20/README.md)では，現行版で2実行の比較もCodeQLの両設定とzizmorも再実行した．重複を除いた92組について，既知の確定版の組ごとの判定，警告の識別子・位置，集計の3ファイルがバイト単位で一致した．作業中の古い集計には警告の数え方を区別する追記がないため，確定版のみを基準とした．過去のCache保存は初期在庫として置き，操作は模擬操作だったことに注意する．

## 再現

当時の入力と生ログがある作業環境のルートを使用する．判定票の作成と自己検査はリポジトリ内の情報だけで可能．初回はソケットの制限でDockerの起動が拒否されたため，生成済み合成入力を保持し，既存のオフライン解析部分を再開した．

~~~sh
set -eu
V=experiments/provenance
E="$V/v29"
R=$(mktemp -d)
cargo build --release --locked --offline
B="$PWD/target/release/workflow-smv"
python3 -B "$E/test_ballots.py"
python3 -B "$V/v3/archived.py" outputs/provenance-v3/constraint "$B" outputs/provenance-v3/review outputs/registry-eval-f8bd432/tan "$R/archived.json"
python3 -B "$E/panel.py" "$B" outputs "$R/panel"
python3 -B "$E/panel.py" "$B" outputs "$R/panel" --audit
python3 -B experiments/stage4/composite/check.py --binary "$B" --out "$R/known-control"
sh "$V/v20/repro.sh" "$R/paired"
python3 -B "$E/summarize.py" "$R" "$R/report.json"
~~~
