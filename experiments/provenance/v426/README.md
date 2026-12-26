# 第426回　保存地点に進めない場合と，保存したのに届かない場合

**受信の可能性を調べる前に，送信側が保存できるかを確認する．** --classify-receipts で生成したSMVの全問検査が完了すると，結果JSONに deliveries が追加される．

## 1．読み方

保存箇所に対応する世代を対応表のobjectsから選ぶ．次の例は object_0 を使う．

|結果JSONの項目|意味|
|---|---|
|deliveries.object_0.saved.reachable|当該世代を保存し，受信側がまだ待機中の状態に到達できる|
|deliveries.object_0.sent.reachable|送信終了時にもその世代が残った状態に到達できる|
|各時点の from_entry|進入直後からどの終了に進めるか．起点自体に到達できない場合はnull|
|各時点の both_from_same_initial|同じ初期状態から権限差あり・なしの両方の復元が可能．初期点の比較を指定し，起点に到達できるときだけ表示|

from_entry 内の gain，plain，missing は，それぞれ「権限差ありの復元」「権限差のない復元」「未復元」で終了できるかを示す．双方の終了が個別に可能でも，同じ進入直後から両方に進めるとは限らない．これを問う項目が both_received，gain_missing，plain_missing と three．stuck は終了への経路がない進入点が存在するかを指す．

**起点に進めないときのnullと，検査対象自体の欠落を区別する．** 部分照会，未完了，式や回答が欠落した場合などは deliveries 自体を付けない．モデルが対応していない処理の有無はstatusと診断から別に確認する．

## 2．実測

[単一世代64設定](../v412/README.md)，[同名上書き48設定](../v413/README.md)，[初期点の共有432設定](../v419/README.md)を再変換した．送受信YAMLの組は88種類．設定と追加の観測指定を含め544モデル，592世代．

|起点|到達可|到達不可でnull|到達できたうち未復元で終了可能|
|---|---:|---:|---:|
|保存済み|576|16|496|
|送信終了時も保存済み|560|32|464|

生成SMVと対応表のSHA-256は全544設定で以前と一致した．NuSMVによる各回答を突き合わせ，JSONに表示された極性，省略，分岐を照合した．先行30設定の部分照会では全件で集約を省いた．同様の件数の[第410回](../v410/README.md)は異なる集合である．

## 3．再現

[計画](plan.md) ／ [先行](pilot.json) ／ [残り](rest.json)．Rust d698be0，NuSMV 2.7.0．保存分の再集計は最初のPythonコマンドまで．新規の作業先WORKと固定実行物BINがあれば，全回答からの集約を再検査できる．

```sh
set -eu
p=experiments/provenance/v426
python3 -B "$p/review426.py"
mkdir "$WORK"
for g in pilot rest; do
  python3 -B "$p/review426.py" "$WORK" "$BIN" "$g"
  python3 -B "$p/review426.py" "$WORK" "$BIN" "$g" --audit
done
```
