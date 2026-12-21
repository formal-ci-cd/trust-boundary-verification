# 第175回　「復元できる実行が一つでもあるか」の読み方

複数の初期状態があるときに，NuSMVが EF p を偽と答えたことから「pには到達できない」と判断するのは誤りである．[計画](plan.md) ／ [再検査](initial.py) ／ [集計](results.json)

|モデル全体に対する回答|初期状態の読み方|単独のEF照会196件|
|---|---|---:|
|EF p が真，AG ¬p が偽|どの初期状態からも，それぞれpに到達する実行がある|108|
|EF p が偽，AG ¬p が偽|一部の初期状態からのみ到達できる|6|
|EF p が偽，AG ¬p が真|どの初期状態からも到達しない|82|

初期集合が空でなく全域性が成立する今回のモデルで，少なくとも一つの実行でpに到達できることは，AG ¬pに反例があることから確認できる．検査器が返した真偽をモデルの外で反転する．モデルの中で ¬AG ¬p と書くと EF p と等価になり，この違いを区別できない．

## 今回間違えたテスト

第172回を恒久テストに移す途中，最初の試作でEFを用い，自由なhead名がtopicのケースとそれ以外のケースをそれぞれ独立に選べると考えた．head名が初期状態ごとに固定されるため，両者ともEFだけでは偽になった．[修正したテスト](../../../tests/regression/member_receipts.rs)では両方の式を検査し，初期状態の違いを明示した．本体のP2は従来からAG否定の反例を調べており，この取り違えによる変更はない．

キャプチャした追加照会239件のうち単独EFは196件．残る43件はAG 40件と複合式3件で，比較の対象外とした．「一部からのみ」の6件は，今回のhead名に関する対照5件と，[既存のrelayの対照](../../../tests/regression/relay_cases.rs)1件だった．後者も複数初期状態の違いを明示していた．対象外の照会全ての意図が正しいと確認したわけではない．[以前の最小対照](../../../tests/regression/ctl_initial_state_controls.rs)も参照．

## 再現

新しいディレクトリで対象のテストを実行して追加照会のSMVを保存する．内容のハッシュの多重集合を固定しており，時刻と実行順序に依存しない．生成器が変更された場合は同じコホートかを先に確認する．

~~~sh
V=experiments/provenance/v175
D=outputs/repeat175
mkdir -p "$D/capture"
SMV_TEST_OUTPUT="$PWD/$D/capture" cargo test --test regression --offline --locked -- \
  --test-threads=4 opaque_reads:: upload_presence:: relay_cases:: provenance_v3:: member_receipts::input_assumption_can_remove
python3 -B "$V/initial.py" "$D/capture" "$D/paired"
python3 -B "$V/initial.py" "$D/capture" "$D/paired" --audit
~~~
