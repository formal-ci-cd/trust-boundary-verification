# 第385回　Composite内部で一つの失敗を許容する場合

[第384回の構造集計](../v384/plan.md)を受け，内部step自身のBooleanのcontinue-on-errorを扱う．[公式メタデータ](https://docs.github.com/en/actions/reference/workflows-and-actions/metadata-syntax#runsstepscontinue-on-error)にあり，[CompositeActionHandler](https://github.com/actions/runner/blob/main/src/Runner.Worker/Handlers/CompositeActionHandler.cs)は生の成否と許容後の結果を区別する．

1. 固定のtrue/falseを内部run，内部の通常Actionにそのまま渡す．省略は従来どおり．動的指定，null，呼出し元でComposite全体を許容する形は別の処理を要するため拒否する．
2. 空入力でerrorになるUpload，warnで空のまま終わるUpload，通常成功の3通りを置き，後続のreportが保存されるかを検査する．失敗を許容しても空の対象は保存されない．生の失敗をifで参照でき，許容後の結論は成功する．
3. 同じ保存を通常のstep，1階層，2階層，ローカル定義の仮定を含む形で比較する．内部呼出し自体の許容に拡張しない．
4. 固定した主入力での変換位置と，原本を個別に追加した場合の展開可否を区別して再測定する．合成の受信結果と実例への適用率を混ぜない．
