# 使い方

コマンドはリポジトリ直下で実行します．ホストへRust・NuSMV・Python依存を追加しません．
入力workflowのShellやActionは実行しません．

外部forkのPRから別runへの復元は，`compile` に `--trace-run-pair 0:1 --trace-pr-placement objects` を指定すると，[保存物単位](../experiments/provenance/v154/README.md)で確認できます．具体的なファイルの配置を調べる場合は，`objects` を [`stages`](../experiments/provenance/v117/README.md) に変えます．どちらも `verify` で `--safety-only bdd-stages` を指定すると，初期状態と4式だけを検査します．全域性や他の性質は通常の検査で確認してください．

## 同じArtifactの受渡しで権限差を確認する

[標準ポリシー](provenance/boundary-policy.md)では，外部PR，対象の保存，別runでの復元，受信jobの書込み権限，その書込み権限が保存jobにはないこと，の5段階を検査します．対象の権限は実効 `contents: write` です．

次の例は `workflow-smv` とNuSMV 2.7.0がPATH上にある環境で実行します．[シナリオ](../examples/receipt-boundary/settings.json)にrun対とモードを指定済みです．コマンドで指定する場合は `--trace-run-pair 0:1 --trace-pr-placement boundary` を使います．両方に重ねて指定しません．

```sh
set -eu
D=$(mktemp -d)
E=examples/receipt-boundary
workflow-smv compile "$E/sender-read.yml" "$E/reader.yml" --scenario "$E/settings.json" --output "$D/pair.smv"
workflow-smv verify "$D/pair.smv" --ctl-decision no_pr_artifact_boundary --ctl-forward --ctl-static-domain --timeout 120 --log "$D/check.log"
```

この例は `formula_value: false` で，検査した有限モデルでは禁止した受渡しが可能です．実行時の `completed-with-unknown-coverage` は対応範囲に留保があることを示します．この例の診断は初期Cacheを閉じた仮定の `cache-inventory-closed` だけです．一般には対応表の診断・前提条件を必ず確認してください．単独判定は反例を出力しません．

5段階を一覧にする場合は単独判定用の `--ctl-*` を外し，`--safety-only bdd-stages` を使います．全域性を含む通常検査と照合する[実行例](../examples/receipt-boundary/README.md)もあります．特定の1経路の禁止と初期状態からの分岐の検査は従来の `outcomes` を使います．

## 変換と検証

```sh
mkdir -p outputs/rust
docker compose build model
docker compose up -d model
docker compose exec model workflow-smv compile \
  examples/producer.yml examples/consumer.yml \
  --repository-visibility public \
  --output /out/demo-001/model.smv
docker compose exec model workflow-smv verify /out/demo-001/model.smv \
  --log /out/demo-001/check.log --timeout 300
```

出力先は毎回新しくします．`/out`はホストの`outputs/rust`です．
`.smv`はモデル，`.smv.map.json`は中間表現・条件・診断，`check.log`はNuSMVの結果です．

`verify` は生成したモデルの照会名とCTL式を隣の対応表と照合し，NuSMVの回答についても式と重複数を確認します．対応しない場合は `verification-failed` として，まず同じ変換で生成したモデルと対応表が揃っているかを確認してください．壊れたJSONがあれば読込み時にエラーになります．対応表がない独立したSMVでは，変換の網羅性は不明です．

`compile --trace-artifact-origins` は，読取り候補のファイルが直接復元されたものかを追跡します．対応するShellの分岐で更新を実行しなかった場合は復元元を保持します．`--trace-cache-sources` はCacheの復元時に選択された保存元の番号を記録します．[例と検査範囲](../experiments/stage4/overnight/README.md)を参照してください．
時間切れは不達と区別します．上の300秒は実行時間の上限です．

入力順が`run0`，`run1`に対応します．複数YAMLは同じcompileへ渡します．
`--run run0 --event pull_request --fork true`で起点条件を指定できます．
複数runの条件は`--scenario 条件.json`へまとめます．同じrunへのCLIとJSONの重複指定はエラーです．
外部再利用workflowは`--workflow-source REF=PATH`で保存済み原本を渡します．自動取得しません．
`--no-job-limit`はjob数と静的matrix候補数の制限を解除します．探索の完了は保証しません．

### 先に復元判定だけを残す

生成時に `--trace-run-pair 0:1 --trace-pr-placement generations`，`objects`，`boundary` または `outcomes` を指定したモデルでは，次のコマンドで復元だけを判定できます．実行済みの出力先を再利用せず，ログごとに新しいファイル名を指定します．

~~~sh
workflow-smv verify pair.smv --ctl-decision no_pr_object_restored --log restore.log --timeout 1800
~~~

指定できるのは隣の対応表 `pair.smv.map.json` のpropertiesにある，生成器が付けた式名です．初期状態と全域性は全変数で，選んだ1式はCOIで検査します．反例は出力しません．このモードは `--condition`，`--safety-only`，`--dynamic-reordering`，`--no-forward` と併用できません．

`formula_value` は安全性の式そのものの真偽です．上の式ならfalseが復元可能，trueがモデル内で不達です．未完了ではnullになります．`completed-with-unknown-coverage` ではdiagnosticsを併せて確認します．この結果からモデル化されなかった動作まで安全とは言えません．[検査の前提と測定](../experiments/provenance/v228/README.md)

#### 単独検査で前向きの到達集合計算を許す

~~~sh
workflow-smv verify pair.smv --ctl-decision no_pr_object_restored --ctl-forward --log restore-forward.log --timeout 1800
~~~

`--ctl-forward` は，指定したCTL式を解くときに限りNuSMVの `-df` を外します．従来の指定では `-df` で前向き計算を省略します．どちらも事前の初期集合・全域性検査を全変数で実施し，ログに両工程のフラグを残します．JSONの `domain_seconds` が前提の検査，`query_seconds` が指定式の検査です．合計を時間制限の対象にします．

長い依存関係で時間切れになった場合に比較できます．[合成26設定での計測](../experiments/provenance/v237/README.md)で速さが入力と式に依存しました．このオプションは `--ctl-decision` と併用するときだけ指定できます．

#### 単独検査の前提確認だけ初期の変数順を固定する

```sh
workflow-smv verify pair.smv --ctl-decision no_pr_object_restored --ctl-static-domain --ctl-forward --log static-domain.log --timeout 1800
```

`--ctl-static-domain` は，初期状態と全域性を確認する間だけ，NuSMVの初期の変数順を維持します．通常の動的な並べ替えをこの段階だけ止めます．job順への並べ直しは行いません．前提確認は全変数を使い，非空性や全域性を確認できない場合は後段の判定を行いません．対象式の検査中は従来どおり動的な並べ替えを使います．

