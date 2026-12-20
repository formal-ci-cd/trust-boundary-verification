# 第116回　コミットしたファイルからの再現と集計の突合

**既存のoutputsや作業ツリーの未追跡ファイルを使わずに，ビルド，デモ，96対象の再検査ができた．** 対象のコミットは `7006657ab2ee54c894adb20a2f8c01e93936d377`．

## 配布した集計を点検する

~~~sh
python3 experiments/provenance/v116/check.py
~~~

[点検スクリプト](check.py)は，各回のJSONから対象数，途中の段階で止まった数，権限の違い，時間切れ，履歴による照合，2環境の回答を確認する．生の検査ログを再生成するものではない．表示する長い4 jobの件数は20分上限で固定し，37分への延長記録と第115回の別の2 job系列も独立に確認する．

## 元の手順を再実行する

Rust，Python 3，NuSMV 2.7.0およびCargoの依存パッケージを用意した環境で，リポジトリ直下から実行する．デモには合成例だけを使用する．

~~~sh
set -eu
D=$(mktemp -d)
git archive 7006657ab2ee54c894adb20a2f8c01e93936d377 -- Cargo.toml Cargo.lock assets src tests experiments/provenance | tar -xf - -C "$D"
cd "$D"
cargo build --offline --release --locked
cargo test --offline --locked --lib verification::safety
cargo test --offline --locked --test regression run_pair_ -- --test-threads=4
B="$D/target/release/workflow-smv"
python3 experiments/provenance/v101/demo.py "$B" --out "$D/examples"
"$B" verify "$D/examples/5/pair.smv" --safety-only bdd-stages --timeout 60 --log "$D/stages.log"
for arg in '' --audit; do python3 experiments/provenance/v114/serial.py "$B" "$D/serial" $arg; done
~~~

実測ではXEONのネットワークなしのコンテナでソースを読取り専用，ビルド先と出力先をそれぞれ外部ディレクトリにした．最初は従来のoutputsのマウント先がなくコンテナ起動前に止まった．このマウントを外した独立環境で実行した．ビルド結果は第113回の実行物と同じSHA-256．安全性検査の単体試験6件，run対の回帰試験8件，6例のデモ，96対象と4つの異常系の再検査を確認した．単体・回帰試験は全体試験からの抜粋で，重複加算しない．

[改めて集計した記録](summary.json) ・ [macOSでの同じ96対象](../v114/README.md)．XEONの原記録は `~/tbv-v42-355564a/run/stage116/`．
