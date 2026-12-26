# 第441回　通常検査で以前の経路が変わらないか

**20設定の29問と，そのうち1問だけの再検査で，以前と同じ回答と反例長が得られた．** 得られた延べ360本，23,508遷移を状態と入力を固定して再生した．そのときSATに与えたXMLの指紋も[第427回](../v427/README.md)と全件一致した．

[計画](../v440/plan.md) ／ [先行](pilot.json) ／ [中規模](medium.json) ／ [大規模](large.json) ／ [SAT先行](sat-pilot.json) ／ [SAT残り](sat-rest.json)

- 使用したRustは ebb9434．[第423回](../v423/README.md)の1a2671eと同一の検査入力を使った．通常BDDについて，反例の受理を厳しくした後も，指定した保存世代の受渡しの判定が変わらないかを比較した．
- 29問×20設定の580回答に350本の反例，別に1問×20設定の20回答に10本の反例があった．後者を独立な20問としては扱わない．同一の入力での回帰検査である．
- 反例には複数の経路があり得る．XMLの完全一致を一般の必要条件とはしていない．[AG専用の比較](../v440/README.md)では一部の入力が異なる経路を観測した．

## 再現

```sh
set -eu
p=experiments/provenance/v441/post441.py
python3 -B "$p"
# 再測定時は空のWORK，実行物BIN，第316回のtimedをMODELSとする
mkdir "$WORK/bdd" "$WORK/sat"
for g in pilot medium large; do
  python3 -B "$p" "$WORK/bdd" "$MODELS" "$BIN" "$g"
  python3 -B "$p" "$WORK/bdd" "$MODELS" "$BIN" "$g" --audit
done
for g in pilot rest; do
  python3 -B "$p" sat "$WORK/sat" "$WORK/bdd" "$g"
done
```
