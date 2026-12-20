# 再現手順

## 1．小規模試験とビルド

Rust 1.91，NuSMV 2.7.0，Python 3.11を使用した．リポジトリのルートで実行する．公開標本のスクリプトは一切起動しない．

~~~sh
cargo test --locked --offline --test regression symbolic_paths
cargo test --workspace --locked --offline -- --test-threads=14
cargo fmt --all -- --check
cargo clippy --offline --locked --workspace --all-targets -- -D warnings
cargo build --release --locked --offline
~~~

[合成試験](../../../tests/regression/symbolic_paths.rs)の INPUT を例に，出力先ごとに別のファイル名を使う．

~~~sh
workflow-smv compile ./input.yml --output base.smv --assume-upload-input
workflow-smv compile ./input.yml --output narrow.smv --assume-upload-input --path-model producer
workflow-smv compile ./input.yml --output wide.smv --assume-upload-input --path-model external
~~~

stepの path_inputs から記号の出所を識別する．記号は同じ変換の中で参照関係を追跡するための識別子で，ファイル名を復元するものではない．SMVでは path_available_… と path_ready_j… を確認できる．モデル検査の到達は AG !対象条件 の反例で判定する．

## 2．第73回との比較

[第73回](../v73/reproduce.md)の結果と同じマウント位置を使う．第73回の results.json と positions.csv のハッシュが必要である．集計には対応表に記録された絶対パスを使うため，別のディレクトリに移すときは実験環境のマウント位置をそろえる．各モードはそれぞれ新しいプロセスで実行する．

~~~bash
set -eu
A=experiments/provenance/v74
DATA=/out/dataset71/dataset
OLD=/out/stage73/result
D=/out/stage74/replay
B=/build/release/workflow-smv
mkdir "$D"
for mode in static query producer external;do
    python3 "$A/run_modes.py" "$B" "$DATA" "$D/$mode" "$mode"
    python3 "$A/run_modes.py" "$B" "$DATA" "$D/$mode" "$mode" --audit
done
python3 "$A/compare_sites.py" "$DATA" "$OLD" "$D"
~~~

- static は第72回相当のフラグ，query はさらに --abstract-cache-dirs を使う．producer と external は query に --path-model の各値を追加する．4設定とも --assume-upload-input を使用．
- 第72回の変換スクリプトを利用し，設定ごとに通常1,000試行とComposite追加80試行を記録する．Composite追加で階層展開が完了した場合のみ追加試行を採用する．通常試行では入手できた再利用Workflowを与える．追加のmatrix候補は指定しない．
- 各プロセス上限12 GiB，1設定あたり同時8入力．コンパイルに個別制限は置かず，NuSMVの読込み・階層展開は各120秒まで．終了マーカーと変数数の出力を要求する．タイムアウト，失敗は不達に数えない．
- 個別の結果は inputs.csv と positions.csv に出力する．公開集計 summary.json のうち，出力位置やビルドに依存するハッシュは別途記録する．

本実験のXEONでの保存先は ~/tbv-v42-355564a/run/stage74/final/ である．ローカルの outputs/provenance-v74/ に inputs.csv，positions.csv，設定別の試行台帳，テストログを保存した．Git管理するのはコードと全体の集計，説明のみ．
