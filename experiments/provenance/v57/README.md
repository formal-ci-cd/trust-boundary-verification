# 第57回　安全性のみの検査と全CTLの照合

e4b123a のgit archiveから両機で実行物を再生成した．fmt，clippy，単体45件，回帰624件が通過した．既存の除外2件．Rust 1.91，NuSMV 2.7.0の同じ版を使用した．

|系列|入力条件|異なるSMV|検査したCTL|L2到達モデル|
|---|---:|---:|---:|---:|
|[第49回](../v49/README.md)|4,096|2,560|92,416|32|
|[第56回](../v56/README.md)|2,048|1,792|62,976|20|
|計|6,144|4,352|155,392|52|

[集計 XEON](xeon-ctl.json)・[集計 iisec-ml](ml-ctl.json)．全域性と非空の初期集合を4,352モデルで確認した．全CTLの式と回答の多重集合をモデル別にまとめたSHAが両機で一致した．[第49回を再生成した照会結果](summary49.json)と[要因別の差](aggregate49.json)も保存した．安全性を直接調べた主式に不一致はなかった．

全件completed-with-unknown-coverage．式の回答は得たが，近似や前提に関する診断を含む．[第58回](../v58/README.md)で診断と主式の反例を確認した．全式の真偽のうち，事前の予測と比較したのは直接検査と対応するものだけである．

## 再現

Dは新規ディレクトリ．Bにe4b123aの実行物を指定し，実験スクリプトは第57回を含む版を使う．

~~~sh
V=experiments/provenance
mkdir "$D"
python3 "$V/v56/design56.py" "$D/input56"
python3 "$V/v49/design.py" "$D/input49"
for arg in '' --audit; do
    python3 "$V/v56/check56.py" "$B" "$D/input56" "$D/grid56" --workers 8 $arg
    python3 "$V/v49/run.py" "$B" "$D/input49" "$D/grid49" --workers 8 $arg
done
python3 "$V/v49/aggregate.py" "$D/grid49" "$D/summary49.json"
for arg in '' --audit; do
    python3 "$V/v57/full.py" "$B" "$D" "$D/ctl" $arg
done
~~~
