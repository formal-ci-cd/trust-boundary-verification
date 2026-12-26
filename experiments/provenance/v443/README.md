# 第443回　固定した2対照のオフライン比較手順

[事前計画](plan.md) ／ [実行・照合](compare443.py) ／ [模擬記録での自己検査](test443.py)．ここにある自己検査の出力は分析ツールの測定結果に含めない．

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
