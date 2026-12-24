# 失敗した実行で，その成果物を復元できるか

**[前景](foreground.yml)と[背景](background.yml)の差は19行目の `background: true` だけ．** [受信側](reader.yml)と[権限や実行の仮定](settings.json)は共通である．

|2番目の保存|生成が失敗する実行あり|reportの復元あり|同じ実行で失敗と復元|書込み側が復元|
|---|---|---|---|---|
|前景|可|可|不可|不可|
|背景|可|可|可|可|

1. 背景でhelperを保存する．この保存の失敗は許容する．
2. もう一度同名のhelperを保存する．ここでは失敗を許容しない．前景なら，この保存が終わってから次を始める．
3. reportを保存する．全員の完了を待つ．
4. 別のworkflowで，生成成功時は読取りのみのjob，失敗時は書込み権限のあるjobがreportを復元しようとする．

同名の後着が失敗するという仮定で，1が先着すると2が失敗する．2が前景なら3が起動せず，書込み側には何も届かない．2が背景ならその失敗が伝わるのは全員を待つ時点で，3はreportを保存できる．受信者が実際に内容を使ったかは問わない．

## 実行

PATHにNuSMV 2.7.0がある環境で，リポジトリ直下から行う．出力先は新しい名前にする．

```sh
cargo build --locked --offline --release
python3 -B examples/receipt-on-failure/run.py target/release/workflow-smv outputs/same-execution-01
```

二組のYAMLは入力データとして読み取るだけで，workflowやActionを実行しない．SMVの状態遷移はそのまま使い，観測用の定義とCTL式を差し替える．初期集合，遷移の全域性，式の対応を確認できなければ判定表を出さない．[照会と実行順の検算](../../experiments/provenance/v379/README.md)では保存済みの結果も読み直せる．
