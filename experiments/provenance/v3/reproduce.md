# 第3回の再計算と追試

[結果](README.md) ｜ [第2回の環境](../reproduce-v2.md) ｜ [今回の条件](plan.md)

## 1．保存済みの結果を確認する

リポジトリ直下で実行する．最初のコマンドは合成テストと公開数値，2つ目は保存済みのモデル・照会・ログ・集計を照合する．2つ目には実験を行った作業環境のローカルファイルが必要．

~~~bash
python3 -B experiments/provenance/v3/test_v3.py
python3 -B experiments/provenance/v3/audit.py outputs/provenance-v2 outputs/provenance-v3
~~~

初期遷移用のモデルは，初期状態がwaitingのPCに限って，ガードが左端の `actor = … & pc_j… = s…` またはpost位置を論理積で必須とすることを確認して簡略化する．否定・論理和・曖昧な式は残す．元の初期制約・通常の状態変数宣言を維持し，未使用のDEFINEだけを落とす．検査には元のCTLSPECを使わず，次時点のPCだけを調べる．解析対象は当該Rust実装の出力形式に限る．

## 2．入力と変換の準備

下記の例は，第2回の実験一式と第1回のアーカイブがある環境向け．新しい実験先を作成し，旧結果を変更しない．アーカイブの配布元と選び方は[初回の手順](../reproduce.md)を参照．`V` には初回測定の固定ログを使用する．旧手順で再計測した実行物ハッシュや経過時間は異なり得る．第2回の最大例は途中中断を繰り返さず，既存の `save.jsonl` で変換成功を確認する．

~~~bash
set -eu
export PYTHONDONTWRITEBYTECODE=1
P=experiments/provenance
S="$P/v3"
V=outputs/provenance-v2
D=outputs/provenance-study-v1/archive
W=$(mktemp -d)
cargo build --offline --locked --target-dir "$W/target"
B="$W/target/debug/workflow-smv"
cargo fmt --all -- --check
cargo clippy --locked --offline --all-targets -- -D warnings
cargo test --locked --offline --workspace -- --test-threads=4
python3 "$S/local.py" select "$D" "$V" "$W/index.json"
python3 "$S/local.py" partial "$D" "$V" "$W/extra-index.json"
~~~

同一コミットの呼出し先が手元にある場合は `calls` と `extra-calls` を新しい作業先へコピーする．再取得する場合だけ以下を実行する．原本のURLは公開履歴の固定されたリポジトリ名とコミットIDから組み立てる．参照先名は固定のワークフローディレクトリ直下に限定する．取得前後に登録値と照合し，不一致の原本を最新の版で置き換えない．

~~~bash
python3 "$S/local.py" fetch "$W/index.json" "$V" "$W/calls"
python3 "$S/local.py" fetch "$W/extra-index.json" "$V" "$W/extra-calls"
~~~

## 3．公開履歴の構造照合

YAMLを実行しない．NuSMVへ渡す性質は構造の確認に限定する．計測時の基準は `6452bb1`，通常モードを改修した版は `d4e3f1e`，最終実装は `00928dd`．初回の通常モード測定を `full2`，呼出し元だけのモードを追加した後の通常測定を `accepted` とした．同じ実装で再実行する場合，`full2` にも最終実装を使える．以下は同じシェルで続ける．

~~~bash
python3 "$S/cohort_v3.py" "$B" "$V" "$W" "$W/full2"
python3 "$S/batch_edge.py" "$B" "$V" "$W" "$W/full2" "$W/edges"
python3 "$S/deeper.py" "$B" "$V" "$W" "$W/longer"
python3 "$S/remainder.py" "$B" "$V" "$W" "$W/rest"
python3 "$S/cohort_v3.py" "$B" "$V" "$W" "$W/accepted"
python3 "$S/partial.py" "$B" "$V" "$W" "$W/call-only" --extra
python3 "$S/drift.py" "$V" "$W" "$W/accepted" "$V/final" "$B" > "$W/change.json"
~~~

旧実験の保存済みの構造確認は，同じ判定条件，同じNuSMV実行物，同じSMVのSHA-256を要件として再利用する．2回の出力で生ログのハッシュだけが異なる場合は，判定やモデルの差とは分けて集計する．

