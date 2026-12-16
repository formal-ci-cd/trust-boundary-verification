# 単独のファイルを再保存するときの修正

## なぜ分かったか

[第14回の再ビルド](../v14/replication.json)で，単体1,000入力の比較に差はなかったが，合成288組では第6回と第8回で138組のSMVの内容が異なっていた．NuSMVの回答に差はなく，回答だけを比べていたら見つからなかった．

最初に store/item.txt を作り，store をCacheに保存する．次のjobで復元し，store/item.txt だけをArtifactとして保存する．最後に，そのArtifactをtargetに取得して target/item.txt を読む．

* 末端から相対名を求めると item.txt になる．ところが再保存時の指定 store/item.txt をディレクトリとみなすと，store/item.txt/item.txt という余分な変数を用意してしまう．最長では item.txt が3回重なっていた．
* [修正](../../../src/compiler/snapshots.rs)では，初期在庫と既に名前の分かるファイルを先に順方向に伝える．その結果，特定の保存操作の対象ルートそのものがファイルと分かれば，それをディレクトリとして遡らない．新たな名前が必要になったときだけ，順方向の計算をやり直す．実行の成否とファイルの存在は引き続きSMVで検査する．
* [恒久テスト](../../../tests/regression/relay_cases.rs)では，単独のファイルの場合と，実際に同名のディレクトリとファイルが入れ子になっている場合の両方を試した．前者で余分な子が消え，後者では子を消さず，どちらでも意図したファイルを受信できる．

## [結果](delta.json)

|比較の単位|結果|
|---|---|
|第6回の288組|第8回でSMVに差が出ていた138組のうち24組は保存メンバーにも差があった．修正後は基準版と左右のSMV・対応表，自己合成後のSMV，全9命題の回答が全組一致した|
|第8回の中継140・配置80入力|SMVの差なし．再検査で由来の期待126一致・14未表現，配置80一致|
|2ファイルの260入力|両方式のモデルと照会に差がなく，第8回の記録を利用|
|単体1,000入力|変換結果と計時以外の分類，観測付きの模型，個別受信のバッチにも差なし|
|第10回の1,466入力|2段の全組合せ1,250入力でSMVの差なし．残る216組で72組の自己合成SMVが変わったため全件を再検査し，[全入力・各9命題で両方式とも回答不変](permissions.json)|

ファイル名とディレクトリ名が実行に応じて切り替わる一般の場合の証明は行っていない．一次の比較対象と修正前の版を区別した[計画](plan.md)も参照．

## 再検査

第14回までのオフライン検査用の出力を保存した環境で実施する．以下のDは生成場所がまだ空の場合とする．第6回の出力をV，第8回をH，第10回をT，現行の実行物の絶対パスをBとして実行する．

```sh
set -eu
E=experiments/provenance
D=outputs/provenance-v15
mkdir -p "$D/rebuilt"
python3 "$E/v6/design.py" "$D/rebuilt/relay"
python3 "$E/v6/study.py" "$B" "$D/rebuilt/relay/design.json" "$D/rebuilt/first" full
python3 "$E/v6/cohorts.py" "$B" "$V" "$D/rebuilt/bench" full
python3 "$E/v11/members.py" prepare "$B" "$V" "$D/rebuilt" "$D/observed"
python3 "$E/v8/verify.py" "$B" "$H/simple/design.json" "$D/main140"
python3 "$E/v8/no_transfer.py" "$D/main140" "$H/simple/design.json" "$D/none"
python3 "$E/v8/layout_check.py" "$B" "$H/layouts/design.json" "$D/layout"
python3 "$E/v8/sets_check.py" prepare "$H/sets/design.json" "$D/sets" "$B"
python3 "$E/v10/compare_modes.py" "$B" "$T/design" "$D/modes" prepare
python3 "$E/v15/verify_delta.py" outputs
for method in bdd sat; do
  python3 "$E/v6/run_batch.py" "$D/modes/$method" --timeout 2400 --workers 2
done
python3 "$E/v10/compare_modes.py" "$B" "$T/design" "$D/modes" finish
python3 "$E/v15/compare_answers.py" "$T/all" "$D/modes"
cmp "$D/modes/results.json" "$E/v10/results.json"
```
