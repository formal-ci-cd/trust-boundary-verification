# 第113回　4段階をまとめて後向きBDDで検査する

> 生成側のディレクトリとMakefileの準備漏れがあった．[準備を明示した入力での追試と6例](../v117/README.md)を参照．

**`--safety-only bdd-stages` で，外部forkのPRを起点とする保存と復元を，受信時の権限まで含めて確認できる．** 初期集合と4式に限定した検査である．全域性や他のCTL式は検査しない．

## 使い方

リポジトリ直下から，NuSMV 2.7.0がPATH上にある状態で実行する．デモは無害な合成入力を生成する．YAMLに書かれた処理自体は実行しない．

~~~sh
set -eu
cargo build --locked --release
B="$PWD/target/release/workflow-smv"
D=$(mktemp -d)
python3 experiments/provenance/v101/demo.py "$B" --out "$D/examples"
"$B" verify "$D/examples/5/pair.smv" --safety-only bdd-stages --timeout 60 --log "$D/stages.log"
~~~

検査に使うモデルを生成するときは `--trace-run-pair 0:1 --trace-pr-placement stages` を指定する．番号は0始まり．個別に保存元と取得地点を指定する場合は[第85回](../v85/README.md)も参照する．

|出力JSONのpr_stages内のキー|reachableが表すこと|
|---|---|
|pr_placement_context|生成側のイベントがpull_requestかつ外部fork|
|pr_member_available|上の条件に加え，保存された同じメンバーが存在し，未信頼の印がある|
|pr_placement|その由来を確認して，指定した受信先にファイルが配置された|
|pr_placement_contents_write|配置された場所のjobに実効contents書込み権限がある|

トップレベルのreachabilityは配置の回答である．到達は利用，実際の書込み，侵害を意味しない．unreachableは与えたモデル内での不達．unknownは初期状態なし，時間切れ，応答不足等であり，判定できた条件に含めない．モデル化の限界を示すcoverage，diagnostic_codesも確認する．

## 初回の結果

[事前計画](plan.md) ・ [回答台帳の集計](summary.json) ・ [別環境と異常系](../v114/README.md)

|対象|判定した対象数|うち外部PR由来の配置|うち書込み権限も成立|未決|
|---|---:|---:|---:|---:|
|第101回の小規模な合成例|7,200|240|120|0|
|第102回の長い4 job|92|20|20|4|

小規模な7,200対象はすべて元のCTLと一致した．長い入力は20分以内に92件が終了し，変数削減ありの結果と一致した．4件は権限の照会を開始した後に時間切れとなり，部分的な回答は採用しなかった．第102回の通常検査は同じ上限で31件が終了した．検査範囲が異なり，同じ仕事に対する高速化率ではない．

[第112回](../v112/README.md)の全域性の補助証明は別の実験である．CLIの出力は `totality_checked=false` を維持する．主式専用の `bdd`，`sat` は従来どおり1式だけを検査する．

## 時間切れ4件の再試行

初回20分で回答が揃わなかった4件は，SMV，対応表，実行物，検査式を変えず，上限を2,220秒（37分）に変更した．[再試行の記録](retry-results.json)では4件とも4段階すべてに到達した．実測は1,197〜1,225秒で，初回と並列負荷が違うため上限だけの効果とは断定できない．

|長い4 jobの96入力|終了|対象の配置に到達|配置不達|未決|
|---|---:|---:|---:|---:|
|20分上限の初回|92|20|72|4|
|再試行分を反映|96|24|72|0|

通常検査の時間切れ65件をこの4式だけの回答で補完した扱いにはしない．

## 元記録での照合

元記録の親を `R`，実行物を `B`，未使用の出力先を `D` とする．第101・102回のモデルと元の台帳に固定している．原記録はXEONの `~/tbv-v42-355564a/run/stage113/`．

~~~sh
set -eu
A=experiments/provenance/v113
mkdir "$D"
for part in base jobs revision long; do
    n=8
    if [ "$part" = revision ]; then n=4; fi
    if [ "$part" = long ]; then n=36; fi
    for arg in '' --audit; do
        python3 "$A/cli113.py" "$B" "$R" "$D" "$part" --workers "$n" --pin cd8538269eb299ba6f36e4cc26bf6f30ce420c96a9294fd21514ec647bf01119 $arg
    done
done
python3 "$A/score.py" "$D"
~~~

時間延長用の `retry.py` は時間情報を含む初回の4件を識別している．そのため別の実験での再実行用ではなく，初回台帳の監査用である．
