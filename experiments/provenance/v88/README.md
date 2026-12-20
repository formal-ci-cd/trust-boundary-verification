# 第88回　上流が失敗しても受信側に届くか

**保存後に別のstepが失敗しても，それまでに保存した物が受信側に届く場合がある．** [workflow_runの公式仕様](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)に合わせ，完了を契機とする受信と成功時に限定した受信を分けた．[事前計画](plan.md) ・ [集計](summary.json)

|媒体と保存時点|条件数|配置に到達|うち上流が失敗終了|うち外部fork由来|うち外部fork由来で受信側にcontents書込みあり|
|---|---:|---:|---:|---:|---:|
|Artifact|480|64|16|32|16|
|Cacheの明示保存|480|32|8|0|0|
|Cacheの終了時保存|480|24|0|0|0|

上流の正常終了または失敗終了を要求した．各内訳は独立の絞込みで，一部は重複する．初期在庫なしで，Cacheが届いたのはmain同士の対照だけだった．保存後の失敗であっても，Cacheの終了時保存の前に失敗終了すれば保存は成立しない．失敗を許容して正常終了する例は失敗終了に含めない．

合成1,440条件に各12式，SATと後向きBDDで各17,280回答が一致し，参照計算との不一致は0件．取消しも許した配置の主式を通常のCTL検査でも照合した．取消しを許した時だけ配置可能になる条件は0件．個別の取消し経路がないことは意味しない．実際のrunnerでは実行していない．

## 再実行

第85回の実行物を `B`，未使用の出力先を `D` とする．XEONの原記録は `~/tbv-v42-355564a/run/stage88/`．

~~~sh
set -eu
A=experiments/provenance/v88
mkdir "$D"
python3 "$A/upstream.py" "$D/plan.json"
for arg in '' --audit; do python3 "$A/probe88.py" "$B" "$D" $arg; done
python3 "$A/report88.py" "$D"
~~~
