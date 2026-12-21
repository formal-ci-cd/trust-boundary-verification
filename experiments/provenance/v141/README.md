# 過去の実験ディレクトリを使わずに再検査する

[照合結果](replication.json)は19項目すべて一致．反例から抽出した記録のハッシュも一致した．同一機器の同一バージョンの検査器による再実行であり，他環境との比較ではない．

[再現計画](plan.md)．Rustの対象版は `ddecbc4`，合成例・検査器の基準は `df99a13`．ここに置いた再現手順と，実行物のSHAを指定して再検査できるようにした変更を加えた．XEONでソースを読取り専用にし，ビルド先を新しく用意した．過去の実験記録をマウントせず，ネットワークを切ったコンテナで実行した．既存の配布済みの期待とSHAは照合に用いる．

## 先に6例だけ試す

[デモ](../v117/README.md)と同じ構成．Python 3とRust，NuSMV 2.7.0を使う．生成側と受信側のYAMLは入力ファイルとして扱い，GitHub Actionsでは実行しない．`D` は未使用のパスにする．

```sh
set -eu
cargo build --locked --release
D=outputs/six-prepared
mkdir -p "$D"
python3 -B experiments/provenance/v117/demo.py target/release/workflow-smv --out "$D/examples"
python3 -B experiments/provenance/v141/view.py "$D"
```

## 主評価を再現する

Linuxで実行する．Rustの依存をあらかじめ取得し，Python 3.11，PyYAML，Bash，GNU Make，NuSMVとactionlintを用意する．新しい出力先に8 GiB以上を確保する．コンパイル用の領域は別途必要．NuSMVのSHAは[第76回](../v76/summary.json)，actionlintのSHAは[検査器](repeat141.py)に固定した．異なるツールの場合には照合段階で停止する．

```sh
set -eu
cargo build --locked --release --offline
B=target/release/workflow-smv
D=outputs/independent-prepared
mkdir -p outputs
PIN=$(sha256sum "$B" | cut -d' ' -f1)
python3 -B experiments/provenance/v141/repeat141.py "$B" "$D" --pin "$PIN" --workers 15
python3 -B experiments/provenance/v141/view.py "$D"
```

実行物のSHAは開始時に登録し，以降の各試行で照合する．今回のLinux実行物は `25c12031fd6440ff525fa0e52ffad45d88522d58abc3ea4133d18dedf02c7a37`．登録したSHAだけではビルドの正しさは証明できない．

[生成器](../v117/corpus.py)からYAMLを再生成し，固定した操作のローカル検査，入力の再変換，通常CTLと後向きBDD，反例の読取り，履歴変数による検査の順に行う．`replication.json` に項目別の比較を残す．固定された外部の選択関数との比較や長い入力の性能測定はこの手順の対象外．
