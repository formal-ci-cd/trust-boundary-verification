# 第244回　短時間で再現する手順

## 保存した回答を再集計する

リポジトリ直下でPython 3.11以降を使う．

~~~sh
python3 -B experiments/provenance/v244/review.py --paired --details
~~~

実験ごとに別プロセスで検査する．`--paired` は第235・237回の両方の計測を使い，未回答を別に数える．`--details` を省くと通過した集計の本数だけ表示する．ここではYAMLを再変換せず，Gitに記録した回答や要約を用いる．元の生ログとの照合には各実験の実行先で `--audit` を使用する．

## 48組のYAML対を再変換し，モデル検査する

Rustのビルド環境とPATH上のNuSMV 2.7.0が必要．実際のWorkflowは起動しない．

~~~sh
cargo build --release --locked
python3 -B experiments/provenance/v244/reproduce.py
~~~

[2例の比較表](../../../examples/receipt-timing/README.md)を出力した後，96モデルと追加の検査式を再生成する．各SMVのSHA-256と2,688回答を第234回の記録に照合する．実行時間や選んだ反例の一致は要求しない．受信側の取消しと取得失敗を変えた[第245回](../v245/README.md)は集計に含み，このコマンドの再実行には含めていない．

## 既定出力に影響がないか

[第165回](../v165/README.md)の生成・検査手順で合成1,000設定の入力とモデルも再生成した．同一のXEONで[第229回](../v229/README.md)の実験と比較し，生成側と受信側のYAML，設定，モデル，対応表，検査用モデルの6種すべてが入力IDごとにバイト一致した．5,944回答と1,567件の反例要約も一致した．[検査実行物と結果](panel.json)

この比較では第229回と同じNuSMVを使用した．以前のMacとの比較では反例要約が違う場合がある．環境が変わっても同一の反例を表示する保証はない．

~~~sh
python3 -B experiments/provenance/v218/compare_panel.py "$EARLIER" "$REBUILT"
python3 -B experiments/provenance/v229/recount229.py "$REBUILT" --hashes
~~~

EARLIERとREBUILTはそれぞれのpanelディレクトリ．
