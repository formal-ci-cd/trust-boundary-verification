# 実装

RustはYAMLの意味を有限状態モデルへ変換します．経路の探索はNuSMVが担当します．
対応しない処理を実行して，意味を補うことはありません．

## 処理の流れ

| 段階 | 処理 | 主なソース |
| --- | --- | --- |
| 1 | YAMLを読み，job・step・保存／取得操作の中間表現を作ります | [parser.rs](../src/parser.rs)，[ir.rs](../src/ir.rs) |
| 2 | 再利用workflow，matrix，式，対応するShell命令を展開します | [reusable.rs](../src/parser/reusable.rs)，[matrix.rs](../src/parser/matrix.rs)，[shell.rs](../src/shell.rs) |
| 3 | 実行位置，成否，ファイル，保存物，由来，権限の状態と更新条件を作ります | [compiler.rs](../src/compiler.rs)，[programs.rs](../src/compiler/programs.rs)，[snapshots.rs](../src/compiler/snapshots.rs) |
| 4 | 状態と遷移をSMVへ出力します | [smv.rs](../src/smv.rs) |
| 5 | 初期状態の存在を確認し，NuSMVの結果・反例を読みます | [verification.rs](../src/verification.rs)，[trace.rs](../src/trace.rs) |

例として，ファイル生成後のupload成功で保存物の存在と由来を記録します．
downloadでは名前・run・権限・保存済み在庫を同時に照合し，ファイルを復元します．
後続の読取りが，その時点のファイルの由来と実効write権限を参照します．
Rustが先に危険経路を決定してSMVへ答えを書く処理ではありません．

## 何を検査するか

| 性質 | 確認すること |
| --- | --- |
| `transfer` | 保存物の復元が成立しましたか |
| `untrusted_saved`／`untrusted_transfer` | PR等の影響を持つ物が保存・復元されましたか |
| `privileged_untrusted_download` | write権限jobが未信頼な保存物を取得しましたか |
| `untrusted_use`／`privileged_untrusted_use` | 対応する処理で内容・派生値を利用しましたか．その時点でwrite権限がありましたか |
| `possible_privileged_untrusted_use` | 明示利用または未知処理が利用し得る経路がありますか．これを主判定に使います |

`AG !P`がfalseなら，生成モデル内にPへ到達する反例があります．
trueなら同モデル内で不達です．未対応・不完全な候補・探索失敗は，真偽とは別に記録します．
初期状態が空の結果を不達証明にしません．反例が依存した未知処理や外部条件も残します．

各規則の更新条件と誤差の方向は[形式化の妥当性](validity.md)に整理しました．

## 主な対応範囲

| 共通処理 | 扱う範囲と条件 |
| --- | --- |
| 実行制御 | 対応イベント，needs，if，失敗・skip・取消，matrixのfail-fast／max-parallel，対応するworkflow_run起動条件を扱います |
| 値と呼出し | 静的env，Boolean入力，有限JSONのmatrix，対応する再利用workflow，GITHUB_OUTPUT／GITHUB_ENVを扱います |
| Artifact | 原本確認済みの参照について，単一静的ファイル／領域，複数path・glob（`*` `**` `?` `[..]`，行頭`!`の反転による除外，末尾`/`はdirectory限定），名前指定の同run・対応上流run取得，保存時の内容・由来・member配置（検索rootはincludeだけから決める共通祖先），同名置換を扱います |
| Cache | scope・key・version・検索順位・保存順，hit／miss，lookup-only，終了時保存を扱います．setup-nodeのnpm Cacheは明示した外部値に条件付けます |
| 初期remote Cache在庫 | scenario入力`cache_inventory`で供給した在庫を，宣言cache保存objectと同じ候補集合へ登録します（branch直値かrun参照の排他指定，`created_order`の新しい順，member contentsと由来flag）．versionを省略した在庫はconsumerの同値類と一致する候補と一致しない候補を初期状態で確定しません．restore点のpathが在庫のarchive配置と違うときは，取得を受理してもmemberをarchive配置側へ展開して内容・由来・shared・untrustedを追跡し，restore側rootには現しません（pathは配置のmetadataであり，key/scope/versionに代わるCache同一性の選別にはしません）．供給しない限り実行内保存のみを対象にします |
| 内容・由来 | 閉じた契約のファイル操作，読取り，digest比較，値と制御への依存を追います．未知コードの「読み得る」は実読取りと区別します |

Actionは[確認済み参照表](../assets/action-references.json)に登録した版・SHAだけを既知契約へ接続します．
`download-artifact`の固定v8.0.2では，静的patternの部分集合とname省略の全件取得を追加しました．一致して存在する全objectを同じ取得操作で復元し，結果1件はpath直下，複数件は名前別directoryへ配置します．正常な一覧応答が0件なら成功しますが，別runのAPI読取権限不足は失敗します．name指定時はpatternを読みません．名前照合と保存pathのglobは別の規則です．
公式機能の[対象版・入力・モデル効果の対応表](official-feature-review.json)を確定しました．主対象は下表の固定SHA版です．入力数はActionごとの宣言数であり，独立した実装の数ではありません．

| 呼出しの分類 | 定義数／入力数 | 対象 |
| --- | --- | --- |
| Artifact | 3／25 | upload，download，merge |
| Cache | 3／18 | 複合，restore，save |
| setup内部Cache | 5／87 | node，python，java，go，dotnet |
| Pages | 2／10 | upload-pages-artifact，deploy-pages |
| その他の内部保存 | 4／154 | stale，dependency-review-action，GitHubのGradle forkのsetup-gradleとdependency-submission |

