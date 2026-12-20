# 第107回　全域性確認を省くだけでよいか

[第102回](../v102/README.md)の96モデルから，全取得・保存を有効にしたものと無効にしたものを選び，長さ3通り，権限を与える側2通りを掛けた12モデルを調べた．[計画](plan.md) ・ [実測](summary.json)

|上限20分の対話実行|終了|時間切れ|最後に開始が確認できた命令|
|---|---:|---:|---|
|全域性確認あり|4|8|check_fsm|
|全域性確認を省略|4|8|check_ctlspec|

同じ8モデルで時間切れになった．全域性確認の有無だけでは差を説明できなかった．命令の前後に置いた印による判定であり，前の命令の経過時間は含まれる．通常の一括実行が必ず同じ位置で止まったとは言えない．

第102回の保存先を `S`，未使用の出力先を `D` とする．XEONの原記録は `~/tbv-v42-355564a/run/stage107/`．

~~~sh
set -eu
A=experiments/provenance/v107
mkdir "$D"
for mode in full skip; do
    for arg in '' --audit; do python3 "$A/phases.py" "$S" "$D" "$mode" $arg; done
done
python3 "$A/score.py" "$D"
~~~
