# 第395回　大きな数を文字列として比較する前に

**以前は，引用符のない9007199254740993を入力にした条件を，withと既定値から渡したときだけ確定していた．** 同じ値をmatrixから渡すと変換を拒否していた．実サービス上での数値の描画を再現できていないため，3経路とも保留するようにした．

[計画](plan.md) ／ [数値対照](numbers395.py) ／ [変更前](before.json) ／ [変更後](after.json) ／ [第393回の再検査](regression.json)

|引数の経路|旧版で受理|新版で受理|新版で保留|
|---|---:|---:|---:|
|直接with|12|8|4|
|既定値|12|8|4|
|静的matrix|8|8|4|

各経路で同じ4件を保留した．対象は小数1.5，2の53乗，その値を超える正負の整数．引用符付きの数字は保持する．例えば文字列として渡した9007199254740993と9007199254740992は異なる．[実装](../../../src/parser/composite.rs)は数値のときだけ絶対値が2の53乗未満の整数を受け付ける．これは本実装の対応範囲である．

継続して受理した24件は同じ観測記録で，指定した生成元からの復元は18件で可能だった．第393回の240設定，1,000主入力と追加の7主入力の構造集計は実行物の指紋を除き変化なし．変更前0115217，変更後92b9cb1．

## 入力と行の名前空間

今回の査読では，内部stepが式で直接matrixを参照する場合も確認した．[runnerのメタデータ定義](https://github.com/actions/runner/blob/main/src/Runner.Worker/action_yaml.json)では内部stepでmatrixを参照できる欄があり，[子の実行文脈](https://github.com/actions/runner/blob/main/src/Runner.Worker/ExecutionContext.cs)は親から式の値を受け取る．[Compositeの処理](https://github.com/actions/runner/blob/main/src/Runner.Worker/Handlers/CompositeActionHandler.cs)は子にinputsとstepsを設定する．内部からmatrixを一律に参照できないと読めたコメントを直し，内部の直接参照と入力として渡した別の値を混同しない[回帰検査](../../../tests/regression/composite.rs)を加えた．リンク先はmainの参照時点で，実サービスでの動作検査ではない．

`python3 -B experiments/provenance/v395/review395.py` で保存表を検算できる．