互換版31定義に58参照を登録しています．[actions/cache v5.0.4](https://github.com/actions/cache/releases/tag/v5.0.4) は，登録済みの[固定コミット](https://github.com/actions/cache/commit/668228422ae6a00e4ad889ee87cd7109ec5666a7)と同じ契約です．入力・既定値・post条件を版ごとに保持します．
全入力に効果・抽象化条件・実装状況と不足理由を付けました．仕様表の完成を実装完了とはしません．
調査報告の誤りと，衝突・部分更新・失敗の扱いは同じ表の`corrections`と`extraction_review`に記録しています．
公開範囲をpublicへ固定したfork PRでは，write token提供を無効にします．他イベントの権限と混同しません．
同じ入力値や出力値を後続条件でも共有し，条件ごとに独立な未知値を選び直しません．

定数job出力は開始前のskip・取消では空にします．参照名に似た文字列から由来を引き継ぎません．
通常のneeds成功待機を保つ限定した再利用呼出しでは，定数JSON断片を入力へ束縛できます．
status関数，matrix producer，未確定の断片等へ，この事前評価を広げません．

### 外部Composite Actionの部分展開

[parser/composite.rs](../src/parser/composite.rs) は再利用workflowを展開してから，登録した参照の呼出しを同じjobの内部step列へ置換します．通常はmatrixの行を確定する前に展開します．静的なmatrixの値を呼出し引数へ直接渡す場合は，各行が決まってから展開します．シェルや外部Actionを実行せず，原本のSHAと内外の位置を保持します．Cacheの復元は展開位置で，複合Cacheの保存は既存のjob終了処理で判定します．登録しない呼出しは従来どおり未対応です．

- 登録した直列の定義を[最大9階層](../experiments/provenance/v382/README.md)まで展開します．静的な入力の直接参照，runnerのOS，固定条件，内部の先行stepの成否や出力を使う一部の式に対応します．内部の参照先は呼出しごとに対応付け，親から呼出し全体の成否・出力を読む形や循環参照は拒否します．[呼出し側の固定ID](../experiments/provenance/v403/README.md)は，同じjobからstep文脈を参照せず，名前の重複やAction名の観測も認めない場合に限り，内部stepへ移さずに展開します．
- [名前やパスの組立て](../experiments/provenance/v389/README.md)では，with，env，working-directoryの固定文字と直接の入力参照を一度だけ結合します．[静的なmatrix](../experiments/provenance/v392/README.md)の列を単独で渡す場合は，必ず同じ行の値を使います．欠損，大小文字の衝突，未確定の式は拒否します．[数値の扱い](../experiments/provenance/v395/README.md)は引数・既定値・matrixで共通です．
- [入力だけで決まる内部if](../experiments/provenance/v393/README.md)では，入力値を文字列として参照します．空文字は偽で，文字列のfalseや0は真です．呼出し元の条件と，通常の暗黙の成功条件は引き続き必要です．[単純なブランチrefとの等値・不等値](../experiments/provenance/v404/README.md)は，同じrunを通じて判定を共有します．タグやPR番号を指定する条件は保留します．[固定のcontinue-on-error](../experiments/provenance/v385/README.md)は内部の通常stepに限ります．
- 内部runは呼出し側の既定作業ディレクトリを継承しません．[静的な相対パス](../experiments/provenance/v381/README.md)には，その場所が存在する仮定を置きます．ローカル定義は別途[実行時の原本の仮定](../experiments/provenance/v383/README.md)が必要です．
- 外部仮定のある場合だけ，指定内部stepで環境変数の保存先を1つの代表ファイルへ，指定のhashFiles式を仮定したダイジェストへ対応させます．診断に仮定を残します．特定のキー全体や転送成否は指定しません．
- 生成過程への影響は従来のpull_request条件を維持します．追加の仮定を有効にすると，pull_request_targetかつforkで，対象のmerge checkoutが同じjobで既に成功した場合も含めます．個々の書込みがPR由来であることを確定する規則ではありません．

## 未対応と近似

Artifactの集合取得は固定v8・merge-multiple:falseに限ります．名前patternのbrace・extglob・先頭の否定・escape・POSIX文字クラス等は診断を残します．ID指定，merge-multiple:true，旧版の集合取得，任意repositoryは未対応のまま対象に残しています．初期remote Cache在庫は`cache_inventory`で供給した分だけを対象にします．初期Artifact，動的key，cache versionのハッシュ実値は供給できず，供給外のremote objectの実在・不在は主張しません（網羅性は`cache_inventory_complete`の明示値だけを根拠にします）．非空の在庫とrestore点飽和モデルの併用は，系が再検証されていないため入力エラーで拒否します．
upload pathでは`{a,b}`・`+`・`\`・`~`・context式・workspace/temp/home外を解決せず，診断だけ残します．
glob選択はモデル内の有限な追跡fileだけを照合するため，未知処理が作る領域では候補に揃った一致を断定しません．
選択規則は固定版@actions/glob 0.6.1の原本に合わせますが，Windowsの大文字小文字，symbolic linkの追跡，`**`の直前pathがregular fileの扱いは再現しません．
一般の式・動的path・任意スクリプトのmatrix生成，Composite Action内部，外部認証情報は網羅しません．
有限run数の外側，実サービスの期限・削除・競合，Shell途中の取消も完全には再現しません．
有限候補の不足による見落としと，未知効果の近似による架空の反例の両方があり得ます．

digest照合の読取りと内容利用は分けます．一致してもPR側の生成由来が自動で消えるわけではありません．
A2等は，明示した内容・期待値・対象命題ごとに結果を確認します．単に「ハッシュあり＝安全」としません．
理論草案を含む旧詳細は[原本archive](archive/2026-12-03-documents.tar.gz)に保持します．
一般のGitHub Actions全体に対する健全性の証明が完成したとは主張しません．
