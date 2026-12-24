# 第298回　保存名・取得名とstep出力を対応させる

[事前規則](plan.md) ／ [名前の解析](../../../src/expression.rs) ／ [テスト](../../../tests/regression/symbolic_paths.rs) ／ [別runでの照合](../v302/README.md)

例えば `report-${{ steps.choose.outputs.kind }}.txt` で，出力がA，B，未発行の3通りなら，文字の連結後に両端の空白を除き，候補を作る．この例では `report-A.txt`，`report-B.txt`，`report-.txt` になる．候補に入っただけでは受信できない．生成側・取得側それぞれで，その実行で選ばれた値に合うことが必要である．

先行stepの出力1個と固定文字列を扱う．初回の対照で，引用符付きの既知の出力値が定数として扱われない場合が判明し，[Shell内の定数の認識](../../../src/shell.rs)をそろえた．複数の式や任意のShellの出力を再現するものではない．出力不明時の記号化は `--path-model producer` 等の仮定を明示した場合に限る．[固定標本で増えた8位置](../v299/README.md)は全てこの仮定付きである．

```sh
cargo test --locked --test regression -- composed_name
```
