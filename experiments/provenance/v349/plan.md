# 第349回　jobの失敗とworkflowの失敗を分ける

第348回の指摘を受けた対応．[公式のjob構文](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idcontinue-on-error)では，job単位のcontinue-on-errorが真なら，そのjobの失敗だけを理由にworkflowは失敗しない．[step単位](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#steps-context)では，失敗したstepのoutcomeはfailure，conclusionはsuccessとなり得る．後続runの条件として[生成runの結論](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#running-a-workflow-based-on-the-conclusion-of-another-workflow)を参照する場合，この2つを別に扱う．

- 省略およびfalseでは従来通り．固定のtrueは，job内部の失敗履歴，通常stepのスキップ，jobの失敗終端を残す．同じrunの未許容失敗が1件以上あればrunは失敗する．取消しの優先規則は外さない．matrixの失敗に伴う他のjobの中止も，失敗を許容したjobからは起こさない．初期条件だけで値が決まらない式を無条件に成功扱いしない．
- このモデルでは，別jobから見る依存先の成否に許容を反映する場合を仮定と明示する．実際にneedsから参照する入力については診断を残す．再利用workflowを呼び出すjobの許容，matrix全体をまとめたresultと個別jobの観測は分けて扱う．
- [第三者の報告](https://www.kenmuse.com/blog/how-to-handle-step-and-job-errors-in-github-actions/)には，job失敗を許容してもworkflow全体が失敗と表示される場合の記述がある．今回の違いは公式文書に従う有限モデルと旧実装の差として示す．実サービスで常にその結果になるとは主張しない．
- 第348回の並行同名，逐次同名，並行後の別名，逐次別名の4種類で，各々送信jobの許容を省略・false・true，受信側の権限を01・10にした24設定を新旧版で比較する．送信jobの失敗は全設定で到達する．許容ありの8設定のみ受信先が失敗側から成功側へ変わり，標準ポリシーの主判定が4件ずつ逆方向に変わると予測する．
