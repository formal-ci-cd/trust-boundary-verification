# 別標本を観察した後の公式Artifact参照の見直し

**未表現65組のうち，7組で新たに両操作を中間表現に残せた．** [第549回](../v549/README.md)の別標本302組から，仮定追加後に階層展開できた278組のうち両操作の揃った213組を除いた．この65組に限って再変換した．第541回の初回評価，第542回の参照表，第549回の感度分析は変更しない．この結果は別標本を見た後の改善として扱う．

[公式原本の指紋](evidence.json) ／ [追加した7版・14参照](../../../assets/artifact-variants-extended.json) ／ [前後の匿名集計](counts.json) ／ [照合](audit551.py)

## 1．照合した範囲

公式の [Upload](https://github.com/actions/upload-artifact/tags) と [Download](https://github.com/actions/download-artifact/tags) の保存済みタグ表で，9版をコミットまで解決した．注釈付きタグではタグオブジェクトからコミットへ辿った値を使用した．各版の action.yml，TypeScript，配布JavaScriptと依存定義を公式アーカイブからデータとして読み取った．アクションの実行，サービスや依存コードの等価性の証明は行っていない．タグは表を取得した時点の解決値であり，過去の実行時の値は不明．

|版|判断|
|---|---|
|Upload v4.3.0，v4.3.3|第542回のv4.3.4と宣言・TSが一致．隠しファイルを含む．artifact-digest出力なし|
|Upload v4.6.1|v4.6.2と宣言・TSが一致．隠しファイルの既定除外とdigest出力を維持|
|Download v4.1.1，v4.1.6，v4.1.9|v4.1.7と宣言が一致．v4.1.1のTS差は情報ログ箇所．名前なし・mergeなしでは1件でも名前のディレクトリに展開|
|Download v8.0.0|v8.0.1と宣言・TSが一致．同じ対応済み機能に限定し，単一件の直下展開などを表現．ID入力への対応拡大は行わない|
|Upload・Downloadのv4.0.0|両方とも登録保留．[保存側](https://github.com/actions/upload-artifact/blob/c7d193f32edcb7bfad88892161225aeda64e9392/action.yml)に上書き入力・URL出力がなく，[取得側](https://github.com/actions/download-artifact/blob/7a1cd3216ca9260cd8022db641d960b1db4d1be4/src/download-artifact.ts)は全件取得で空なら失敗し，pattern・merge指定がない|

## 2．何が改善したか

送信runに1箇所以上のUploadと，受信runに1箇所以上のDownloadがある組を数えた．65組とも再度階層展開できた．新たに両方を表現できたのは両側に参照を追加した3組，取得側の参照だけを追加した4組である．残り58組の内訳を示す．

|理由|組数|
|---|---:|
|少なくとも片側がv1〜3．両側旧版45組，取得側のみ旧版1組，取得側旧版かつ保存側の参照が未確認1組|47|
|両側v4.0.0，または取得側の指定SHAが別のActionのもの|各1|
|同一リポジトリか確認できない取得|4|
|保存パス未解決|3|
|名前を決定できない式，または未対応の取得ID指定|各1|

診断が複数ある場合，取得先リポジトリが未確定の行のrun ID診断を別の組として数えない．旧版に現行版の効果を代入しない．SMVの性質は照会していない．第三者の受渡しが実在するか，安全かは判定しない．

## 3．再現

```sh
V=experiments/provenance/v551
python3 -B "$V/audit551.py"
cargo test --locked --offline --test regression -- symbolic_paths:: provenance_v4::
```

原本のある環境では以下も実行できる．最後の引数に指定した公式アーカイブは，evidence.json記載の各40桁コミットについて `https://codeload.github.com/actions/<Action名>/tar.gz/<SHA>` を `<SHA>.tar.gz` として保存したもの．

```sh
python3 -B "$V/audit551.py" outputs/provenance-v4 outputs/provenance-v4/upstream outputs/qa551
ulimit -s 49152
python3 -B "$V/replay551.py" outputs/qa541 "$BIN" outputs/new-551
```

再変換は9ccd796に今回の参照表と読込みのみを加えた隔離版を使用した．第549回の同一入力，参照定義，Cache式共有，producerと保存対象存在の仮定を固定し，既存の assumed2 配下の記録を照合した．集計キーは「以前の保存／以前の取得／今回の保存／今回の取得」の順．他の機能変更と統合した版では結果が変わり得る．
