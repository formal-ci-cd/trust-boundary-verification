# 第197回　同じジョブ順に限定した場合の反例再生

**分岐のある25対のうち22対で2本の実行を再生した．** [計画](plan.md) ／ [短い群](short.json) ／ [長い群](long.json)

[第196回](../v196/README.md)から，2本目の保存後の各遷移で実行ジョブの番号を1本目と同じにするように変更した．どの入力でもトレースを要求し，分岐しない場合も検査器のメッセージと突き合わせる．

- 144step追加までの15対は全て再生できた．第196回で時間切れだった3対の2本目を，それぞれ21.3秒，67.6秒，52.2秒で補完し，元のSMV上で検査した．
- 168step以上追加した10対のうち7対で再生できた．240追加の受信側と252追加の両方は，2本目の補完で600秒を超えた．分岐の判定は全75対で予測と一致した．

この手順では保存後に実行順が分かれる例を取り出せない．[第199回](../v199/README.md)ではその制約を外した．

~~~sh
V=experiments/provenance/v196
B="$PWD/target/release/workflow-smv"
for a in '' --audit; do
  python3 -B "$V/replay196.py" outputs/repeat189/short outputs/repeat197-short "$B" short --same-actors $a
  python3 -B "$V/replay196.py" outputs/repeat201/long outputs/repeat197-long "$B" long --same-actors $a
done
python3 -B experiments/provenance/v199/compare.py
~~~
