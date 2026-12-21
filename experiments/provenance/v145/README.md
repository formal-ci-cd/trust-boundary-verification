# YAMLが同じでも実行時の前提で答えが変わる

[第144回のZIP](../v144/README.md)から生成側と受信側のYAMLが同じで，観測対象も同じ2つの試行を選んだ．[条件](plan.md)・[結果](summary.json)

|1項目だけ変更|比較数|PR由来の復元が不達から到達|該当するYAML対|書込み権限付きも不達から到達|
|---|---:|---:|---:|---:|
|同じリポジトリのPR → 外部forkのPR|1,536|80|72|40|
|受信側の定義がない → ある|3,024|112|104|56|

2行の対象には重複がある．104組すべてで，受信側の定義が実行に必要な版に存在するかを変更した対照があった．例えば `p82e109bac3ac68c8` では，この条件の変更により `o58717a6d7f4fc933` から `oe8aea84215d4a01e` へ判定が変わる．個別の設定値はZIP内の `observations.csv` から確認できる．pushとpull_requestだけが異なる対は今回の設定にはなかった．

外部PRを要求するのは検査式自体の定義である．同一リポジトリの場合の不達は，復元自体を拒否できた根拠にはならない．受信側の定義の有無は[workflow_runの起動条件](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)に関する仮定．この比較だけで既存手法に対する優位性や脆弱性の有無を主張しない．

再集計は `python3 experiments/provenance/v145/contrast145.py synthetic-pr-placement.zip`．SHA-256を確認し，ZIPを展開せずに比較する．
