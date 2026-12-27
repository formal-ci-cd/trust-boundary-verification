# 第534回　送受信の実行とSMVの観測項目を対応付ける

**同一リポジトリのPRでも保存と復元は比較できる．外部fork由来という条件は成立しないので，その実行だけでは信頼境界の主判定を検証できない．** この違いを含む合成12設定で，NuSMVの42回答が[事前予測](plan.md)に一致した．ここでの実行は変換器と検査器だけであり，[第531回の実行適合性評価](../v531/plan.md)とは分母を分ける．

[照合結果](measured.json) ／ [合成入力と検査式の生成](check534.py) ／ [信頼境界の規則](../../../docs/provenance/boundary-policy.md)

## 1．何と何を比較するか

方式Aは，固定した送信定義と受信定義，その参照先と実行設定を検査する．最初の起動を許可済みとし，受信側は既定ブランチにある管理者の定義とする．実行時には送信・受信の両方の定義の版，run ID と attempt，解決されたActionの版を残す．PR側のコミットと既定ブランチのコミットは別々に特定する．

|比較したいこと|実行で記録する事実|モデルの観測|
|---|---|---|
|どの版を受け取ったか|保存直後のID，実際の取得元runとID，取得ファイルの無害な目印|対応表の `object_receipts` にある世代・受信job・stepの組と `object_receipt_N`．N は受信記録の番号であり，GitHubのIDとは異なる|
|外部PR由来か|送信が pull_request であることと，PR元と受入先のリポジトリの同一性|外部forkと未信頼の印を持つ同じ世代を復元した場合に `object_receipt_N_pr_restored` が立つ|
|権限差があるか|保存・復元の各ジョブで実効的な contents 書込みが付与されたか|上の履歴と，同じ組の「保存側は書込みなし，復元側は書込みあり」の積を取る．`AG !pr_artifact_boundary` が偽なら該当経路がある|

実測の1回について，その同一経路で送受信の結果と世代が揃うかを問う．一つの実行の複数項目について，それぞれが別経路で到達可能だっただけでは足りない．実行を観測できたのに，起動条件を合わせたモデルでその経路が存在しなければ，変換漏れ・条件の不一致を疑う．逆にモデルだけで到達したものは，実測が有限回であるため未観測とする．時間切れや資料欠損を不達に含めない．この手続きで全振る舞いの等価性は証明できない．

## 2．公式資料，変換規則，実行時の照合先

実装位置は f9f2a3a の読取りに基づく．「過大」は実際にはない実行を含み得ること，「過小」は可能な実行を除き得ることを指す．[第531回](../v531/plan.md)のペア名は対応する観測設計であり，以下の表はGitHubでの成功を表していない．