`--ctl-decision` と併用してください．`--ctl-forward` の指定は任意です．指定しない場合も前提確認の条件と後段での変数順の扱いは同じです．処理時間はモデルによって異なります．[実測結果と正常・異常時の照合](../experiments/provenance/v292/README.md)．

### 全ての検査式と反例を残してBDDの設定を変える

```sh
workflow-smv verify pair.smv --job-order --monolithic --timeout 1800 --log grouped.log
```

- `--job-order` は変換時の対応表を使って，関連する変数をjobごとにまとめます．NuSMVの初期順を取得し，並べ替えた順序を読み戻して照合します．ログにはビット数，順序のSHA-256，準備時間が残ります．準備時間は制限時間に含みます．対応表の欠落や準備中の時間切れでは検査に進まず，ログに `job_order_error` を残します．
- `--dependency-order` は `--job-order` と同じ単位で変数をまとめ，runごとに直接の `needs` を使って並べます．親を全て配置済みのjobのうち，直近に配置した親を持つものを優先し，同順位なら元の番号順にします．両方式とも，開始前から存在するCache在庫の状態変数は作成jobに割り当てず，共有の変数として扱います．変更するのはBDDの初期変数順だけです．独立ジョブ間の実行順は制約しません．ジョブ名や依存先が解決できない場合は検査を中断します．`--job-order` との併用はできません．
- `--monolithic` はNuSMVの `-mono` を指定し，遷移関係を一つにまとめます．メモリのピークが増える場合があります．両オプションとも既定は無効で，個別に指定できます．

通常検査の初期集合，全域性，CTLの全式と反例出力を維持します．複数の反例があるとき，示される経路は設定によって変わります．`--dynamic-reordering` も指定すると，初期順は検査中に変わり得ます．`--condition`，`--ctl-decision`，`--safety-only` とは組み合わせられません．未使用のログパスを指定してください．

### まず真偽を集計し，必要な式だけ反例を取得する

次は `no_pr_artifact_boundary` を含むモデルと，その `.map.json` がある場合の例です．検査のたびに未使用のログ名を指定してください．

```sh
workflow-smv verify pair.smv --answers-only --job-order --monolithic --large-bdd-tables --timeout 43200 --log answers.log
workflow-smv verify pair.smv --property no_pr_artifact_boundary --job-order --monolithic --large-bdd-tables --timeout 43200 --log path.log
```

1. `--answers-only` は通常CTLの初期集合，行き止まり，対応表との照合を残して，NuSMVに反例を出力させません．JSONで `answers_only: true` のときは，偽の式があっても `witnesses` は空です．判定にはまず status を確認し，未完了の場合は途中の回答を採用しません．`completed-with-unknown-coverage` はモデルの検査が完了しても変換範囲に留保があります．
2. `--property` で反例を取得したい禁止式を指定し直せます．複数回の指定もできます．上の例の式が偽なら，対象とする権限差を伴う復元へ到達する経路があります．式の未収録，空の初期集合，時間切れは不達ではありません．
3. `--large-bdd-tables` はBDDのキャッシュと表の設定を拡大して，実効値と検査完了を確認します．指定しなくても上の二段階は利用できます．`--answers-only` は `--ag-only`，`--ctl-decision`，`--safety-only`，`--condition` と併用できません．通常の反例付き検査はこれまでどおり既定です．

### AGの反例で，進行位置から分かるジョブをSATに伝える

```sh
workflow-smv verify model.smv --log replay.log --job-order --monolithic \
  --property no_pr_artifact_boundary --ag-only --ag-pin-actor
```

生成したSMVと対応表を使います．`--ag-pin-actor` はAG専用の探索が終わった後，反例の入力を補うときにだけ働きます．遷移で `pc_jN` が一つだけ動いた場合に `actor=N+1` を指定し，それ以外はSATで入力を選びます．全状態を固定して再生し，出力の操作主体と最後の目標を照合します．指定した数はログの `ag_actor_pins` に残ります．補完できない場合は反例として返しません．

未指定の場合は従来どおり全入力をSATで選びます．入力の割当てが複数あるため，同じ状態列でも入力値や補完時間が変わることがあります．スケジューラの意味を変更した手書きのモデルでは使わないでください．

### 同じ保存世代の終了時の選択肢を全て調べる

`trace_pr_placement: boundary` のシナリオで，compile に `--exact-receipt-outcomes` を付けます．シナリオJSONの `"exact_receipt_outcomes": true` でも同じです．`--classify-receipts` が有効になります．追加は1世代に12式です．

全式の検査が完了したら `deliveries.object_0.saved.from_entry.exact_endings` を確認します．`object_0` はモデルの世代番号です．保存元は対応表の objects で確認します．`saved` を `sent` に替えると，送信runの終了直後を調べられます．

|例|有限モデルで分かったこと|
|---|---|
|`[["gain","missing"]]`|同じ進入直後から，権限差ありの復元とその世代の未復元のいずれにも進めます．他の組合せを持つ進入点はありません．|
|`[["gain"],["gain","missing"]]`|上記に加えて，終了するなら権限差のある復元しか残っていない進入点があります．|
|`[[]]`|進入点はありますが，そこからどの終了にも進めません．|
|`from_entry: null`|その進入点自体に到達できません．|

`plain` は対象世代を復元して権限差が一度もない終了です．内側の配列は同じ進入状態から可能な終了の全種類，外側は実現した組合せです．到達する状態数や経路数，必ず終了するかどうかは表しません．[実演用YAMLとコマンド](../examples/receipt-outcomes/README.md)．

### 保存後に結果が変わり得るかを調べる

[1行だけ違う2例](../examples/receipt-timing/README.md)を検査する場合は，次のコマンドを使います．

~~~sh
python3 -B examples/receipt-timing/show.py
~~~

独自の入力には次のように指定します．外部取消しと有効な取得候補の非選択を制限する場合の例です．

~~~sh
workflow-smv compile source.yml reader.yml --scenario settings.json --trace-run-pair 0:1 --trace-pr-placement outcomes --disable-cancel-input --require-artifact-selection --output pair.smv
workflow-smv verify pair.smv --dynamic-reordering --timeout 1800 --log outcomes.log
~~~

禁止する経路を指定しない場合，`outcomes` は `objects` と同じ主式・遷移に10問を追加します．Cは外部PR由来の受信候補が存在し受信側の全jobが待機，Dはさらに生成側全jobが終了した状態です．終了は指定した2runの全jobについて判定し，失敗やスキップ，取消しも含めます．

|Cでの式名|禁止式がfalseになった場合|
|---|---|
|no_pr_outcome_saved|Cに到達できる|
|no_pr_outcome_saved_yes|Cから復元して終了できる|
|no_pr_outcome_saved_no|Cから復元せずに終了できる|
|no_pr_outcome_saved_branch|同じ一つのCから，上の両方の終了に進める|
|no_pr_outcome_saved_stuck|終了に至る経路を一つも持たないCに到達できる|

