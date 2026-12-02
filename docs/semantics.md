# Rust版の意味論と対応状況

## 検査対象

公式Artifact／Cache Actionで保存した共有物について，PR側が生成過程へ影響できることを保存時に記録し，後続のwrite権限を持つjobが取得・利用する経路を調べる．literalの成果物でもPR側で生成されるなら未信頼性を持つ．攻撃文字列の注入やpublishの成功は検査条件にしない．

| 観測対象 | 意味 |
|---|---|
| `transfer` | 公式保存物の復元が成立した |
| `untrusted_saved`／`untrusted_transfer` | PR制御や未信頼入力の影響を持つ保存物が保存・復元された |
| `privileged_untrusted_download` | write権限を持つjobが未信頼な保存物を取得した |
| `untrusted_use`／`privileged_untrusted_use` | 対応済みの明示読取り，または共有物由来のoutput/envのdata/control利用が成立した／その時点でwrite権限もあった |
| `possible_privileged_untrusted_use` | 上記，または未知局所コードによる読取りの可能性があった（主判定） |

各履歴は`AG !履歴`で検査する．falseは有限モデル内の反例，trueは同モデル内での不達を表す．未対応，候補の網羅性，検査失敗は真偽とは別に残す．

## 入力からIR，SMVへの変換

静的matrixの軸にはscalarに加え，scalarの葉を持つオブジェクトを指定できる．include/excludeはオブジェクト全体を照合し，展開したjob内では`matrix.build.config.os`のようなドット参照で各値を読む．runs-onでは，親オブジェクト内のrunnerフィールドが省略または空文字の場合に，`matrix.build.config.os || 'ubuntu-latest'`の形で既定ラベルを使える．配列の葉，空のオブジェクト，ドットを含むキーは入力エラーにする．

`parser.rs`がworkflow/job/stepの構造を読み，`expansion.rs`が静的matrixとtemplateを展開する．同じ元jobのmatrix候補は別jobとして保持し，needsは全インスタンスの終了を待つ．include/excludeは上書き可能な元の組合せと追加候補を区別する．fail-fastでは同じmatrixの失敗から未完了の兄弟jobへ取消を伝え，max-parallelでは同じmatrixの実行中job数を開始guardへ加える．

Boolean入力とliteralを`!`・`&&`・`||`で組み合わせてJSONを選ぶ`fromJSON`も，有限候補と元の式の等値条件へ変換する．同じrunの入力値をmatrixと後続ifで共有し，選ばれない候補は操作を実行しない．任意文字列入力や一般の関数からJSONを推測しない．[契約と対照テスト](input-matrix-contract-2026-12-03.md)を参照する．

静的envはworkflow，job，stepの順に重ね，withのpath/name/keyなどへ反映する．対応する単純cat/cp/rmの静的env pathも解決する．閉じたShell契約のGITHUB_ENV/GITHUB_OUTPUTをVARへ保存し，後続if，step env，needs経由のjob outputsから参照する．動的envに依存する未解決pathは古い静的値へ戻さず，診断付きの未知局所処理として扱う．

`compiler.rs`がIRからPC，成否，file，object，履歴とguardを作り，`smv.rs`が出力する．Rust側で危険経路を事前に計算しない．

| SMV構文 | 用途 |
|---|---|
| `FROZENVAR` | event，fork，repository設定など，実行中に変わらない有限候補 |
| `IVAR` | scheduler，操作成否，未知局所効果，object選択などの遷移入力 |
| `VAR` | PC，step outcome/conclusion，file存在・由来，保存物，保存epoch，履歴 |
| `DEFINE`／`CONSTANTS` | 状態を増やさない導出式／文字列値の記号 |
| `INIT`／`ASSIGN`／`TRANS`／`CTLSPEC` | 初期制約／初期値と次状態／合法な遷移／検査式 |

## 実行条件