|規則と公式の根拠|Rustで変換していること|実測の対応先・限界|
|---|---|---|
|[PRの起動][pr]|[activity](../../../src/compiler.rs#L1581) は省略時に opened，synchronize，reopened．[初回run](../../../src/compiler.rs#L5463) は開始済みとする|全組でevent，activity，PR元，起動の有無を保存．承認待ち，競合などで起動しない場合の予測には使えない．起動済み前提を外すと過大になり得る|
|[workflow_run の起動][wr]|[上流名の解決](../../../src/compiler.rs#L1675)と[上流の全jobの終了・定義の存在・completed](../../../src/compiler.rs#L3304)を要求．起動の可否とjobの if は別|base，failure，guard でイベント，送信結論，受信側起動有無とjobのskipを区別．実際に受信runが作られないことと，モデル上のjobのskipを混同しない．[types省略・completed以外は診断](../../../src/parser.rs#L2008)し，requested，in_progress は過小．再実行や長い連鎖は今回の対象外|
|[分岐と状態関数][expr]|[job](../../../src/compiler.rs#L5473)・[step](../../../src/compiler.rs#L5586)で状態関数を含むか調べ，含まなければ既定の成功条件を加える|failure，guard で上流結果，後続の通常処理，always の実行有無を確認．未解決の式が自由入力なら過大になり得る|
|[needs とスキップ][syntax]|[先行終了待ち](../../../src/compiler.rs#L5456)と[先行成功条件](../../../src/compiler/job_result.rs#L31)を分ける．既定は直接の依存先，追加設定で間接先も要求|matrix で全行の終了と後続開始を照合．失敗を明示的に越える中間jobがある場合の間接依存は別検査が必要．単純な全先行成功の要求は過小になり得る|
|[失敗許容とstep結果][ctx]|[outcome と conclusion](../../../src/compiler.rs#L6090)を分離し，失敗したstepの許容があれば後者は成功．[jobの失敗伝播](../../../src/compiler/job_result.rs#L6)も別に扱う|collision，failure で実際の保存成否，stepの両結果，jobとrunの結果を別々に記録．job成功だけから保存成功を推定しない|
|[実効権限とfork制約][perm]|[permissions](../../../src/compiler.rs#L3065) のjob指定，workflow指定，既定値，呼出し元の上限を反映し，forkの書込み制限を重ねる．[読み取り](../../../src/compiler/boundary.rs#L66)は別判定|base，read でジョブ起動ログの実効権限を確認．既定値未固定は過大になり得る．同一repoではfork制約を測れない．実際の書込み操作やsecretは不要|
|[保存対象と非空性][upmeta]|[検索前の入力仮定](../../../src/compiler/upload.rs#L62)と[除外後に保存できる集合](../../../src/compiler.rs#L3871)を区別．隠しファイルの扱いは版による|base，empty で対象パス，該当数，発行IDを確認．ビルド成功や対象の存在は一般には証明しない．存在固定では空の場合を落とすため，空入力テストでは明示した別パスを使う|
|[該当なしと同名衝突][up]|[入力値](../../../src/parser.rs#L1358)の既定は warn．[同名の存在と保存可能性](../../../src/compiler.rs#L5810)を判定する．空なら warn，ignore と error を区別|empty，failure，collision で新規IDの有無と旧IDの残存も確認．検索成否とサービス上の作成失敗は別．異常終了・失敗時の全副作用を網羅しない|
|[上書きの段階][up]|非空時に削除を試してから保存する．[既定の一括処理](../../../src/compiler.rs#L4510)と[実験用の分離](../../../src/compiler/overwrite.rs#L36)がある|overwrite，parallel で旧ID・新ID・残存ID・取得内容を照合する．同名の競合が可能なら一括化で過小，分離して割込みを自由に許せば過大になり得る．単一の静的な上書きが分離の対象|
|[別run取得][down]と[権限][api]|[認証入力とID](../../../src/parser.rs#L1701)と[取得元](../../../src/compiler.rs#L3398)を解決する．tokenなしの場合は自run．認証付きの上流取得には[読取り権限](../../../src/compiler.rs#L6012)を要求|base，absent で送信IDと参照先のrun ID，同名候補，取得stepの成否，受信ファイルを照合する．外部リポジトリ在庫，任意の認証方式，過去の再実行を復元する規則は範囲外|
|[取得方法ごとの失敗][down]|[単一名・一覧・ID条件](../../../src/compiler.rs#L5944)を区別し，候補・権限・選択条件を判定する．実在候補の選択強制は設定に依存|absent は単一名で不一致のときだけを対象とする．一覧の0件，複数ファイルの競合，部分的な取得失敗を同じ結果として数えない．候補なしで主式を作れない場合は未判定|
|[matrix，fail-fast，並列数][matrix]|[静的な展開](../../../src/expansion.rs#L89)，[有限候補の解決](../../../src/parser/matrix.rs#L11)，[並列枠](../../../src/compiler.rs#L5436)，[失敗時の取消し](../../../src/compiler.rs#L6117)を用いる|matrix は静的2行と後続．公式ではjobの if をmatrixより先に評価する．動的候補の不足は過小．行の生成に失敗する場合や並行取消しの順番は未確認|
|[再利用ワークフロー][call]|[呼出し先を展開](../../../src/parser/reusable.rs#L25)し，入口・終了を補い，権限の上限を引き継ぐ|call で呼出し元，解決したファイル版，内部保存と後続の取得を照合．実行の照合では合成した入口・終了を実jobとして数えない．参照定義欠落は未判定|
|[Composite Action][composite]|[展開可能な定義の内部step](../../../src/parser/composite.rs#L888)を照合し，必要な場合はmatrixの行別に展開|第531回の call は再利用workflowでありCompositeの実測にはならない．外部定義の版，条件と内部step結果を別に記録する必要がある|
|[復元済みの扱い][policy]|[受信そのもの](../../../src/compiler/boundary.rs#L313)と[外部PRの条件](../../../src/compiler/run_pair.rs#L141)を分ける．[実際の復元遷移で同じ世代を確認](../../../src/compiler/run_pair.rs#L603)し，その組の権限差を[主式](../../../src/compiler/run_pair.rs#L644)で問う|同一repoと外部fork，送信元と受信側の権限，run内の世代を区別する．復元は内容が実行されたことや実被害を表さない|

## 3．上書きに関する根拠の強さ

[固定版の upload 実装][up] は入力が空なら該当なしの分岐に入り，同名の旧版を削除しない．非空なら，overwrite が真のときに削除APIを先に呼び，失敗しても例外を捕捉してアップロード処理に進む．[公式説明][overwrite]でも上書きはIDが変わる．

この順番から分かるのは，Action が複数の処理を順に行うことまでである．別ジョブからその途中の状態を観測できること，あるいは削除・作成が必ず成功することは導けない．並列実行では，ジョブの開始・終了時刻だけから削除と作成の順を確定しない．同じ版，別の版，取得なしのどれが観測されたかを照合する．

## 4．合成対照と再現

[記録](measured.json)の `properties` は禁止式の真偽，`reach` はその否定であり到達を表す．

|条件|通常の復元|外部PRの履歴|権限差あり|
|---|---|---|---|
|fork|世代0|あり|あり|
|same-repo|世代0|なし|なし|
|read|世代0|あり|なし|
|absent，no-actions，skip|なし|なし|なし|
|duplicate，empty-warn，empty-ignore，empty-error|世代0|あり|あり|
|atomic，split|世代1|あり|あり|

この表の absent は受信定義の存在条件を偽にした設定であり，第531回の別名取得とは異なる．duplicate と empty-error では送信失敗時に受信する．分離と一括の比較は競合相手がいない逐次保存なので，中間状態の観測可能性は評価していない．全12設定に閉じたCache在庫の診断があり，no-actions には権限不足の診断もある．実行物の判定範囲は全件 `completed-with-unknown-coverage` で，モデル内の確認に限る．同一の入力・モデル・式・診断・真偽を2回照合した．

リポジトリ直下から実行する．1行目は保存した式，入力ハッシュ，解釈，診断，Action版の照合．2行目は NuSMV を用いた再測定で，新しい作業先を指定する．YAMLに記載したstepは実行しない．

```sh
python3 -B experiments/provenance/v534/check534.py
python3 -B experiments/provenance/v534/check534.py target/release/workflow-smv outputs/semantics534-new
```

[pr]: https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request
[wr]: https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run
[expr]: https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#status-check-functions
[syntax]: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idneeds
[ctx]: https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#steps-context
[perm]: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#how-permissions-are-calculated-for-a-workflow-job
[upmeta]: https://github.com/actions/upload-artifact/blob/ea165f8d65b6e75b540449e92b4886f43607fa02/action.yml
[up]: https://github.com/actions/upload-artifact/blob/ea165f8d65b6e75b540449e92b4886f43607fa02/src/upload/upload-artifact.ts#L10-L75
[overwrite]: https://github.com/actions/upload-artifact#overwriting-an-artifact
[down]: https://github.com/actions/download-artifact/blob/d3f86a106a0bac45b974a628896c90dbdf5c8093/src/download-artifact.ts#L37-L136
[api]: https://docs.github.com/en/rest/actions/artifacts#download-an-artifact
[matrix]: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstrategymatrix
[call]: https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows#nesting-reusable-workflows
[composite]: https://docs.github.com/en/actions/reference/workflows-and-actions/metadata-syntax#runs-for-composite-actions
[policy]: ../../../docs/provenance/boundary-policy.md

## 5．修正後の再測定

[第531回と同じ実行物での結果](release.json)も照合した．12設定のモデルと照会の指紋，診断，42回答は全て一致した．ファイル先頭の solver は検査器の指紋，各設定の solver は一時パスと時間の入ったログの指紋である．後者の差を除いて各設定の記録を比較する．原ログも一時パスのプロセス番号と所要秒数だけを揃えると12組が一致した．設定数は2倍にしない．
