# 第410回　検査する式を絞り，復元の反例を残す

**全式検査と3問指定で，544設定の1,632回答が一致した．** 復元が可能な設定は544，権限差を伴う復元は329，保存直後から違反の有無が分かれる設定は64．いずれも[元の合成例](../v396/README.md)の予測と一致した．同じ入力の再測定であり，実OSSの検出率は分からない．

## 使い方

以下は[小さな実演例](../../../examples/receipt-dependencies/README.md)での指定．BINは変換器の絶対パス，WORKは新規のディレクトリ名．NuSMV 2.7.0をPATHに置く．

```sh
set -eu
mkdir "$WORK"
p=examples/receipt-dependencies
"$BIN" compile "$p/free.yml" "$p/reader.yml" --scenario "$p/settings.json" --output "$WORK/free.smv"
"$BIN" verify "$WORK/free.smv" --log "$WORK/selected.log" --job-order --monolithic \
  --property no_pr_object_restored \
  --property no_pr_artifact_boundary \
  --property no_boundary_outcome_saved_entry_branch
```

生成済みのSMVと対応表が必要．元の全ての式名と宣言を照合してから，指定された式だけを検査する．初期状態と全域性の確認，反例出力は維持する．対応していない公平性制約や無名の式があれば停止する．未指定時は従来どおり全問を検査する．

指定時のJSONでは selected_properties から式名と式本体を対応付ける．結果は properties の expression で突き合わせる．この例の3式は全て禁止式で，false のときに該当経路が存在する．部分検査には全問の終了分類を付けない．初期Cacheを空とした診断により，この実験の完了時の分類は completed-with-unknown-coverage．

## 反例の確認

復元と権限差のある復元について，それぞれの偽回答に対応する計873本を各方式で確認した．同じ反例の中で，対応表から求めた保存stepが成功し，この世代が消えずに残り，受信側の取得stepが成功した遷移で，その世代の復元履歴と配置先ファイルの存在・共有・未信頼が同時に成立した．権限差の反例では受け取ったjobのcontentsがwrite．送信側は読取りの外部forkで固定．記録した世代・送受信位置・権限・保存と復元の遷移番号は両方式で全て同じだった．反例全体の一意性を主張しない．

|指標|全問|3問|
|---|---:|---:|
|時間の中央値（秒）|0.455|0.229|
|延べ回答数|23,072|1,632|
|復元2問で照合した反例数|873|873|

時間比（全問／3問）の中央値は1.984．全問を先にした273設定では1.982，3問を先にした271設定では1.985．いずれも各1回のCLI内部の秒数で，変数順の準備と反例出力を含む．式数が違うので，同じ計算が倍速になったという意味はない．分岐は別のCTL式で判定し，1本の反例から二つの終了先を推測していない．[復元の失敗も許す場合](../v411/README.md)は違反しない終了の内訳に注意する．

## 再計算

[計画](plan.md) ／ [先行7件](pilot.json) ／ [残り537件](rest.json)．変換器は f87cb8b．初回の実行物照合で未設定の識別値を検出し，NuSMV起動前に停止した．値を設定し，先行から実行した．保存した表は反例の要点と指紋を持つ．反例の全遷移を照合し直すには新しい作業先で再実行する．

```sh
set -eu
p=experiments/provenance/v410
python3 -B "$p/test410.py"
python3 -B "$p/select410.py"
# 再測定時のみ，WORKを別の新規ディレクトリ名に設定する
mkdir "$WORK"
for g in pilot rest; do
  python3 -B "$p/select410.py" "$WORK" "$BIN" "$g"
  python3 -B "$p/select410.py" "$WORK" "$BIN" "$g" --audit
done
```