最初のworkflowは宣言triggerに整合する実行が開始済みとする．後続workflow_runは上流workflow名，activity，branch filter，上流全jobのpost処理を含む完了，default branch上でのworkflow存在を条件にする．最初のworkflow自体がworkflow_runの場合，開始前の上流runを入力外の実行として区別する．

`github.event.pull_request.draft`の真偽判定とBoolean literalとの等値・非等値比較を扱う．同じrun内で1つの値を共有し，PR系eventの`converted_to_draft`はtrue，`ready_for_review`はfalseに制約する．PR以外では欠損値が偽として働き，`draft == false`も成立する．workflow_runを宣言していないworkflowでは，対応済みのworkflow_run metadata参照を欠損として扱う．

最初の入力workflowが`workflow_run: completed`で，入力外の上流runを参照する場合，`event`と`conclusion`は同じrun内の全jobで共有する有限候補として扱う．`head_branch`は起動branch filterと同じ上流ブランチ候補を参照する．候補にない値，それ以外の外部metadata，外部runの保存物には診断を残す．

宣言event，対応activity，fork，branch，repository既定write権限，forkへのwrite token提供，後続workflow存在を探索し，明示CLI/JSONで制約する．repository設定とdefault branchは全runで共有する．repository_default_write=falseはrestricted既定値を表し，permissions省略時のactions:readは与えない．actions:readの明示指定はこの既定値と別に扱う．根拠は[公式repository設定](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository)（2026-11-24参照）である．runs-onから既知OSを導出し，異なるOSを勝手に選び直さない．

branch filterはliteral，`*`，`**`，順序付き否定を扱う．現在の有限候補を照合し，一致例も追加するが，自由文字列全体を網羅するとは扱わない．それ以外のglob構文，後続workflowのpath/tag filter，repository identityの一般化，runner architectureは未移植である．

通常stepは先行失敗後にskipし，明示status関数はASTで判定する．continue-on-errorではoutcomeとconclusionを分離する．job ifのfailure()はneedsの祖先の失敗も参照する．外部取消はstep境界でのjob単位の過大近似として探索し，cancelled()，通常stepのskip，終端のcancelledへ反映する．concurrency groupの共有関係やShell途中の取消は厳密に再現しない．concurrencyは各workflowのgroupをIRへ保持し，入力run間で固定prefix/suffixから非競合を証明できない場合に診断を残す．入力していない他runからの競合は有限モデルの対象外である．

## Action契約と局所処理

対応する公式転送はupload-artifact，download-artifact，cache，cache/save，cache/restoreの登録済み契約である．checkout v4も扱う．`assets/action-references.json`に保存したreview済みのタグ・SHAだけを照合し，未確認SHAを既知の版として代用しない．初期のv4記録はPython版から引き継いだものであり，2026-12-02に実データの未登録参照を公式原本へ照合して追記した．タグの解決先，metadataとTypeScript・依存lockfileのhashを記録する．タグの解決は確認時点のもので，過去のworkflow実行時のSHAを同定した意味ではない．Actionコードは実行していない．

未対応のActionは診断を残し，公式の隠れた転送は生成しない．ただし取得済みfileを局所的に読んだり変更したりする可能性は，未知プログラムと同じ有限抽象化へ接続する．

対応するShell本文は全体を命令IRへ読み，命令順とif分岐をSMVへ残す．対応形は下表に示す．失敗し得る命令が途中にある複数命令列ではset -eを要求し，失敗後も継続する一般のShellは未知局所処理へ渡す．未対応行が1つでもあれば，既知行だけを抜き出す簡易解釈は行わない．未知局所処理は追跡fileのkeep/remove/createとmay-readを選ぶ． 未対応の`run`には`shell-contract`診断を残し，モデル内で不達でも検査状態を`completed-with-unknown-coverage`とする．これは実際の実行や読取りの証拠ではない．完全なShell解釈は研究スコープへ追加しない．

