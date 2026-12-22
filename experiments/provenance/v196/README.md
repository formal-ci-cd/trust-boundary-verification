# 第196回　2本目を自由に探索して，具体的な実行まで再現できたか

**分岐が成立する25対のうち12対で，保存直後までの状態が同じ2本を確認した．** 判定と説明を区別する．[計画](plan.md) ／ [短い群](short.json) ／ [長い群](long.json)

CTLで保存直後の状態から異なる2世代に進めるかを検査した．肯定された入力では，COIで得た部分反例をSATで補完し，その先頭部分を固定した2本目を作った．保存後は取消し禁止と反対側の世代の受信を要求し，その他の選択は検査器に任せた．この系列では各jobの開始と各stepを合計した遷移数を使った．この長さで全てのYAMLの反例をカバーできるとは仮定しない．

|区分|入力|分岐がある|1本目を再生|2本とも再生|2本目が600秒超過|
|---|---:|---:|---:|---:|---:|
|追加0〜144step|45|15|15|12|3|
|追加168〜252step|30|10|10|0|10|

分岐の判定は75対で予測と一致した．13件は2本目の経路補完だけの時間切れで，CTLによる復元不達ではない．各試行のアーカイブで `alt.json` のtimeoutを確認した．短い群は第189回，長い群は第201回の検査入力を使用．この試行は陽性を予測した入力だけでXMLを出力するため，予測と違う陽性の説明には対応しない．[第197回](../v197/README.md)ではジョブ選択の固定，[第199回](../v199/README.md)では別の部分反例の利用を調べた．

## 再現

~~~sh
V=experiments/provenance/v196
B="$PWD/target/release/workflow-smv"
for a in '' --audit; do
  python3 -B "$V/replay196.py" outputs/repeat189/short outputs/repeat196-short "$B" short $a
  python3 -B "$V/replay196.py" outputs/repeat201/long outputs/repeat196-long "$B" long $a
done
python3 -B experiments/provenance/v199/compare.py
~~~

[異常系](negative.py)では両実行が同一，接頭部の改変，状態変数の欠落，部分割当ての改変，再実行失敗，遷移数違いを拒否した．予備例の再生成には次を使う．

~~~sh
D=outputs/repeat196-pilot
mkdir "$D"
S=experiments/provenance/v189/scaling189.py
python3 -B "$S" "$D/base" 0,6 --freeze
python3 -B "$S" "$D/base" 0,6 --pin f8ca83c56de62c514435289f9663e6e5fbb1a84b6eb1e710ddb5c404bda8c9a0 --binary "$B"
python3 -B "$V/replay196.py" "$D/base" "$D/replay" "$B" pilot
python3 -B "$V/negative.py" "$D"
~~~
