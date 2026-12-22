# 第195回　受信候補がなかった04をどう評価するか

**元の2ファイルでも，Prepareの保存には到達した．その保存物の復元は未判定のままにする．** [設計](plan.md) ／ [結果](rows.json) ／ [補足対照の集計](summary.json)

04の受信Workflowが要求する上流名はAnotherである．第187回のrun対による照会は，指定した2入力間に受信候補がなく停止した．今回は元のYAMLを保ち，run対に限定しないモデルで保存ステップの実行も照合した．Prepareは保存可能．受信stepに進む状態も存在したが，入力外のAnotherの実行内容・在庫がないので，その取得成功を具体化できなかった．モデルに外部runの診断が残る．この結果から現実の受信可否は決めない．

追加対照では，別途合成したAnotherを併せて入力した．両生成側が同名のファイルと同名のArtifactを使う．どちらのWorkflowを待つか，それぞれの保存の有無，生成側の入力順を変えると16設定になる．指定した上流に保存がある8設定でのみ受信．うち4設定の受信元はAnotherであり，さらにそのうち2設定ではPrepareも保存可能だった．生成元の区別を落とすと後者2設定を混同し得る．いずれも入力順で判定は変化しなかった．

この16設定は元の04の採点を置き換えない．ここで変えたのは，欠けていた上流の**仮想的な定義**である．

~~~sh
V=experiments/provenance/v195
D=outputs/repeat195
for a in '' --audit; do
  python3 -B "$V/link.py" "$D" target/release/workflow-smv $a
done
cmp "$V/summary.json" "$D/summary.json"
~~~
