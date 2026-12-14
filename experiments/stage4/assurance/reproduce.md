# 再現手順

すべてリポジトリ直下から実行する．Python 3.11以降，Cargo，NuSMV 2.7.0，ローカル保存済みの固定入力を使用．SSHの転送先は元のXEON実験領域．実workflowは起動しない．

## 1．手元の実験記録を再照合する

~~~bash
cargo build --locked --offline
cargo test --workspace --locked --offline
bash experiments/stage4/assurance/recheck.sh
~~~

生ログと過去版の一時生成物はGit管理外．元の記録は `outputs/assurance-5eecbcd/` にある．recheck.shはそこから回答を再集計し，権限別SMVを再生成し，メタデータ照会を再実行する．新しい出力先を自動作成する．別マシンの新規実験では時間と絶対パスが異なるので，時間を含む表を比較するときは回答・入力・SMVの列ごとに照合する．

## 2．入力から生成する

[旧稿の再現](../october/README.md)で得た `outputs/paper-replay-64da59f/{captured,old}`，固定のRust評価束，および[台帳の固定パケット](../../public-cases/registry/README.md)を使用する．元の10月版再現スクリプトには旧ソースの照合があり，新実装の実行には以下を使う．

~~~bash
export PYTHONDONTWRITEBYTECODE=1
a=experiments/stage4/assurance
w=$(mktemp -d)
bin=$PWD/target/debug/workflow-smv
bash "$a/legacy.sh" "$w/legacy4" "$bin"
cp -R "$w/legacy4/full-context" "$w/full-context"
python3 "$a/compact.py" "$bin" "$w/full-context" "$w/small1"
python3 "$a/routes.py" prepare "$w/small1" "$w/routes1"
python3 "$a/scope.py" "$bin" "$w" "$w/scope2"
python3 "$a/paired.py" prepare "$w/full-context" "$w/small1" "$w/pairs1"
python3 "$a/controls.py" "$w/predictions.json"
python3 "$a/metadata.py" "$bin" outputs/registry-eval-f8bd432/packet "$w/metadata"
~~~

対象の原形・共通化版と履歴追加版には継続的な同値検査を行う．共通化は `cache_guard_N` の定義を番号順に展開する．履歴追加は宣言・初期化・更新の行を取り除き，元の遷移式やプロパティが残るかを確認する．上記の操作ではモデルを変更するスクリプトは新しい出力先のみを使用する．

## 3．XEONで実行する

既存の `~/tbv-xeon-20261213-e9398d5/run01` を基準とする．前回の `boundary-v3/source` はハッシュ固定のLinux実行補助，`october-v1/full-context` は変換失敗3件を含む旧索引．既存のNuSMVバイナリとネットワークを閉じたDockerイメージを使う．

~~~bash
stage=routes
batch="recheck-$stage-$(date -u +%Y%m%dT%H%M%SZ)"
python3 "$a/package.py" "$stage" "$w" "$w/$batch.tgz"
ssh Olab-XEON "set -eu; cd tbv-xeon-20261213-e9398d5/run01; umask 077; mkdir $batch; cd $batch; tar xzf -; bash source/launch.sh" < "$w/$batch.tgz"
ssh Olab-XEON "docker logs --tail 5 tbv-run01-$batch"
~~~

段階ごとに新規batchを使う．終了はコンテナの状態，exit code，記録数で判断する．コンテナの終了だけでは有効な回答とみなさない．

|stage|取得先のディレクトリ名|対象|
|---|---|---|
|context|context1-raw|標準2性質のSAT 11件と追加CTL 3件．SAT集計にはplan.jsonと全*.satが必要|
|routes|route1-raw|指定元からの復元を含む10条件|
|scope|scope2-raw|同じ経路に対する権限別10条件|
|proofs / scopeproof|proofs1-raw / scopeproof-raw|各未決条件に補助式を加えた2方式の証明|
|pairs|pairs1-raw|8模型×2表現×3反復|
|bdd|bdd-raw|独立の検査手順による補足．未完了は未判定|
|matrix|grid4-raw|1,728条件の合成対照を新規ビルドで検査|

