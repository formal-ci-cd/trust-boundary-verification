# 階層展開を止めた未宣言定数を修正し，同じ標本を再測定する

**第541回の初回結果を凍結した後，評価用302組のうち，SMVは生成されたが階層展開に失敗した5組を調べた．** 今回はこの結果を見てから修正したため，以後の数値は同じ入力に対する再検査である．

[修正前の整理](plan.md) ／ [対応表](results.json) ／ [検算](audit548.py) ／ [回帰検査](../../../tests/regression/scheduling.rs)

## 1．未宣言定数

PRなどで github.event.action を求めるとき，活動種別が none の場合は空文字に読み替える式を生成していた．PRだけが宣言されると活動種別の値域に none が存在せず，定数を別途宣言しなければ階層展開で失敗する．4組がこの条件だった．もう1組では，後続の workflow_run で completed という比較対象が宣言されていなかった．

代入できる値を増やさず，既存の定数登録処理を通して比較対象を利用できるようにした．5組でSMVの3行目に比較定数が一つずつ増え，残りのバイトは一致した．先に展開できた357組（88＋269）は全てSMVが同じだった．completed以外の時点での後続起動が表現できるようになったとは扱わない．

2つの合成テストは修正前に両方失敗し，修正後に両方成功．PRがopenedに限定される場合に空文字と別のactivityが成立せず，後続がrequestedまたはin_progressのみであればcompletedとして扱わないことを検査した．

## 2．何組が回復したか

|評価用302組での条件|SMV生成|階層展開|送信の保存と受信の取得を両方表現|
|---|---:|---:|---:|
|[第541回](../v541/README.md)の修正前|274|269|200|
|第541回の最初の評価|274|269|205|
|定数宣言を修正|274|274|209|
|さらに不足していた同版の定義を補完|278|278|212|

5組のうち4組では両操作を表現した．改善用標本と片側の本文も重ならない299組では，定数宣言の修正で両操作が203組から207組に増えた．

評価後に行った補完では，参照不足だった6組に，同一コミットから取得した10本のローカル再利用定義を補った．4組が階層展開まで進んだ．残る2組は参照を補った先で別の変換拒否が生じた．補完後の302組の内訳は，両操作あり212，保存のみ10，取得のみ4，両操作とも未表現52，変換拒否24．拒否はmatrix 14，未定義参照5，外部再利用定義3，その他2．未取得の実行時出力や外部の可変参照を仮定で埋めていない．

## 3．一般標本

主入力1,000件を実行物 0c3ca9c3 で再変換した．971件が階層展開でき，既知のArtifact操作位置を全て表現できたものは221 / 272，既知825位置中675位置に対応した．修正前の[第536回](../v536/README.md)と件数は一致．同じ971件中969件のSMVはバイト一致し，残り2件で差があった．差のある箇所には未列挙対象・除外入力を表す変数があった．判定の等価性まで確認していない．

## 4．再現

```sh
python3 -B experiments/provenance/v548/audit548.py
cargo test --locked --test regression activity_literals
```

原本を用いる場合は第541回の環境から続ける．B は修正後の実行物，PREV は第536回の一般標本の作業先．recover548だけが固定コミットの資料を取得する．一般標本の roots-result.json は第532回の集計処理で生成する．

```sh
V=experiments/provenance
python3 -B "$V/v541/measure541.py" "$W" "$OLD" "$B" "$W/final402"
python3 -B "$V/v541/measure541.py" "$W" "$OLD" "$B" "$W/final100" v2
python3 -B "$V/v548/recover548.py" "$W" "$OLD" "$B" "$W/extra"
for flag in '' --audit; do
  python3 -B "$V/v153/roots153.py" "$B" outputs/provenance-v71/dataset outputs/provenance-v76/inputs.csv "$W/roots" $flag
done
python3 -B - "$W" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0,'experiments/provenance/v532')
from audit532 import coverage,save
w=Path(sys.argv[1])
save(w/'roots-result.json',coverage(Path('outputs/provenance-v71/dataset'),w/'roots'))
PY
python3 -B "$V/v548/audit548.py" "$W" "$PREV"
```
