# 第344回　同一job内の非同期stepを暗黙に直列にしない

[公式のworkflow構文](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepsbackground)には background，wait，wait-all，cancel と parallel が記載されている．backgroundはrunにもusesにも使え，parallelでは複数のstepを並行に起動して最後に待つ．現在の1jobにつき1個の進行位置で記載順に進める変換について，まずこの構文を識別できているかを確認する．

1. 一つの送信jobで2回の同名保存と別runでの復元を試す．通常の操作成功，ファイル存在，取消しなし，同名上書きなしを仮定．処理は実行せず合成YAMLだけを使う．逐次化が不適切な場合に，後のstepから先に保存できる経路を消してしまわないか，完全な群が落ちないかに注目する．
2. 基準の逐次，backgroundが明示false，直接の非同期，明示の待合せ，取消し，並行群，ローカルComposite呼出しを用意する．未対応の場合は順序を仮定した確定結果を出さない．runの文字列やwith入力に同名の単語があるだけのものは除外しない．
3. 後から表現を広げられるように，未対応のキーと場所を報告する．第340回の例にはこの構文を含めていない．

初回の18入力では，通常のComposite対照にも呼出しidを置いていたため，既存の制限で拒否され採点が止まった．18入力と結果は[初回記録](initial18.json)に残す．元の入力と回答を変えず，idなしの同期・非同期の2対照を追加する．id付き同期呼出しの誤った期待は撤回し，既存の拒否が維持されることを確認する．明示falseではstep-keyの未対応診断だけを外す．
