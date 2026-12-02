# 公式Action参照の確認・実装・実例への適用結果

## 結論

リポジトリごとの専用処理を追加せず，公式Actionの参照と版ごとの条件を共通の保存・取得操作へ接続しました．未登録参照を含んでいた55実例のうち，36実例でモデルの保存候補が増えました．比較用群では，参照未登録の問題が残るリポジトリ数が48件から4件へ減りました．候補群では7件から2件へ減りました．これはAction参照への対応の改善であり，入力全体への完全対応や安全性の証明ではありません．

最終実装は`231fc73cc6089c433454472b1ef020f6e957e5b3`です．XeonのDocker上で単体テスト16件と回帰テスト138件，合計154件が成功しました．整形と全targetのClippy警告なしも確認しました．入力workflowと外部Actionは実行しておらず，ホストへの依存追加もしていません．RustでIRと状態遷移を生成し，NuSMVで探索する方針を維持しています．

## 公式原本で確認したこと

[実例分類](observed-case-families.md)に現れた未登録30参照と，対照用の既存v4参照3件を調べました．全33参照を公式リポジトリの22個のcommitへ解決し，metadata，TypeScript，package情報，依存lockfile等の261ファイルを保存しました．既存v4との差分を作り，入力の解釈，名前と取得元の選択，保存・復元，終了時保存，digest検査に関わる箇所を確認しました．依存ライブラリ全体の形式的な等価証明を行ったものではありません．

未登録30参照のうち27参照を登録しました．同じ原本へ解決されたSHAの別名も含め，契約表全体は13参照から49参照になりました．名前にv4等の文字列があるだけで承認する仕組みではなく，確認済みの完全な参照を照合します．各追加記録にはcommit，runtime，機能，既定値，metadataと原本のhashを保存しました．タグは確認時点の解決先であり，過去のworkflow実行時に同じSHAだったことまでは確認できていません．

| 公式操作 | 今回登録した未登録参照数 | 共通化した処理 |
| --- | ---: | --- |
| upload-artifact | 7 | 圧縮保存時の存在・内容・由来のsnapshot |
| download-artifact | 8 | 名前・run・認証・選択した保存物の復元 |
| cache | 6 | 復元とjob終了時の保存 |
| cache/restore | 3 | キー・scope・版・順位による復元 |
| cache/save | 3 | 存在・モード・非上書き条件を満たす保存 |
| 合計 | 27 | リポジトリ名による分岐は追加していません |

