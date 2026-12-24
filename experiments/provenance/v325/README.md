# 第325回　展開の前後で意味が変わるか

**変換を拒否すべき13入力で，解釈系が違っても局所変数からmatrixが生成され，成果物を保存できる経路が現れた．** 生成stepに適用する解釈系を確認するようにした結果，13入力を拒否し，残る161入力は全て保存記録が一致した．

[事前規則](plan.md) ／ [合成入力](panel325.py) ／ [照合](check325.py) ／ [修正前](record.json) ／ [修正後](after.json)

## 1．原因と修正

[第317回](../v317/README.md)では，次のように局所変数を経由してJSONを発行する場合を扱った．

```yaml
- id: choose
  shell: bash
  run: |
    ROWS='["blue"]'
    echo "pick=$ROWS" >> "$GITHUB_OUTPUT"
```

上記の解釈系だけをPythonに変えても，修正前は同じ保存物に到達した．[既存のShell解析](../../../src/shell.rs)は，中途の命令が失敗したときに後続が動くかを検査する．代入と末尾の出力だけの場合には，後続命令がないためfail-fastが不明でも受理する．この仕組みだけでは，代入と変数展開の構文を解釈できるかは決まらない．

[実効Shellの決定](../../../src/parser.rs)では生成step，生成jobのdefaults，そのworkflowのdefaults，生成側のrunner OSの順で解釈系を選ぶ．[matrixの局所変数規則](../../../src/parser/matrix.rs)を適用できるのは，明示のbash・sh，あるいは既定のLinux・macOSとした．[公式のShell仕様](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepsshell)に照らし，Windows既定と明示bashを区別した．未知のテンプレートには同じ構文を一律に仮定しない．

## 2．同じ174入力での比較

|合成対照|設定|修正前|修正後|
|---|---:|---|---|
|Composite呼出し，内部ID改名，直接記述|72|位置・名前の期待に全て一致|同じ|
|出力の記号化・不透明な処理の比較|36|候補なし30，仮定付き到達6|同じ|
|Composite内の参照範囲外とmatrixの入力不備|24|24件拒否|同じ|
|matrixの条件分岐と再代入|22|到達する名前は全て期待どおり|同じ|
|生成側の解釈系と既定値|20|20件で保存可|7件で保存可，13件拒否|

- 2回の呼出しを有効・無効にし，出力が未発行のときと発行されたとき，内部の条件が省略・成功・スキップの場合を組み合わせた．24群で直接記述と2種類の内部IDを比較した．名前の候補だけで判断せず，保存元の位置ごとの存在変数をNuSMVで調べた．
- 記号化は18群で直接記述とCompositeを比較した．出力を単独で指定し，名前が列挙できない場合等の30件は `NoModeledSharedObject` があり，不達として採点していない．6件は前後に固定文字を含み，生成元・外部処理に関する仮定が付く．両群を合計した42群の内部で，SMVと診断コード集合，保存判定に差はなかった．
- 13件はcmd，pwsh，Python，任意のテンプレートの4種類をstep・job・workflowの3位置で指定した12件と，Windows既定1件．旧版でも `step-key`，`runtime-matrix` 等の留保はあった．修正後は保存不可と判定せず，変換段階で未対応として拒否する．

## 3．再現と限界

リポジトリ直下で上の2行を実行すると，入力と期待の登録，保存した2版の集計が検算できる．再測定にはLinux，Python 3.12，NuSMV 2.7.0を使う．各版の実行物をB，版ごとに未作成の出力先をNEWとする．

```sh
python3 -B experiments/provenance/v325/panel325.py
python3 -B experiments/provenance/v325/check325.py
python3 -B experiments/provenance/v325/check325.py "$NEW" "$B"
python3 -B experiments/provenance/v325/check325.py "$NEW" "$B" --audit
```

実行物2本はc7f600fと，そのソースに今回のsrc/parser.rs・src/parser/matrix.rsの変更だけを重ねてビルドしたもの．実行物とNuSMVは[照合処理](check325.py)で指紋を固定した．再ビルドで指紋が異なる場合，この記録との同一性を主張できない．初回はJSONのキー順序と例外の列挙順が異なり，保存後の再集計時に比較が停止した．登録した順序で読み直し，期待と保存済みの回答は一切変更しなかった．

[追加の回帰テスト](../../../tests/regression/input_matrix_cases.rs)は解釈系の優先順14設定について `set -e` 記述の有無を切り替えた．最初の13件の観測後に作成した28条件であり，独立標本には加算しない．XEONで関連76テスト，clippyが通過した．

```sh
cargo test --offline --locked --test regression -- matrix composite:: restore_content_rci_probes:: input_matrix_cases:: --test-threads=4
cargo clippy --offline --locked --all-targets -- -D warnings
```

この変更は局所変数を経由するmatrixだけに適用した．直接文字列を出力するものや他のShell命令の解釈全体の保証ではない．現実のOSS，実際のWorkflow実行，クラウドサービスでの挙動は評価していない．
