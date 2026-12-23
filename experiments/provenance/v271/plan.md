# 第271回　受信したという判定の前提を点検する

独立レビューで挙がった5項目を，架空の固定名Artifactを1つ渡す小さい合成入力で確認する．各条件で，変換，初期状態の存在，受信stepの実行結果，実際の復元，指定先での書込み権限の有無を分ける．入力を実行せず，検査対象は生成した有限モデルのみ．初期状態の矛盾による空集合と，検査式を構成できないものを不達と数えない．

|入力条件|実行前に求めること|
|---|---|
|生成側のheadがtopic，workflow_runの上流headをmainに固定|候補1本でも2本でも両立しない組合せの判定を出さない．固定しない場合や一致する場合を対照にする|
|認証付き取得にrepositoryを指定|既定の `github.repository` は同一リポジトリ．それ以外で同一性を証明できないときは指定受渡しを未判定にする．別名や未知の式を同一とみなさない|
|受信側がpushとworkflow_runの両方を持つ|push時にはworkflow_runの上流からの取得成功を仮定しない．実際に認証済みの上流候補を必要とする固定名の取得で，成功なのに受信履歴なしという組合せが現在可能かを調べる．一覧取得で該当数0件の成功とは区別する|
|起動元リストの一部だけを入力|入力内にある候補について検査を続ける場合も，入力外の候補を検査したとは読めない診断が必要|
|権限省略，明示読取り，明示書込み|リポジトリ既定がrestrictedならactions権限なし，permissiveならactions読取りとcontents書込みあり．明示権限では省略したscopeに既定を継承しない．明示読取りだけならcontents書込みはない|

## 参照した範囲

[workflow_runと起動元](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run) と [受信側のイベント文脈](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#github-context)を確認した．ここでいう受信側headは，この研究のシナリオで上流のbranchに付ける制約であり，受信run自体の既定branchと区別する．GitHubがこの実験と同じ入力形式で条件を受け付けるわけではない．

[download-artifactの固定版の入力定義](https://github.com/actions/download-artifact/blob/d3f86a106a0bac45b974a628896c90dbdf5c8093/action.yml)と[呼出し処理](https://github.com/actions/download-artifact/blob/d3f86a106a0bac45b974a628896c90dbdf5c8093/src/download-artifact.ts#L48-L60)を確認した．認証付き取得はリポジトリとrunを指定する．イベントにIDがない場合のサービスの応答内容を断定しない．

[リポジトリ既定権限](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository#configuring-the-default-github_token-permissions)と[権限計算](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions)による．restrictedのcontentsとpackagesへの読取りをactionsへの読取りに一般化しない．

34試行の入力表のSHA-256は `1c09caa1126c94fe93a6f513bed0e1674fc954249626ccc70a4e956baa589ece`．対照間で同じ入力を再利用している．各照会は診断・初期集合を確認し，受信stepの成功・失敗は実行全体の成功とは分けて評価する．
