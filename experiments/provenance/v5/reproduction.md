# 第5回の再現方法

リポジトリ直下から実行する．Cargoの依存キャッシュ，Rust，Python 3.11以降，Ruby（Psych），NuSMV 2.7.0を使用．結果は新規の作業ディレクトリへ出力する．実workflow，Action，YAMLに含まれるコマンドを実行しない．

## 1．小規模の対照

```sh
export PYTHONDONTWRITEBYTECODE=1
P=experiments/provenance/v5
S=experiments/provenance/v4
mkdir -p outputs
D=$(mktemp -d outputs/provenance-v5.XXXXXXXX)
export CARGO_TARGET_DIR="$PWD/$D/target"
cargo build --locked --offline
B="$CARGO_TARGET_DIR/debug/workflow-smv"
sh "$P/reproduce.sh" "$B" "$D/full5"
cmp "$P/small.json" "$D/full5/audit.json"
sh "$S/reproduce.sh" "$B" "$D/clean-v4"
sh experiments/provenance/v3/reproduce-product.sh "$B"
cargo test --locked --offline --workspace -- --test-threads=4
cargo fmt --all -- --check
cargo clippy --offline --locked --all-targets -- -D warnings
```

報告したケースはすべて期待ファイルのdigestを検査する．初回の期待と違ったキャンセル例とCacheの表記例は，異常を隠さず生ログから理由を再検査する．小例は90秒，二実行の合成は120秒の上限．不完全なログは成功として報告しない．

## 2．複数版との比較

別ディレクトリでビルドしたd9f39ee，3bf24aa，77b27a2，e0236afの実行物をそれぞれDの直下にone，two，three，fourとして用意する．現行の実行物はfiveとする．初版は第4回の保存済み実行物（ce855ae）．ファイル名やビルド先による差があるので，生成物の一致を要求する．

```sh
cp "$B" "$D/five"
python3 "$P/pins.py" "$D/one" "$D/two" "$D/pins"
python3 "$P/pin_audit.py" "$D/pins"
cmp "$P/pins.json" "$D/pins/rows.json"
python3 "$P/relay_pairs.py" "$D/pairinputs"
python3 "$P/relay_pairs.py" "$D/multiline" multiline
python3 "$P/relay_pairs.py" "$D/four" "$D/multiline" "$D/reference"
python3 "$P/relay_pairs.py" "$D/five" "$D/pairinputs" "$D/newpairs"
python3 "$P/pair_audit.py" "$D"
cmp "$P/pairs.json" "$D/pairs.json"
```

現在の実装だけで2表記を比較したい場合はfourにも同じfiveを渡せる．その場合に旧版との比較はできない．テスト固定値の移行確認には必ず旧実装が必要である．

## 3．固定500入力

[第4回の手順](../v4/reproduction.md)に従い，先に第2～4回の保存データを用意する．以下は第4回を `outputs/provenance-v4` とした場合である．第4回の基準実行物0e4d55bをW/base，最終実行物ce855aeをW/target/debug/workflow-smvに置いた．保存データの実行物SHAと異なる場合，その実行物から作った当時の記録を再使用せず，第4回を再生成する．未公開のYAML・ログは同梱していない．

```sh
W=outputs/provenance-v4
python3 "$P/partition.py" "$W/target/debug/workflow-smv" "$W/final" "$D/partition.json"
ruby "$P/path_sources.rb" "$W/final/rows.jsonl" > "$D/sources.json"
for pair in three:c3 four:c4 five:c5; do
    bin="$D/${pair%:*}"
    dir="$D/${pair#*:}"
    python3 "$S/cohort.py" "$W/base" "$bin" "$W/sites.jsonl" "$dir"
    python3 "$S/steps.py" "$bin" "$dir" "$W/facets.jsonl" "$S/metadata.json" "$dir/measured.jsonl"
done
python3 "$P/paired.py" "$W/final" "$D/c5" "$D/delivery"
cmp "$P/structure.json" "$D/delivery/summary.json"
python3 "$P/roles.py" "$D/four" "$D/c4" "$D/roles4.json"
cmp "$P/roles.json" "$D/roles4.json"
python3 "$S/delta.py" "$W/final" "$D/c3" "$D/delta"
python3 "$S/delta.py" "$D/c3" "$D/c4" "$D/changes"
mkdir "$D/logs" "$D/more"
```

## 4．検査の実行と回収

第4回と同じ[実行スクリプト](../v4/xeon.sh)を使用する．群ごとに作成されたinput.tar.gzのほか，orderの行数とSHA256SUMS自体のSHA-256を別に記録する．実行先にはNuSMV 2.7.0と同スクリプト記載のコンテナイメージが必要．下記の環境変数を群ごとに設定して実行する．

