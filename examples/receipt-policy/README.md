# 同じ名前で保存されたとき，どの世代が届いたのか

**受信先reportへ，Bが保存したcardを渡してはいけないとする．Cからの報告は許可する．** これは例として置いた規則である．

Rustのrelease版とNuSMV 2.7.0を用意し，リポジトリ直下から実行する．YAMLにある処理は実行しない．

```sh
python3 -B examples/receipt-policy/show.py target/release/workflow-smv
```

|Bの上書き|調べる経路|指定元で保存|指定先へ復元|全体で何らかの復元|
|---|---|---|---|---|
|なし|B → report|可|不可|可|
|なし|C → report|可|可|可|
|あり|B → report|可|可|可|
|あり|C → report|可|可|可|

[上書きなし](source.yml)と[上書きあり](replace.yml)の違いはBの `overwrite` の1行だけ．Aの保存は無効である．BとCは同名で保存し，Cは上書きできる．[受信側](reader.yml)は上流の成功時にreport，失敗時にreviewが受け取る．

1. Bが上書きできない場合，Cが先ならBが失敗しreportは動かない．Bが先で後続のCが成功すれば，reportはCの世代を受け取る．Bの保存とreportの受信が一つの実行で起きても，Bの世代はreportに届かない．
2. Bの上書きを許すと，Cの保存後にBが置き換えて成功する順序も可能になる．この実行ではBからreportへの復元が成立する．

## 1経路だけ確かめる場合

```sh
B="$PWD/target/release/workflow-smv"
D=$(mktemp -d)
cd examples/receipt-policy
"$B" compile source.yml reader.yml --scenario settings.json --output "$D/pair.smv"
"$B" verify "$D/pair.smv" --ctl-decision no_denied_artifact_restored --ctl-forward --log "$D/check.log" --timeout 60
```

[設定](settings.json)では `trace_run_pair` の0が生成側，1が受信側．`denied_artifact_route` は送信jobとstep ID，受信jobとstep ID，保存名の5項目である．指定した受渡しを禁止する式 `AG !denied_artifact_restored` は，この設定では `formula_value: true` になる．`replace.yml` に替えて別の出力先で実行すると `false` になる．単独判定は反例を出さない．経路も確認するには新しいログ名で `verify "$D/pair.smv" --dynamic-reordering --log "$D/all.log"` を使う．

通常操作成功，候補選択必須，外部取消しなし，削除と作成を一括とした有限モデルである．初期Cache在庫を閉じているため `completed-with-unknown-coverage` の診断が残る．判定は指定した規則のもとでの復元まで．内容の実行や実サービスで許される順序までは確認していない．[規模を変えた測定](../../experiments/provenance/v255/README.md)
