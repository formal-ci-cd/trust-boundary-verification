# ディレクトリを再保存するとき，最後に読むファイルを遡れるか

ビルドコマンドの予測が不要になる範囲を小例で調べた．例えば，生成 → Artifact保存 → 展開 → Cache保存 → 復元 → 読取り，の順に進む例を作る．途中のパスが全てディレクトリで，最後の読取りで初めてファイル名が分かる場合を含む．

修正前は，末端で読む名前が再保存するjobに伝わらず，そのファイルの状態変数が作られないことがあった．[変換処理](../../../src/compiler/snapshots.rs)では，取得先から見た相対名と次の保存ルートを使って，追跡すべきパスを中継元に伝える．この操作で増えるのは観測用の変数や候補である．実際に存在するかは，先行処理が実行され，対象が生成され，条件に合う保存・復元が選ばれたかを状態遷移上で決める．

|検査|修正前|修正後|残る制約|
|---|---:|---:|---|
|保存から末端での由来付き読取りまでの期待一式，140入力|一致48，不一致8，未表現84|一致126，不一致0，未表現14|別名取得14入力は個別の由来述語を作れない|
|取得先と再保存元の階層等，80入力|同一ルートの修正後で配置62一致|配置80一致，個別由来59一致|個別由来21未表現．配置を期待した39入力は39一致|
|未知生成と4通りの具体的な生成の比較，52系列|未測定|260入力で両方式が期待一致．52系列で配置集合が等しい|2ファイルの有無と共有フラグ．内容や生成物全体の同一性は含まない|

別名14入力は，保存した状態で次の取得を試みる経路が存在し，モデル内のどの共有物も転送されないことを別のBDD照会で確認した．未表現の14を一致に移していない．2ファイルでは必ず転送できる別ファイルを加え，2対象とも無い状態と，前提自体が成立しない状態を区別した．複数初期状態のいずれかからの到達には不変条件の反例を使う．

第7回の更新版で単体1,000入力を再変換した結果と比べ，今回の修正で観測対象のSMVが変わった入力は0件．合成入力で示した改善を実標本での改善数に足していない．[設計と変更履歴](plan.md)，[生ログ再集計](results.json)，[集合比較](sets-results.json)，[単体標本差分](changes.json)を参照．

## 再現

リポジトリ直下，Python 3.12以降，NuSMV 2.7.0．各版を同じ設定の cargo build --locked でビルドし，B0，B1，B2 に a7f18a9，4000d09，31393fa の workflow-smv の絶対パスを指定する．受信元の観測を有効にした実験用の入力である．生成したYAMLは実行しない．

```sh
set -eu
P=experiments/provenance/v8
D=$(mktemp -d)
python3 "$P/cases.py" "$D/simple"
python3 "$P/verify.py" "$B0" "$D/simple/design.json" "$D/before"
python3 "$P/verify.py" "$B1" "$D/simple/design.json" "$D/after"
python3 "$P/verify.py" "$B2" "$D/simple/design.json" "$D/final"
python3 "$P/no_transfer.py" "$D/after" "$D/simple/design.json" "$D/none"
python3 "$P/no_transfer.py" "$D/final" "$D/simple/design.json" "$D/none-final"
python3 "$P/layouts.py" "$D/layouts"
python3 "$P/layout_check.py" "$B1" "$D/layouts/design.json" "$D/layout0"
python3 "$P/layout_check.py" "$B2" "$D/layouts/design.json" "$D/layout1"
python3 "$P/audit.py" "$D"
cmp "$P/results.json" "$D/audit.json"
python3 "$P/sets.py" "$D/sets"
python3 "$P/sets_check.py" control "$D/sets/design.json" "$D/control" "$B2"
python3 "$P/sets_check.py" prepare "$D/sets/design.json" "$D/powers" "$B2"
for kind in bdd sat; do
  python3 "$P/../v6/run_batch.py" "$D/powers/$kind" --workers 2 --timeout 600
done
python3 "$P/sets_check.py" finish "$D/sets/design.json" "$D/powers"
```

集合比較の実測はLinuxのXEONで行った．手元で再検査する場合は，summary.json の cases，families，design を比較する．実行時間は同一性の判定に使わない．
