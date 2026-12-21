# 合成したYAML対と検査結果を手元で閲覧する

[第144回のZIP](../v144/README.md)を使い，2,192組の生成側・受信側YAMLと6,688観測を1つのHTMLにまとめる．標準ライブラリのPython 3で生成できる．

```sh
python3 -B experiments/provenance/v151/viewer151.py "$D/dataset/synthetic-pr-placement.zip" "$D/results.html"
```

生成した `results.html` をブラウザで開く．通信は不要．登録されたZIPのSHA-256と各ファイル，実行条件別の集計を確認してから生成する．HTMLからYAMLや検査器を実行する処理はない．

- 最初の例では同じYAML対に対して，外部forkかどうかと受信定義の有無で結果が変わる．
- 行を選ぶと，その観測に対応する設定・オプション・元の試行IDを展開できる．
- 上部の件数はYAML対の数．観測数ではない．「復元可能」は1つ以上の観測が復元可能だった組に絞る．
- 媒体をCacheに絞っても，このデータで外部PRから復元可能だった組は0件．Cache全般が安全であることは意味しない．
