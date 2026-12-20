# 第99回　取得を両方許す場合，どちらも許さない場合を加えた追試

受信側2 jobの長さを変え，保存するか，取得するか，どちらの受信jobに書込み権限を与えるかを独立に動かした．[計画](plan.md) ・ [結果](summary.json)

|検査の段階|到達|不達|未決|
|---|---:|---:|---:|
|SAT帰納法，深さ12|0|48|48|
|補助命題・状態列再生を追加|24|72|0|
|全変数の後向きBDD|24|72|0|
|変数削減ありの後向きBDD|24|72|0|

権限不問なら42件で復元された．そのうち24件は書込み権限のある受信jobが復元できた．書込みができる側の条件を固定して他方の保存・取得だけを変えると，24組すべてで権限付きの判定は不変だった．第97回の主張を，未知の長さの組合せに対して確認した．検査方法はこの4 jobの形に依存する．

第92回の実行物を `B`，未使用の出力先を `D` とする．原記録はXEONの `~/tbv-v42-355564a/run/stage99/`．

~~~sh
set -eu
A=experiments/provenance/v99
python3 "$A/predict.py" "$B" "$D" freeze
for stage in models combined bdd coi; do
    n=12
    if [ "$stage" = combined ]; then n=8; fi
    if [ "$stage" = bdd ]; then n=16; fi
    for arg in '' --audit; do
        python3 "$A/predict.py" "$B" "$D" "$stage" --pin 8055d307ad85c28e607c4105f47f33e6480f8af1882462664aaa5830d04f5760 --workers "$n" $arg
    done
done
python3 "$A/score.py" "$D"
~~~
