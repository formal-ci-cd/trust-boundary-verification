# 同じ成果物を復元したかを実測と照合する

[全15組の対応表](pairs.tsv) ／ [方式Aの結果と限界](../../../docs/provenance/method-a.md) ／ [PRの事前予測](plan.md) ／ [失敗許容の事前予測](../v535/plan.md) ／ [出力分岐の事前予測](../v537/plan.md)

## 比較単位

同一リポジトリで送信と受信を1回ずつ実行したものを1組とする．PRの11組と，手動起動の補助4組は分けて数える．登録は 183b210，d1f93ea，6166099．再利用定義やCompositeの定義は参照資料．1組を複数の条件で検査しても観測数は増えない．

|対象|同一リポジトリの設定数|外部forkを仮定した設定数|検査式数|実測値・照会|
|---|---:|---:|---:|---|
|PR 11組|11＋削除成功固定3|10＋削除成功固定3|265|[実測](observed.json)・[照会](records.json)|
|失敗許容 2組|2|0|18|[実測](../v535/observed.json)・[照会](../v535/records.json)|
|先行出力 2組|2|0|22|[実測](../v537/observed.json)・[照会](../v537/records.json)|

実測で保存したIDを送信ジョブ名とステップ位置の組に置き換える．取得ログのrun ID，保存・取得時のArtifact ID，残存する一覧の名前・ダイジェストと取得ログの期待ダイジェスト，読み取ったテキストを突き合わせた．IDはSMV上の世代に対応させる．受信がスキップされた guard はダウンロードログがない．定義名，イベントとコミットで対応させたが，取得元run IDの直接照合はできない．absent は別名での取得失敗であり，受渡し候補を要求した変換は no-object-candidate で拒否される．候補を要求しない同じ入力で終了結果のみ照合した．

## 何を検査したか

[check531.py](check531.py) は，終了した状態，ジョブの成否，見えるステップの outcome と conclusion，残った世代，起動したジョブの contents 書込み可否，取得した世代，保存先の共有属性・テキストのうち，対象に存在する項目を一つの論理積 joint にする．権限は起動ログに基づき，実際の書込みを試していない．ジョブ単位の失敗許容は生のジョブ結果と，送信の成否を条件に起動する受信側を組にして確認した．ワークフロー全体の結論に独立したSMV変数を追加したわけではない．

- 各 q に対し `AG !observed_q` が偽のとき positive が真になる．joint は同一の終端での同時成立，other はいずれかの項目が違う終端の存在を表す．fork_boundary は時系列上の独立した到達照会で，joint への追加条件にはしていない．
- 既定のCTLSPECを照合用の式に交換し，元の遷移部は維持する．初期状態の存在，デッドロックなし，式と回答の一対一対応を確認する．[保存値の検算](verify531.py)は式の結合，禁止式の極性，回答数，観測値の指紋，シナリオ，対照の成否を確認する．回答だけを求める設定で，逐次的な実行履歴との一致は検証していない．
- 事後に別解のある2組を詳しく検査した．[追加20式](alternatives.json)は同一リポジトリの既存4設定を再利用し，観測項目を満たす候補同士の重複と，どの候補にも当てはまらない終端も照会した．ともに4設定で不達．全状態や実環境の実行を列挙したという主張には使わない．

## 照合時に直した点

1. 受信定義は main 上にあるが，受信が参照する送信イベントの head_branch は sample．初回は両方を main として初期状態を失った．また，候補なしでは object_receipts が省略されるため，空の候補として読めるようにした．
2. matrix の一括遷移で120秒の時間切れが1件あった．同じ照会を分割遷移で再試行したときの所要時間は約0.147秒．採用した全条件は同じ分割設定で測り直した．時間切れの試行から真偽は得ていない．
3. 第537回の未選択行を skipped として初回の joint が不達になった．当該行のジョブは実機で生成されていない．SMVの依存上は done で，各ステップは pending．未選択側の全ステップが未実行で，その側の保存がなく，skipped にもならないことを追加照会した．Composite内部で個別に観測できないステップの結果は補っていない．

## 再現

リポジトリのルートで実行する．1行目は公開値の検算，2行目は異常系，3行目はビルド，4行目は同じYAMLからSMVを生成してNuSMVで照会する．NuSMV を PATH に置き，未作成の作業先を使う．GitHubへの接続は不要．実行物の指紋が異なる場合は表示し，観測値，条件，SMV，検査式，診断と回答の差を拒否する．

```sh
python3 -B experiments/provenance/v531/verify531.py
python3 -B experiments/provenance/v531/test531.py
cargo build --release --locked
sh experiments/provenance/v531/run531.sh target/release/workflow-smv outputs/hosted-replay-new
```

実測の再集計は原記録を保有する環境に限る．送信・受信の各runに対して，Actionsのrun情報を `sender-名前.json`，ジョブ一覧を `sender-名前.jobs.json`，ログを `sender-名前.zip` とし，受信側は sender を receiver に置き換える．送信のArtifact一覧は `sender-名前.artifacts.json`．取得は有効期間内に行った．実測側の変更を確認する際は各runに対応する版の定義ファイルも必要．非公開の識別子，生ログ，ホスト名は公開データに含めていない．

```sh
V=experiments/provenance
python3 -B "$V/v531/observe531.py" "$PR_LOGS" "$DEFINITIONS/workflows" | cmp - "$V/v531/observed.json"
python3 -B "$V/v535/dispatch535.py" --observe "$FAIL_LOGS" "$DEFINITIONS/workflows" | cmp - "$V/v535/observed.json"
python3 -B "$V/v537/composite537.py" --observe "$SELECTOR_LOGS" "$DEFINITIONS" | cmp - "$V/v537/observed.json"
```
