# 第373回　アップロード時の名前検査と，未起動のままスキップする順序

**第370回のスキップ順の差5件を修正した．** 名前の禁止文字を含む入力も含めて合成159件を2回検査した．11件は想定どおり変換を拒否した．148件の1,702回答は期待と一致し，2回の記録はバイト一致した．

[判断基準](plan.md) ／ [元の対照](../v370/README.md) ／ [再実行](retest373.py) ／ [結果](results.json)

## 1．保存される対象があるときに名前を検査する

[公式Toolkitの名前検査](https://github.com/actions/toolkit/blob/main/packages/artifact/src/internal/upload/path-and-artifact-name-validation.ts)には，ファイルパスとは別にArtifact名の禁止文字がある．[v4で対象がない場合の処理](https://github.com/actions/upload-artifact/blob/ea165f8d65b6e75b540449e92b4886f43607fa02/src/upload/upload-artifact.ts)と[v7の処理](https://github.com/actions/upload-artifact/blob/cf430e030ddbb5b0abf93d22962f4752f3646cd9/src/upload/upload-artifact.ts)も照合した．リポジトリに登録したv4〜v7の各Upload・Mergeの配布ファイル8本を固定したリビジョンから取得し，実行せずテキストとして読んだ．[各配布ファイルの指紋と該当行](contracts.json)を残した．

- 11個の禁止文字のいずれかを含む具体名なら，保存対象を見つけても新規作成は失敗する．stepの失敗を許容しても保存やartifact-id発行は行わない．対象が0件のときは，名前の検査まで進まないため，既存のwarn・ignore・errorの処理を保つ．
- [名前の検査](../../../src/artifact_name.rs)を[成否の条件](../../../src/compiler.rs)に接続した．処理がスキップされる場合に失敗を作らない．Mergeでは作成に失敗したときに合成元を削除しない．パターンやファイルパスをArtifactの名前とは扱わない．空名は既存の変換制約のまま．未解決の式を具体名とせず，任意の文字列を網羅したとは扱わない．

## 2．スキップの記録

前景の未許容失敗が起きる前に起動済みだった背景処理は完了できる．それ以降は後続の未起動の子を記載順にスキップする．[選択の条件](../../../src/compiler/parallel.rs)に，処理をしない子は先頭か直前の子が処理済みであることを加えた．背景保存の完了順を固定する制約は課していない．

|対照|設定|照会|修正前からの反転|
|---|---:|---:|---:|
|処理の順序・位置・拒否|41|522|5|
|既存の名前対照|6|60|30|
|11禁止文字と3許可文字，4版，2種類の順序|112|1,120|修正後のみ検査|

通常は順序の違い自体を主判定に含めないが，途中の状態を直接調べると差が現れた．[第370回の反例](../v370/witness.json)で到達した逆順のスキップは5件全てで不達になった．実サービスにおける各子の起動時点を直接表したわけではない．

## 3．再現

Rust 6a42be4，NuSMV 2.7.0．fmtとclippyは通過，workspace 868件成功，既存除外1件．検算には次を使う．

```sh
p=experiments/provenance/v373
python3 -B "$p/contracts373.py"
python3 -B "$p/retest373.py"
```

[配布物の解析](contracts373.py)は，手元にある各版のdist/upload/index.jsとdist/merge/index.jsをそれぞれ「リビジョン-upload.js」「リビジョン-merge.js」としたディレクトリを受け取る．リビジョンは[固定表](../../../assets/action-references.json)のupload-artifactの各メジャー版を使用した．

```sh
set -eo pipefail
python3 -B "$p/contracts373.py" "$BUNDLES" | diff -u "$p/contracts.json" -
python3 -B "$p/retest373.py" trial "$B"
python3 -B "$p/retest373.py" replay "$B"
cmp trial/results.json replay/results.json
```