最大モデルの未縮約検査は別の長時間実験．[再試行スクリプト](xeon.sh)は前回の原本があるXEON環境を前提に，SMV・NuSMV・照会を照合してからネットワークを切ったコンテナで実行する．上限は43,200秒，メモリ96 GiB．Dockerのメモリ値はプロセスRSSとは異なる．1遷移専用の検査結果には混ぜない．

## 4．合成モデルとローカル対照

`concrete.py` はYAMLを受け取らない．記述済みの小さなコマンドだけを一時ディレクトリで実行する．`contrast.py` が作るYAMLと外部のActionは実行しない．

~~~bash
python3 "$P/confirm_models.py" "$V" "$B" "$V/baseline" "$W/confirmed.json"
python3 "$S/concrete.py" "$W/oracle.json"
python3 "$S/contrast.py" prepare "$W/controls"
python3 "$S/contrast.py" measure "$W/controls" "$V/final" "$W/before"
python3 "$S/contrast.py" measure "$W/controls" "$B" "$W/final-set"
python3 "$S/sat.py" "$W/final-set" "$W/final-sat"
python3 "$S/contrast.py" zizmor "$W/controls"
docker run --rm --network=none --pull=never --memory=4g --cpus=2 --platform linux/arm64 \
  -v "$PWD/.tools:/opt/tools:ro" -v "$W/controls/tools/inputs:/inputs:ro" \
  -v "$PWD/experiments/stage4/holdout/codeql.sh:/codeql.sh:ro" \
  -v "$W/controls/tools/codeql:/results" \
  debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
python3 "$S/contrast.py" compare "$W/controls"
python3 "$S/audit.py" "$V" "$W" "$W/recomputed.json"
~~~

実行物，経過時間，非決定経路の例は実行環境によって異なる．比較は入力，観測地点，肯定と否定の両照会，回答数，判定を基準とする．

## 5．独立評価票

[判定規則](../../public-cases/registry/protocol.md)を参照．実行した環境では `outputs/provenance-v3/worksheets/A` と `B` が別々の判定資料である．`private-index.json` は取りまとめ用．新しい環境では次の2コマンドで作成する．

~~~bash
python3 experiments/public-cases/registry/review.py \
  --sample outputs/public-policy-2026-12-03/sample-dataset \
  --snapshots outputs/public-registry-28b18ee --packet "$W/review"
python3 "$S/adjudication.py" prepare "$W/review" "$W/worksheets"
~~~

各自の記入が完了してから `python3 "$S/adjudication.py" compare "$W/worksheets"` を実行する．両者の経路や条件が異なる場合は未対応付けとし，unknownは別集計とする．独立性の確認や根拠の妥当性，意見の相違に対する合議は自動化していない．

### 合議前と合議後を分けて保存する

[集計用スクリプト](review_record.py)のcheckは，回答を読まずに入力版ごとの識別子とファイル集合，両者の判定規則を照合する．recordは独立した2人の記入が完了した時点でのみ実行する．経路の識別子，policy，assumptionsが違う行は未対応．それらが一致しても，jointがunknownまたはnaの行は判定保留とする．agreeは7欄が同じかつjointがyesまたはnoという意味であり，一部の段階にunknownが残り得る．変更点の記述の相違は別に記録する．

~~~bash
R="$W/worksheets"
python3 "$S/review_record.py" check "$R"
# 2人が独立に記入した後
python3 "$S/review_record.py" record "$R" "$R/votes.json"
# 合議し，別途作成した consensus.csv についてのみ実行
python3 "$S/review_record.py" freeze "$R" "$R/votes.json" "$R/consensus.csv" "$R/locked.json"
~~~

合議表はreview.csvと同じ列でreviewerをconsensusとし，両者の経路の和集合を残す．経路の重複や不一致に対する判断をnotesに明記する．対応付けに根拠が足りない場合はunknownを残す．freezeは元の回答が変化していないことと合議表の形式を確認し，ハッシュを新規ファイルに書く．第三者による署名，後からの書き換え防止，両者の独立性の証明は行わない．出力の件数は行数であり，事例数に変換していない．架空資料による[検査](test_review.py)は未記入・資料差替え・前提差・不一致・合議時の説明漏れを含む．

[保存と受信の追加検査](transfer-checks.md)の引数と検査順序は[別紙](reproduce-transfer.md)を参照．
