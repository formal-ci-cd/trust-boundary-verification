# setup-node内部Cacheの条件付きモデル化

`actions/setup-node`内部のnpm Cacheを，既存のCache状態遷移へ接続しました．ただし，YAMLだけでは実行時のCacheディレクトリとキーを確定できません．**必要な値を外部から明示した場合に限る条件付きの対応です．実例のunknownが解消した，という結果ではありません．**

RustでYAMLから中間表現（IR）と状態遷移を生成し，NuSMVで探索する構成を維持しています．任意Shellの解釈や入力workflowの実行は追加していません．

## 原本確認と対象

公式リポジトリの次の4版について，metadata，main，Cacheの復元・保存・補助処理，package情報とlockfileの8ファイルずつを確認しました．原本のSHA-256は`assets/setup-node-references.json`に記録しました．タグと確認時点のSHAの計8参照を登録しています．過去の実行でタグが同じSHAを指していたことは保証しません．配布bundle・依存ライブラリ・サービス全体の等価性を証明したものでもありません．

| タグ | 確認したcommit | npmキーの構成 | `cache`省略時 |
| --- | --- | --- | --- |
| v3 | `3235b876344d2a9aa001b8d1453c930bba69e610` | OS・npm・lockfileのhash | Cacheを明示的に有効化しません |
| v4 | `49933ea5288caeca8642d1e84afbd3f7d6820020` | OS・architecture・npm・lockfileのhash | Cacheを明示的に有効化しません |
| v5 | `a0853c24544627f65ddf259abe73b1d18a591444` | v4と同じ構成 | package情報による自動有効化があり得ます |
| v6 | `249970729cb0ef3589644e2896645e5dc5ba9c38` | v4と同じ構成 | package情報による自動有効化があり得ます |

