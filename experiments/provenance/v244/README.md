# 第244回　短時間で再現する手順

## 保存した回答を再集計する

リポジトリ直下でPython 3.11以降を使う．

~~~sh
python3 -B experiments/provenance/v244/review.py --paired --details
~~~

32経路の照合を含む計18本の処理を別プロセスで実行する．`--paired` は第235・237回の両方の計測を使い，未回答を別に数える．`--details` を省くと通過した集計の本数だけ表示する．ここではYAMLを再変換せず，Gitに記録した回答や要約を用いる．元の生ログとの照合には各実験の実行先で `--audit` を使用する．

### 集計が誤りを検出できるか

~~~sh
python3 -B experiments/provenance/v244/negative.py
~~~

入力のコピーをメモリ上で変更する．観測式名を差し替えたのに総数は変わらない場合，先着順と終点の対応が逆になった場合，組の片方の記録が欠けた場合など，3系列18種類を全て拒否した．これは集計時の整合性の検査であり，任意の誤変換に対する保証ではない．

## 48組のYAML対を再変換し，モデル検査する

Rustのビルド環境とPATH上のNuSMV 2.7.0が必要．実際のWorkflowは起動しない．

~~~sh
cargo build --release --locked
python3 -B experiments/provenance/v244/reproduce.py
~~~

[2例の比較表](../../../examples/receipt-timing/README.md)を出力した後，96モデルと追加の検査式を再生成する．各SMVのSHA-256と2,688回答を第234回の記録に照合する．実行時間や選んだ反例の一致は要求しない．さらに[第246回](../v246/README.md)の8組32経路について，補助の実行順を指定して経路を補完し，再実行する．

## 受信側の対照と1,000設定も再検査する

~~~sh
python3 -B experiments/provenance/v244/reproduce.py --full
~~~

XEONでビルド後にかかった時間は3分49秒（スクリプト9e2b869，Rustソース4fe0042）．上記の96モデルと32経路に加え，[第245回](../v245/README.md)の受信側384試行・7,296回答と，第165回の合成1,000設定を検査する．出力は毎回新しい `outputs/timing-reproduction-*` に作る．ビルド済みの実行物は `--binary` で指定できる．長時間の性能実験は保存済みの記録を集計し，数時間かかる検査自体は繰り返さない．

## 既定出力に影響がないか

[第165回](../v165/README.md)の生成・検査手順で合成1,000設定の入力とモデルも再生成した．同一のXEONで[第229回](../v229/README.md)の実験と比較し，生成側と受信側のYAML，設定，モデル，対応表，検査用モデルの6種すべてが入力IDごとにバイト一致した．5,944回答と1,567件の反例要約も一致した．[検査実行物と結果](panel.json)

この比較では第229回と同じNuSMVを使用した．以前のMacとの比較では反例要約が違う場合がある．環境が変わっても同一の反例を表示する保証はない．

~~~sh
python3 -B experiments/provenance/v218/compare_panel.py "$EARLIER" "$REBUILT"
python3 -B experiments/provenance/v229/recount229.py "$REBUILT" --hashes
~~~

EARLIERとREBUILTはそれぞれのpanelディレクトリ．
