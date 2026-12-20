# 第76回の再現手順

XEONのネットワークを遮断したコンテナで実行した．Rust 1.91，Python 3.11，NuSMV 2.7.0を用い，NuSMVをPATHに入れる．バイナリと検査器のSHA-256は[集計](summary.json)にある．リポジトリ直下で実行し，出力先は未作成のディレクトリを指定する．

~~~sh
cargo build --release --locked --offline
cargo fmt --all -- --check
cargo clippy --workspace --offline --locked --all-targets -- -D warnings
cargo test --workspace --offline --locked -- --test-threads=10
B="$PWD/target/release/workflow-smv"
A=experiments/provenance/v76
sh "$A/repro.sh" "$B" /out/stage75 /out/replay76
sh "$A/oss.sh" "$B" /out/dataset71/dataset /out/stage73/result /out/stage74/final /out/replay76/oss
~~~

1. [合成例](repro.sh)は前回の保存済みの入力と出力を参照する．第75回の入力生成と実行は[前回手順](../v75/reproduce.md)を参照．比較元の新規3系列の回答表は前回公開値とハッシュ照合するため，保存済みの第75回の表が必要．
2. [実行制御](recheck.py)と[引数記録](compile.py)は第75回の検査器を再利用する．最初の候補確認でのみ観測名を指定し，L2用の再変換では追跡指定からの導出を使う．基本・末尾追加・固定部分の対照はSAT帰納法 zigzag の上限32と後向きBDDを併用し，各実行の上限は90秒．単なる打切りを不達としない．[割当て別照合](values.py)では指定した値を満たす状態が存在することも要求する．
3. [全体集計](report.py)の individual は値を固定せずに得た回答と個別期待との差を残す．existential は同じ記号化入力に対する期待の論理和と比較する．valuation が割当て指定後の結果．[対応表](alignment.json)のキーは期待・前回・今回の順．[追加照会](examples.py)は代表2例の全域性と，別出力が等しいときの同一実行の状態列を確認する．
4. [OSS](oss.sh)は別工程．第71回の固定標本と第73，74回の保存済みの比較元を用いる．第74回の各設定に引数を追加せず，変換と階層展開に限る．元のWorkflow，Action，スクリプトは実行しない．
5. 実測は小規模試験の後，独立した系列を並行実行した．一括用シェルは同じ各工程を順に並べ，構文検査を行った．実行ログの時刻，所要時間，ファイルの絶対パスによりハッシュは変わり得る．比較は各実行内での整合性と，回答・件数の一致を区別する．

XEONの `~/tbv-v42-355564a/run/stage76/final/` が採用分．入力，SMV，照会と生ログはそちらに保管した．試行段階の親ディレクトリの結果と旧版試行の value-pilot.log は集計対象外．手元の `outputs/provenance-v76/` に回答表と代表例のログを複製した．Gitには合成例の要約，方法と匿名集計のみを収録する．
