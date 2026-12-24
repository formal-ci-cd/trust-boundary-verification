# 第330回　29問をまとめた対照

[測定計画](plan.md) ／ [実行コード](sweep330.py) ／ [両方が完了した設定での比較](../v332/README.md)

[第316回](../v316/README.md)と同一のSMVに対して，29問を一度に検査する．[固定20設定の監査](../v329/checks.json)の指紋と照合し，両方式ともNuSMVで初期集合の非空と全域性を検査する．変数順の生成規則は両方ともjob別．射影処理は完全版側でも比較元の検査式を準備するために呼ぶが，検査本体の時間からは外す．

リポジトリ直下から，第316回の変換済みtimedと同じ実行物BINを使う．compact，pilot，fullはそれぞれ新規出力先を使用する．先行のpilotが測定した生成側10jobの4設定はfull側で再試行しない．

```sh
set -eu
ulimit -s 49152
export MALLOC_ARENA_MAX=2
s=experiments/provenance/v330/sweep330.py
for group in compact pilot full; do
  python3 -B "$s" timed "$group" "$BIN" "$group"
  python3 -B "$s" timed "$group" "$BIN" "$group" --audit
done
```

第316回の1問に対するCLIの費用との比較には使わない．上限12時間以内に回答が揃わない試行について，未出力の答えは推定しない．
