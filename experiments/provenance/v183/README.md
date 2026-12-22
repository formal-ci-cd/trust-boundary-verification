# 第183回　Macでの検査をXEONでやり直すと結果が変わるか

**1,508設定で，入力，変換したSMVと対応表，検査用SMVが一致した．計10,708回答の差は0件．** [計画](plan.md) ／ [照合結果](results.json) ／ [照合コード](collect.py)

|対象|設定数|回答数|差|
|---|---:|---:|---:|
|[第165回　5系列の合成入力](../v165/README.md)|1,000|5,944|0|
|[第178回　外部処理](../v178/README.md)|128|896|0|
|[第179回　終了と復元](../v179/README.md)|256|2,304|0|
|[第180回　隠しファイル](../v180/README.md)|16|160|0|
|[第181回　同じ保存状態からの分岐](../v181/README.md)|108|1,404|0|

同じ入力を設定や性質を変えて再利用している．1,508件の異なるプロジェクトを意味しない．元の設計者の期待と異なった第179回の8設定も同じ結果になった．2台で一致しても，期待や変換規則の妥当性を独立に検証したことにはならない．

[第182回](../v182/README.md)の追試は上表とは別に，反例から選んだ40個の状態について，対象の状態ベクトルとその後に受信できた世代を比較した．全40試行で選んだ状態のハッシュと受信可能な世代の集合が一致した．分岐式で陽性だった12組の全てで，どちらの環境でも同じ状態を通過する2本の経路を取得できた．完全な経路全体のバイト一致は要求していない．

## 実行環境

|項目|Mac|XEON|
|---|---|---|
|OS・CPU|macOS arm64|Linux x86_64|
|rustc|1.100.0|1.91.1|
|Python|3.14.7|3.11.2|
|GNU Make|3.81|4.3|
|モデル検査器|NuSMV 2.7.0|NuSMV 2.7.0|

XEONでは2730530から必要なファイルを取り出してネットワークを無効化したコンテナでオフラインビルドした．Macでは各実験で同じコンパイラ実行物を使用した．RustとNuSMVの実行物のハッシュは両環境で異なる．実験のために記述したMakefileだけを手元で使った．実CIは実行していない．

## 再現

各環境でGitのソース，Cargo依存キャッシュ，Python，GNU Make，NuSMVを用意し，次を実行する．保存する環境名は別々にする．第178回以降の入力には手元で実行する実験用の固定Makefileが含まれる．無関係なプロジェクトのスクリプトを実行しない．

~~~sh
V=experiments/provenance/v183
D=outputs/repeat183
B="$PWD/target/release/workflow-smv"
bash "$V/replay.sh" "$D" "$B"
python3 -B "$V/collect.py" linux "$D" "$B" outputs/linux.json
~~~

collect.py の linux は replay.sh の出力配置を読むモード，mac は従来の outputs/provenance-vNNN の配置を読むモードである．どちらもOSとCPUは実行時に取得する．新規に2環境で実行する場合は両方で linux モードを使う．集計した2ファイルを同じ作業ディレクトリに用意して比較する．

~~~sh
V=experiments/provenance/v183
python3 -B "$V/collect.py" compare outputs/mac.json outputs/linux.json outputs/comparison.json
python3 -B "$V/test_counts.py" outputs
~~~

後者は片側の項目欠落，照会欠落，異なるSMV，回答差，未判定などを模擬し，7種類とも完全一致に分類されないことを確認する．
