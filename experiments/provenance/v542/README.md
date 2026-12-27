# 固定した公式Artifactの参照と，取得時の一時ディレクトリ

[第538回](../v538/README.md)でSMVを生成できた同じ88組を用いた．**保存・取得の両方が中間表現に残る組は65組から75組に増えた．** 先行する出力を仮定した場合は76組．この数字は操作の記述を変換できた組数である．実際の保存，転送，復元，権限差を判定した件数とは区別する．

|変更範囲|両操作あり|直前との差|根拠|
|---|---:|---:|---|
|既定の参照・パス|65|―|[前回の状態](../v538/roles.json)|
|公式の照合済み参照を追加|72|既知版へのタグ追加2組，固定SHAの追加5組|[対応表](reference-isolated.json)|
|さらにPOSIXの /tmp を取得先に限定して扱う|75|取得側4組を回復．うち1組は保存側も未対応|[対応表](reference-temp.json)|
|さらに出力への追加仮定を許す|76|保存側の動的パス1組|[感度分析](reference-producer.json)|

第538回の生成拒否12組を分母から消していない．この回は残る88組の階層展開までを再測定した．同一コミットで同時に変更された補助定義と Cache 式共有の2フラグを全条件で使用した．型別カウントの順序は変更前の保存／取得，変更後の保存／取得．既存の操作が消えた組は0．第538回を観察して改良したので，この100組は以後は開発標本として扱う．

## 1．参照の照合

固定した公式リポジトリのタグ表を用い，アクション名，タグ，40桁のコミットを完全一致で確認した．[記録](evidence.json)の各タグに対応するコミットは調査時点の解決値である．過去の実行時に同じ値を指したことは確認できない．タグの前方一致や未照合のパッチ番号への拡張を行わない．

- [Upload](https://github.com/actions/upload-artifact/tags) の v4.6.2，v5.0.0，v6.0.0，v7.0.1 と [Download](https://github.com/actions/download-artifact/tags) の v4.3.0，v5.0.0，v6.0.0，v7.0.0，v8.0.1 は登録済みの同一SHAへ結び付けた．参照先の入力，出力，配置規則をそのまま用いた．[互換表](../../../assets/official-compatibility.json)に追加した9件は `add_revision=false`．
- [Upload v4.3.4](https://github.com/actions/upload-artifact/tree/0b2256b8c012f0828dc542b3febcab082c67f72b) は隠しファイルを含める旧挙動．[v4.4.0](https://github.com/actions/upload-artifact/tree/50769540e7f4bd5e21e526ee35c689e35e0d6874) と [v4.4.3](https://github.com/actions/upload-artifact/tree/b4b15b8c7c6ac21ea08fcf65892d2ee8f75cf882) は隠しファイルを既定で除外する．この3版はいずれも artifact-digest の出力を持たない．
- [Download v4.2.1](https://github.com/actions/download-artifact/blob/95815c38cf2ff2164869cbab79da8d1f422bc89e/src/download-artifact.ts) は名前なしで1件だけ選ぶ場合でも，merge-multiple 未指定なら成果物名のサブディレクトリを使う．digestの不一致は警告で，旧版にない任意のID指定や新しい版のエラー規則を流用しない．package.json 上の版は4.2.0であり，リリースの同定はタグ表・SHAで行う．
- 以上の差分がある4版は [別の参照表](../../../assets/artifact-variants-reviewed.json) で各タグとSHAの8参照を登録した．原本は公式リポジトリの固定コミットから，action.yml，TypeScript，配布JavaScript，依存定義をデータとして読み取った．実サービスや依存ライブラリの全挙動の等価性は示さない．

## 2．取得先と未対応の区別

ダウンロード時は展開先に受信した相対名を結合する．Linux・macOSを明示したときに限り，取得先の /tmp と末尾スラッシュ付き表記を受理した．検索側で /tmp 全体を列挙する必要はない．通常の workspace_path，Upload，Cache のルート制約は維持した．マウント・runner.temp との別名は診断 artifact-temp-destination に残る．WindowsやOS不明，先頭二重スラッシュや親参照を同じ根拠で受理しない．

残る1組では保存側が先行stepの出力を使う．既存の `--path-model producer` を明示した場合に両操作が表現される．その出力の値が実機で得られるとは確定できない．感度分析後の未対応12組は旧版v1〜v3が両側にある9組，同一リポジトリかを確定できない取得2組，未対応の集合指定1組．旧版の実行基盤や同名保存の契約を現行版で代用せず，外部取得を手元の保存物につなげていない．

## 3．再現

```sh
V=experiments/provenance/v542
python3 -B "$V/audit542.py"
python3 -B tools/check_official_scope.py
cargo test --locked --offline --test regression -- symbolic_paths:: provenance_v4::
```

公式原本で再検算する場合は，次の3ディレクトリを順に指定する．第4回の git ls-remote --tags の保存値（upload-artifact.tags と download-artifact.tags），第4回と同じ配列の原本（各リポジトリ名／40桁SHA下の action.yml，package.json，src．v7.0.1 は既存の公式契約資料から補った），上の4版の公式アーカイブ（40桁SHA.tar.gz）．

```sh
python3 -B "$V/audit542.py" outputs/provenance-v4 outputs/qa542/upstream outputs/qa542
ulimit -s 49152
python3 -B "$V/replay542.py" outputs/qa538/structure1 "$BIN" outputs/new-542
python3 -B "$V/replay542.py" outputs/qa538/structure1 "$BIN" outputs/new-542-producer producer
```

個別の原本・モデル・ログは手元の出力先のみ．`BIN` は照合するバイナリ．切り分けには 73991f5 のRustに今回の参照表と読込みを追加した条件と，さらに取得先の変更を追加した条件を別々に使用した．全修正統合後の結果は個別の変更だけの効果と区別する．

[初回の参照追加時の作業ツリー測定](reference-only.json)も保存した．初回と隔離版で集計は同じだが，生成SMVは86 / 88組のみ一致した．差のある2組のIRは一致し，対応表で異なるのはvariablesだった．他の作業中の変更の影響を除くため，表は隔離版を採用した．
