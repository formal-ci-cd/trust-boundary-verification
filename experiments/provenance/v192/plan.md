# 第192回　1ステップを一つの遷移として扱う仮定の点検

## 公式の根拠と残る仮定

- [固定版のupload処理](https://github.com/actions/upload-artifact/blob/ea165f8d65b6e75b540449e92b4886f43607fa02/src/upload/upload-artifact.ts#L10-L75) は対象ファイルが見つかった後に，明示した上書きに限り削除を試みる．削除呼出しで例外が出てもそれだけで処理を終えず，新しい保存を試みる．対象0件ならこの部分を通らない．固定版は [対応表](../../../assets/action-references.json) に記載したv4のrevisionを参照した．
- [v4の説明](https://github.com/actions/upload-artifact/blob/v4/README.md#not-uploading-to-the-same-artifact)では複数jobから同一名への追加保存はサポートされない．削除の失敗は，そのままstepの失敗を意味しない．モデルで旧版が残り，その後の同名保存が衝突する場合に失敗とする．
- [GitHubのworkflow_run](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)で上流の完了と，その結論を参照する受信jobの実行条件を区別する．[stepsのcontext](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#steps-context)で失敗後の継続を扱う前後の値を区別する．[取得側のv4の説明](https://github.com/actions/download-artifact/blob/v4/README.md#download-artifacts-from-other-workflow-runs-or-repositories)を踏まえ，取得に必要な権限と対象runを明示する．
- ここからサーバ側の排他制御，例外時に旧版が残ること，競合順，失敗頻度は導けない．以下は仮に処理の間に別jobの操作が入る場合に，抽象化の影響を調べる感度試験．実際のサービスにその動作が存在するという検査ではない．

## 比較する二つの有限モデル

第157回の合成2生成job，1受信job，空の初期在庫を使う．上流の各jobは通常の保存か，上書き付きの保存を1回行う．通常処理は成功，取消しなし，空きがあれば作成，同名があれば衝突，指定した受信jobが実行されると対象が存在すれば選択する．

1. 現行の一括遷移．上書きの削除と作成の間に別のjobは進まない．
2. 分離した参照計算．上書きは削除と作成の2ステップ．他方の保存が間に入れる．依存関係は両方の処理が終了してから満たされる．

双方について，削除の成否を選択する場合と，必ず削除する仮定を置いた場合を比較する．これらの影響を交絡させない．同じ入力を使い，順序自由と片方の先行を明示する対照を分ける．

## 事前予測

1. 一括遷移を参照計算で列挙した到達集合は，Rustから出力したSMVでの世代ごとの受信と一致する．
2. 一括は分離の一部のスケジュールなので，分離で可能性が減る方向の変化はない．生成jobの順序が固定なら分離しても変わらない．
3. 自由な削除成否を選べる場合，間に入った他方の保存物を削除せず衝突する結果は，一括遷移でも削除できなかった経路で表現できると予測する．
4. 削除成功固定では差が生じ得る．例として両者上書きで，先に両方の削除が済み，片方だけが作成に成功するスケジュールを許すと，失敗時だけ受信するjobへの経路が増える可能性がある．
5. 比較は受信可能な世代の集合であり，操作の中間状態を観測するCTLの同値性は主張しない．
