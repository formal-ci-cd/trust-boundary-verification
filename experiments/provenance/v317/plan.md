# 第317回　局所変数を経由する有限なmatrix

[未対応分類](../v303/README.md)ではArtifactを含む主入力の変換拒否17件中13件がmatrixに関係し，9件で生成Shellが先頭の診断だった．この9件はShell自体を既存契約で読めない．ここではそれと区別して，Shell命令を既に読めていても，JSONを出力へ渡す途中で候補を失う問題に取り組む．実標本での改善数は仮定しない．

## 事前規則

[公式のmatrixと出力の例](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/run-job-variations#using-an-output-to-define-two-matrices)と[出力の書込み](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#setting-an-output-parameter)を対象とする．[単純な変数参照](https://www.gnu.org/software/bash/manual/html_node/Shell-Parameter-Expansion.html)を含む合成YAMLを使い，記述されたShellは実行しない．

1. 直接のneedsにある単一の生成jobと一意な生成stepに限り，閉じた既存Shell契約で読めた命令を順に見る．同じstepで文字列を代入された局所変数に対し，変数名から取り得る固定値の有限集合を保持する．再代入では置き換え，入力ファイルの読取り，digest，実行時の展開を含む代入では未確定に戻す．
2. 分岐は共通の開始状態から両辺を評価し，どちらも確定済みの変数だけ候補を合併する．片側だけが値を変えた場合は，もう片側の直前の値も残る．未宣言のままの分岐があれば固定値にしない．
3. 出力値が単一の局所変数である場合だけその時点の候補を使う．JSON検査，job数上限，後段の出力との照合は従来どおり．候補を生成する段階で分岐を選ばず，軸の相関や発行の有無はSMVに残す．既存の外部候補による条件付き実験とは別に扱う．

## 実装前の合成対照

- JSON objectを局所変数に2回代入し，最後の値だけで消費先が2件に展開する．同じ値を直接出す場合と展開候補と出力条件が一致する．
- 軸を2つ作る．pushではlinux-small，pull_requestではmac-largeだけを保存できる．変数のない直接出力と比較し，軸をまたいだlinux-largeとmac-smallは不達．生成stepを飛ばせばどの保存物にも到達しない．
- 出力後の上書きで古い値を再利用しない．変数の有無が片側のみ，未定義・動的・読取り後・不正JSON，出力式への別文字列の混在，依存先の欠落，出力元の曖昧さは拒否する．不透明な外部生成は既存の明示的な入力域がない限り拒否を維持する．

## 引用の前提に関する追加対照

初回の合成対照が通った後，Shellの代入命令は外側の単一引用符を除去済みなので，`X='["linux"]'` と `X=["linux"]` の構文上の違いが消え得ることに気付いた．後者はShellで内側の引用符が除去され得る．追加した範囲に限り，原文でJSONの代入を単一引用，変数を渡すprintfの引数を引用ありに制限する．入れ子の引用，変数展開，コマンドファイルの上書き，曖昧な出力名は保留する．この追加対照は初回登録とは別であり，事前期待を反転させない．
