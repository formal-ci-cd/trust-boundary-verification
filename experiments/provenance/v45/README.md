# 第45回　未知処理の依存を寄与ごとにまとめる

`--opaque-flow per-edge --group-opaque-edges` に限り，SMVで未知の処理の入力と出力の依存をまとめる．[事前計画](plan.md)・[独立の論証](../v45-review/README.md)・[有限の全列挙](../v45-review/truth.json)・[32例の比較](controls.json)

読取りが許され，存在し，実際に選択された入力に限って，(共有由来，そのうち未信頼，指定した起点の由来) の寄与を考える．1出力に同じ寄与を重ねても論理和は変わらない．同じ遷移で同じ寄与を持つ入力のうち，少なくとも一つからその出力へ依存があったかを1ビットにまとめる．逆向きには有効な入力の中で代表を一つ選べる．有効な入力がないクラスの選択は出力に影響しない．この議論は状態の各成分に同じ依存ビットを用い，遷移ごとに入力を自由に選べる場合に限る．

nパスで起点追跡ありなら依存入力数は n² から 5n，なしなら 2n．nが小さければ増える場合もある．個々の辺の選択や選択数，確率，辺ごとの説明は保持しない．タグ用の式を構成するとき，クラス所属条件を一緒に置換しないよう，クラスの定義を最後に生成する．

第19回の合成32例で，通常版とまとめた版を各10命題，SATと後向きBDDで検査した．各方式・各表現で73件到達，247件不達，期待との差0件．実行時間が改善するかは別に測る．

~~~sh
set -eu
V=experiments/provenance
cargo build --release --offline --locked
B=target/release/workflow-smv
D=$(mktemp -d)
python3 "$V/v45-review/check.py"
for f in '' --audit;do python3 "$V/v45/controls.py" "$B" "$D/grid" $f;done
for f in '' --audit;do python3 "$V/v45/scale.py" "$B" "$D/scale" --mini --limit 60 $f;done
~~~
