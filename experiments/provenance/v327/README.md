# 第327回　NuSMVの回答から保存時点の違いを読む

**通常の全件検査で，保存直後と任意の保存状態を区別する集計を追加した．** 例は[使い方](../../../docs/usage.md#保存直後に結果が確定したか)．`--classify-completions` で変換したモデルを対象に，回答を取得した後で各式の否定を戻す．検証器はNuSMVを使用する．

## JSONの読み方

`completions` の中に，生成時の設定に応じたキーがある．`boundary_outcome_saved` は未信頼の保存物が存在し受信側が全て待機中の状態での違反，`boundary_outcome_sent` は加えて生成側完了を要求する．`pr_outcome` と `denied_outcome` はそれぞれいずれかの候補の復元と，指定世代から特定位置への復元を対象にする．

|項目|意味|
|---|---|
|reachable|対象時点に至る実行がある|
|on_entry / anywhere|進入直後 / 対象時点のどこかに，各分類に該当する状態が一つでもある|
|yes_required_on_completion / no_required_on_completion|全ての到達可能な対象状態から終了でき，終了時の結果がどの状態からでもあり / なしに限られる|
|may_lose_completion|そこから終端に進めない状態に至る経路がある|
|may_run_forever|終了せずに続く経路がある．待機を無限に続ける経路を含む|

各分類はonly_yes（終了時はありだけ），only_no（終了時はなしだけ），branch（同じ状態から両方の終端），stuck（どちらへも進めない）．異なる状態があると，各フラグは同時に真となり得る．

reachableが偽か，終了不能な対象状態が一つでもあれば，二つのrequired項目をnullにする．通常の検査が失敗した場合，対応表がない場合，回答や式が不整合な場合等には集計を付けない．`completed-with-unknown-coverage` で得られた集計の意味もそのモデル内に限る．単独式や安全性だけの検査には集計を付けない．

## 確認

[第320回](../v320/README.md)の既定・削除成功限定の960設定ずつを，Rust版b93ed16の通常の公開CLIで検査した．[事前の期待](../v320/plan.md)に対する集計の差と，[第322回](../v322/README.md)の元の権限差26回答との差は，1,920試行全てで0．事前固定は実験用SMVの書換えが必要なため除いた．集計だけの指紋検査と全工程の再実行を分ける．

```sh
p=experiments/provenance/v327/replay327.py
python3 -B "$p"
python3 -B "$p" "$NEW" "$B"
python3 -B "$p" "$NEW" "$B" --audit
```

1行目の代入後，最初の実行は[集計値](summary.json)と登録内容の確認．下の2回はNEWを未作成の出力先，Bを実行物として検査し，入力・呼出し・ログ・回答を照合する．`--pack "$NEW/results.json"` は回答別の照合に加えて保存済み実行物とログ由来の指紋まで一致する場合に限り通る．