```sh
COUNT="$count" PIN="$sha" LIMIT="$seconds" MEMORY="$memory" CPUS="$cpus" PARALLEL="$parallel" sh xeon.sh < input.tar.gz
```

|Dからの相対位置|項目数|秒/項目|群のメモリ上限|CPU上限|並列|
|---|---:|---:|---:|---:|---:|
|delta/save，delta/object|54，26|600|各60g|12|14|
|delta/member|3|600|18g|3|3|
|changes/save|1|600|10g|2|1|
|c4/retry/save，schedule2/save|各8|450|各65g|8|8|
|c4/retry/member，schedule2/member|各15|450|各74g|15|15|
|long/save，long/member|1，7|400|12g，90g|2，8|1，7|
|focus/save，focus/object|1，2|600|41g，83g|各3|1，2|
|fold/small，fold/save，fold/object|各1|480|各52g|各3|各1|
|narrow/small，narrow/object|各1|360|各52g|各3|各1|

まずdeltaとchangesを実行する．回収したtraces.tgzを転送前後でSHA照合し，deltaはD/logs/群名.tgz，changesはD/more/save.tgzに保存する．以降は各群のinput.tar.gzと同じディレクトリにtraces.tgzを置く．制限値は使用量ではない．

```sh
python3 "$P/check_models.py" "$D" c4
python3 "$P/check_models.py" "$D" c5
python3 "$P/ablation.py" "$D" "$D/ablation.json"
cmp "$P/ablation.json" "$D/ablation.json"
python3 "$P/extend.py" "$D/c4" "$D/clean-v4/controls" prepare
# c4/retryの2群を実行・回収
python3 "$P/extend.py" "$D/c4" "$D/clean-v4/controls" finish
python3 "$P/schedule.py" control "$D/clean-v4/controls" "$D/schedule2"
python3 "$P/schedule.py" prepare "$D/four" "$D/c4" "$D/schedule2"
# schedule2の2群を実行・回収
python3 "$P/schedule.py" finish "$D/c4" "$D/schedule2"
python3 "$P/depth.py" "$D" prepare
# longの2群を実行・回収
python3 "$P/depth.py" "$D" finish
python3 "$P/strengthen.py" "$D" control "$D/strength"
python3 "$P/strengthen.py" "$D" proof "$D/strength"
cmp "$P/strength.json" "$D/strength/results.json"
python3 "$P/restrict_actor.py" "$D" control "$D/focus"
python3 "$P/restrict_actor.py" "$D" prepare "$D/focus"
# focusの2群を実行・回収
python3 "$P/restrict_actor.py" "$D" finish "$D/focus"
python3 "$P/fold.py" "$D" control "$D/fold"
python3 "$P/fold.py" "$D" prepare "$D/fold"
# fold/smallを実行・回収し，既知の受信例が保たれるか調べる
python3 "$P/fold.py" "$D" calibrate "$D/fold"
# fold/save，fold/objectを実行・回収
python3 "$P/fold_audit.py" "$D"
python3 "$P/fold.py" "$D" finish "$D/fold"
python3 "$P/slice_receipts.py" "$D" control "$D/narrow"
python3 "$P/slice_receipts.py" "$D" prepare "$D/narrow"
# narrow/smallを実行・回収
python3 "$P/slice_receipts.py" "$D" calibrate "$D/narrow"
# narrow/objectを実行・回収
python3 "$P/slice_receipts.py" "$D" finish "$D/narrow"
python3 "$P/aggregate.py" "$D" "$D/schedule2" "$D/verification.json"
cmp "$P/verification.json" "$D/verification.json"
```

初期状態の確認，帰納法による証明，有界検査での具体例を区別する．異なるCPU・メモリ，実行順，SATソルバー等により時間切れや発見した経路が変わることがある．最後の追加実験は今回の未確定項目を個別に選んでおり，未確定集合が異なればそのまま後続の集計を流用できない．不一致が生じたら最初に変化した段階を記録し，応答のない項目を不達としない．実行時刻，実行物のSHA，生ログのSHAは別の環境との一致条件に含めない．

## 5．変化した保存2件の必要条件

第1節の小例と第4節の初回検査の結果を使用する．モデルに履歴を追加し，保存処理がその情報を参照しないことを確認する．

```sh
python3 "$P/necessity.py" "$D" "$D/necessary" control
python3 "$P/necessity.py" "$D" "$D/necessary" check
cmp "$P/necessity.json" "$D/necessary/results.json"
```

比較表は第4回と第5回の公開集計だけでも再生成できる．

```sh
python3 experiments/provenance/v5/tables.py | cmp experiments/provenance/v5/tables.md -
```
