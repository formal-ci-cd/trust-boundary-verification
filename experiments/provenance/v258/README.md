# 第258回　未判定の1件を保存と復元に分ける

[元の04](../v186/cases.json)では生成側がPrepare，受信側が完了を待つのはAnotherである．受信側が指定するrun IDは起動元のものである．[GitHubのworkflow_runの説明](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)と[download-artifact v4の入力定義](https://github.com/actions/download-artifact/blob/v4/action.yml)を参照．

## 元の20対で判定した範囲

[第256回](../v256/README.md)では04の規則付き変換が止まった．今回は同じ2ファイルのまま，規則を外して保存物を観測し，SMVに照会を追加した．外部PRの起点，Prepareの対象保存物の存在，その未信頼性が同じ状態で成立し，保存stepも反例で確認した．受信変数を作れないことと，生成側の保存が成立するかどうかは別の問題だった．

|問い|期待 可／不可|実測 可／不可／未判定|
|---|---:|---:|
|対象世代の保存|18／2|18／2／0|
|指定箇所への復元|11／9|11／8／1|
|同じ場所での書込み権限付き復元|8／12|8／11／1|

最初の行のみ，第256回の19件と今回の追加1件を統合した．04では `external-workflow-run` の診断が残る．元の入力外のAnotherの在庫は不明であり，Prepareからの復元を問う変数も存在しない．規則指定時に `workflow-run-name-mismatch` と両者の名前を表示するようにした．検査器で不達を確認した件数には加算しない．

## 上流を明示した対照6設定

Prepareと同じ処理のAnotherを別途置く．両者に同名の保存物がある．上流の宣言順を逆にした場合も，復元時に選択したスロットは起動元に対応した．

|受信側が待つ上流|Prepareからの復元|Anotherからの復元|
|---|---|---|
|Prepare|可|照会なし|
|Another|照会なし|可|
|両方|可|可|

両方を候補とした2設定では起動元が選ばれた状態自体を確認した．各設定で2方向，合計4問で選択した起動元と異なる世代の復元が不達だった．どの問いにも前提となる起動元と，そこからの正常な復元が存在する．これは上流を追加した仮想例であり，元の04への回答には含めない．

[事前計画](plan.md) ／ [照会と反例の検査](upstream258.py) ／ [個別回答](results.json)

```sh
python3 -B upstream258.py
python3 -B upstream258.py "$NEW" "$BINARY"
python3 -B upstream258.py "$NEW" "$BINARY" --audit
```
