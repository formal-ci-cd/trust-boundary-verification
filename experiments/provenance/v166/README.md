# 第166回　保存済みでも受信側の依存関係だけで復元の可否が変わるか

**依存関係の辺を1本変えただけで，保存済みの同じ成果物を復元できる場合とできない場合に分かれた．** 復元先は別のWorkflowであり，保存側と受信側の状態を分けて追う．第165回の再集計には含めない．[計画と根拠](plan.md) ／ [初回120件](initial.json) ／ [追試144件](ancestors.json)

## 1．どちらの失敗を条件にしたか

保存後に生成側が成功又は失敗する．受信側では受信ジョブの直前に別のジョブがあり，そのジョブも成功，失敗，スキップのいずれかになる．生成側の結論に関する条件と，受信側の先行ジョブに関する条件を独立に変えた．

|受信側の状態条件|条件数|復元の期待|復元の実測|書込み権限付き|
|---|---:|---:|---:|---:|
|状態関数なし|24|4|4|2|
|success()|24|4|4|2|
|always()|24|12|12|6|
|failure()|24|4|4|2|
|!cancelled()|24|12|12|6|

全120件で起点と保存が成立した．復元は36件，不達84件．[GitHubの状態検査関数](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#status-check-functions)に基づき，状態関数を指定しない条件に既定の成功条件を適用した．取消しを除外した試験であり，always()と!cancelled()を一般に同値とは言えない．

## 2．直前のジョブを見るだけで十分か

追試では受信側の先行ジョブgateと受信ジョブreceiveの間にbridgeを入れた．h025とh029では上流runが成功し，gateは失敗する．receiveの条件は上流の成功と受信側のfailure()の両方．変えたのはbridgeに対するgateの依存指定だけである．

|条件|受信側の依存関係|bridge|復元|
|---|---|---|---|
|h025|gate → bridge → receive|スキップ|到達|
|h029|gateは独立，bridge → receive|成功|不達|

[GitHubの説明](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#failure)では，ジョブのfailure()は依存関係をたどった先の失敗を含む．h025ではgateがreceiveの祖先だが，h029では祖先に含まれない．受信側の全ジョブの失敗を一律に用いると区別できない．

144件の全てで対象が保存され，復元32件，不達112件，書込み権限付き復元16件．直前のbridgeの失敗だけを数えた場合は8件見逃し，受信側の全ての失敗を数えた場合は8件過剰．通常CTLと後向きBDDはいずれも事前の期待と一致した．この2つの比較方法は限定した仮想の判定規則であり，既存ツールの判定結果ではない．

## 3．解釈上の限界と再現

期待と入力を各回の検査前に固定した．[初回](scenarios.py)は手で定めた許可表とローカルの一時ZIPを使い，許可された場合だけ展開先の内容を確かめた．[追試](ancestors.py)では失敗したジョブ集合と依存先集合が交わるかを参照にした．いずれも同じ研究者による設計で，実サービス上で実行された事実を検証していない．上流と受信側のYAMLの版，初期在庫，操作の成否，取消しの扱いは固定している．実行前に保存された期待に不整合があれば，そのまま不一致として記録する．

~~~sh
ulimit -s 49152
V=experiments/provenance/v166
D=outputs/repeat166
B=target/release/workflow-smv
python3 -B "$V/scenarios.py" "$D"
python3 -B "$V/trial.py" "$D" "$D/first" "$B"
python3 -B "$V/trial.py" "$D" "$D/first" "$B" --audit
python3 -B "$V/ancestors.py" "$D/chain"
python3 -B "$V/trial.py" "$D/chain" "$D/second" "$B" --chain
python3 -B "$V/trial.py" "$D/chain" "$D/second" "$B" --chain --audit
~~~