旧Artifact v2/v3と旧Cache v2は，現在の契約へ登録しませんでした．旧形式・旧サービスとの相違を既知の版と同じ扱いにしないためです．これは過去の環境やGHESで使えなかったという主張ではありません．今回の公開GitHub向けモデルでは未対応診断を保持します．[Artifactの公式資料](https://github.com/actions/upload-artifact#v4---whats-new)と[Cacheの公式資料](https://github.com/actions/cache#whats-new)も確認しました．

## 版の違いとして実装したこと

upload v7には非圧縮の単一ファイル保存があり，ファイル名がArtifact名になる等の差があります．今回，既定の`archive: true`は従来の圧縮保存へ共通化し，`archive: false`は明示的な未対応としました．downloadの`skip-decompress: true`も，従来の展開処理で代用せず未対応とします．根拠は[v7の入力](https://github.com/actions/upload-artifact/blob/cf430e030ddbb5b0abf93d22962f4752f3646cd9/action.yml)と[v7の保存処理](https://github.com/actions/upload-artifact/blob/cf430e030ddbb5b0abf93d22962f4752f3646cd9/src/upload/upload-artifact.ts)です．

download v8はdigest不一致を既定で`error`にします．原本ではファイルの取得・展開が終わってからエラーにするため，step失敗によって既に展開したファイルが消えるわけではありません．モデルでも，配送・展開とstep成功を分離しました．`error`なら不一致時に失敗し，通常の後続stepは止まります．一方，`always()`やcontinue-on-errorで後続処理が動く場合は，取得済みファイルを読む経路が残ります．`warn`／`info`／`ignore`も区別して受理します．根拠は[v8の原本](https://github.com/actions/download-artifact/blob/9000827ccba6bdab643e8b6fd33ac0654aef8333/src/download-artifact.ts)です．

この検査は配送時の整合性確認であり，PRが生成過程へ影響できる保存物を信頼済みへ変換する処理ではありません．モデルでは照合結果を遷移入力として扱い，任意の破損archiveの内容を再現する範囲へは広げていません．独立した信頼済み期待値を用いるA2の照合とも分けています．

原本のBoolean入力に合わせ，`true`／`True`／`TRUE`と`false`／`False`／`FALSE`を解釈する共通処理も追加しました．include-hidden-filesやoverwriteの不正値・未解決式を，黙ってfalseへ丸めません．不正なdigest policy，非対応の形式，未知の参照も診断として残します．

## 実証に使った対照

| 対照 | 確認したこと |
| --- | --- |
| 登録済み49参照 | parserが対応するUpload／Download／Cache／Checkoutへ接続すること |
| 未確認SHAと旧形式 | 対応済みの保存・取得効果を勝手に生成しないこと |
| 新版Artifactの陽性・名前不一致・read権限・取得のみ | 名前，権限，利用の条件が結果へ反映されること |
| digest不一致と通常継続・always・エラー継続・warn | 展開済みファイルを保持し，後続処理の実行条件を区別すること |
| Cache v4/v5/v6の版一致・不一致 | 同じCache状態遷移で復元・利用の成立と遮断が分かれること |
| Booleanの表記差と未知値，非圧縮等の指定 | 正しい表記を保持し，未解決値や非対応機能を診断すること |

これらを既存の回帰テストへ統合しました．小さなYAMLをIRとSMVへ変換し，NuSMVで到達・不達の対照を確認しています．実workflowの実行や攻撃成立の実証ではありません．従来のv4の出力を固定したテストも通過しました．

## 55実例の変更前後比較

比較用100件のうち未登録参照を含んだ48件と，候補100件のうち同様の7件を対象にしました．候補群は，前回選択されたファイルの和集合を入力にしています．候補群全体や元repository全体を再検査した結果ではありません．

同じ入力・同じ保存済み外部workflowを使い，変更前の固定バイナリと変更後の固定バイナリを比較しました．job数とメモリに追加の上限を設けず，変換は各180秒，CTLによる探索は各8秒，BMCは深さ24・各15秒としました．時間切れは未決として残しました．

以下の「保存候補数」は，モデルに宣言した保存候補の個数です．実際に作成されたArtifactやCacheの個数ではありません．

| 項目 | 比較用の対象48件 | 候補の対象7件 | 合計55件 |
| --- | ---: | ---: | ---: |
| 変更前に変換成功 | 43 | 7 | 50 |
| 変更後に変換成功 | 43 | 7 | 50 |
| 保存候補が増えた構成 | 32 | 4 | 36 |
| 変更前の保存候補数の合計 | 33 | 20 | 53 |
| 変更後の保存候補数の合計 | 226 | 62 | 288 |
| 保存候補0の構成：変更前 | 39 | 0 | 39 |
| 保存候補0の構成：変更後 | 10 | 0 | 10 |

今回は変換成功件数だけでは改善を捉えられません．以前も未対応Actionを含むモデルを生成できましたが，公式の保存・取得効果は生成していなかったためです．今回，29構成で0だった保存候補が生成されました．ただし，対応外のパス，式，Action，Shell等は依然として残り，変換成功50構成全てに診断があります．保存候補0も安全の根拠にはしません．

変換できなかったのはOSS029，OSS053，OSS068，OSS074，OSS089です．OSS068は`run`も`uses`もないstepを含む入力不正であり，他4件は動的matrix生成の有限候補を確定できませんでした．入力を変更したり，診断を消して成功にしたりしていません．

### 探索の結果と適用範囲

変換成功50構成のCTL検査は全て8秒で時間切れでした．続くBMCでは，7性質全てに結果が得られた構成が19件，一部の性質に結果が得られた構成が21件，結果が得られなかった構成が10件でした．BMCの正常終了と7性質全ての判定完了は同じ意味ではありません．深さ24まで反例がないだけなら未決とし，不達証明は非空の初期集合を確認できたものだけ採用しました．

この探索は生成した有限モデルに対するものです．未知のShellや外部Actionによる利用の近似が残るため，実際の侵害可能性，実repositoryの安全性，他ツールに対する検出精度の優位性は確定していません．CodeQLとzizmorは今回は再実行していません．

## 来歴の確認と再現

主要な証拠は`outputs/action-contract-review-2026-12-02/`に保存しています．公式原本は`sources/`，参照の解決と判断は`resolved.json`／`decisions.json`，採用した結果は`audited-results.jsonl`，集計は`audited-summary.json`です．Xeon作業場所は`/tmp/tbv-contracts.OviK9L`です．入力manifestと全YAMLのhashを照合し，既存の結果は保持しました．

`xeon-evidence.tar.gz`には変更前後と最終版の生成モデル，対応表，生ログ，評価スクリプト，テストログ，最終ソース，固定バイナリを含めました．SHA-256は`8796f7859fc873d26ef826a3fc0e6f83636e2a2102d4d43d480f8e3b1797c5ac`です．大きな証拠ファイルはGit追跡対象外です．従来のExcelは今回更新していません．

最終のBoolean修正後にも55構成を再変換しました．変換成功50構成全てで，先行実行のSMVと最終版のSMVがSHA-256で一致しました．NuSMVと入力も同一なので，その50構成は既存の探索ログを引き継いでいます．最終バイナリで50構成のNuSMV探索をもう一度行った，という意味ではありません．モデル不一致があれば再探索する処理を用意し，今回は不一致0件でした．

評価補助スクリプトでは，当初CTLの標準出力JSONと標準エラーの`エラー: timeout`を同じファイルへ保存しており，50件を`invalid-output`と記録していました．原本ログを消さず，JSONと既知のtimeout末尾を分けて再読し，全50件が実際はtimeoutだったことを確認しました．BMCも生ログから再読し，判定変更0件，検査エラー0件，モデルと検査用モデルのhash不一致0件を確認しています．

| 対象 | SHA-256 |
| --- | --- |
| 変更前の固定バイナリ | `cf8d3901bf88ae968a3db9532d5a25cff2c8671f0d80182f05b36076a408afb1` |
| 最終バイナリ | `d7c514ed8d6b72a96aba75a4cb56c6de88172855d1af6528f8f6ceab03aa8322` |
| NuSMV | `b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f` |

## 次に進める範囲

次は[実例からの計画](observed-case-families.md#実装と評価の順序)の項目2，セットアップ用Action内部のCacheです．今回の参照未登録の問題が解消した44／48件でも，内部Cache，未解決の値，パス・メンバー選択，未知処理は別の課題として残っています．各版の原本で公式Cache操作を確認できるものから共通契約へ接続し，同じ回帰テストと固定データで効果を測ります．今回の作業でコンパイラ全体が完成したとは扱いません．

以下は55実例の内訳です．OSS／CANDの番号は[200ケースの分類表](observed-case-families.md)と同じです．保存候補数の増加は，成立する経路や危険性を保証しません．

<!-- generated case comparison -->

| ケース | リポジトリ | 変換：前／後 | 保存候補数：前／後 | BMCの判定済み性質数／7 |
| --- | --- | --- | ---: | ---: |
| CAND015 | ymatrix1/PortPS5 | 成功／成功 | 2／3 | 7 |
| CAND019 | open-web3-stack/boka | 成功／成功 | 3／39 | 0 |
| CAND037 | csrdelft/csrdelft.nl | 成功／成功 | 3／6 | 7 |
| CAND040 | QUBIP/qryptotoken | 成功／成功 | 3／3 | 5 |
| CAND063 | ARM15C/ardupilot-flightdock | 成功／成功 | 2／2 | 6 |
| CAND069 | jwdb/Shipwright | 成功／成功 | 2／2 | 7 |
| CAND095 | cloudfloo/cloudfloo.io | 成功／成功 | 5／7 | 7 |
| OSS002 | soil-kt/soil | 成功／成功 | 0／5 | 4 |
| OSS005 | portabilis/i-educar | 成功／成功 | 0／0 | 7 |
| OSS007 | dymmond/ravyn | 成功／成功 | 0／0 | 7 |
| OSS008 | texus/TGUI | 成功／成功 | 0／12 | 6 |
| OSS009 | AndreaPontrandolfo/sheriff | 成功／成功 | 0／0 | 7 |
| OSS011 | webstudio-is/webstudio | 成功／成功 | 3／4 | 7 |
| OSS017 | wpengine/faustjs | 成功／成功 | 0／2 | 1 |
| OSS022 | nbcraft-org/nbcraft | 成功／成功 | 0／42 | 0 |
| OSS024 | gambitproject/gambit | 成功／成功 | 0／1 | 6 |
| OSS025 | arangodb/python-arango | 成功／成功 | 0／1 | 3 |
| OSS028 | up-for-grabs/up-for-grabs.net | 成功／成功 | 0／1 | 7 |
| OSS029 | boozook/playdate | 変換エラー／変換エラー | —／— | 未実行 |
| OSS030 | martinrotter/rssguard | 成功／成功 | 0／0 | 0 |
| OSS031 | bdwgc/bdwgc | 成功／成功 | 0／0 | 0 |
| OSS032 | Synesthesias/PLATEAU-SDK-for-Unity | 成功／成功 | 0／4 | 6 |
| OSS034 | fastapi/asyncer | 成功／成功 | 0／12 | 6 |
| OSS035 | damongolding/immich-kiosk | 成功／成功 | 0／1 | 6 |
| OSS036 | secureCodeBox/secureCodeBox | 成功／成功 | 0／12 | 0 |
| OSS038 | simsong/bulk_extractor | 成功／成功 | 2／3 | 5 |
| OSS041 | apache/hop | 成功／成功 | 0／5 | 7 |
| OSS042 | doorkeeper-gem/doorkeeper-openid_connect | 成功／成功 | 0／2 | 7 |
| OSS043 | skiptools/skip | 成功／成功 | 0／4 | 0 |
| OSS044 | shibing624/text2vec | 成功／成功 | 0／0 | 7 |
| OSS048 | oconnor663/blake3-py | 成功／成功 | 0／15 | 6 |
| OSS051 | ntop/n2n | 成功／成功 | 23／27 | 0 |
| OSS053 | paketo-buildpacks/samples | 変換エラー／変換エラー | —／— | 未実行 |
| OSS054 | tinygrad/tinygrad | 成功／成功 | 0／6 | 6 |
| OSS055 | roskakori/pygount | 成功／成功 | 0／7 | 0 |
| OSS056 | magicdawn/Bilibili-Gate | 成功／成功 | 0／2 | 1 |
| OSS057 | riscv-non-isa/riscv-rvv-intrinsic-doc | 成功／成功 | 0／1 | 3 |
| OSS059 | Traewelling/traewelling | 成功／成功 | 0／2 | 7 |
| OSS060 | dxx-rebirth/dxx-rebirth | 成功／成功 | 0／9 | 6 |
| OSS064 | mvantellingen/python-zeep | 成功／成功 | 0／0 | 7 |
| OSS065 | phoenixframework/phoenix_live_view | 成功／成功 | 0／14 | 0 |
| OSS067 | firebase/firebase-js-sdk | 成功／成功 | 0／2 | 7 |
| OSS068 | ardatan/whatwg-node | 変換エラー／変換エラー | —／— | 未実行 |
| OSS073 | DarkaOnLine/L5-Swagger | 成功／成功 | 0／7 | 4 |
| OSS074 | arrayfire/arrayfire | 変換エラー／変換エラー | —／— | 未実行 |
| OSS083 | prostgles/ui | 成功／成功 | 5／5 | 6 |
| OSS084 | privatenumber/tsx | 成功／成功 | 0／0 | 7 |
| OSS088 | tahowallet/extension | 成功／成功 | 0／2 | 6 |
| OSS089 | citusdata/citus | 変換エラー／変換エラー | —／— | 未実行 |
| OSS090 | soulfiremc-com/SoulFireClient | 成功／成功 | 0／0 | 6 |
| OSS093 | log2timeline/plaso | 成功／成功 | 0／0 | 7 |
| OSS095 | simonwep/viselect | 成功／成功 | 0／1 | 7 |
| OSS096 | tediousjs/tedious | 成功／成功 | 0／8 | 0 |
| OSS099 | wojtekmach/req | 成功／成功 | 0／4 | 7 |
| OSS100 | nextcloud/twofactor_totp | 成功／成功 | 0／3 | 6 |
