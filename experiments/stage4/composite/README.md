# TanStack Routerの対策前後を再検査する

~~~bash
python3 experiments/stage4/composite/check.py
~~~

リポジトリ直下で実行します．Python 3.10以降，Rust 2024対応のCargoと依存キャッシュ，PATH上のNuSMV 2.7.0が必要です．初回に出力した一時ディレクトリにモデル，実行した照会，ログ，判定結果を保存します．既存の実行物は `--binary PATH`，新規出力先は `--out DIR` で指定できます．実workflow，Actions，pnpm等は実行しません．

[評価結果](../../../docs/evaluation.md#外部action展開後のtanstack再検査) ／ [検査前の計画](plan.md) ／ [機械判定と比較表](comparison.json)

## 判定が意味すること

**過去のCache政策で，別実行の公開側が未信頼な保存内容を読む可能性があったか**を検査します．[事故報告](https://tanstack.com/blog/npm-supply-chain-compromise-postmortem)と，保存した[固定入力](../../public-cases/tanstack/manifest.json)に基づく既知事例です．対象は2実行，初期在庫なし，操作成功．対応するイベントの起動とパスフィルタ成立を前提に，実行順は固定しません．

1. `conditional-may-read` は，未信頼な生成側の保存，公開側の取得，対象の権限付き処理による読取り可能性が同じ実行で成立した場合です．さらに保存側に未信頼の代表ファイルが存在する反例を確認します．
2. `blocked-in-model` は，生成側の未信頼な保存と公開側の対象stepの成功を同時に確認でき，対象の復元，利用可能性がこのモデル内で不達の場合です．
3. `unknown` は，必要な回答がない場合や前提に到達できない場合です．前処理・入力検査・ビルドに失敗した場合も，非ゼロで停止し安全と扱いません．

[外部仮定](same-store.json)は実行時の領域を1つの代表ファイルに抽象化し，両側で同じhashFiles結果を仮定します．64桁のaは比較用ラベルです．実在するlockfileのハッシュやCacheの実内容を復元したものではありません．バージョンの一致はSMVが探索し，主判定は完全一致hitを要求します．初期在庫が空で，対象外の保存物は観測時に不在，このケースのCacheは削除されません．これに加え反例の復元選択番号，復元先の存在・共有由来・未信頼，利用時の読取り選択を照合します．別の保存物が競合する一般の場合への帰属は未検証です．

`assume_pr_merge_checkout` はforkのPR mergeを取得した後に生成過程への影響を仮定します．外部setupの版は推定で，CLIは内部コマンドやパッケージ管理系の意味を完全には解釈しません．`pnpm install` は未解釈処理の読取り選択です．実際にバイトを使用・実行した証明，トークン行使の証明は得ていません．

## 検査の仕方

[model.py](model.py)はIRから対象jobとstepを選び，1式ずつ `NuSMV -dynamic -coi -int` の `check_invar` で検査します．対象は到達可能な状態に関する不変条件です．時間切れ，型診断，回答の欠落は未決です．初期空による見かけの不達を除くために，両版で肯定的な経路を要求します．モデル全体の遷移の全域性は未確認です．別に `check_invar_bmc_inc` の深さ32で陽性の反例を再確認し，深さ以内に見つからないことを不達の根拠にしません．

- `baseline` と `expand` は，外部原本なしと，原本のみです．保存候補が0件のため到達性を採点しません．
- `bound` は原本と外部仮定を使う主検査です．`joint` に対し，事後に追加した `materialized` では，保存側jobが完了しても未信頼の代表ファイルが残ることを要求します．
- `no-origin` は新しいmerge仮定だけを外します．通常のpull_requestでの影響は既存の規則が残ります．
- `current-policy` は両版を実装の別の保存政策に切り替える感度分析です．実サービスでの追試ではありません．

## 既存ツールを含めた再現

[段階④のローカルツール構成](../README.md)に加えGit履歴を使います．CLI 2.27.6とActionsパック0.6.41を用意し，外部Actionの保存済み原本を静的解析にも含めます．ローカル複製先は旧比較に合わせます．呼出し参照をローカル用に改変せず，SARIFで対象3ファイルを確認します．解析器が外部参照を解決した保証はありません．

~~~bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
e=experiments/stage4/composite
out=$(mktemp -d)
echo "$out"
CARGO_TARGET_DIR="$out/target" cargo build --offline --locked
python3 "$e/fixtures.py" "$out/inputs"
python3 "$e/model.py" "$out/target/debug/workflow-smv" "$out"
mkdir "$out/scanner"
for v in pre-incident mitigation; do
  .tools/bin/zizmor --offline --no-config --no-exit-codes --no-progress --persona regular \
    --format sarif "$out/inputs/$v/.github/workflows/"*.yml \
    "$out/inputs/$v/.github/actions/tanstack-config-setup/action.yml" \
    > "$out/scanner/$v.sarif" 2> "$out/scanner/$v.log"
done
image=debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75
docker run --rm --network=none --pull=never --memory=4g --cpus=2 --platform linux/arm64 \
  -v "$PWD/.tools:/opt/tools:ro" -v "$out/inputs:/inputs:ro" \
  -v "$PWD/$e/codeql.sh:/codeql.sh:ro" -v "$out/scanner:/results" \
  "$image" bash /codeql.sh
python3 "$e/compare.py" "$out" "$out"
diff -u "$e/comparison.json" "$out/comparison.json"
~~~

ツール版や探索順が異なると，反例の状態番号などが変わり得ます．本検査の生ログは `outputs/composite-recheck-9f5fe5d/` の `final/` と `scanner/`，簡易手順の再検査は `repro/` です．初期試行および追加前提の少ない試行は合算していません．

### 試行記録

本検査は10模型です．未展開と展開だけの4模型は未採点，仮定付き6模型は各8式です．対策前の追加反例は別集計です．最初の試行ではjobに権限宣言がない場合の継承を集計側が扱えず停止したため，workflowからの継承を確認した上で再実行しました．探索の途中で実施した全変数での遷移全域性検査は前後とも75秒で時間切れでした．この結果は不達に含めていません．

静的解析の入口分類は [compare.py](compare.py) の3規則に限定し，位置情報は関連箇所とコードフローも含めて単一の指摘内だけを集計しました．保存済みの旧集計は履歴 dfdde91 の圧縮SARIFと照合しました．旧入力は当時の範囲であり，今回の3ファイルの再実行とは合算しません．
