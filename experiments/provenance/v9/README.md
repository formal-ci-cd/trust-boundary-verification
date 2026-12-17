# 実行順を限定して見つけた経路を，元のSMVで再生する

第6回で用いた同一の単体入力について，モデル検査で一度でも保存や受信に至ることを確かめる．候補が複数あっても，1件のYAMLで一度でもいずれかの候補が成立すれば1件とする．[対象と探索順](plan.md)・[実行順を限定した検査の集計](restricted.json)．

|単体標本|対象|候補あり|第1候補で成立|再探索で新たに成立したYAML|成立例あり|この方法で未確認|
|---|---|---:|---:|---:|---:|---:|
|開発用|保存|111|102|4|106|5|
|開発用|受信|46|43|0|43|3|
|確認用|保存|134|125|2|127|7|
|確認用|受信|46|42|1|43|3|

この表には，実行順を制限しない第6回の照会結果をまだ足していない．確認用の受信で追加の成立例が4経路あったが，いずれも同じ入力なので増分は1件．対象は保存物単位．受信があっても個別のファイル名や利用を判断できるとは限らない．

## 成立例の採用方法

1. 最初に非終端の実行位置数の合計が少ない候補を選ぶ．該当するjobとその先行jobだけを優先順に実行する．失敗や取消を自由に選べた実行の一部を調べる．元の検査命題は残す．
2. その条件では成立しない式を簡略化し，簡略化した部分の根拠を別に照合する．NuSMVの有界探索で保存又は受信に達した場合は，実行者，受信前の保存物，保存元の成功と由来を調べる．受信を観測した組に限り，実際に受信した保存物が予定した候補と必ず同じとは仮定しない．
3. 先頭から最初に対象が成立した状態までの，全ての固定値，状態変数と遷移入力をXMLにする．変更されなかった値を復元する．元の観測付きSMVのハッシュを確認し，簡略化・実行順制限のない状態で，NuSMV の execute_traces -e sat により完全な経路として受理されるか検査する．初期状態・入力・末尾の状態を意図的に1点変更した6対照は全て拒否された．
4. 合計322経路，5,561遷移を再生できた．この結果は，元の模型でもその経路が成立する証拠になる．経路を見つけられなかったときに不達とは言えない．同じNuSMVを使っており，検査器の実装自体や実環境との対応を独立に保証しない．

## 再検査

Bは第6回のバイナリ，Vは第6回の生成先．第5回の小例も使用する．実測はLinux版NuSMV 2.7.0．ローカル再検査はメモリの余裕を確認し，並列数を調整すること．未確定になった第1候補が異なると再探索の対象も異なる．

```sh
set -eu
P=experiments/provenance/v9
D=$(mktemp -d)
python3 "$P/witnesses.py" controls "$D/control"
python3 "$P/replay.py" controls "$D/replay-control" "$D/control"
for g in dev confirm; do
  python3 "$P/witnesses.py" prepare "$B" "$V" "$D/trial" "$g"
  for k in save object; do
    python3 "$P/../v6/run_batch.py" "$D/trial/$g/$k" --timeout 9000
    python3 "$P/witnesses.py" finish "$V" "$D/trial" "$g" "$k"
  done
  python3 "$P/second.py" "$B" "$V" "$D" "$g" prepare
  python3 "$P/../v6/run_batch.py" "$D/second/$g" --timeout 7200
  python3 "$P/second.py" "$B" "$V" "$D" "$g" finish
  python3 "$P/replay.py" prepare "$V" "$D" "$g" original
  python3 "$P/../v6/run_batch.py" "$D/original/$g" --timeout 16800
  python3 "$P/replay.py" finish "$V" "$D" "$g" original
done
python3 "$P/combine.py" restricted "$V" "$D" "$D/restricted.json"
python3 "$P/combine.py" combined "$V" "$D" "$D/combined.json"
```

[第6回の直接検査と組み合わせた結果](combined.json)では，開発用と確認用の保存候補245件全てで成立例を確認した．受信候補92件は86件で成立，2件で不達，4件が未決となり，[第12回](../v12/README.md)で残り4件を再検査した．ここまでは第6回の模型である．第7回の追加対応後は保存の分母が1件増える．
