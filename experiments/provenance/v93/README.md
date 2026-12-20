# 第93回　長い入力でも外部PRからの配置を区別できるか

[事前計画](plan.md) ・ [集計](summary.json)

2 jobの合成108入力を作り，外部PR由来を要求する主式と，受信側のcontents書込みも要求する主式を検査した．**配置までは確認できても，外部PR由来を確認できない反例候補が36件あった．** いずれも同じリポジトリのPRを想定した対照だった．

|方法|到達|不達|未決|
|---|---:|---:|---:|
|深さ8のSAT帰納法|6|126|84|
|上記に状態列の再生を追加|54|126|36|
|さらに[第94回](../v94/README.md)の補助式を追加|54|162|0|
|別途，全変数の後向きBDD|54|162|0|

再生した84列はすべて元のSMV上で有効な配置の例だった．このうち主式の対象が成立したのは48列である．最長で257遷移を再生した．一般の配置が可能なことだけで外部PRに関する不変条件の反例にしてはいけない．補助式は予備試験の観察後に追加したので，初回の未決と区別した．最長のBDD実測は2,948.103秒．通常のCTL検査の全域性・他の性質はここでは対象外である．

## 再実行

第92回の実行物を `B`，未使用の出力先を `D` とする．XEONの原記録は `~/tbv-v42-355564a/run/stage93/`．

~~~sh
set -eu
A=experiments/provenance/v93
python3 "$A/longpr.py" "$B" "$D" freeze
for stage in models combined bdd; do
    n=12
    if [ "$stage" = combined ]; then n=8; fi
    for arg in '' --audit; do
        python3 "$A/longpr.py" "$B" "$D" "$stage" --pin 424c724eb5f45fa9a4787d189c8812b3a9451b14936e585bd10eee67c183d8bf --workers "$n" $arg
    done
done
for arg in '' --audit; do
    python3 experiments/provenance/v94/lemma.py "$D" "$D-lemma" $arg
done
python3 "$A/score.py" "$D" "$D-lemma"
~~~
