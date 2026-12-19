# 第65回　前提を元の変数集合で確認する

[実測結果](summary.json)．第60回の初回SATで時間切れだった20件すべてが，COIを指定しない後向きBDDで前提に到達した．最大経過は約2,543秒，実行プロセスの最大RSSは約297 MiB．先に完了した32件と合わせ，全52件の前提が空虚でないことを確認した．

## 第62回から第65回までの再検査

Dは提出時の第60回の実行記録，Rは新しい出力先の親とする．4手順は保存したモデルを用いる．計測値の入った提出時の記録を取り違えないようにSHAが固定されている．再生成した入力を使う場合は，各コマンドに [第67回の追加指定](../v67/README.md) `--new-timings` を付け，モデル・照会等の一致を確認する．

~~~sh
V=experiments/provenance
for f in '' --audit;do
    python3 "$V/v62/replay62.py" "$D" "$R/fixed" $f
    python3 "$V/v63/check63.py" "$D" "$R/coi" $f
    python3 "$V/v64/compare64.py" "$D" "$R/order" $f
    python3 "$V/v65/control.py" "$D" "$R/control" $f
done
~~~
