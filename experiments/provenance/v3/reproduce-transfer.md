# 保存・受信の検査を再現する

[集計の読み方](transfer-checks.md) ｜ [入力の準備](reproduce.md) ｜ [計画](consistency-plan.md)

## 記録済みの結果の検査

リポジトリ直下で次の順に実行する．前半はGitに含めた対照とローカルのNuSMV 2.7.0だけで実行できる．後半は実験時のSMV・ログなどを必要とする．公開先に第三者のYAML・SMV・トレースや外部の実行ファイルは含めていない．

~~~bash
set -eu
export PYTHONDONTWRITEBYTECODE=1
S=experiments/provenance/v3
W=outputs/provenance-v3
for name in test_consistency test_receipt test_review test_v3
do
  python3 "$S/$name.py"
done
T=$(mktemp -d)
python3 "$S/composition.py" "$T/rule"

for name in consistency_audit consistency_followup receipt_audit final_retries order_certificate trace_replay
do
  python3 "$S/$name.py" "$W"
done
~~~

再集計は入力ハッシュ，照会，解答とログのSHAを照合する．公表値には保存用アーカイブのSHAや時間があるので，再計測ではこれらが異なる．再集計を通すために旧ログは変更しない．

## 新規に計測する場合

[前段](reproduce.md)で準備した作業先WとV，実行物B，スクリプトのあるSを使う．元の保存の検査ではbe5d606の実行物，保存物受信の検査では2d3d845を使用した．後者で保存，具体名の受信，保存物単位の受信をすべて再生成し，3組でそれぞれモデル・命令・順番のSHA一覧と記録の一致を確認した．同じ版で構造集計の元となった観測表も再現した．

~~~bash
python3 "$S/consistency.py" "$B" "$V" "$W" "$W/invariants"
python3 "$S/induction.py" "$W/invariants" "$W/strength"
python3 "$S/receipt.py" "$B" "$V" "$W" "$W/receipt3"
python3 "$S/objects.py" "$B" "$V" "$W" "$W/whole"
python3 "$S/scope.py" "$B" "$V" "$W" "$W/scope2"
~~~

XEON側は作業ディレクトリ直下にNuSMV-2.7.0-linux64と[実行スクリプト](consistency-xeon.sh)を準備する．Linux版の実行物とDockerイメージはハッシュ固定．作業用ディレクトリを毎回新規作成し，ネットワークなしで検査する．自分で作ったハッシュ確認済みの入力アーカイブだけを使う．以下はoriginalの例．残りも表に従いTRIALとLIMITおよび入力を変更する．コンテナ単位の資源制限と同時実行数はマシンに合わせて設定する．

~~~bash
TRIAL=original LIMIT=90 PARALLEL=4 sh consistency-xeon.sh < invariants/input.tar.gz
~~~

|TRIAL|入力ディレクトリ|再現用の上限秒|入力数|traces.tgzの手元でのファイル名|
|---|---|---:|---:|---|
|original|invariants|90|107|save-traces.tgz|
|inductive|strength|90|107|strength-traces.tgz|
|activation|activation|600|11|activation-traces.tgz|
|short|shorter|600|2|short-traces.tgz|
|receipt|receipt3|600|5|receipt-traces.tgz|
|objects|whole|600|37|whole-traces.tgz|

receiptの5件には元のログに時間切れがなく，実測最長は128秒である．表の600秒は再試行用の設定値．上限は1入力のプロセス全体に適用する．各試行の保存先にあるtraces.tgzを表示されたSHAと照合し，W直下で表の名前にする．[証明延長](induction-retry.sh)はstrength/input.tar.gz，[スタック変更](order-retry.sh)はwhole/input.tar.gzを別途標準入力に渡し，それぞれの作業先で `tar czf - stats commands solver.log` の出力をW直下のinduction-retry.tgz，order-retry.tgzにする．

追加の計測には，先に取得した結果から選んだ入力が必要．以下は選択条件が同じ場合のみ実行できる．測定の違いで集合・反例・時間切れが変化したときは，新規実験として扱う．

~~~bash
# original，inductive の検査後
python3 "$S/consistency_audit.py" "$W" "$W/combine"
python3 "$S/activation.py" "$W" "$W/activation"
# activation，証明延長の検査後
python3 "$S/consistency_followup.py" "$W" "$W/followup"
python3 "$S/activation.py" "$W" "$W/shorter" --short
# receipt，objects の検査後
python3 "$S/receipt_audit.py" "$W" "$W/receipts-audit"
python3 "$S/trace_replay.py" "$W" "$W/replayed.json"
~~~

保存済みのアーカイブとの比較を必須にした検査器は，元の実験の再監査用である．再計測では経過時間やtarの時刻まで固定できないため，保存された元の集計から独立して，各試行の解答と未決を比較する．

### 深さ64での受信例の探索

この試行は元の37件・5件の入力と証明結果および未決の集合が固定済みの場合にだけ適用する．1回目の集計のSHAが異なる再測定は別試行とする．

~~~bash
python3 "$S/receipt_extension.py" prepare "$W" "$W/deep-receipt2"
# XEONで TRIAL=deep LIMIT=600 PARALLEL=4 CPUS=5 MEMORY=70g を指定し，
# deep-receipt2/input.tar.gz を consistency-xeon.sh の標準入力に渡す．
# 出力の traces.tgz は W 直下の deep-traces.tgz とする．
python3 "$S/receipt_extension.py" audit "$W"
~~~

保存物の13照会とメンバーの1照会を区別するため，後者の試行番号に1000を加算した．[追加検査](receipt-additional.json)は従来の回答との合計に同一入力を二重に加算しない．

## 版の照合と標本の重複

手元の実験で最終版の実行物を `$W/objects` とした．`$W/rebuild-final` の下に，前段のaccepted，call-only，confirmed.json，final-set，final-sat，補足のpins.json，およびこのページのinvariants，receipt3，whole，scope2を再生成した．VとWは元の資料を読むための変数とし，各コマンド末尾の出力先だけを新規のディレクトリにした．sat.pyの入力には再生成したfinal-setを指定した．

~~~bash
V=outputs/provenance-v2
python3 "$S/verify_final.py" "$W" "$W/rebuild-final"
python3 "$S/denominators.py" "$V" "$W" outputs/provenance-study-v1/selection.json
~~~

集計は[版の照合](compatibility.json)と[標本の重複](denominators.json)にある．再生成側の比較ではログのハッシュそのものを照合条件から外し，SMV・照会のハッシュと回答を比較した．アーカイブ済み22入力版は，旧結果との一致・不一致の比較表を再現した．
