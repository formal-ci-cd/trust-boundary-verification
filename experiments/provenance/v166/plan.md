# 第166回　必ず先に保存できる場合の受信条件

第165回で保存後に復元できなかった例は98件だった．追加する小例では入力の存在を仮定せず，外部fork，明示的な固定ファイルの生成，通常操作の成功，取消しなし，保存成立を全条件で揃える．実CIは使用しない．

1. 生成側はArtifactを保存後，成功または失敗で終わる．受信側は別runで，先行ジョブgateが成功，失敗，スキップのいずれか．後続ジョブはgateに依存する．上流runの結論と，今のrunの依存先の状態を混同しない．
2. 後続の条件を，成功の暗黙指定，明示のsuccess()，always()，failure()，!cancelled() の5種にする．それぞれ上流runの成功または失敗を要求し，受信側のcontents読取り・書込みを両方含める．計120条件．受信側の先行ジョブは保存物を取得しない．
3. [GitHubのneedsの規則](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idneeds)，[状態検査関数](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#status-check-functions)，[workflow_run](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)を基に，受信側の許可表を手で定める．取消しを除外したので !cancelled() は常に真．暗黙・明示の成功条件はgateの成功，failure()はgateの失敗だけを許す．上流runの要求した結論も一致すること．
4. 許可される場合は無害な一つのファイルをローカルで保存・復元してバイトと識別子を照合する．参照表とフィクスチャをSMV生成前に固定する．GitHub実機を観測した正解ではない．
5. 不一致は，参照規則，入力生成，モデル，照会，検査ログの順に切り分け，最初の回答を残す．同じモデルで起点と保存，P2，P2w，受信地点を照合する．結果が出なかった行は未判定．

## 追試　祖先の失敗と無関係な失敗

初回120件を採点した後，別の144件を事前に設計した．上流の結論2通り，受信側で先行するgateの結果3通り，bridgeからgateへの依存あり・なし，bridgeの動作3通り，要求する上流の結論2通り，権限2通りの直積．受信ジョブはbridgeに依存し，failure()と上流の結論の一致を同時に要求する．

bridgeは既定条件で成功するかスキップ，またはalways()で成功，またはalways()で失敗．[GitHubの状態検査関数の説明](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#failure)に従い，直接依存するbridgeが失敗した場合と，推移的な先祖であるgateが失敗した場合だけfailure()を真とする．無関係な失敗や別のrunの失敗だけでは成立しない．直前のジョブだけを見た場合と，同一runの全失敗を見た場合の誤りを測る．
