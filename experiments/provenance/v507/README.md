# 第507回　新しいCLIで6条件を再現する

[手元で動かす実演](../../../examples/receipt-contention/README.md)を70d5dbaの実行物でXEON上で実行した．送受信の2ファイルは全条件で共通．各条件のSMVと対応表の指紋は，[第499回の先行6条件](../v499/pilot.json.gz)と一致した．

全式の真偽と，操作主体を指定した主判定の反例の有無を照合した．同じ入力での再現性確認であり，入力件数には追加しない．[実行結果](summary.json)から，事前に計算した終了集合と主判定への対応を検算できる．

```sh
python3 -B experiments/provenance/v507/check507.py
```
