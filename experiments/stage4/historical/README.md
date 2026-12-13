# A1〜A5，TanStack，固定68構成の再検査

[判定と限界](../../../docs/evaluation.md#現行版による旧実験の再検査) ／ [測定前の取り決め](plan.md) ／ [版とSHA](versions.json) ／ [結果](results.json)

[段階④の事前条件](../README.md#1事前条件)と同じ環境で，リポジトリ直下からBashを使います．Git履歴が必要です．NuSMVの同時実行数は2以下とします．例は逐次実行です．YAML，Action，保存済みのコード片は解析用のデータです．GitHub Actionsでは実行しません．

## 1．固定版を用意する

~~~bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
e=experiments/stage4/historical
tan=experiments/public-cases/tanstack
bundle=outputs/rust/fixed-evaluation-53f3550
out=$(mktemp -d)
echo "$out"
for rev in 713305e 8447f59; do
  mkdir "$out/$rev"
  git archive "$rev" Cargo.toml Cargo.lock assets src | tar -xf - -C "$out/$rev"
  (cd "$out/$rev" && CARGO_TARGET_DIR="$out/$rev/target" cargo build --offline --locked)
done
current="$out/8447f59/target/debug/workflow-smv"
old="$out/713305e/target/debug/workflow-smv"
mkdir "$out/scanner"
for v in prior current; do
  rev=dfdde91
  if [[ $v == current ]]; then rev=8447f59; fi
  mkdir -p "$out/inputs/$v"
  git archive "$rev" ':(glob).github/workflows/artifact-a*.yml' | tar -xf - -C "$out/inputs/$v"
  .tools/bin/zizmor --offline --no-config --no-exit-codes --no-progress --persona regular \
    --format sarif "$out/inputs/$v"/.github/workflows/*.yml \
    > "$out/scanner/$v.sarif" 2> "$out/scanner/$v.log"
done
~~~

## 2．模型と照会

~~~bash
python3 "$e/archive.py" "$out/archive"
python3 "$e/probes.py" "$current" "$out/inputs" "$out/final"
mkdir "$out/confirmation"
ln -s ../inputs "$out/confirmation/inputs"
python3 "$e/probes.py" "$current" "$out/inputs" "$out/confirmation/final"
cmp "$out"/{final,confirmation/final}/probes.json
python3 "$e/paper.py" "$out/confirmation" "$old" "$current"
python3 "$e/standard.py" "$current" "$out/standard" "$bundle" "$tan"
python3 "$e/extended.py" "$current" "$out" "$tan"
python3 "$e/dynamic.py" "$out"
~~~

固定68の入力と保存表はローカルの旧評価一式を使います．同梱していない環境では冒頭の `bundle=-` で68構成とその照合だけを省略できます．そのとき `fixed68` はnullで，統合結果全体のバイト比較はできません．初回の35秒検査と追加の300秒検査は標準CLI，追加の60秒検査は同じSMVで `NuSMV -dynamic -int` を用います．両者は変数順と検査手順が異なり，差の原因は特定していません．

## 3．CodeQLと集計

~~~bash
image=debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75
docker run --rm --network=none --pull=never --memory=4g --cpus=2 --platform linux/arm64 \
  -v "$PWD/.tools:/opt/tools:ro" -v "$out/inputs:/inputs:ro" \
  -v "$PWD/$e/codeql.sh:/codeql.sh:ro" -v "$out/scanner:/results" "$image" bash /codeql.sh
python3 "$e/compare.py" "$out" "$bundle"
if [[ $bundle != - ]]; then diff -u "$e/results.json" "$out/results.json"; fi
~~~

時間切れの有無やツール版により差が生じる場合があります．回答の欠落は不達に換算しません．比較は規則IDと1指摘内の参照ファイル集合単位です．対象はA系列の合成入力だけです．TanStackの静的解析については以前の記録を引用しています．

## 4．照会の意味と事後検査

1. `archived_smv` は旧SMVに書かれたCTL式を再照会します．公開側2実行での終端4条件は追加検査です．旧変換器や独立探索は起動しません．
2. `probes.identical_pairs` の `true` は対応する述語を満たす状態への到達を示します．新旧の入力でSMV，照会，回答が一致したため1組を1行で記録します．`mixed` は候補を併せた条件です．互いに違う照会の到達を1実行とみなしません．A1の `decision_true` は読取り後に再書込みのない条件で，終端で分岐式を評価します．A2の `blocked` は照合結果と利用stepのスキップを同時に要求します．
3. A5の `exact_joint` は実際に読んだ2値と，改行を除いた出力2値，その由来，後続の利用と完了を同時に要求します．初回の不正SHA対照では正常値の定数が定義されず，新旧2件が型エラーになりました．初回の一式は採用せず，入力ごとの値を照会し，不正値では出力の正常値を要求しない版で全件を再検査しました．
4. `version_control` は事後検査です．`rows` は草稿参照版と現行版の標準7命題を比較し，同一のときは現行の結果1組を保存します．`checkout` は現行版にGit履歴内の研究用ファイルのバイト列を与え直す対照です．A5のdistは固定条件の代替文字列から原本のマーカーに変わります．
5. `fixed68` の `reachable` は標準7式で到達した述語名，`flips` は旧表と異なる述語名です．空配列と未決のnullを区別します．共有物が欠落したとき，対象の経路の有無は評価できません．

生ログは `outputs/stage4-recheck-8447f59/` にローカル保存しました．`freeze.sha256` は入力・実行物の検算用，`detail/` は初回の不採用分，`final/` と `confirmation/` が再検査分です．