例としてroutesの記録を取得する．SSHからのtarは自分の実験ディレクトリだけを対象とする．

~~~bash
mkdir "$w/route1-raw"
ssh Olab-XEON "cd tbv-xeon-20261213-e9398d5/run01/$batch/data/run && tar czf - --exclude='*.smv' ." | tar xzf - -C "$w/route1-raw"
~~~

routesとscopeの回答を取得後，以下で追加照会を生成する．未決の内訳が変われば証明対象も変わる．今回の補助式はこの10条件向けで，別の入力には自動適用しない．

~~~bash
python3 "$a/proofs.py" prepare "$w/routes1" "$w/route1-raw" "$w/proofs1"
python3 "$a/scope_proof.py" "$w" "$w/scopeproof"
python3 "$a/crosscheck.py" prepare "$w" "$w/bdd"
~~~

## 4．照合する

~~~bash
python3 "$a/audit.py" "$w" "$w/route-results.csv"
python3 "$a/verify_scope.py" "$bin" "$w" "$w/permissions.csv"
python3 "$a/paired_audit.py" "$w" "$w/performance.csv"
~~~

matrixだけは，回答に加えて同じrunの各 `*/model.smv` を相対パスのまま別のtarにまとめる．

~~~bash
ssh Olab-XEON "cd tbv-xeon-20261213-e9398d5/run01/$batch/data/run && tar czf - */model.smv" > "$w/grid4-models.tgz"
python3 "$a/matrix_audit.py" "$w" "$w/matrix.json" grid4
~~~

grid1は削除未対応，grid2は削除対応後，grid3は真偽値修正後，grid4はcheckout入力の観測追加後．最初の2つは開発中の保存済みソースに基づき，個別のGitコミットはない．各実験の入力一式とハッシュは作業領域の `gridN.tgz`，生ログは `gridN-raw`，模型は `gridN-models.tgz` に保持した．新しいcheckoutからは最終版の期待との照合が可能である．

## 5．長時間検査の進捗と再試行

`progress.py` は対象コンテナと記録を読む．`long_status.py` は進捗を集計する．`recent` は実行中かつ直近90秒以内にサンプルがある件数で，回答数とは別に扱う．時計差や停止で古いサンプルが残ったものは `no_recent_sample` とする．最大RSS欄は，その時点で継続中の個別プロセスの標本最大値のうち最大のもの．総メモリ消費量ではない．

~~~bash
a=experiments/stage4/assurance
w=$(mktemp -d)
ssh Olab-XEON 'cd tbv-xeon-20261213-e9398d5/run01 && python3 - safety-v1 october-v1 induction-v2 assurance-context1 assurance-bdd assurance-retry-dual' < "$a/progress.py" > "$w/snapshot.json"
python3 "$a/long_status.py" "$w/snapshot.json" "$w/current.csv"
cat "$w/current.csv"
~~~

旧 `induction-v2` は20入力を同一の12 GiBコンテナで処理した．P01は16,183.661秒でrc=-9，timeout=false，コンテナはOOM記録あり．直近の完了した探索深さは81だった．その個別ログには終了と全回答がない．P02は5,267.765秒で正常終了したが深さ128で1性質が未決．どちらも不達の証拠には採用しない．

[専用の再試行](retry_dual.py)はP01のモデル・照会・検証器・終了状態と失敗ログを照合して別領域にコピーする．[起動スクリプト](retry_dual.sh)で48 GiB，24時間に変更した．旧成績の置換はしない．初回の主評価は別に初期状態を確認し，補助条件を含む不変式の証明を得た結果である．

[追加BDD検査](crosscheck.py)では全モデルの初期状態の存在を先行SATログで確認している．同じ入力の縮約を使う追加検査は別のソルバによる再現ではない．応答が得られたときのみ，照会と生ログを照合して比較する．
