# 同じ保存状態から違反の有無が分かれる例を見る

リポジトリ直下で次の2行を実行する．既存の出力ファイルは上書きしない．

```sh
mkdir -p outputs/provenance-v308
python3 -B examples/receipt-evidence/render.py outputs/provenance-v308/trace.html
```

生成したHTMLはオフラインで開ける．左右キーまたはS0〜S9を選び，2本の経路を同じ時点で比較する．S5は上書きの試行直前，S6は試行後，S9は終了時点．展開欄に直前の入力と各変数の差がある．

使用したのは[合成例のSAT再生記録](../../experiments/provenance/v324/README.md)と[仮説ごとのCTL回答](../../experiments/provenance/v322/README.md)．ここでは検査済みの2本を読み出す．削除成功限定と成否の事前固定は末尾の表で区別した．