根拠は[v3の復元処理](https://github.com/actions/setup-node/blob/3235b876344d2a9aa001b8d1453c930bba69e610/src/cache-restore.ts)，[v4の復元処理](https://github.com/actions/setup-node/blob/49933ea5288caeca8642d1e84afbd3f7d6820020/src/cache-restore.ts)，[v5のmain](https://github.com/actions/setup-node/blob/a0853c24544627f65ddf259abe73b1d18a591444/src/main.ts)，[v6のmain](https://github.com/actions/setup-node/blob/249970729cb0ef3589644e2896645e5dc5ba9c38/src/main.ts)です．v7の原本も取得しましたが，今回の契約へ登録していません．未登録SHA・旧版・将来版を名前だけで受理しません．

内部Cacheのディレクトリは，npmの設定を問い合わせて得られます．キーにはlockfileから計算したhashが含まれます．YAMLの`cache: npm`から固定の`~/.npm`や架空の共通キーを生成すると，実際には一致しない保存・復元を結び付けてしまいます．今回，その補完は行っていません．[v4のCache補助処理](https://github.com/actions/setup-node/blob/49933ea5288caeca8642d1e84afbd3f7d6820020/src/cache-utils.ts)を参照してください．

## 実装の流れ

1. `src/parser.rs`は，確認済みsetup-node参照とCache有効化の可能性を識別します．v5/v6では，`package-manager-cache`の文字列判定を原本に合わせます．これは通常のArtifact ActionのBoolean入力判定とは異なります．
2. `src/setup_cache.rs`は，後述の外部指定を照合します．指定がなければ`setup-cache-unresolved`診断と未対応操作を残します．架空の保存候補は作りません．
3. 指定が有効なら，既存のCache操作へ変換します．主キーによる復元と，job成功時の終了処理による保存を利用します．Cacheのbranch scope・検索順位・version・保存モード・非上書き規則は既存実装を共用します．
4. `src/compiler.rs`は，setup-node固有の`cache-hit`出力を反映します．Nodeの導入など，Cache以外の局所効果は引き続き未知操作として残します．

setup-nodeの出力は，完全一致と部分一致のどちらでも`true`，ミスなら`false`です．通常の`actions/cache`は完全一致が`true`，部分一致が`false`，ミスが空文字です．一方，終了時保存を抑止する条件はどちらも主キーの完全一致です．**出力が`true`かどうかと，終了時保存を行うかどうかを別々に判定します．** 根拠は上記の復元処理と[v4の保存処理](https://github.com/actions/setup-node/blob/49933ea5288caeca8642d1e84afbd3f7d6820020/src/cache-save.ts)です．

## 外部指定の契約

既存の`compile --scenario conditions.json`へ，`setup_cache_bindings`配列を追加しました．各要素は次の情報を持ちます．合成テストで与えた仮定と，実環境で確認した観測値は，`evidence`で区別してください．記述された根拠の真偽をコンパイラが認証する機能ではありません．

| フィールド | 意味と検査 |
| --- | --- |
| `run`, `job`, `source` | run ID，展開後job ID，元stepの正確な位置です．対応表に記録される位置を指定します．重複・未使用の指定はエラーです． |
| `workflow_sha256`, `action_revision` | 元YAML全体のSHA-256と確認済みAction commitです．再利用workflowでは呼出し先のYAMLへ結び付けます． |
| `path` | モデルが扱う領域へ正規化したCacheディレクトリです．workspace，runner temp，runner homeの既存契約内に限ります．任意の絶対pathへの対応は追加していません． |
| `primary_key` | 観測または明示仮定に基づく完全な主キーです．OS，対応architecture，版ごとの形式，64桁のhash表記を検査します．lockfileからhashを計算したことまでは保証しません． |
| `version`, `evidence` | versionは実際のサービスhashではなく，既存モデルの同値性ラベルです．省略・nullなら既存の有限同値類を探索します．根拠は必須です． |

指定を受理した場合も，npm Cacheが有効でサービスを利用できること，指定したディレクトリ・キー等が妥当であることに依存します．自動有効化ではpackage情報の確認も必要です．`setup-cache-binding`診断にこの条件を残します．`setup-runtime`診断も保持するため，入力全体を完全対応や安全とは表示しません．

受理した外部指定は，生成する`.smv.map.json`の`setup_cache_bindings`にも保存します．原本のhash・Action revision・指定値・根拠を，後から診断文だけに頼らず確認できます．指定が空ならこのフィールドは出力しません．

現在はnpmのみが対象です．Yarn，pnpm，setup-python，setup-java等の内部Cache，setup-nodeの`continue-on-error`付き実行はこの外部指定契約へ接続しません．npmの既定Cacheが実際のrunner homeにある場合も，既存モデル内の領域と実pathの対応を別途確認する必要があります．入力workflowを実行して観測値を収集する機能はありません．

具体的なJSON生成と利用例は`tests/regression/setup_cache_cases.rs`の`binding`および`setup_observations_pass_through_cli_scenario`にあります．その値は合成対照の仮定です．実OSSの観測結果として転用しないでください．

## 対照テスト

Xeonのネットワーク無効Dockerで，Rust単体16件・回帰148件，計164テストが成功しました．整形と全targetのClippy警告なしも確認しました．追加した7テストは次を検査します．

| 対照 | 確認内容 |
| --- | --- |
| 有効化可能・無効・既定値・未観測 | 内部Cacheを推測で生成せず，診断を保持すること |
| 登録8参照と不整合な指定 | v3のキー形式の差，古いYAML hash，異なるAction commit，OS，path，指定先，重複等を検査すること |
| 完全一致・部分一致・ミス | 固有の出力値と，終了時保存の抑止条件を別々に扱うこと |
| 複数runの成立・遮断 | 下表の5条件で明示的利用への到達が変わること |
| CLIと再利用workflow | JSON指定が変換器まで届き，子workflowの原本へ結び付くこと |

次の5構成は自作した合成対照です．fork PRで生成したArtifactを中継runが取得し，条件付きのnpm Cacheへ保存し，後続runが復元する構成です．期待値は保存・一致・実効権限・明示的な読取りの条件から定めました．検査する命題は「権限付きjobによる未信頼内容の明示的利用」です．

| 合成対照 | 有限モデル内の期待と結果 |
| --- | --- |
| キー一致・保存可・write権限・内容を読む | 到達しました |
| 後続runのキーだけ不一致 | 不達でした |
| 後続jobをread権限へ変更 | 不達でした |
| 復元するが後続stepは内容を読まない | 不達でした．取得の不達を意味しません |
| 中継runでCache保存を禁止 | 不達でした |

全構成で初期集合が非空であることを確認しました．外部指定と未知操作が残るため，いずれも`completed-with-unknown-coverage`です．NuSMVは合成モデルを検査しており，実runnerや実サービスの振舞いを実証したものではありません．

## 固定実例での変更前後比較

比較用100リポジトリと候補100リポジトリの保存済み入力のうち，評価に選択され，setup-node参照を含む71リポジトリ・148 YAMLを抽出しました．内訳は比較用群34リポジトリ，候補群37リポジトリです．選択されなかったYAMLや全repositoryに対する評価ではありません．

基準は`a0f56f1baace3642c836cb71c7d7a343b4c3a056`のソースから再構築しました．新旧とも同じ入力path，入力hash，既定条件，job数制限なしで，YAML単位に変換しました．呼出し先を欠落させないため，同じ71リポジトリの保存済み417 YAMLを同梱してhashを検査しました．417 YAMLすべてを独立したrunとして入力したわけではありません．観測値を捏造せず，外部指定は与えていません．今回の148 YAML比較ではNuSMVを実行していません．

| 比較項目 | 結果 |
| --- | ---: |
| 両方で変換成功 | 147 YAML |
| 両方で変換エラー | 1 YAML |
| 成功147件中，生成SMVがバイト単位で一致 | 147 YAML |
| 保存候補数が変わった入力 | 0 YAML |
| 変更後もunknown coverage | 成功した147 YAMLすべて |
| 内部Cacheの情報不足を明示する診断 | 60 YAMLの119箇所 |

Action参照未確認の診断は798箇所から629箇所へ変わりましたが，確認済みの169箇所には`setup-runtime`診断を残しました．診断数の減少を対応率改善や安全性の根拠には用いません．この比較は，未観測の実例へ保存効果を勝手に追加しなかったことを確認するものです．実例上の検出能力向上を示した結果ではありません．

両方で変換エラーとなった入力はOSS072の`publish-pet-clients.yml`です．needs output以外を入力とする動的JSON matrixが原因です．予備比較では4件の呼出し先YAMLを同梱し忘れていましたが，最終比較では修正しました．これをコンパイラの非対応として数えていません．予備結果も削除せず保存しています．

## 証拠・再現・次の判断

証拠はローカル`outputs/setup-cache-2026-12-03/`とXeonの`/tmp/tbv-setup.6rwlAU/`に保存しました．公式原本，入力一覧・hash，変換前後のSMVと対応表，テストのSMV・NuSMVログ，ビルド・テストログを含みます．最終比較は`comparison-final/`です．バイナリと比較スクリプトのhashは`comparison-final/provenance.json`にあります．生成物はGitの追跡対象外です．

| 証拠 | SHA-256 |
| --- | --- |
| 基準バイナリ | `5e9ad864cf9a77a7e3eb75cbaa0ba8dfb0ceaa8c8bf32177fbf8c69d9bd5b988` |
| 変更後バイナリ | `fc58b931baa4923b90a5b199b73c5dff40456d4a677e32593a7f2bd66f2ec324` |
| `setup-evidence.tar.gz` | `c4c557458991d25ea5312befeb9418e5e6b25dc37134f2106912a5a473627738` |

アーカイブには最終の入力・モデル・対応表・NuSMVログ，検証済みRust原本，契約表，評価スクリプト，新旧バイナリを保存しました．公式Action原本は，同じローカル出力directoryの`sources/`に別途保存しています．契約表に記録した全32原本ファイルのhash一致を確認しました．

入力抽出はリポジトリのrootで次の形式です．出力先には未使用のdirectoryを指定します．元の保存済みデータ200件が必要です．

```sh
python3 experiments/compare_setup_contracts.py outputs/setup-comparison-new --prepare
```

Xeonへ入力とスクリプトを転送し，Linux用の新旧コンパイラを用意してから比較します．入力workflowは実行しません．

```sh
python3 experiments/compare_setup_contracts.py outputs/setup-comparison-new \
  --before /path/to/before-workflow-smv --after /path/to/after-workflow-smv
```

次は，実例で必要になるnpm設定・package情報・lockfileの有限な扱いを決める必要があります．PRによって変わり得るキーやpathを，一度の観測値で固定して全PRへ一般化できません．この妥当性を検討してから，追加データによる効果を測定します．並行して，[独立した評価ラベルの手順](evaluation-labeling-protocol.md)に従い，候補群を提案手法から独立に確認します．現在の候補100件から，他手法に対する再現率や実際の危険件数は算出しません．