| 閉じた契約 | 状態への変換 |
|---|---|
| literal代入，単一変数展開，`if [ A = B ]; then ... else ... fi` | 同じ局所値を参照し，branchごとの値と更新をcaseで合流する |
| `echo VALUE > FILE`，明示file間のcp，flagなし単一fileのrm | file存在・由来・共有物経由・必要な内容を順序付きで更新する |
| 単一fileのcat，`v=$(cat FILE)`，`v=$(tr -d '\r\n' < FILE)` | file存在を要求し，共有物由来の読取りを履歴へ残す |
| `v=$(sha256sum FILE \| cut -d ' ' -f 1)`，digestの文字列比較 | digestを検査値として保持する．検査用読取りとその診断表示だけでuntrusted_useを成立させない |
| `echo 'key=value' >> "$GITHUB_OUTPUT"`／GITHUB_ENV，同じ出力先への単一%sのprintf | step/keyまたはjob/keyの同じVARへ保存する |
| `test -f`，`grep -Eq 'PATTERN' FILE`，長さ検査，登録した2種類のcase文字種検査 | 有限候補上のguardへ変換する．test -fだけでは内容のreadを記録しない |
| exit 0／exit 1，表示だけのecho/printf，summaryへの閉じた表示group | 命令を終了する／共有物のfile効果を追加しない |

file操作の成否は遷移入力で探索する．途中失敗時も成功済みprefixの効果は残る．`operation_outcome=true`を指定した比較ではI/O成功を仮定するが，file不存在・明示exit 1・ifの不成立などの意味上の条件は消さない．

Shell契約は汎用Shell interpreterではない．cpのdirectory宛コピー，複合引用，任意のpipeline・command substitution・loop・関数は同じ規則で代用しない．grepの既知候補評価にはRust regexを使い，任意のPOSIX ERE・localeとの差異を網羅しない．

## Artifact

uploadは単一の静的fileまたはregionを対象とし，保存時の在庫・内容・由来をobjectへsnapshotする．既知fileのmember名はbasename，regionのmember名はrootからの相対pathである．未知regionのうち観測するmemberは保存時に存在候補を選び，同じobjectを取得し直しても選び直さない．manifestのmembersにmember名・存在記号・由来記号・既知source fileを保存する．

同じrun/nameのuploadは衝突し，overwriteを指定した場合だけ既存objectの削除成功を条件に新しいobjectを保存する．削除とupload成功は別であり，削除後のupload失敗もあり得る．既に復元済みのfileは，保存物を削除しても消さない．対象fileがない場合，warn/ignoreはobjectを作らず成功し，errorは失敗する．include-hidden-filesの真偽を検索候補へ反映する．

downloadはname，run selector，保存済みobject，必要な対応tokenと実効actions権限を同時に要求する．省略とgithub.run_idは同run，github.event.workflow_run.idは対応する上流runを表す．研究用のrun0などの明示IDも有限入力runへ対応付ける．tokenなしではActionがcross-run指定を使用しないことに合わせ，同runの検索へ戻す．認証できないまま上流保存物を復元しない．

復元はarchive内の存在するmemberのoverlayとし，archiveにない既存fileは消さない．復元したfileの内容・由来は保存時snapshotから戻す．共有物経由の由来を別のBooleanで保持し，まだ保存・取得していないローカルPR fileのreadを共有物の利用と数えない．既知literalで無条件に上書きすれば以前の由来を消し，値や条件が復元fileに依存する派生書込みでは由来を引き継ぐ．

