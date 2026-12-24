# 保存した時点で，行き先は決まっていたか

リポジトリ直下で生成し，出力先のHTMLを開く．標準ライブラリのみを使用．出力先は新しいファイルを指定する．

```sh
mkdir -p outputs/provenance-v308
python3 -B examples/branch-at-save/render.py outputs/provenance-v308/choices.html
```

1. ①→②→③の順に選び，表の1行の中で左右の色が異なるかを見る．
2. ①から②では，送信側43行目の失敗許容を外す．②から③では同じく11行目で失敗を許容する．
3. 設定を展開すると，4か所の失敗許容と2か所の受信権限を個別に変更できる．

表は前後2組で先に保存する側の組合せを使った説明図．同じ行の2通りは，中央の保存直後までの全ての状態を共通にできる．元の状態全体やスケジューラの全実行を4通りに限定していない．64設定の入力と計算は[第340回](../../experiments/provenance/v340/README.md)，観測列の比較は[第342回](../../experiments/provenance/v342/README.md)と[第343回](../../experiments/provenance/v343/README.md)．表示のためにNuSMVを再実行せず，照合済みの判定を読み込む．