`saved` を `sent` に替えるとDでの5問になります．C自体が不達なら，Cでの分岐も成立しません．まずCの到達を確認してください．`stuck` の不達は全経路が必ず終了するという意味ではありません．復元は指定run間の保存物のいずれかです．Cに存在した特定の世代の復元を要求する場合は，別途 `generations` の世代別の式を確認します．

#### 初期状態を同じにしたときの比較

`compile` に `--compare-initial-outcomes` を追加すると，`outcomes` でのみ，`no_pr_outcome_saved_same_initial` と `no_pr_outcome_sent_same_initial` を出力します．シナリオJSONでも `"compare_initial_outcomes": true` を指定できます．禁止経路の指定時は `pr` を `denied` に替えた経路別の2問も追加します．主検査式，初期条件，状態遷移は変わりません．通常のCTL検査か `--ctl-decision` で判定してください．

|どの禁止式が偽になったか|分かること|
|---|---|
|`_yes` と `_no` の両方|復元ありの終了と復元なしの終了が可能．上流ブランチなどの初期値が違ってもよい|
|`_same_initial`|同じ初期状態から両方の終了が可能．保存までの実行順が違ってもよい|
|`_branch`|同じ一つの保存状態から両方の終了が可能|

[3つの違いを実演する手順](../examples/receipt-timing/README.md#初期状態までそろえる)を用意しています．

`--disable-cancel-input` は全jobの外部取消し入力を0に固定します．`--require-artifact-selection` は通常操作成功・認可済みの単一名取得時に，有効な候補があれば選択を要求します．両方とも既定は無効で，シナリオJSONではそれぞれ `disable_cancel_input`，`require_artifact_selection` です．[仮定を変えた場合の比較](../experiments/provenance/v230/README.md)

#### 保存直後に結果が確定したか

`compile` の `--classify-completions` で検査式を追加します．シナリオJSONでは `"classify_completions": true` を指定します．標準の `boundary` では，違反の有無を `boundary_outcome` で検査します．`outcomes` では，復元の有無を全候補の `pr_outcome` と個別禁止の `denied_outcome` に分けて検査します．

保存中は `saved`，生成側終了後は `sent` を選びます．次は `boundary` の例で，最初に挙げたシナリオを用います．

```sh
D=$(mktemp -d)
E=examples/receipt-boundary
workflow-smv compile "$E/sender-read.yml" "$E/reader.yml" --scenario "$E/settings.json" --classify-completions --output "$D/pair.smv"
workflow-smv verify "$D/pair.smv" --ctl-decision no_boundary_outcome_saved_entry_only_yes --ctl-forward --ctl-static-domain --timeout 120 --log "$D/entry.log"
```

`formula_value: false` は，対象の保存状態に入った直後に，終了でき，かつ全ての終了で違反となる状態が一つ以上あることを示します．全ての保存状態がそうなるとは限りません．単独検査の前提と，対応表の診断も確認してください．全件検査では，[JSONのcompletions欄](../experiments/provenance/v327/README.md)に，進入直後の分類，一つでも該当する状態があるか，全ての状態で結果が確定しているかを分けて出力します．

|末尾|禁止式が偽のときに存在するもの|
|---|---|
|`_only_yes`，`_only_no`|終了でき，終了時の結果は片方だけになる状態|
|`_entry_only_yes`，`_entry_only_no`|対象条件が偽から真になった直後の，片方の終了だけに進める状態|
|`_entry_branch`，`_entry_stuck`|進入直後から両方の終了に進める状態，またはどちらにも進めない状態|
|`_may_block`|以後終了に進めない状態に至る経路|
|`_may_diverge`|終了せずに続く無限の経路．idleによる待機も含む|

`--assume-overwrite-delete` （JSONの `assume_overwrite_delete`）は上書き時の削除成功だけを仮定する感度比較です．保存stepの実行や新規作成を強制しません．[同一世代の復元](../experiments/provenance/v312/README.md)と[権限差まで含む検査](../experiments/provenance/v322/README.md)の実験結果を分けています．

### 指定した世代の受渡しを一つだけ禁止する

[同じ名前の世代を区別する例](../examples/receipt-policy/README.md)は，次のコマンドで試せます．

~~~sh
python3 -B examples/receipt-policy/show.py target/release/workflow-smv
~~~

`outcomes` のシナリオに次の項目を加えます．生成側・受信側は `trace_run_pair` で指定し，その中でどのjobとstepに注目するかを決めます．

~~~json
{
  "denied_artifact_route": {
    "from_job": "b", "from_step": "publish",
    "to_job": "report", "to_step": "inspect",
    "name": "card"
  }
}
~~~

stepは文字列ならYAMLで明示したID，整数なら展開後の0始まりの位置です．IDを推奨します．同じIDを別処理に再利用した場合は別途確認してください．通常jobの固定名の単一Artifactを対象とし，matrix展開，合成，複数候補をまとめて取得する操作，Cacheは規則の対象外です．対象を一意に結び付けられず変換が停止した場合は未判定です．

主式は `no_denied_artifact_restored` に変わります．対象の外部PRの保存物が指定した場所で実際に復元された履歴をHとして，`AG !H` が偽なら禁止した受渡しが可能です．受信側の実効権限も要求する場合は `no_denied_artifact_restored_contents_write` を確認します．入力の実行を制限する規則ではありません．対象外を含む全体の式も引き続き確認できます．

上表の `no_pr_outcome_` を `no_denied_outcome_` に替えると，Cでは指定世代が現存し，復元にはその世代と受信先の両方が一致することを要求します．`--ctl-decision` の引数に使えます．`--safety-only bdd-stages` は外部PRの起点，指定世代の保存，復元，権限付き復元の4項目に限ります．

対応表の `run_pair.denied_artifact_route` に選んだ規則と保存・受信・履歴の記号を記録します．規則付きのSMVと対応表を取り違えると検査を拒否します．古い規則付きモデルも，両方を同じ設定で再生成してください．この検査はファイルの取り違えを検出するためのものです．

### 受信と読取りを指定する

[合成例](../experiments/provenance/v41/synthetic.yml)では，先行stepが出力したパスのファイルを保存し，次のjobで復元して読みます．ローカルにビルド済みのworkflow-smvとNuSMVを使う場合の例です．

```sh
B=target/release/workflow-smv
D=$(mktemp -d)
"$B" compile experiments/provenance/v41/synthetic.yml --output "$D/result.smv" \
  --trace-lineage object_0:color.txt --lineage-receipt 1:0 \
  --lineage-destination /workspace/store/color.txt \
  --l2-site 1:1 --trace-write-scope contents --no-opaque-reads
"$B" verify "$D/result.smv" --log "$D/result.log" --timeout 60
```

jobとstepは展開後の0始まりの番号です．同じjobで受信より後の明示読取りを1か所と，権限を1種類指定します．保存物番号，メンバー，配置先は対応表で確認します．配置先が一意の場合は `--lineage-destination` を省略できます．読取りが一意に特定できない場合はエラーです．

`--l2-site` を付けると未信頼の起点と受信後の由来を追跡し，主検査式を `AG !l2_target` にします．`result.smv.map.json` の `l2_target` に検査対象が残ります．この例では式がfalseになり，指定の受信から権限付き読取りに至る実行がモデルにあります．初期在庫を起点にした場合は `initial_inventory` がtrueとなり，今回の実行で新たに保存されたことまでは示しません．

未知処理の影響を調べるには，新規出力先で `--no-opaque-reads` を外した場合も検査します．その場合だけ到達する結果は仮定に依存します．未表現，検査エラー，時間切れは不達に数えません．[99例での照合](../experiments/provenance/v41/README.md)も参照してください．

### 同じjob内の並行保存を検査する

1つの `parallel` にまとめた，固定の名前とパスを持つ1〜10個の通常の公式Uploadを扱えます．例えば以下を，2ファイルを作成したstepの後に置きます．

```yaml
- parallel:
    - uses: actions/upload-artifact@v4
      with: {name: report, path: note0.txt}
    - uses: actions/upload-artifact@v4
      continue-on-error: true
      with: {name: report, path: note1.txt}
```

この範囲では `--disable-cancel-input` またはシナリオの `"disable_cancel_input": true` が必要です．通常操作成功で同じ名前への後着は失敗するという仮定では，どちらが先に完了したかでjobの成否が変わります．モデルは未完了の子を遷移ごとに選択し，最後の子で失敗を反映します．`parallel_choice_j0_s1` がある場合，値は群の先頭を0とする子の番号で，jobのPCは合流まで群の先頭にとどまります．`map.json` の `steps[].parallel` に展開後の先頭番号firstと子数count，`source` に元のYAMLの位置を記録します．

同じ制約の保存が連続し，その全件を待つ場合も扱えます．例えば次のwaitで指定した順序は，保存に成功する順序を固定しません．

```yaml
- uses: actions/upload-artifact@v4
  id: first
  background: true
  with: {name: report, path: first.txt}
- uses: actions/upload-artifact@v4
  id: second
  background: true
  continue-on-error: true
  with: {name: report, path: second.txt}
- wait: [second, first]
```

待ち先のidは全件を一度ずつ同じ表記で指定してください．1件なら `wait: first` でも構いません．代わりに引数なしの `- wait-all:` を置くか，この群がjobの末尾であれば暗黙の待ち合わせも使えます．明示した待ち合わせは最後の子の遷移で扱います．`steps[].parallel.join` に種別と明示した場合の元のstep番号（0始まり）を残します．以降のSMVのstep番号には待機専用stepを含めません．[全件待ちの対照](../experiments/provenance/v361/README.md)を参照してください．

背景保存と同期の間に通常の保存を挟む[混合実行](../experiments/provenance/v366/README.md)も，同じ制約の公式Uploadなら，群全体で10件まで扱えます．通常の保存を前景と呼びます．前景が完了するまで，その後の子は起動しません．未許容の前景失敗は後の子をスキップさせますが，先に起動した背景は完了できます．この形では `steps[].parallel.foreground_mask` があり，群の先頭をビット0として前景の位置を示します．明示のwaitでは背景の全員だけを指定します．

子のif，動的なパスや名前，同期前の出力依存，上書き，外部取消し，部分待ちや，同期前に通常のコマンドを挟む場合は範囲に含みません．未対応の入力には `unsupported-step-scheduling` を返します．[検証した入力とモデルの制限](../experiments/provenance/v346/README.md)を確認してください．

### どの失敗を許容したか

step単位の `continue-on-error` はそのstepの失敗を許容し，通常の後続stepも実行できます．job単位ではjob内部の失敗を残し，run全体の失敗に含めません．依存先が許容した失敗を成功として扱う場合，診断に `assumed-tolerated-job-result` を残します．[固定値または展開済みのmatrixだけで決まる条件](../experiments/provenance/v352/README.md)を扱い，それ以外は `unsupported-job-failure-policy` で区別します．[同じ実行から復元先が変わるかを比較する例](../examples/branch-at-save/README.md)も参照してください．

### 依存先の成功をどこまで要求するか

既定ではjobの暗黙の成功条件と明示的な `success()` は，直接の依存先を調べます．`--require-successful-ancestors` またはシナリオの `"require_successful_ancestors": true` を指定すると，その前の依存先も含めて全員の成功を要求します．この条件を付けた場合は対応表にも記録します．途中のjobが `always()` で実行される場合などの[前提を比較するための設定](../experiments/provenance/v380/README.md)です．`needs` の値を読める範囲自体，job内のstepの成功条件，別のrunの成否の判定は変更しません．

### 保存した外部Composite Actionを指定する

`compile --composite-sources FILE` で[参照と原本の対応](../experiments/public-cases/tanstack/composite-contracts.json)を指定できます．JSONのキーは呼出し参照，値の `path` は作業ディレクトリから読む原本，`sha256` はそのダイジェストです．自動のネットワーク取得は行いません．[対応範囲](implementation.md#外部composite-actionの部分展開)を確認してください．

[複数階層の呼出し](../experiments/provenance/v382/README.md)は呼出す各原本を同じ対応表へ登録します．[相対パスを使うローカルのAction](../experiments/provenance/v383/README.md)は，例えば `./.github/actions/note` をキーにし，その値に `path`，`sha256` のほか `"assume_workspace_snapshot": true` を付けます．参照と同じ文字列を使用してください．この指定は，呼出し時点で同一内容の定義が存在するという仮定を置きます．実行中のcheckoutや原本の書換えは確認しません．仮定の診断 `composite-workspace-snapshot` を確認してください．

[静的なmatrixとComposite入力](../experiments/provenance/v392/README.md)では，例えば呼出し元の `with` に `name: ${{ matrix.tag }}` を指定し，内部のUploadで `name: report-${{ inputs.name }}` と書けます．対象の全行でtagを確定できることが必要です．行ごとに別名で保存する場合は受信側の指定にも名前の違いが現れるかを確認してください．`composite-unused-input` は固定した原本の内部で使わない引数のenv参照を省略したという診断です．

`python3 experiments/stage4/composite/check.py` で[固定事例の対策前後](../experiments/stage4/composite/README.md)を検査できます．この例では別途，保存領域とhashFiles結果，scenarioの `assume_pr_merge_checkout` を仮定しています．

## Web画面

**Workflow Lens** のトップ画面は一括検査．YAMLの名前と `workflow_run.workflows` で外部PRの送信・受信の候補を対応付け，Rustの変換結果に対してNuSMVで復元と権限差を検査する．「解析ビュー」ではYAMLの行，SMVの原文，NuSMVの経路を並べて表示する．[手で追う例](../examples/validated-transfer/README.md)と同じ基本例もある．

### 配布版の起動

リポジトリ直下で以下を実行し，[検査画面](http://127.0.0.1:8766/)を開く．初回ビルドにはネット接続が必要．終了は `docker compose -f compose.lens.yaml down`．

```sh
docker compose -f compose.lens.yaml up -d --build
```

[入力条件・上限とZIP配布手順](../tools/visualizer/README.md)を参照．一括検査の生成物は各組の終了時に削除する．Docker版の解析ビューのファイルはコンテナの一時領域にのみ保存し，停止すると消える．

軽量なソース一式をZIPにするには `python3 tools/visualizer/package_lens.py outputs/Workflow-Lens-source.zip` を使う．イメージを同梱する場合は，上でビルドした `workflow-lens:local` を `docker image save -o /tmp/workflow-lens.tar workflow-lens:local` で書き出し，別の出力名と `--image /tmp/workflow-lens.tar` を指定する．いずれも既存ZIPには上書きしない．

開発時の対照試験は，リポジトリ直下で `VIZ_COMPILER="$PWD/target/release/workflow-smv" VIZ_NUSMV="$(command -v NuSMV)" python3 -B tools/visualizer/check_pairs.py` を実行する．release版の現行バイナリとPyYAMLが必要．第539回の登録済み384設定のうち外部forkの192設定を同じ実行条件で検査する．これは実OSSの正解率を測る試験ではない．

### ローカル起動

リポジトリ直下で次を実行し，[Workflow Lens](http://127.0.0.1:8765/)を開く．停止は端末で Ctrl+C．Rust，Cargo，NuSMV 2.7.0，初回のPython環境作成にはuvを使う．

```sh
./tools/visualizer/start.sh
```

標準ではRustのrelease版をビルドする．ビルド済み実行物の指定には `VIZ_COMPILER`，NuSMVの指定には `VIZ_NUSMV` を使う．いずれもパスで指定する．別ポートにする場合は `VIZ_PORT=8767 ./tools/visualizer/start.sh`．ローカル版の解析ビューの入力，生成物，ログは `outputs/visualizer-next/runs/<解析ID>/` に残る．ローカル利用専用で，YAMLに含まれるShellやActionは実行しない．機密情報を入力しないこと．

### 送信側1本の変換を学ぶ

[変換を学ぶ](http://127.0.0.1:8765/?lesson=1#write)では，基本例の送信側だけをコンパイルして，YAMLの行，実際のIR，SMVの抜粋を並べる．「ファイル生成」と「成果物の保存」を順に選び，[保存条件を変えた例](http://127.0.0.1:8765/?lesson=skip#save)と比べる．ここで選ぶ式は `AG !untrusted_saved` で，受信側が必要な権限差の検査とは区別している．[行番号と遷移規則の読み方](../examples/validated-transfer/one-yaml.md)も参照．

### まず1本の経路を読む

1. [解析ビュー](http://127.0.0.1:8765/explorer)の基本例は最初の保存を選択して開く．S2，S3，S5の順に選び，作業ファイルだけがある状態，成果物を保存した状態，別jobが受け取った状態を比べる．左右キーも使用できる．
2. YAMLのstepを押すと，表示中の経路にある場合はその処理直後に移動する．複数回現れた場合は最後を選ぶ．経路にないstepは候補の式だけを表示する．「中間表現 IR」で操作と世代の対応を確認できる．
3. 右の差分から変数を押すと，SMVの宣言・初期値・更新規則へ移動する．nextの参照値は更新前，DEFINEは現在の状態．式中の変数から別の定義へ移動できる．「全文」は検索対応．32 MiBを超えるモデルはダウンロードで確認する．
4. 「受信側を読み取り専用に」と「取得権限なし」を比較する．前者では受け取っても違反は成立しない．後者は取得が失敗する．「同名の成果物を上書き」では旧世代が消えてから新世代が作られる順序を追える．
5. 「編集」で現在の入力を変更できる．「YAML を開く」では複数ファイルの読込みと貼付けができ，先頭をrun0にする．独自入力の解析条件は既定で未指定．必要に応じて例題の2実行条件を選び，「実行条件」でシナリオ・検査式・時間上限を変更する．

### 判定と経路の違い

- 既定の例題は `AG !pr_artifact_boundary` を検査する．FALSE なら権限差のある復元に至るモデル内の反例を表示する．TRUE なら，別の照会で全jobが終了した状態までの一例を探す．この終了例は不達の証明には用いない．「診断・ログ」から元の検査結果と終了例のログを分けて取得できる．
- 問いの選択に応じてCTL式は変わる．初期状態が空，対象となる共有物がない，検査の時間切れ，解析失敗などを安全と読み替えない．診断がある場合は仮定・未対応範囲を確認する．例題のシナリオは空のCache在庫を仮定する．
- 「遷移図」は同じモデル・経路と選択位置を[従来の画面](http://127.0.0.1:8765/classic)に引き継ぐ．job・step図は候補規則，SMV状態列は選んだ経路の実際の状態．全状態空間の列挙ではない．従来の画面では外部workflowの参照元指定やシミュレーションも利用できる．
- 例題は[第577回](../experiments/provenance/v577/README.md)の6設定に対応する．Web実行時にはRustとNuSMVを起動する．Leanは実行しない．可視化用の `visual_write_j*` は any-write の補助観測であり，主式の contents 権限とは区別する．

## 開発時の確認

```sh
docker compose build dev
docker compose run --rm --no-deps dev python3 experiments/evaluate.py controls
docker compose run --rm --no-deps dev cargo fmt --all -- --check
docker compose run --rm --no-deps dev cargo clippy --locked --offline --all-targets -- -D warnings
```

研究用の重い検証はXeonのDockerで実施します．接続は`ssh iisec@iisec-xeon`です．
Mac向けcomposeのメモリ上限を，Xeon評価の条件として流用しません．
XeonでWeb画面を起動した場合は，Macで`ssh -N -L 8765:127.0.0.1:8765 iisec@iisec-xeon`を使います．

## 結果の探し方

Gitで共有する[評価結果](provenance/dec23-day.md)と[再現手順](../experiments/provenance/v244/README.md)から，実験ごとの記録を確認できます．

ローカルの `outputs/00_確認用/` には，入力・実験証拠・過去の試行をまとめています．このフォルダはGitの管理対象外です．
分類は原本への相対リンクです．入力・モデル・ログと，既存スクリプトの保存先は移動しません．
`python3 tools/organize_outputs.py`で更新し，`--check`を付けると変更せずに点検します．
新しい保存先は「未分類」に現れます．結果の真偽や，安全・危険を自動で分類する機能ではありません．

## 旧資料の確認

```sh
tar -tzf docs/archive/2026-12-03-documents.tar.gz
tar -xOf docs/archive/2026-12-03-documents.tar.gz docs/boundary-pattern-inventory.md
```

1行目は旧資料の一覧，2行目は公式操作の最小YAML集を表示します．展開や上書きはしません．
他の原本は2行目の末尾を[原本一覧](archive/manifest.json)のpathへ置き換えます．
旧資料のコマンドは当時の配置です．現在の実行手順はこのページを使います．

## 名前のある保存メンバーの受信を観測する

`compile` に `--trace-member-receipts` を指定すると，復元したファイルを後のShellが読まない場合も，モデル内にある具体メンバーの受渡しを調べられます．scenarioの `trace_member_receipts: true` でも有効になります．既定では出力しません．

`.smv.map.json` の `member_receipts` は受信Job・Step，保存物，メンバー名，配置先ごとの**候補**です．`received` の指す履歴は復元効果とそのメンバーの存在が同じ遷移で成立したとき，`untrusted` はさらに当該メンバーに未信頼の由来があったときに真になります．`--trace-write-scope contents` も指定すると，`scoped_write.contents` に未信頼の受信と受信側の実効contents書込み権限を同時に要求する式名が入ります．名前のない領域やlookup-onlyは含めません．候補がないときはフィールドを省略します．

この履歴は取得した事実だけを保持し，後から値が上書きされても消えません．読取り時の由来の証明に単独で使わないでください．[合成例での検査条件](../experiments/provenance/plan.md)では，供給元と取得地点を一つに絞り，読取り地点まで同じ経路をたどります．

### 指定メンバーを再保存後まで追う

最初に通常の `compile` で出力した `.smv.map.json` の `objects` と `members` から起点を選び，同じ入力で指定します．以下は起点が `object_0` の `entry.txt` の場合です．

~~~sh
workflow-smv compile 0.yml 1.yml --scenario scenario.json \
  --trace-lineage object_0:entry.txt --trace-write-scope contents --output traced.smv
~~~

`lineage.states` は現在の影響，`snapshots` は保存時点，`reads` は明示読取り履歴，`rights` は権限条件です．`limits` と通常の診断を併読してください．起点は1回につき1つです．判定の方法と未対応範囲は[追加規則](provenance/lineage.md)に記載しました．

以下のCache用オプションはすべて既定で無効です．`--share-cache-guards` は既存の取得候補式を共有します．`--share-cache-save-guards` は保存条件を共有します．`--compact-cache-priority` は取得候補の共有を含み，同順位での最大時刻を共通式にします．式が短くても検査時間が増える例があります．

### 原本がない外部再利用workflowの呼出し元だけを調べる

通常は `--workflow-source REF=PATH` で参照先の原本を指定します．原本が手元にない場合に限り，次の追加指定で呼出し元の条件，依存関係と呼出しの成否を確認できます．

~~~sh
workflow-smv compile caller.yml --external-call-control-only --output caller-control.smv
~~~

対象となる外部参照があれば，対応表の `analysis_mode` は `external-call-control-only` です．`ir.jobs[].unresolved_call` に参照を記録します．内部処理，生成物，出力値が欠けるので，通常の安全性命題は出力しません．`no_call_jN_done` などの否定命題に反例があれば，その抽象モデル内で該当状態への経路があると解釈します．呼出しの成否は通常のStepに設定する `--operation-outcome` の値から独立させています．

原本が登録済みならその内容を優先します．ローカル参照先の欠損や指定原本の不正をこの指定で補うことはありません．[検査の範囲](../experiments/provenance/v3/control-plan.md)も確認してください．

### Cacheの候補数が多い場合

`--constrain-cache-priority` で，各順位の最新時刻を一意に指定する遷移制約を生成します．`--share-cache-save-guards` を併用できます．最新時刻の求め方は `--compact-cache-priority` と同時指定できません．既定では従来の候補間比較を使用します．[式の意味と2モデルでの測定結果](../experiments/provenance/v3/addendum.md)

### 保存物の選択と，個別ファイルの復元を区別する

`--trace-object-receipts` を指定すると，`.smv.map.json` の `object_receipts` に，Job，Step，保存物番号，配置先，観測記号が出ます．scenario JSON では `"trace_object_receipts": true` を使います．既定は無効です．

- `received` はその保存物を選択して復元する遷移があったという履歴です．ダウンロード操作やCacheの検索が存在するだけでは成立しません．lookup-only の検索は復元に含めません．
- `untrusted` はその時点の保存物全体の未信頼性との積です．どのファイルが未信頼かは断定できません．
- `--trace-member-receipts` は相対名が分かるメンバーに限って実際の配置をモデル内で記録します．`--trace-lineage` は特定した1つのメンバーの後続の内容への影響を追います．
- 観測記号の存在は候補があることだけを示します．履歴が到達するかはNuSMVで別に調べます．取得後の削除で過去の受信履歴は消えません．

## Artifactの入力が存在すると仮定する検査

対象はモデル化した通常の `actions/upload-artifact` です．既定の変換規則は保持しています．同じ入力を次の3条件で比較できます．

|compile の指定|実行時に要求すること|
|---|---|
|`--trace-upload-presence`|観測のみ．元の許可された遷移を変えない|
|`--assume-upload-input`|正の指定に一致する入力が1つ以上ある．除外後に空でもよい|
|`--assume-upload-present`|選択後も1つ以上残る．より強い前提での感度試験|

下2つは観測を含み，併用できません．scenarioキーはそれぞれ `trace_upload_presence`，`assume_upload_input`，`assume_upload_present`（真偽値）です．適用した前提は対応表の `upload_presence` と診断に記録します．名前候補を具体化できない場合，その候補に制約は掛かりません．対応しないAction，Cache，merge等に適用されると解釈しないでください．

まず `upload_presence` で元YAMLの位置と `assumed` を確認してください．各行の `available`，`empty`，`unresolved` は実行位置における選択後の非空，空，名前未解決の状態です．入力を仮定した場合の `input_empty` は除外前の空性を表します．いずれも「次にこのjobが選ばれた」ことまでは要求しません．`attempted` は実際にstepを実行した履歴です．各記号を否定した `AG !記号` の反例が成立例です．`attempted` が不達なら，その先の受信が不達でも安全性の根拠にできません．未解決名による失敗も実行に含まれるので，必要に応じて `upload_j0_s1_resolved` のような同じstepの名前解決条件と組み合わせます．

### 単一パスの型だけを外部指定する場合

`path: pkg` が通常ファイルを指すという別の根拠があれば，次のようなscenarioを指定できます．この例は展開後のjob 0，step 1（0始まり）を照合し，そのjobの `/workspace/pkg` を通常ファイルとして扱います．

```json
{
  "upload_file_roots": [{"job": 0, "step": 1, "path": "/workspace/pkg"}],
  "trace_member_receipts": true,
  "assume_upload_input": true
}
```

通常ファイルという宣言だけでは生成されません．末尾のスラッシュ，複数指定，glob，追跡中の子との矛盾等は拒否します．入力の型が分からない場合は仮説を追加した実験だと明示してください．[小規模な再現手順](../experiments/provenance/v16/README.md)．

## 復元後に未知の処理がある場合

同じYAMLについて `compile --trace-opaque-reads` と `compile --no-opaque-reads` を比較できます．どちらも `--trace-uses` を含みます．前者では遷移ごとに読む・読まないを選び，後者では未知処理の読取りを全jobで禁止します．scenarioでは `trace_opaque_reads` と `no_opaque_reads`（真偽値）です．両方を有効にすると禁止条件になります．

対応表の `opaque_reads.sites` と `privileged_explicit_file_read`，`privileged_opaque_may_read` を確認してください．既定の主判定は利用可能性のままです．未知処理の選択だけでは個々のファイルの利用や権限操作への影響を示せません．[再現手順と前提](../experiments/provenance/v17/README.md)

## 復元先の追跡範囲

`--trace-received-reads` は通常の追跡範囲で，共有由来の明示的な読取りと未知処理の選択を観測する．`--track-received-paths` は同じ観測を有効にし，保存物の展開先として列挙できる具体名も作業領域に加える．どちらも `--trace-member-receipts` と `--trace-opaque-reads` を含む．scenarioでは `trace_received_reads` と `track_received_paths`（真偽値）を指定できる．

1. 対応表の `received_reads.added` と `missing` は，追加した宛先と未追跡の宛先をそれぞれ job 番号とパスの組で示す．後者が残る場合は個別由来の集約命題を発行しない．
2. `--trace-lineage object_0:item.txt` 等を併用すると，明示読取りではその命令の直前，未知処理ではその遷移の直前に指定由来が残っていたかを記録する．利用候補がない場合，空の論理和の不成立から実際の非利用を推論しない．
3. 未知処理には読取りを選ぶ経路と選ばない経路がある．`--no-opaque-reads` を追加すると読取りを禁止する対照になる．禁止条件の不達を通常の検査へ流用しない．

パスを加えた場合は未知処理の書込み先も増え得る．もとの遷移に対する観測だけの追加とは区別する．[第18回の設計と検査](../experiments/provenance/v18/README.md)

`--per-path-opaque-reads`（scenario の `per_path_opaque_reads`）は，未知処理が追跡パスの任意の部分集合を選べる方式．`--trace-received-reads` を含む．`--track-received-paths` は独立に指定する．対応表の `opaque_reads.path_choices` はファイル変数から入力変数への対応．読取りには job の `may_read_j` と当該パスの選択の両方を必要とする．領域も1つの追跡対象なので，領域だけを選んでも具体メンバー全体を読んだことにはならない．

## 未知の処理の入力と出力を分ける

`--opaque-flow`（scenario の `opaque_flow`）は未知処理が生成した出力に共有由来を伝える条件を指定する．各方式とも `--trace-received-reads` を含む．入力の選択単位は `--per-path-opaque-reads` で別に設定する．

|指定|読取りがあったときの新規出力|
|---|---|
|省略|従来どおり未信頼で共有由来の入力を出力全体に反映する|
|`all`|信頼度を問わず読み取った共有由来を全出力に伝える|
|`per-output`|各出力に，読み取った共有由来をまとめて伝えるかどうかを選ぶ|
|`per-edge`|各入力と出力の組ごとに依存するかを選ぶ|

後の2方式は各遷移で入力変数を選び直す．未信頼の読取りの影響も同じ選択に従う．Job自体が受ける別の影響は残る．`per-edge` の依存選択はjobの追跡パス数の2乗なので，まず小さい例で使う．生成する値そのものが入力と等しいとは仮定しない．

`--lineage-require-untrusted`（scenario の `lineage_require_untrusted`）を `--trace-lineage` と併用すると，指定した起点に未信頼性がある場合だけ由来の印を付ける．信頼度の異なる複数の入力が合流する例で，結果の未信頼性を各起点へ逆に割り当てないために使う．[検査例](../experiments/provenance/v19/README.md)

### 復元後に次に動く処理を調べる

`--trace-receipt-windows`（scenario の `trace_receipt_windows`）は，`--trace-object-receipts` と `--trace-received-reads` を含む．`receipt_windows` に，受信候補より後にある同一jobの未知処理と，その直前の状態式を記録する．対応する地点がない方式の観測変数は作らない．

|観測記号|成立する条件|
|---|---|
|`receipt_window_adjacent_allow`，`receipt_window_adjacent_deny`|直前のstepで受信し，今回の未知処理を実行|
|`receipt_window_skip_only_allow`，`receipt_window_skip_only_deny`|上記のほか，受信から今回の未知処理までのstepがすべてスキップされた場合も含む|

`allow` は当該遷移でjobの読取り入力が真，`deny` は偽．処理失敗前の機会を含む．パス別に選ぶ方式でもjobの入力だけを見る．この履歴は当該ファイルの存在や利用を要求しない．実ファイルの読取りや信頼境界違反の証拠には使えない．追加変数は観測専用で，既存の読取り履歴や主性質に加算しない．[実験の説明](../experiments/provenance/v24/README.md)．

### 個別名を列挙していないCacheの保存も追う

`--trace-cache-residuals`（scenario の `trace_cache_residuals`）には `--trace-receipt-windows` の観測も含む．複数パス・globの保存で，追跡ファイル以外の一致物を表す `cache_other_*` が真のときに保存した場合，`cache_residual_saved_object_N` に記録する．同じ保存物を選んだ受信に限って，上記の順序と読取り許可を調べる．

例えば `cache_residual_receipt_window_skip_only_allow` は，この保存物を受信した後，途中のstepがすべてスキップされ，次に実行された未知処理が読取りを許した履歴．対象を開いたことや内容への依存，個別のメンバーの存在は要求しない．初期在庫やArtifactはこの追加観測の対象外．[検査例](../experiments/provenance/v26/README.md)．

### 同じメンバーを受け取る地点を区別する

1. `--trace-member-receipts` を指定して変換し，map.json の `member_receipts` から対象の object，relative_path，job，step，destination を確認する．番号は展開後の0始まり．
2. 例えば `--trace-lineage object_0:color.txt --lineage-receipt 1:0 --lineage-require-untrusted --track-received-paths --trace-write-scope contents` を追加する．シナリオでは `"lineage_receipt": [1, 0]`．同じ起点から同じ地点への具体的な受信先が1つであることを要求する．
3. `lineage.via_receipt` が意図した受信先に一致することを確認する．`received_reads.explicit` から指定したsiteの `member_privileged_untrusted_read` と，当該siteの対象権限を同一の実行で検査する．選択した受信地点を通ることを強制するオプションではない．

[合成例と再現手順](../experiments/provenance/v36/README.md)．指定しなければ従来どおり，そのメンバーを起点にするすべての受信を対象にする．

## 型が未確定の保存と依存入力の扱い

- `--match-cache-demands` は未知のCache内のファイル名を復元先から逆引きするとき，lookup-onlyを除外し，取得の候補となり得る保存物に限定します．取得専用の動的出力キーでは従来の広い候補を残します．このオプションで名前が減っても，不達を証明したことにはなりません．[比較手順](../experiments/provenance/v61/plan.md)
- `--branch-cache-kind` は単独Cacheが通常ファイルだと仮定できる場合の観測を追加します．既定は無効です．対応表の `cache_kind_conditions` と受信ごとの `cache_kind_condition` で仮定を識別します．対象を `--trace-lineage object_0:.` のように指定した場合も，受信と起点のタグの両方に同じ仮定が必要です．[対象と限界](../experiments/provenance/v55/README.md)
- `--branch-upload-kind` は型を決められない単一のArtifactパスに限り，通常ファイルの仮説をSMVの初期条件で選びます．仮説に依存するメンバーと，元から名前を追えたメンバーは別に集計します．[型の検査](../experiments/provenance/v44/README.md)
- `--opaque-flow per-edge --group-opaque-edges` は未知処理の入力が各出力に伝える共有由来・未信頼性・起点タグについて，同じ寄与をまとめる実験用指定です．元の依存ビットを個別に固定・観測する実験では付けません．[比較条件](../experiments/provenance/v45/plan.md)

いずれも省略時は無効です．型の仮定に依存するかを確認するときは，同じ入力・同じ観測項目で型の指定なしと比較します．型の指定なしではメンバーを表現できない場合，その側の答えは未表現です．

## 長いjobの変換

`compile --step-limit 259` のように展開後の1 jobに含められるstep数を明示できます．指定しなければ上限は64です．上限を超えた場合は後続を切り捨てず変換を拒否します．`--no-job-limit` を付けてもstep上限は変わりません．SAT帰納法の上限や実行時間は別に設定します．

## 主検査式の安全性だけを検査する

生成済みのSMVとその対応表に対し，`AG !状態名` 形式の主検査式を1件だけ調べるオプションです．既定の `verify` は従来どおり全域性も検査します．合成データで比較するには，上の「受信と読取りを指定する」で作った `$B` と `$D` を使います．

~~~sh
"$B" verify "$D/result.smv" --log "$D/sat.log" --safety-only sat --timeout 300
"$B" verify "$D/result.smv" --log "$D/bdd.log" --safety-only bdd --timeout 300
~~~

`reachability` は有限の遷移列で対象の状態に到達できるかを示します．到達例があるとき `property_value` は false です．反例の原文は各ログに残ります．このモードでは他の検査式と `check_fsm` を実行しません．遷移の全域性や実環境での安全性は結論できません．`diagnostic_codes` と変換時の仮定も確認してください．

SATはzigzagによる帰納検査の上限を既定で32とし，明示的な証明または反例が得られない場合は `unknown` にします．BDDは後向きの不変条件検査です．初期状態が空，時間切れ，照会不一致などでは正常判定を返しません．`--condition` との併用はできません．

SATで `inconclusive` が返った場合，例えば次のように同じモデルの帰納検査上限を増やせます．`--sat-bound` は正の整数で，`--safety-only sat` 専用です．秒数の上限は `--timeout` で別に設定します．結果JSONの `bound` に使用した上限が残ります．照会の途中で時間切れになれば，深さに達していなくても未決です．

~~~sh
"$B" verify "$D/result.smv" --log "$D/sat96.log" --safety-only sat --sat-bound 96 --timeout 300
~~~

## 初期集合と全域性

通常の `verify` では，有限の実行における初期状態の有無を `initial_states_nonempty` に，CTLのFALSEに反例が得られたかを `ctl_initial_states_nonempty` に記録します．初期状態があっても先へ進めない場合があります．`empty-initial-domain`，`non-total-model`，`empty-ctl-initial-domain` はいずれも完了した安全判定に含めません．[行き止まりを含む対照](../experiments/provenance/v66/README.md)

## 全域性と全検査式を残したまま変数順を変更する

通常の検査で長時間かかるとき，`--dynamic-reordering` を付けるとNuSMVの `-dynamic -ctt` で全域性と全CTLを検査できます．主式だけに絞るオプションとの併用はできません．短い入力ではかえって遅くなる場合もあります．[同じ128条件での比較](../experiments/provenance/v48/README.md)

~~~sh
"$B" verify "$D/result.smv" --log "$D/reordered.log" --dynamic-reordering --timeout 300
~~~

## 別run間の復元を検査する

リポジトリ直下で `python3 experiments/provenance/v85/demo.py "$PWD/target/release/workflow-smv"` を実行すると，固定した合成入力だけで3例を確認できる．[準備と期待結果](../experiments/provenance/v85/README.md)．入力中の処理は実行しない．

1. `compile` で2本以上の定義を入力し，`--trace-run-pair 0:1` を付ける．番号は入力順のrun番号である．この組から選ばれる具体的なメンバーのいずれかが作業領域に配置されるかを検査する．主式は `no_run_pair_placement`．
2. 一つの保存物を追う場合は，同じオプションに `--trace-lineage object_N:相対名` と `--lineage-receipt JOB:STEP` を追加する．複数の宛先があれば `--lineage-destination` に展開後の絶対パスも指定する．番号とパスは同じ版の対応表の `run_pair.placements[].receipt` で照合する．番号は展開後の全jobを通した0始まりで，run内の番号とは異なる．
3. 対応表の `primary_property` が `no_run_pair_selected` で，`run_pair.selected` が指定した配置の記号であることを確認する．`verify --safety-only bdd` 等では主式だけを検査する．個別指定に失敗した場合は集約結果へ戻さない．未表現，時間切れ，空の初期集合は不達に数えない．
4. この照会は配置の事実を扱う．受信時の権限や外部fork起点，後続の利用，受入れ方針の違反を自動で意味しない．`--l2-site` と `--lineage-require-untrusted` を組み合わせず，目的別に照会する．単一名取得で選択可能な物があるときに未選択を除外する比較だけに `--require-artifact-selection` を用いる．[仮定の範囲](../experiments/provenance/v84/README.md)．