登録済みv4のdownload実装ではdigest mismatchはwarningであり，digest mismatchを即時のstep失敗とはしていない．登録済みv8は`digest-mismatch`の既定値が`error`であり，`ignore`／`info`／`warn`も指定できる．モデルでは配送・展開完了と照合結果を分け，`error`で不一致ならstepを失敗させるが，展開済みfileと由来は残す．通常の後続stepはskipされる一方，`always()`やcontinue-on-errorの後で読む経路は残る．この配送時の整合性確認は，未信頼な生成元を信頼済みに変える処理ではなく，ユーザーが独立した期待値と行うSHA256比較とも異なる．照合の真偽は操作の成否と同様に遷移入力で探索し，輸送中に壊れたarchiveの任意の内容は再現しない．根拠は[v4のdownload](https://github.com/actions/download-artifact/blob/d3f86a106a0bac45b974a628896c90dbdf5c8093/src/download-artifact.ts)，[v8のdownload](https://github.com/actions/download-artifact/blob/9000827ccba6bdab643e8b6fd33ac0654aef8333/src/download-artifact.ts)，[upload検索実装](https://github.com/actions/upload-artifact/blob/ea165f8d65b6e75b540449e92b4886f43607fa02/src/shared/search.ts)である．

登録済みupload v7は，既定の`archive: true`を既存の保存snapshotへ接続する．`archive: false`はファイル名と配置が変わるため未対応の診断を残し，zipと同じ効果を生成しない．downloadの`skip-decompress: true`も同様に未対応とする．未解決・不正な形式指定とdigest policyを既定値へ置き換えない．旧Artifact v2/v3と旧Cache v2は登録せず，現行の契約と同じ効果を与えない．その他の複数取得やglob等の既知の未対応診断も保持する．

ArtifactのBoolean入力は，`core.getBooleanInput`の`true`／`True`／`TRUE`と`false`／`False`／`FALSE`を区別して解釈する．include-hidden-filesやoverwriteの未解決・不正な値をfalseとして黙って受理せず，診断を残して当該保存操作を未対応とする．

Artifact名，Cacheのキーとrestore-keysでは，静的runnerの`runner.os`，宣言イベントが一つの場合の`github.event_name`，明示したworkflow名の`github.workflow`を展開する．名前付きdownloadの`path`が省略または空文字の場合はworkspace直下へ展開する．

名前付きdownloadの`with.name`が同じjobの先行stepへの単独の`steps.<id>.outputs.<key>`参照なら，対応済みのcommand fileで保持した値を保存物名と比較する．成功条件と復元には，同じrun・名前・object選択の条件を使う．空の値による全件取得と未列挙値の一致は範囲外のため，この形式の取得には範囲の診断を残す．

uploadでも，同じjobの先行stepへの同じ参照形式を扱う．分岐内を含めて空でないliteralを名前候補とし，実際のoutputと一致する候補だけを保存・上書きに使う．先行stepがskipしてoutputが空なら保存しない．空値・未列挙値・未対応outputの診断を残す．

既存remote object，任意repository，それ以外の動的selector，globや複数path，name省略・空文字の全件取得，pattern／artifact-idsによる取得は未対応として診断する．未知selectorを網羅したものとして不達を安全保証に使わない．

## runの作業ディレクトリ

`run`の相対パスは，step，jobの`defaults.run`，workflowの`defaults.run`の優先順で選んだ静的な`working-directory`を基準に解決する．指定がなければworkspaceを使う．絶対パスと`uses`の入力には作業ディレクトリを適用しない．モデルでは指定先が実行時に存在すると仮定する．指定先を静的に解決できなければ，Shellを未知操作として扱い診断を残す．[GitHub Actionsの作業ディレクトリの仕様](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepsworking-directory)

## Cache

公式`cache/restore`の主キーが同じjobの先行stepへの単独の`steps.<id>.outputs.<key>`参照なら，同じ値を使って完全一致・prefixの順位と`cache-hit`を計算する．対応する値は列挙済みの空でないキーに限る．`cache/save`とcombined `cache`では，分岐内を含む空でないliteralを保存キー候補とし，実際のoutputと一致する候補を選ぶ．combined Actionは復元に使ったキーを同じstepのpost保存へ引き継ぐ．動的なrestore-keys，空値・未列挙値の診断は残す．

単体の`cache/save`は，静的なキーで検索する先行`cache/restore`の`cache-primary-key`も参照できる．保存候補には検索に使った主キーを登録する．prefix hitの一致キーやmissで変化せず，復元stepがskipしたときは保存しない．失敗時には主キー公開の前後を探索する．サービスが検索前に正常終了する場合や動的な主キーには診断を残す．[公式restore実装](https://github.com/actions/cache/blob/0057852bfaa89a56745cba8c7296529d2fc39830/src/restoreImpl.ts)

静的matrixのjobでCacheのキーとrestore-keysが存在しない単純なmatrix属性を参照するときは，空文字へ展開する．オブジェクト自体への参照や一般式は診断に残す．[GitHub Actionsのcontext参照規則](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts)

Cache Actionの`~/`で始まる単一の静的pathは，checkout先から独立したrunner home内のpathへ変換する．Shellでの任意のhome展開や実runnerのfilesystemは再現しない．

検索順は現在scope→PR base scope→default branchとし，各scope内で主key完全一致→主key prefix→restore-keysの記述順に検索する．同順位の候補は保存epochが新しいものを優先する．scopeとversionの一致，現在存在する候補だけで順位を計算する．同じscope/key/versionのCacheは書き換えない．lookup-onlyはcache-hitだけを更新し，復元やtransferを発生させない．cache-hitは主key完全一致が`'true'`，prefix hitが`'false'`，missが空文字である．後続ifは同じoutput状態を参照する．

`actions/cache`と`actions/cache/restore`では，`fail-on-cache-miss: true`を指定し，有限モデル内の検索で候補が見つからなければstepを失敗にする．前方一致と`lookup-only`での一致も検索成功に含める．指定を静的に解決できない場合は診断を残す．[actions/cache v4の復元処理](https://github.com/actions/cache/blob/v4/src/restoreImpl.ts)

combined Actionはmain stepで保存せず，exact hitでないこととjob成功を満たしたpost hookで保存する．post hookを1つずつ進め，保存epochの順序を保持し，最後のpost処理後にrun完了を公開する．この検索・不変性の根拠は[GitHub公式Cache資料](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)（2026-11-14参照）と既存の研究仕様である．

同じjobの復元候補には先行stepの即時保存だけを含める．後続stepとpost hookの保存はその復元時点の在庫に入らない．別jobの保存については実行順をモデルで探索する．

現行政策`github-current-2026-11-14`ではcache-modeのjob指定をworkflow指定より優先し，read/write/write-only/noneを保存・復元guardへ接続する．省略時はeventとdefault branchへの解決条件から，対応済みの既定modeを導出する．履歴版`github-historical-2025`は明示指定時だけ使い，cache-modeとの併用を拒否する．政策版はmanifestに保存する．現行modeの根拠は同じ[公式資料のcache-mode節](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#controlling-cache-access-with-cache-mode)（2026-11-14参照）である．

versionはサービスhashを計算した値ではなく，同じ操作間で共有する有限同値類である．回帰fixtureのwith.versionは研究用の同値性注記であり，GitHub公式Actionの実入力として追加した仕様ではない．未指定versionの診断は残す．容量制限，eviction，圧縮互換性，cache-modeに影響する実組織設定は網羅しない．

## repositoryの公開範囲

`repository_visibility=public`を明示するとfork PRへのwrite token提供をfalseへ制約し，trueとの併用を拒否する．非公開向け設定を公開OSSへ適用しないためである．同一repository PR，pull_request_target，workflow_runの権限は各イベントの規則を維持する．指定値はmanifestへ保存し，未指定の場合は従来どおり公開範囲を固定しない．[公式根拠・対照・200件評価](public-policy-evaluation-2026-12-03.md)を参照する．

## 検証結果と条件付き反例

検証用の一時モデルへ`CTLSPEC FALSE`を追加し，非空初期集合ならfalseになることを利用して初期状態の存在を確認する．元SMVは変更しない．空集合は`empty-initial-domain`，FSMが非全域なら`non-total-model`，timeoutや検証失敗も通常の不達から分離する．他の未対応がなく保存候補の宣言もない場合はcompleted-no-modeled-shared-objectとして，未対応とも危険経路とも分ける．

反例の`observed_conditions`は，実際にtraceへ現れた外部条件の値である．Boolean条件の必要性は，`--condition run0.fork`などで同じモデルを両側へ制限し，両側が非空・完了・未対応診断なしの場合だけ比較する．片側だけで到達した場合に限り，その値を有限モデル内の必要条件とする．両側到達，片側が空，unknown，timeoutでは必要条件と表示しない．

反例ではState差分からvaluesを復元し，IVARをinputsへ分離し，loop開始を保持する．未知memberの存在はobserved_model_assumptionsへ記録する．PCは元のstepの論理source pathへ戻す．正確なYAML行・列，全object経路を統合する可視化は未移植である．idleは許し，fairnessは付けない．

## 残る実装項目

閉じた契約を超えるGITHUB_ENV/GITHUB_OUTPUT生成，一般の式・動的path，Composite Action，任意プログラムのdata/control dependency，OIDC/secret/外部credential，旧完全scenario形式，trace viewer，評価101モデルの全互換は対象外または未移植である．未知式間の値相関やGitHub式の一般的な型変換も網羅しない．

有限候補の不足や未対応効果の省略による見落としと，未知局所効果の過大近似による架空の反例の両方があり得る．モデル内の不達をGitHub Actions全体の安全保証にはしない．

## 内容を明示した対照

`other`で表す未列挙の内容では，各検査の通過と失敗を探索する．同じstep内では同じ値への長さ検査と同種の文字種検査の結果を共有する．相異なる長さの同時成立と，長さ0と非空を要求する文字種検査の同時成立を除く．代入による別名や，同じ内容を同じ方法で読み直した値も共有する．別stepが同じjobのfile状態を同じ方法で直接読む場合も，実際に書込みや復元が起こるまで長さの候補を保持する．同じstep内で書込み後に読んだ値と後続stepとの相関，異なる読取り変換や正規表現を含む一般の組合せには未確定な相関が残る．未列挙値での通過経路は抽象上の可能性として扱う．

scenarioのfilesにはrun，path，contentsを指定する．同じrun/pathのcheckoutまたは未知生成時の内容候補を制約する．存在そのものは対応するfile生成・checkoutの条件に従う．未使用のpathへ値を指定してもfile生成命令にはならない．

```json
{
  "operation_outcome": true,
  "files": [
    {"run": "run0", "path": ".research-artifact-input/payload.txt",
     "contents": ["publish=true\n", "publish=false\n"]}
  ],
  "runs": [{"run": "run1", "workflow_present": true}]
}
```

既知byte列のdigestはSHA256で計算する．未指定内容はliteral群とotherによる不完全な有限抽象化であり，診断を残す．otherからdigest一致が出ても具体的なpreimageを見つけた証拠ではない．反例の観測値，内容の仮定，必要条件の判定を区別する．

## A1〜A5の読取り方

保存済み実験用YAMLのcontents権限はreadであり，dummy markerを出すことと実際のwrite権限は区別する．A1/A5のmarker到達を，そのままprivileged_untrusted_useの到達と読み替えない．

A2の信頼したdigestはpublish=falseのbyte列に対応する．publish=trueを明示すると不一致で後続の内容読取りが遮断され，publish=falseを明示すると一致後に内容を読む．後者でもPR側の生成由来は消さない．したがって「A2の全readが不達」ではなく，「どの内容条件でどのpropertyに到達するか」を比較する．攻撃やpublish成功の判定を新しい研究対象に持ち込まない．

共有物を低権限jobが読み，step output→job output→needs/envで特権jobへ渡した場合も，由来を引き継ぐ．閉じた表示命令や共有物由来の条件で実行した命令を利用として記録する．digestの検査結果・診断表示は内容利用と分ける．任意プログラムの全データ依存を復元する意味論には拡張しない．

workflow_runの対応する起動時点はcompletedである．requested/in_progressを指定した場合とtypes省略で全activityを含む場合は，未対応timingを診断する．completedだけのモデルが不達でも，それ以外の起動時点まで安全としない．github.event.actionは選択したactivityへ対応し，PR以外のgithub.head_ref/base_refは空文字とする．
