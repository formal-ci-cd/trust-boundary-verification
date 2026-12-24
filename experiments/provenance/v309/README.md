# 第309回　Composite内部の出力をArtifact名とパスに渡す

[事前規則と対照](plan.md) ／ [変換](../../../src/parser/composite.rs) ／ [合成テスト](../../../tests/regression/composite.rs)

公式UploadとDownloadの `with.name` と `with.path` に，Composite内の先行run stepの出力を1個ずつ指定できるようにした．例えば以下は内部の抜粋である．

```yaml
- id: label
  shell: bash
  run: echo "value=blue" >> "$GITHUB_OUTPUT"
- id: dirs
  shell: bash
  run: |
    mkdir -p store
    echo ready > store/note.txt
    echo "value=store" >> "$GITHUB_OUTPUT"
- uses: actions/upload-artifact@v4
  with:
    name: pkg-${{ steps.label.outputs.value }}
    path: ${{ steps.dirs.outputs.value }}/note.txt
```

## どの値を見るか

定義を読むときに，内部IDを同じ定義内の先行位置に対応付ける．展開時に呼出しの開始位置を足し，該当するrunだけに内部の位置名を割り当てる．同じ名前の出力でも，この例の保存名はlabel，保存対象はdirsを参照する．呼出し側にlabelがあっても参照せず，内部位置名の衝突や直接参照は拒否する．値の選択は既存の[出力と名前の結合](../v298/README.md)および[パスの解決](../../../src/parser/path_inputs.rs)を経て，モデル内で扱う．

## 確認結果

|合成入力|確認したこと|結果|
|---|---|---|
|保存名または取得名を出力で指定，両側を含む8設定|直接記述とのSMVの一致と実際の受信履歴|8設定で一致．受信可6，不可2|
|保存パスまたは取得先を出力で指定，両側を含む3設定|直接記述とのSMVの一致と復元先|3設定で一致．いずれも `/workspace/inbox/note.txt` に到達|
|同じ定義を2回呼出し，外側にも同名IDあり|呼出し条件と内部の判定に使うstepの分離|スキップした初回は保存不可，2回目は可|
|出力元のスキップと固定部付きの名前|空の出力と非空の出力の区別|固定部だけの名前で受信可．未発行の値を含む世代は保存不可|
|外部PRと別runの受信側の4設定|標準ポリシーでの復元と権限差|復元可2，権限差あり1．[事前表](plan.md)と全8回答一致|

新規6テストは未束縛・重複・衝突・未対応欄・複数式の拒否，親ディレクトリを含む値の未対応診断も点検した．名前の実装前は許可側3テストで内部参照を拒否した．パスの実装前は追加のパス対照で同じ拒否を確認した．初回の名前の確認では検査側で受信履歴の観測を有効にしておらず，観測を指定してから再実行した．

XEONで関連74テストが通過し，clippyも通過した．リポジトリ直下で，NuSMVをPATHに入れて実行する．

```sh
cargo test --locked --offline --test regression -- composite:: path_inputs:: symbolic_paths::
cargo clippy --locked --offline --all-targets -- -D warnings
```

## 適用範囲

未解決の出力を推定していない．値の未発行時や列挙外の値に関する直接記述の診断も残る．内部参照の拡張対象に任意のShell本文，env，複数式，第三者Actionの入出力，呼出し元への出力公開，入れ子は含めない．合成例のSMV一致は展開規則の整合性を示す．GitHub上の実行との差や[第303回](../v303/README.md)の未対応31位置のうち何位置が解消するかは未評価である．
