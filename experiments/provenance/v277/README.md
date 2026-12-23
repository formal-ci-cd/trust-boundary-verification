# 2名分の判定票を用意する

[進め方と適用範囲](protocol.md)．リポジトリ直下から，存在しない出力先を指定する．

```sh
V=experiments/provenance/v277
D=outputs/receipt-review-new
python3 -B "$V/check277.py"
python3 -B "$V/packet277.py" prepare "$D"
python3 -B "$V/packet277.py" audit "$D"
```

A，Bは同じ20問で順番だけ異なる．各部に説明と空のCSVがある．原本を複製し，第1部から別々に記入する．空の原本の検査に `audit` を使う．回答ファイルには使用しない．

```sh
python3 -B "$V/packet277.py" compare "$A1" "$A2" "$B1" "$B2"
```

A1，A2は1人目の第1部，第2部の記入済みCSV．B1，B2は2人目のもの．いずれも同一ファイルを使い回さない．入力内容や理由を自動採点せず，回答形式と論理的な矛盾の一部を確認してから項目別の一致を表示する．「記載なし」は提示された規則文に関する確定回答になり得るが，復元可能かつ規則記載なしの事例は違反の有無を保留する．回答者の独立性は機械的には確認できない．
