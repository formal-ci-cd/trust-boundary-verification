# Rust版を読む

## 最初に追う処理

`src/main.rs`の`run()`から読む．`compile`では引数を整理し，`parse_workflows()`でYAMLをIRへ変換し，`compiler::compile()`でSMVとmanifestを作る．`verify`ではNuSMVを別プロセスとして起動する．

`src/ir.rs`の`struct`は，1つの対象が持つ情報をまとめる型である．例えば`Step`はID，元YAML内の位置，if，操作列を持つ．`Operation`の`enum`は，Upload，Download，Readなどのどれか1つを表す．文字列の綴りを各所で比較せず，`match`で操作ごとの処理を分ける．

```text
main::run
  ├─ parser::parse_workflows → ModelInput
  │    └─ Workflow / Job / Step / Operation
  ├─ compiler::compile
  │    ├─ prepare：外部条件，PC，file，objectを宣言
  │    ├─ transitions：step順，guard，状態更新を追加
  │    └─ TransitionSystem::render → SMV
  └─ verification::verify → NuSMVのlogと結果
```

## 所有権と参照

- `String`は文字列を所有する．`&str`は文字列を借りて読む．読み取るだけの引数には主に`&str`を使う．
- `&self`は構造体を借りて読む．`&mut self`は借りて更新する．同じ対象を読む途中に別の場所から更新しないことをコンパイラが検査する．
- `.clone()`は独立したコピーを作る．IRを読みながら生成先を更新する処理では，対象の小さな情報をコピーして読取りと更新を分離している．
- `Vec<T>`はT型の可変長リスト，`BTreeMap<K,V>`はキー順を持つ辞書である．辞書をキー順に走査し，同じ入力から出るSMVの順序を安定させる．
- `Option<T>`は「値あり／なし」，`Result<T,String>`は「成功値／エラー文」を表す．`?`は失敗を呼出し元へ返すための記法である．

## 変換の具体例

`examples/producer.yml`のuploadは，`Operation::Upload { name, path }`へ変換される．コンパイラはその保存候補にobjectを割り当て，存在状態と未信頼性を別々のBooleanとして宣言する．先行stepがfileを作り，uploadのstepが成功すると，objectの存在と保存時の由来を更新する．

`examples/consumer.yml`のdownloadでは，同じnameか，上流runか，認証があるか，取得元objectが存在するかを条件にする．取得の選択は`IVAR`で行う．取得したfileの存在と由来を`VAR`へ保存し，後続catのReadがそれを参照する．

Rustが危険経路を見つけてからSMVに答えを書くのではない．PC，scheduler，成否，外部条件，file/objectの更新規則をSMVへ出力し，それらをNuSMVが組み合わせて探索する．

## テストの読み方

`tests/regression.rs`は，小さなYAMLを一時directoryへ書き，Rust版でSMVを生成し，NuSMVを実行する．`property()`は`AG !P`の真偽を取り出す．falseを期待するテストは到達例，trueを期待するテストは条件を遮断した対照例である．

`assert!`や`unwrap()`はテストの失敗位置を明確にするために使う．CLIで扱う入力不正やI/O失敗は`Result`で返し，正常な検証結果とは区別する．

## 今回追加した処理

`expansion.rs`のmatrix関数は，軸の直積を作ってからexclude/includeを適用する．展開後のjobはそれぞれ別PCを持ち，needsは元jobの全インスタンスへ張り替える．静的envはworkflow→job→stepの順に上書きする．

`compiler.rs`のcache_operationは，候補の存在・scope・versionを調べた後，検索順位と保存epochでeligible集合を作る．同じ集合をcache-hit，選択入力の制約，file復元に共用する．よって「hitなのに別のobjectを復元する」といった相関の崩れを防ぐ．

`verification.rs`は一時モデルにFALSEの検査式を追加し，初期状態が非空であることもNuSMVで確かめる．`conditional.rs`は同じモデルをBooleanの両側へ制限して再検査する．`trace.rs`は反例で観測した値を復号するだけで，それを必要条件とは断定しない．

## 命令列と保存物を読む

