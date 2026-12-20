# 第110回　別のCPUとOSで96件を照合する

Linux x86_64での第101回の結果と，macOS arm64のdevビルドによる新しい変換・検査を照合した．[抽出方針](plan.md)のとおり，各系列と到達段階に応じて選んだ96対象で，SMV，対応表，通常CTLの4段階の回答がすべて一致した．NuSMVの版は両方2.7.0．検査器のアルゴリズム自体の独立検証や全数の再現を意味しない．

[抽出先のモデル・対応表ハッシュと回答](selected.json) ・ [照合結果](summary.json)

## 小規模な再実行

`B` は実行物，`D` は未使用の出力先．逐次実行する．実測時のローカルの記録は `outputs/provenance-v110-local/serial/` にある．比較先のファイルを再作成する場合だけ，第101回の原記録を使って `portable.py export 新規ファイル --archive 原記録ディレクトリ` を実行する．

~~~sh
set -eu
A=experiments/provenance/v110
for arg in '' --audit; do python3 "$A/portable.py" run "$D" --binary "$B" $arg; done
python3 "$A/portable.py" compare "$D" --archive "$A/selected.json"
~~~
