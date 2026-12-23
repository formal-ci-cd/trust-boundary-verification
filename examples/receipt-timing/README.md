# 保存した時点で，結果はもう決まっていたか

~~~sh
cargo build --release --locked
python3 -B examples/receipt-timing/show.py
~~~

2行目はビルド済みならXEONで約3秒．Python 3.11以降とNuSMV 2.7.0を使い，ローカルのYAMLからSMVを作ってモデル検査する．WorkflowもActionも実行しない．出力先は毎回新しい `outputs/receipt-timing-*`．

|本命の保存job|復元ありで終了|復元なしで終了|同じ保存状態から両方|生成側終了後も両方|
|---|---|---|---|---|
|補助を待たない|可|可|可|不可|
|補助の終了を待つ|可|可|不可|不可|

## YAMLは1行だけ違う

[parallel.yml](parallel.yml) と [after.yml](after.yml) で，本命のjobが補助2jobを待つかだけを変える．どちらも `always()` により，補助が失敗した場合にも本命は実行できる．

~~~diff
   author0:
+    needs: [author1, author2]
     if: always()
~~~

[受信側](reader.yml)が復元するのは本命の `bundle` だけ．上流が成功したときだけ受信する．補助は両方とも `report-a` を保存する．先着に成功し，後着が同名保存で失敗するモデルを使う．author2だけは失敗しても継続する．

- author1が先なら，author2の失敗を許容して上流は成功し，受信側は復元する．
- author2が先なら，author1の失敗で上流が失敗し，受信側はスキップする．

**補助を待たない場合**には，bundleを保存した後でどちらが先着するかを選べる状態がある．**補助を待つ場合**には，bundleが保存された時点で補助の先着が決まっている．

ここで仮定するのは，[固定したシナリオ](settings.json)での通常操作成功，有効な取得候補の選択，外部取消し入力なし．実際の競合順の確率や，この受渡しを許可してよいかは別の問いである．

[95変数が同じ保存状態を通る2経路](../../experiments/provenance/v246/README.md) ／ [48組での比較](../../experiments/provenance/v234/README.md) ／ [変換器の指定](../../docs/usage.md#保存後に結果が変わり得るかを調べる)
