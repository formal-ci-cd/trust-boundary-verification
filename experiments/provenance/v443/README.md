# 第443回　固定した2対照のオフライン比較手順

[事前計画](plan.md) ／ [実行・照合](compare443.py) ／ [模擬記録での自己検査](test443.py)．ここにある自己検査の出力は分析ツールの測定結果に含めない．

## 1行が違う合成例で比較した結果

[入力を固定した2対](../v439/README.md)に対し，4組とも両YAMLの抽出・解析を確認した．モデル検査は第433回の保存値．1組あたり43問で，静的解析にはシナリオを渡していない．

|変更した条件|モデルで判定の変わった問い|CodeQL 既定|CodeQL 拡張|zizmor|
|---|---:|---:|---:|---:|
|2回目の保存に上書きを指定|8/43．権限差がある側へ届くのが世代0から1に交替|0→0|0→0|5→5|
|読取り側の条件を常時起動に変更|2/43．同じ送信終了直後から，権限差あり・なしへ分岐可能になった|0→0|0→0|4→4|

右の3列は1組ごとの警告数．両対とも規則・ファイル・指摘行も不変．zizmorの合計18件のうち4件は dangerous-triggers，14件は unpinned-uses．**権限差のある復元の有無だけなら，両対とも変更前後で同じ**．復元した世代や復元直前までに残る選択肢を区別した例であり，警告が少ないことから検出漏れを主張しない．モデルの結果を見て選んだ対照なので，他の入力に対する差の頻度も推定できない．

[記録](result.json)の再集計は `python3 -B experiments/provenance/v443/check443.py`．ローカルの生ログとSARIFからの再集計は下記の check を使う．

## 診断せずに動作確認する

```sh
p=experiments/provenance/v443
python3 -B "$p/test443.py"
```

外部プロセスを禁止したテストで，行だけの差と警告の有無の差を区別した．失敗したSARIF，ファイル抽出不足，規則IDや版の相違，完了印や完了ログの欠落，改変した入力，余分な入力の計8件を拒否し，測定不能の場合には件数を出さないことを確認した．

## 実測の前提

- リポジトリ直下，Python 3.11以降．[第439回の4組](../v439/README.md)を再構成し，送受信2本と設定のハッシュ，第433回の観測値を照合する．実行時に任意のYAMLや任意の入力先を指定する機能はない．
- macOS の `/usr/bin/sandbox-exec`．[第356回](../v356/README.md)と同じ `.tools/bin/zizmor` 1.33.1 の指紋を要求する．隔離したHOMEで通信を禁止し，`--offline --no-config --no-exit-codes --no-progress --persona regular --format sarif` を使用する．1組90秒まで．
- 起動済みのローカルDockerとUnixソケット，手元にあるlinux/arm64版 `debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75`．`--network=none --pull=never`，5 GiB・2 CPU．コンテナを起動するコマンドの待ち時間上限は2,500秒．
- `.tools/codeql/codeql` 2.27.6 と `.tools/codeql-home/.codeql/packages/codeql/actions-queries/0.6.41/` および必要な依存パック．[既存の実行手順](../v6/codeql.sh)を利用し，DB生成と各スイートはそれぞれ180秒まで．既定17規則と security-and-quality 27規則のIDを照合する．

## 実測と再検算

未使用のラベルを使う．入力，ログ，SARIF，集計は `local-ラベル/` に残す．既存の結果は上書きしない．

```sh
set -eu
p=experiments/provenance/v443
python3 -B "$p/compare443.py" run first
python3 -B "$p/compare443.py" check first
```

`check` は診断を実行せず，生記録から `result.json` が再現するか確認する．[第356回の照合処理](../v356/compare356.py)で両ファイルの処理記録，CodeQL入力ハッシュ，抽出成功，終了印，パック，SARIF正常終了，規則集合と警告位置を検査する．`records` には対象のID・SARIFのハッシュと正規化した指摘，`totals` には方式ごとの件数，`contrasts` には2対ごとの警告差とモデル上の変更式を記録する．`changed` の各要素は順に件数，規則とファイル，行も含めた差を示し，1は変化あり，0は変化なしを表す．モデル回答は第433回の保存値を使用し，ここでNuSMVは再実行しない．

処理に失敗すると `unconfirmed` を記録し，集計を停止する．必要な環境がなく起動できない場合は，例えば次のように実際の理由を記録する．どちらも終了コードは2で件数欄はない．

```sh
python3 -B experiments/provenance/v443/compare443.py unavailable skipped '固定したコンテナイメージがない'
```
