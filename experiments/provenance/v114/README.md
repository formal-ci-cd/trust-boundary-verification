# 第114回　別の環境での4段階の照合と異常入力

[第110回](../v110/README.md)と同じ96対象で，macOS arm64のdevビルドから `--safety-only bdd-stages` を実行した．Linux x86_64で先に記録した通常CTLの4段階と，すべての回答が一致した．入力から再生成したSMVと対応表もハッシュで確認した．[結果](summary.json)

通常のrun対だけを指定した入力，ステージの一部がない入力，対応表とSMVが異なる入力では検査器を起動する前に拒否した．初期集合が空になる入力では4段階ともunknownとなった．単なる不達と混同していない．

第113回の実行物を `B`，未使用の出力先を `D` とする．逐次実行だけを用いる．ローカルの実測記録は `outputs/provenance-v114-local/check/`．

~~~sh
set -eu
for arg in '' --audit; do
    python3 experiments/provenance/v114/serial.py "$B" "$D" $arg
done
~~~
