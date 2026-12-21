# 第160回　入力ファイルの存在をどこまで仮定するか

**同じjobに別のuploadがあると，全箇所で入力が存在すると仮定することで，検査したい後続の保存・復元を見逃す場合がある．** [計画](plan.md) ／ [既存対照](results.json) ／ [反例](control.json) ／ [個別指定](scoped.json)

## 1．既存データだけでは分からなかった点

第158回のArtifact 2,336条件で，入力存在の指定だけを除いた．SMVのバイト列は全件変わったが，起点，保存，復元，書込み権限付き復元の回答は全件変化なし．通常CTLと後向きBDDの両方で確認した．2,272件が明示的な生成（復元212件），64件が未知処理を含む生成（復元8件）．この後者8件について実際にファイルが生成されることは確認していない．

## 2．反例

上流は first.txt の送信後に card.txt を作り，別の名前で保存する．受信側は後者しか取得しない．先行ファイルの有無，送信stepの実行条件，見つからない場合の warn / error を全列挙した8通り．[設計](control.py)で期待値を固定後，全体仮定の有無を比較し，[個別指定](site.py)を追加した．

|先行側の条件|前提なし|全uploadで存在を仮定|後続のcardだけ存在を仮定|
|---|---|---|---|
|入力がない，実行あり，warn|復元可|不達|復元可|
|入力がない，実行あり，error|不達|不達|不達|
|入力がある，または先行stepをスキップ（6条件）|復元可|復元可|復元可|

全体仮定では，入力がない状態で先行uploadを処理する遷移が制約で除かれる．初期状態が空になるとは限らず，待機等も可能なため，行き止まり検査だけでは気付けない．これが「前提を追加しても復元判定は不変」に対する反例である．後続で実際に入力を作るこの例では，後続だけに仮定を課せば警告後に進む経路が残る．

## 3．新しい指定

シナリオJSONの例．先にオプション --trace-upload-presence を使って出力した map.json の upload_presence[].source を転記する．次の例はこの反例での表記であり，パスと添字は入力に依存する．

~~~json
{"assume_upload_input_at":["source.yml:jobs.send.steps[2]"]}
~~~

指定したstepの正のパスに一致する入力を，除外前の時点で仮定する．隠しファイルの除外，保存の成否や受信は強制しない．Cacheには適用しない．指定なしは既存動作を維持する．全体仮定との併用，重複，存在しない送信箇所，展開後に同じsourceが複数のuploadに対応する場合などはエラーとする．実験ではYAMLの版も固定し，行の移動やstepの入替え後は指定を確認し直す．

実装後に[既定設定の再変換](default.json)を行い，第158回の全4,960条件でSMVと対応表のハッシュが一致した．ここで再実行したのは変換まで．新しい8例は通常CTLと後向きBDDも実施した．実OSSへの適用時は前提なし，対象への前提，全体仮定の差を記録し，実行できない前提下の不達を安全の根拠に使わない．

## 再現

第158回と同じバイナリで前提を外す．第158回を現行版で再現してから，同一バイナリを使って以下をまとめて実行できる．保存した測定の版は前提の比較が d0c134a 相当，個別指定はその追加後．

~~~sh
ulimit -s 49152
V=experiments/provenance/v160
B=target/release/workflow-smv
P=outputs/repeat158
Z=outputs/provenance-20261221T1200/synthetic-pr-placement.zip
D=outputs/repeat160
PIN=9afdf11ae6bf4cf0d8ee8fbc14f67be7865ca055a7856932d7d3c1903e9c35bc
python3 -B "$V/ablation.py" "$B" "$Z" outputs/provenance-v155/xeon.json "$P" "$D"
python3 -B "$V/recount.py" "$P" "$D"
python3 -B "$V/control.py" "$D/control"
python3 -B "$V/control.py" "$D/control" "$B" "$PIN"
python3 -B "$V/site.py" "$B" "$D/sites" "$PIN"
python3 -B "$V/check_default.py" "$B" "$Z" "$P" "$D/default.json"
~~~