`src/shell.rs`は，受理した本文全体を`Program`へ変換する．未知行が混ざれば，既知行だけを部分適用せず`Opaque`へ渡す．コマンドを実行して意味を補う処理はない．

`src/compiler/programs.rs`の`Frame`は，1つのstep内で次の命令へ渡す局所状態である．`locals`はShell変数，`state`はそのstep内で更新済みのfile/output/env，`alive`はまだ命令を継続できる条件を保持する．`put()`が直前の値を参照して更新式を重ねるため，同じfileへの2回目の書込みが1回目を上書きする．分岐はframeを複製し，DEFINEのcaseで合流する．

`GITHUB_ENV`は次stepから見えるjob内のVARである．現在のShellで同じ変数を読み直しても，command fileへの書込みを即座に反映しない．step envが明示されていれば，そのstepではstep envを優先する．outputはstep/keyで同じVARを参照し，矛盾したifを別々の未知値へ分解しない．

`src/compiler/snapshots.rs`は，object内の相対member名と，保存時の存在・由来を対応付ける．内容を参照する場合は内容・digestも保存する．未知regionのmember在庫は保存時に選び，downloadごとに選び直さない．復元は存在するmemberのoverlayであり，archiveにないfileを削除しない．

## 再利用workflowとmatrixの展開

`src/parser/reusable.rs`は，呼出し先のjobを同じrun内へ展開する．呼出し開始と結果集約の待機点を別jobとして残し，if・needs・取消を呼出し先へ接続する．入力値，呼出し先のenv，出力参照，権限上限を保持する．循環参照や明示的な権限・cache-modeの拡大はエラーにする．

ローカル参照は入力YAMLと同じworkflows directoryから読む．外部参照は保存済み原本を`--workflow-source REF=PATH`で指定する．変換中にネットワークへ接続しない．branch・tag参照の元実行時SHAが確定していない場合は診断を残す．

`src/parser/matrix.rs`は，literal JSONと，対応するShell契約のliteral outputから得られるJSON候補を扱う．各候補に生成元outputとの一致条件を付け，別の候補のjobを勝手に実行しない．任意スクリプトのJSON生成，型を確認できない動的input・動的numberの呼出しinput，再利用workflowのmatrix outputの最終完了順による集約は未対応である．有限候補の外側や生成失敗の未表現を診断に残す．

`--no-job-limit`は，総job数と静的matrixの32候補制限を解除する．依存関係の循環検査は完了したjobを再訪しないため，共通の依存先を持つ多数のmatrix jobでも同じ部分を繰り返し走査しない．

## 利用箇所を確認する

`--trace-uses`を付けると，元の7性質に加えて，利用箇所ごとの履歴変数と検査式を生成する．manifestの`use_sites`には元YAMLの位置，job，step，対象file，処理の種類を保存する．反例の`use_sites`からその箇所へ戻れる．種類は`integrity-check`，`file-read`，`value-or-control-use`，`opaque-may-read`であり，書込み権限下での成立も別の履歴に記録する．完全性チェックの観測は，内容利用の既存フラグから独立している．

`workflow_run`の上流候補が複数ある場合は，同じ選択変数を起動元・metadata・取得元に共用する．入力外の上流runは保存物の在庫を補わず，未対応範囲として記録する．

## 候補100件の権限条件別評価

`experiments/recheck_risk100.py`は，保存済み候補を再コンパイルし，fork PRへの書込みトークン提供をfalseとtrueに固定して比較する．各実行の入力・モデル・検査用モデル・バイナリのSHA-256，診断，初期状態の非空性，7性質の到達・不達・未決を新しい出力directoryへ保存する．初期状態を確認できない結果と検査エラーは，不達証明に採用しない．

この評価は候補抽出時の有限シナリオにおける条件依存性を調べる．repositoryの実際の設定や元実行時の外部Actionの解決先まで同定した正解ラベルは，別途必要である．

Booleanのworkflow inputは同じrunの全jobで共有する．再利用workflowへ渡すBoolean式は型を確認し，falseを文字列の非空値として真扱いしない．複合env式と複数のShell変数の連結も有限候補内で照合し，表現できない文字列の診断を残す．
