# GitHub Actions YAML→SMV変換器（Rust）

PRなどの外部の人が影響できる実行で保存されたArtifact／Cacheが，後続のwrite権限を持つjobへ渡り，利用される経路を調べる．保存・取得の対象はGitHub公式のArtifact／Cache Actionとする．

YAML → RustのIR → SMV → NuSMVの順に処理する．Rustは実行条件，状態，遷移を生成し，到達可能性はNuSMVが探索する．入力したShellやActionの実コードは実行しない．変換器本体にはPythonを使用しない．

## 実行

リポジトリのルートで実行する．ホストにはRustやNuSMVを導入しない．

```sh
mkdir -p outputs/rust
docker compose build model
docker compose up -d model
```

YAMLからモデルを生成する．出力先は毎回新しくする．

```sh
docker compose exec model workflow-smv compile \
  examples/producer.yml examples/consumer.yml \
  --output /out/demo-001/model.smv
```

生成されたSMVを検証する．コマンド，NuSMVの診断，反例，所要時間，結果の要約は1つのlogに保存する．

```sh
docker compose exec model workflow-smv verify /out/demo-001/model.smv \
  --log /out/demo-001/check.log --timeout 300
```

`outputs/rust/demo-001/`にSMV，IR・条件・診断を含む`.map.json`，検証logの3ファイルができる．

## YAMLと状態遷移の可視化

[ローカルWeb可視化ツール](tools/visualizer/README.md)で，元YAMLとjob・stepの遷移図を並べて確認できる．画面からNuSMVの例示経路または反例を生成し，手動で進む／戻る操作に合わせて処理したYAMLを強調する．SMV状態列へ切り替えると，その経路の各状態と変数差分も確認できる．Rustの変換規則を再利用し，入力workflowは実行しない．

## 評価

回帰テストと公開OSSの固定入力は，[共通の評価手順](experiments/public-cases/README.md#評価コマンド)から実行する．モデル上の転送・未信頼な由来・write権限下の利用を別々に記録する．

## 条件を制限する

```sh
docker compose exec model workflow-smv compile \
  examples/producer.yml examples/consumer.yml \
  --run run0 --event pull_request --fork true \
  --output /out/fork-001/model.smv
```

条件を省略すると，対応する有限候補をSMVの`FROZENVAR`として探索する．最初のworkflowは宣言triggerに整合する実行が開始済みとし，後続の`workflow_run`は上流完了と起動条件を検査する．

## 読む順番

| ファイル | 役割 |
|---|---|
| `src/ir.rs` | workflow，job，step，操作，条件をRustの型で定義する |
| `src/shell.rs` | 閉じたShell契約を順序付きの命令IRへ変換する |
| `src/compiler/programs.rs`・`src/compiler/snapshots.rs` | 命令の順序・output/env・内容検査／共有物の保存時snapshotを生成する |
| `src/parser.rs` | YAMLを読み，IRを作る |
| `src/expression.rs` | 対応する式を構文木へ分解する |
| `src/expansion.rs` | 静的matrixとenv/templateを展開する |
| `src/cache.rs`・`src/filters.rs` | Cacheの検索順位とbranch filterを照合する |
| `src/setup_cache.rs` | 原本を確認したsetup-nodeの内部Cacheを，明示した外部値に条件付けて既存Cacheへ接続する |
| `src/compiler.rs` | 実行条件と操作から状態・遷移を組み立てる |
| `src/smv.rs` | 状態・遷移をNuSMVの構文へ出力する |
| `src/verification.rs`・`src/conditional.rs` | 初期状態の存在確認，NuSMV実行，Boolean条件の両側検査を行う |
| `src/trace.rs` | 反例の外部条件を復号し，PCを元のstepへ対応付ける |
| `src/main.rs` | 引数を読み，変換と検証を呼び出す |

Rustの読み方は[実装ガイド](docs/rust-guide.md)，対象と制限は[意味論](docs/semantics.md)，コンテナの操作は[実行ガイド](docs/container-guide.md)を参照する．

静的matrix，workflow/job/stepの静的env，review済みv4のSHA参照，Cacheのscope/key/保存順，cache-hit，stepのoutcome/conclusionに対応する．Boolean外部条件の両側再検査と，反例の条件名への復号も行う．

閉じたShell契約の代入・if・file操作・digest比較，GITHUB_ENV/GITHUB_OUTPUTとneeds経由のjob outputsを状態へ接続する．Artifact memberは保存時にsnapshotし，同じobjectの再取得で存在・内容・由来を変えない．詳しい契約範囲は[意味論](docs/semantics.md)を参照する．

任意のShell，一般の動的path/selector，Composite Action，旧Python版scenario形式は対応範囲に含めない．未対応の診断があるモデルのCTLがtrueでも，元workflow全体の安全性とは扱わない．

setup-nodeの内部npm Cacheは，YAML・Action revisionへ結び付けたpath・キー等を`--scenario`の`setup_cache_bindings`へ明示した場合に限り接続する．未観測の実例へ架空のキーを補わない．[実装・対照テスト・固定実例比較](docs/setup-cache-contract-2026-12-03.md)と[独立した評価ラベルの手順](docs/evaluation-labeling-protocol.md)を参照する．

公開OSSの解析では`--repository-visibility public`を指定できる．fork PRへwrite tokenを渡す非公開向け設定を排除し，矛盾する指定をエラーにする．[公開条件での200件評価](docs/public-policy-evaluation-2026-12-03.md)に条件と未決を含む結果を記録した．

## 条件ごとの比較

```sh
docker compose exec model workflow-smv verify /out/demo-001/model.smv \
  --condition run0.fork --log /out/demo-001/fork-check.log --timeout 300
```

同じモデルへfork=true/falseの初期条件を追加し，それぞれをNuSMVで検査する．両側の初期集合が非空で，検査が完了し，未対応診断がない場合だけ，片側で必要となる値を有限モデル内の必要条件として表示する．片側が空の場合や，両側とも到達する場合には，必要条件と表示しない．
