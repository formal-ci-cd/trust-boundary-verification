# 第51回　イベントで選ぶmatrix

選択式に含まれる github.event_name とASCII文字列の比較を扱った．有限のJSON候補を列挙して，どの候補のjobが実行されるかを同じイベントに結び付けた．別々の軸が矛盾したイベントのもとで同時に有効にならないことも調べた．参考にしたのはGitHubの[比較と論理演算](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions)と[コンテキスト](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts)である．対応は[計画](plan.md)の範囲に限る．

イベント選択に対応すると，その先のShellにあるOS名とホームディレクトリが未解決だった．既知のrunnerでのみRUNNER_OSを束縛し，HOMEとUSERPROFILEはjob内で共有する外部値にした．既存の環境変数を優先する．値が未知の場合，パスを確定したとは扱わない．

[第41回からの累積差](compare.json)を[第47回の集計](../v47/comparison.json)と比較した．変換と階層展開は935から936入力に増えた．追加した1入力の2位置でパスの解決が残ったため，直接呼出しの全展開に対応した位置は802/1,028のままである．一部だけ対応4，対応なし118，入力ごと拒否104．受信候補93，具体名を持つ7も変わらない．入力ごとの残り64件の最初の拒否理由は外部workflow 30，ローカル参照17，jobs抽出2，matrix 15．

[回帰試験](../../../tests/regression/input_matrix_cases.rs)を含めてXEONでunit 45，regression 615が通過，既存の除外2．fmtとclippyも通過．固定標本は構造の集計だけに使った．

~~~sh
V=experiments/provenance
sh "$V/v42/census.sh" "$B" "$D" "$FROZEN41"
python3 "$V/v42/compare.py" "$FROZEN41" "$D" "$D/compare.json"
~~~
