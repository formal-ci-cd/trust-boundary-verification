# 第17回　受け取り側を固定したとき，未知の読取りが判定に影響するか

## 脅威モデル

主な想定は，外部からの未マージのPRで作られた生成物を，既定ブランチの `workflow_run` で受け取る構成．PR作者にそのブランチの変更権限はないとする．[GitHubのイベント仕様](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)では，下流の起動に使うrefは既定ブランチ．下流の権限は実効設定を別に確認する．[pull_request](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)でマージ結果を読み込む場合に同じ仮定を適用できるとは限らない．YAML，チェックアウトするコード，後から復元するデータの出所は分ける．

受け取り側のコマンドを変更したものは対照用の別入力である．固定された `cat` の読取りがあっても，外部のPR作者がこのコマンドを変更できるという根拠にはならない．実行時の影響を主張するには，受け取り側を同じに保ったまま入力値によって操作が変化する根拠が必要になる．

## 観測するもの

[実験計画](plan.md)と[実装](../../../src/compiler/opaque.rs)．解析できない処理のうち，変換器で `Operation::Opaque` に分類したものを対象とする．次の二つの条件では，変換器が有効化する観測を揃える．

|指定|選択|
|---|---|
|`--trace-opaque-reads`|既存の `may_read_j` を遷移ごとに自由に選ぶ|
|`--no-opaque-reads`|同じSMVに対象jobごとの `TRANS !may_read_j` を追加する|

未知stepを実行する条件を E，現在の job に共有由来かつ未信頼の追跡対象が存在する条件を U，選択入力を R とする．同一の遷移で E ∧ U ∧ R または E ∧ U ∧ ¬R が成立した履歴を別々に記録する．対象がなければ，どちらの履歴も立たない．同じjobでも別のstepで R を選び直せる．更新は処理の直前の状態を見る．失敗前の読取りを含むため操作成功は必須にしない．

対応表 `opaque_reads.sites` にはjob・step・入力位置と記号を出力する．`shared_read` と `shared_not_read` は信頼度を問わず共有由来の対象がある場合の選択．`untrusted_read` と `untrusted_not_read` は U も要求する．`privileged_untrusted_read` は同じ利用地点での書込み許可も要求する．非読取りは当該選択の否定を観測したもので，すべてのファイルを読まないことの証明ではない．

|モデル内の記号|解釈|
|---|---|
|`privileged_explicit_file_read`|書込み権限を持つ地点で未信頼な共有由来の値を明示的な file-read として読んだ履歴がある|
|`privileged_opaque_may_read`|同じ権限条件で未知処理による読取りを選んだ履歴がある|
|`possible_privileged_untrusted_use`|従来の利用可能性の集約．派生値等も含むので上記2つの論理和とは限らない|

いずれも `AG !記号` の反例が到達例となる．具体的な保存元・メンバーを主張するには，別途 `--trace-lineage` 等で同じ実行上の結び付きを確認する．未知処理の選択はjob内の集約で，ディレクトリ等も候補に含む．どのファイルを実際に開いたかは識別しない．明示的な読取りにも手前の未知操作が影響する場合がある．

同じ命題を両条件で比較し，自由条件でのみ到達する場合に，そのモデルでは未知の読取りを少なくとも一度許す必要があったと言える．禁止条件でも到達すれば，その選択を必要としない実行が一つある．禁止条件は全jobに適用するため，この比較だけでは原因となったstepを一つに特定できない．他の抽象化，未表現，空の前提，時間切れは別に確認する．

## 合成入力の対照

[再現プログラム](compare.py)・[実測](results.json)．未信頼と指定した合成Cacheの初期在庫を用いる．保存段階はこの対照の検査範囲外．各行の2条件で，YAML・在庫・権限は変えず，違いが選択入力の制約だけであることを照合した．

|受け取り側|自由条件の読取り|禁止条件の読取り|
|---|---|---|
|`make install`|未知処理で読む場合と読まない場合がともに到達|読まない場合のみ到達|
|`cat store/item.txt`|明示読取りに到達|明示読取りに到達|
|同じパスをローカルの定数で置換してから `cat`|復元した由来の明示読取りは不達|同左|

[回帰検査](../../../tests/regression/opaque_reads.rs)には別途，Artifactを保存する側と受け取る側を含む小例を置いた．同一実行上の保存・受渡し・未知処理の選択と受け取り側job終了を確認する．この小例で結んだのは保存物単位であり，特定の内容が実際に利用されたとは主張しない．

```sh
cargo build --offline --locked
cargo test --offline --locked --test regression opaque_reads::
python3 -B experiments/provenance/v17/compare.py target/debug/workflow-smv outputs/v17-new
```

出力は存在しないディレクトリを指定する．いずれもNuSMVを使用し，実際のActionやMakefileは実行しない．**L2を違反の定義とするかは未決定**．明示的な由来付き読取り，未知処理に依存する利用可能性，権限操作への影響を区別して報告する．
