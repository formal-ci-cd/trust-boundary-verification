# 第306回　生成元リポジトリの比較をどう表すか

[公表された修正](https://github.com/actions/attest/pull/488)で取得前の条件に生成元の照合が含まれると確認した後に立てた合成実験．同じ入力の旧版と新版を比較する．実際のリポジトリでの発生率や修正前後の正解を推定しない．

## 仮定と範囲

[workflow_run](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run) が入力内の pull_request から起動し，その head_repository の full_name がイベントで与えられる場合を扱う．[リポジトリ名](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#github-context)が同じかだけを見る．名前の変更・削除がなく，モデルの fork が外部からのPRを表すという仮定を使う．PRが同じリポジトリからで，そのリポジトリ自体が別のforkである場合は対象外．

1. 比較相手は github.repository．[等値・不等値](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#operators)と左右の入替えを扱う．外部PRなら等値は偽，同一リポジトリなら真．固定名や別フィールドとの比較に流用しない．
2. 保存側のfork条件と同じ変数を使用する．複数上流では受信runが実際に選んだ起動元に従う．workflow_run以外ではこのフィールドは欠損し，空でないgithub.repositoryと等しくない．
3. 入力外の上流やPR以外からの起動は不明のままにし，未知診断を残す．未知時にも同じ比較の等値と不等値は補集合とする．

## 期待の先行固定

[入力と期待](controls306.py)のSHA-256は b48ba31182b7d11100b2d93f3ef8f2b43e4b27832bec54f3be2a9acdf0ddce2e．PRの出所2通り，受信側の権限2通り，各15対照．jobとstepで各6条件，追加で無条件・復元先変更・取得停止．60設定それぞれで外部PR，保存，復元，受信書込み，権限差と，外部PRの条件を課さない実際の受信履歴を調べる．予測は順に30，30，12，6，6，36．不明式に依存した旧版の回答は仮定付きとして区別し，未知を陰性に含めない．

## 登録の訂正

修正前の変換器を使った最初の測定で，先頭に否定記号を書いた8設定がYAMLのタグと解釈され，構文エラーになった．この試行は52回答組と8件の入力エラーとして残す．否定の8入力だけを式のラッパーで囲み，修正前から取り直す．期待と母数は不変．訂正後の指紋は a72ac4f86804e59404989dc741750dfc40b26fa849f10794a6c3ab3d86694574．
