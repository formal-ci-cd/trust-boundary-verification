# 第82回　長いモデルの単一深さでの反例探索

[第80回](../v80/README.md)の合成174条件で，受信までの距離を予測し，NuSMVでループなしの有限長探索を行った．保存側の開始，生成，保存，受信側の開始，対象の配置に5遷移を数え，追加stepをNとした．変数の削減は行っていない．

|対象|深さ|反例あり|この深さで反例なし|時間切れ|
|---|---|---:|---:|---:|
|到達を期待した58条件|N+5|40|0|18|
|同じ58条件|N+4|0|39|19|
|不達を期待した116条件|N+5|0|116|0|

[計画](plan.md) ・ [集計値](summary.json) ・ [検査](distance.py)

N+5で得た40例は，いずれも予測した時点で初めて配置履歴が立った．N+4では回答のある39件で配置を観測しなかった．この実験だけからすべての最短距離を証明したとはいえない．不達の判定には第80回の検査を用いる．[第83回](../v83/README.md)では具体的な実行順を与え，元モデルでの再生を追加した．

XEONの保存先は `~/tbv-v42-355564a/run/stage82/`．第80回のSMV，対応表，設計表をハッシュ照合する．Python 3.11，NuSMV 2.7.0．

~~~sh
V=experiments/provenance/v82
S=/out/stage80/final
B=/build/release/workflow-smv
D=/out/replay82
mkdir "$D"
for phase in pilot hit short miss; do
    limit=900
    if test "$phase" = miss; then limit=600; fi
    for arg in '' --audit; do
        python3 "$V/distance.py" "$B" "$S" "$D" "$phase" --limit "$limit" $arg
    done
done
python3 "$V/report82.py" "$D" "$S"
~~~
