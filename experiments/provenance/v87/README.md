# 第87回　長い入力で配置を確認する

[事前計画](plan.md)に従い，第80回と同じ二つのjobからなる合成モデルで，追加step数だけを未使用の12水準に変えた．[144条件の結果](summary.json)は到達48，不達96．次の方法で変数を絞らない後向きBDDの主判定と全件で一致した．

1. 主式を深さ8までのSAT帰納法で調べた．96件は帰納法で不達を証明し，4件は到達を確認した．
2. 深さが足りなかった44件は生成側，受信側の順で状態列を作った．この2 jobでの分岐を具体的に選んだ．
3. XMLの配置状態を読み，元のSMV上で別プロセスによる全遷移の再生に成功した44件を到達とした．探索や再生が失敗した場合は未決のまま残す．

検査時間の中央値は一連の手順が1.259秒，BDDが11.734秒．前者が短いものは136件，長いものは8件だった．2方式で並列数が異なるため，速度は参考値である．既存の長さ以外の構造への一般化は未確認．安全性の主式以外の性質や，全域性は検査していない．

## 再実行

第79回の実行物を `B`，未使用の出力先を `D` として，リポジトリ直下から実行する．

~~~sh
set -eu
A=experiments/provenance/v87
mkdir "$D"
python3 "$A/study87.py" "$B" "$D" freeze
for stage in models combined bdd; do
    workers=12
    if [ "$stage" = combined ]; then workers=8; fi
    for arg in '' --audit; do
        python3 "$A/study87.py" "$B" "$D" "$stage" --workers "$workers" --pin 548b68d1d46ebf58c0caf4ab2b54176c3161d839019fab57a85f9c827d9962ef $arg
    done
done
python3 "$A/results87.py" "$D"
~~~

XEONの原記録は `~/tbv-v42-355564a/run/stage87/`．実行後に実験ファイル名をstudy.pyからstudy87.pyへ整理し，登録名でも保存済みログの再読と集計を確認した．
