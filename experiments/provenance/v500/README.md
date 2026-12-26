# 第500回　真の回答に続く反例を誤って捨てない

**反例を含む真の回答や，応答の前に現れる反例を，検査失敗として扱うようにした．** 模擬応答48件に対して，以前のCLIが誤って完了扱いにした27件を修正後は全て拒否した．実際のNuSMVがこの矛盾を生じたことを示す結果ではない．

[事前計画](plan.md) ／ [修正前](pre.json) ／ [修正後](post.json) ／ [従来の対照](controls.json)

- 真の回答の後の反例は，偽の回答に対応する経路を取り出す段階で無視されていた．[修正](../../../src/verification.rs)では，経路を復号する前に各反例の出現位置を検査する．初期確認の FALSE が偽の場合も，その直後の反例を許す．回答だけを求めた検査は反例を許さない．
- 通常，AG専用，BDD設定拡大，回答のみの4方式に，各12件を与えた．各方式の正常応答1件に加え，反例を出力する3方式では初期確認2種類の反例を受理した．10件を受理，38件を拒否した．
- 以前の[65対照](../v446/README.md)は各試行の終了コードと採否を含めて同じだった．XEONのオフライン環境で fmt，clippy と workspace テストを実施した．929件成功，失敗0，除外1．

## 再現

```sh
set -eu
p=experiments/provenance/v500/responses500.py
python3 -B "$p"
# 再測定時は3b286e5と70d5dbaの実行物，空のWORKを指定
mkdir "$WORK/pre" "$WORK/post"
python3 -B "$p" "$OLD" "$WORK/pre"
python3 -B "$p" "$NEW" "$WORK/post"
python3 -B experiments/provenance/v446/controls446.py "$NEW" "$WORK/controls"
```

対象は応答と経路の対応である．任意の偽造出力の検出，YAMLと対応表の出典証明や，非AGの全反例のSAT再生はこの修正の対象外．
