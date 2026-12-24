# 第380回　成功の確認に，直接の依存先だけを使うか祖先も使うか

[第377回](../v377/README.md)の追加考察を受けた感度分析．[公式のneeds](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idneeds)は，失敗やスキップが依存の連鎖に伝わることを説明する．[needsコンテキスト](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#needs-context)には明示した直接の依存先だけが含まれる．[状態関数](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#status-check-functions)のfailure()は祖先を対象に含める．コンテキストの可視範囲だけから，暗黙の成功確認が同じ範囲であるとは決められない．

特に X が失敗又はスキップ，Y は X に依存するが always() で成功，Z は Y にだけ依存するときの暗黙の成功判定を区別する．[過去の報告](https://github.com/actions/runner/issues/2205)もあるが，ここでは現在のサービスを再現実行していない．

1. 既存実験の前提である直接の依存先での成功判定を保持する．追加条件 `--require-successful-ancestors` またはシナリオの `require_successful_ancestors` で，jobの暗黙の成功判定と明示的なsuccess()を，依存関係を遡って現れる全jobの成功に替える．有効時は対応表に記録する．
2. jobの起動待ち，needsの直接参照，failure()，always()，stepの成功，別runの状態は変えない．許容したjobの失敗が外部に成功として伝わる仮定は両条件でそろえる．
3. 失敗・スキップ・許容・手動で直接依存先を増やした対照と，YAMLの表記を変えず設定を切り替えた対照を照合する．既存の第375回は従来の実行物のまま保存する．
4. 第375回の全条件について，先行関係の推移閉包をneedsとして明記した場合との関係を独立計算する．直接のneedsを読む式を含まない合成例では，状態に新しい観測を増やさないため，祖先モードとこの明示変形は一致するはずである．一般のYAMLに冗長な辺を追加する変換は行わない．
