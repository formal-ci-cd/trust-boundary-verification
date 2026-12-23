# 第258回　受信側の待つ名前が違う場合，元の入力だけで何が答えられるか

第256回で未判定だった第186回04の元の2ファイルを変更せず再検査する．旧期待は指定世代の保存が可，復元と書込み権限付き復元が不可．公式の[workflow_run](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)の起動元指定と，[download-artifact v4の入力定義](https://github.com/actions/download-artifact/blob/v4/action.yml)のrun-idを区別する．対象は固定名，指定した認証付き取得，固定したYAMLの有限モデルに限る．

1. 元のPrepareとReceiveの2本だけで，規則を付けると変換は停止し，保存元の名前と起動元リストが異なる旨の診断が出るはずである．同じ入力を通常の保存物観測で変換し，Prepareの指定世代の未信頼な保存をNuSMVで問う．この保存単独の予測は可．対応する復元変数がないときは復元について何も断定しない．
2. 別の対照として，もう一つの上流Anotherを明示する．Prepareを複製し，名前だけ変える．受信側はPrepareのみ，Anotherのみ，両方の3条件，生成側の記載順は各2条件．元の受信側YAMLはAnotherのみの場合．各上流に同名の成果物があるときに，受信先での実際の復元元をたどる．
3. 上流2本の6設定で保存可能はそれぞれ6．Prepareからの復元候補があるのはPrepare単独と両方の計4設定．Anotherも同様．両方を待つ場合は，どちらかに固定された起動元と違う世代の復元は両方向とも不達と予測する．一致する方向が実際に到達し，前提が成立することも要求する．照会の不在と不達は区別する．
4. 対照を増やしても元の04のYAML対に対する復元の未判定は置き換えない．
