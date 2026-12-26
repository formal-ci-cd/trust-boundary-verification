# 第412回　保存世代ごとに「権限差のない復元」と「復元なし」を分ける

**同じ保存直後から，権限差のある復元と，権限差が生じない復元の両方へ進めるか**を，変換器が生成した式だけで検査できるようにした．対象は別run間のArtifact．受信後の内容利用は問わない．

[全問を検査したときの世代別JSONの読み方](../v426/README.md)も参照．

## 1．実行方法

[reportを1回だけ保存する例](../../../examples/receipt-dependencies/free.yml)で，対象名reportの保存箇所を対応表から選ぶ．NuSMV 2.7.0とリリース版の変換器を使い，BINに実行物のパス，WORKに未作成の作業先を指定する．

```sh
set -eu
mkdir "$WORK"
p=examples/receipt-dependencies
"$BIN" compile "$p/free.yml" "$p/reader.yml" --scenario "$p/settings.json" \
  --classify-receipts --output "$WORK/free.smv"
object=$(python3 -c 'import sys,json; [o]=[o for o in json.load(open(sys.argv[1]))["objects"] if o["name"]=="report"]; print(o["id"])' "$WORK/free.smv.map.json")
"$BIN" verify "$WORK/free.smv" --job-order --monolithic --log "$WORK/check.log" \
  --property no_pr_artifact_boundary \
  --property "no_delivery_${object}_saved_entry_both_received" \
  --property "no_delivery_${object}_sent_entry_both_received"
```

最初の式は従来の主判定で，全候補のいずれかを保存元にないcontents書込み権限で受け取る実行を禁止する．残りは選択した世代を調べる．いずれも禁止式のため，該当する実行・分岐が存在するとfalseになる．object番号は各モデル内で保存元job・stepと照合する．

## 2．状態と式

[追加した定義](../../../src/compiler/delivery.rs)は同一世代の受信履歴に限る．両runの終了時点で，権限差が一度でもあればgain，復元はしたが権限差が一度もなければplain，復元しなければmissingとする．読取りと書込みの両方の受信者が一つの経路で復元した場合，権限が増える受渡しが含まれればgainに分類する．同じ状態から異なる二つの終了へ進めることとは区別する．

- savedは当該世代が外部PR由来で保存され，全受信jobがまだ待機中．sentはさらに全送信jobが終了済み．送信途中の上書きで消えた旧世代はsavedを満たしてもsentを満たさない場合がある．
- 各時点の到達，進入直後から各終了へ進む3式，二つの終了へそれぞれ進める3式，三つ全てに進める1式，終了可能な経路がない進入点の1式．合計は1世代につき9式×2時点．例えば両方の復元を問う式は次の形になる．

```text
AG !(!saved & EX ((saved & EF gain) & EF plain))
```

一つのEXの内側で二つのEFを評価する．保存した直後の状態を共有するため，独立に二つの到達性を検査して後から結合する方法とは答えが異なることがある．

## 3．評価

[第411回](../v411/README.md)の64設定を使用した．同じ入力でCLI指定とシナリオの classify_receipts を比較し，全件でSMVと対応表がそれぞれ一致した．追加の定義・式を取り除いたSMVは変更前のまま．新規1,152回答が期待に一致．[照合処理](verify412.py)では第411回の受信先と権限，復元失敗の可否から期待を組み立て，一部は当該設定の仮定から導出した．全ての式に独立した外部正解があるわけではない．

|同じ進入直後からの終了|保存直後|送信終了直後|
|---|---:|---:|
|権限差ありの復元が可能|35|35|
|権限差のない復元が可能|35|35|
|復元しない終了が可能|32|32|
|権限差あり・なしの復元がそれぞれ可能|4|0|
|上記に加え復元なしの終了も可能|4|0|

各行は設定数で重複あり．両時点とも全64設定で到達可能．終了への経路がない進入点は0件だが，全ての経路が必ず終了するとは言えない．

## 4．再現

[計画](plan.md) ／ [先行](pilot.json) ／ [残り](rest.json)．Rust d161587．保存した結果を再集計するには1行目の変数設定と2行目を実行する．再測定には新しいWORKを使用する．

```sh
p=experiments/provenance/v412
python3 -B "$p/verify412.py"
set -eu
mkdir "$WORK"
for g in pilot rest; do
  python3 -B "$p/verify412.py" "$WORK" "$BIN" "$g"
  python3 -B "$p/verify412.py" "$WORK" "$BIN" "$g" --audit
done
```
