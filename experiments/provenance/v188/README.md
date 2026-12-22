# 第188回　入力存在の仮定と，実際の書込みの表現を分ける

**20対中19対を検査でき，その19対で事前の期待と一致した．** 1対は指定run間に受信候補がなく，モデル検査に進んでいない．[設計](plan.md) ／ [設定ごとの不一致欄](results.json) ／ [前回の測定](../v187/README.md)

|固定した20対|入力の仮定なし|アップロード対象が存在|除外後の対象が非空|
|---|---:|---:|---:|
|90ec174で期待に一致|14|19|19|
|固定のprintf出力を扱った後に一致|19|19|19|

第186回の前提には入力の存在が含まれる．その前提を満たす設定では，今回の変更以前にも19対で一致した．追加で示したことは，固定の入力を作る具体的な処理を表現すれば，制約を追加しなくても同じ判定に至ること．結果を見てから変更したため，新しい未知例での精度向上を示したことにはならない．

`printf "%s\n" old > note.txt` のような固定出力は，bash/shに対してfail-fastが確定したとき，既存のWrite命令と同じ扱いにした．未知のビルド全体に適用する規則ではない．変更前に残った5対の余分な到達は，初回の保存対象が欠けたまま次へ進む場合などを含む．条件を一つずつ切り替えた集計で，重複する問いまで誤検出数に加えない．

第181回の108設定では，2モードのSMVと対応表が計432件とも前回とバイト一致した．各設定の初期Cacheを空とする前提の診断は残る．04は受信側の上流名が入力と違う．変換を停止したことから不達を推定しない．

## 再現

90ec174の成果物を別のディレクトリで作り，以下の `PRE` に指定する．ここでは比較しやすいよう，前回の `first` と `pre` というサブディレクトリ名を固定している．

~~~sh
PRE=outputs/repeat187
D=outputs/repeat188
mkdir "$D"
cargo build --locked --release
for a in '' --audit; do
  python3 -B experiments/provenance/v187/evaluate.py "$D/comparison" target/release/workflow-smv $a
  python3 -B experiments/provenance/v187/premise.py "$D/premises" target/release/workflow-smv $a
done
python3 -B experiments/provenance/v188/check.py "$PRE" "$D"
~~~

results.json の空配列は差のある項目が0個，unknownは未判定を示す．
