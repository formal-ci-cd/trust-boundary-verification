# 実例の分類から決めるRust版の実装計画

## 何を明らかにする分類か

2026-12-03追記：setup-node内部npm Cacheの条件付き接続と，固定した71リポジトリ・148 YAMLでの変更前後比較を[実装報告](setup-cache-contract-2026-12-03.md)へ記録した．外部値なしの実例のunknownは解消していない．以下の分布は元の分類時点の観測値である．

同日追記：[Boolean入力からJSONを選ぶmatrix](input-matrix-contract-2026-12-03.md)へ対応し，同じ148 YAMLで変換成功が147件から148件になった．増えた1件はOSS072である．未知範囲の診断は残しており，安全と判定した件数ではない．

目的は，保存済みの実例にどのような共通構造があり，どの共通処理を実装すれば複数の事例に対応できるかを明らかにすることである．危険な件数の集計とは分ける．羽田大樹氏の資料「研究のAI活用を考える vwhoisを例に」（2026-12-01）10〜11ページでは，複数の単位で実データを分析して特徴が見える単位を選び，共通処理と専用処理に分けて実装方針を決めている．14ページでは分類ごとのデータ数を示し，収集の不足を確認している．本書は，この進め方をActionsの保存・取得の研究へ適用したものである．

本研究では，リポジトリごとに専用処理を増やす方針を採らない．公式Action名は保存・取得の基本操作を見分ける単位になるが，同じ名前でも版，入力式，呼出し元，権限，ファイル選択によって必要な処理が変わる．そこで，**保存・取得の操作と呼出し方式を主分類とし，値の決まり方と経路を成立・遮断する条件を別の軸として重ねる**．この単位で十分かは，追加データと対照実験で確かめる．TLDに相当する単一の最適な分類軸が既に確定した，という主張ではない．

既存の[境界違反パターン集](boundary-pattern-inventory.md)は，研究対象となる条件と人工的な対照例を整理した資料である．[パターン網羅表](pattern-taxonomy.md)はそれらの人工テストとの対応を示す．本書は実データの分布を観測して実装計画を決めるための資料であり，これらを補う．

## 対象と抽出方法

比較用100件と検出候補100件は重複しない200リポジトリである．比較用100件は固定commitの531ファイルを全て分類した．検出候補100件は1,963ファイルを保存しているが，前回の評価に選ばれたファイルの和集合は203ファイルだった．主な比較は，評価入力となった計734ファイルを対象とする．候補群については，全保存ファイルの分布も別に集計した．

`experiments/classify_workflow_cases.py`でYAMLを静的に読み，job・step単位のAction参照，入力式，matrix，明示的な権限指定，再利用workflowを抽出した．YAMLの`on`が真偽値に変換されないようにし，Pythonオブジェクトを生成するタグを拒否する．ShellもActionも実行していない．未登録の公式参照は，現行の`assets/action-references.json`との完全一致で判定した．

以下の「宣言」は，記述が存在することだけを示す．同じ保存物が選ばれること，保存・取得が成功すること，後続で内容を使うこと，実効write権限があることは，宣言だけからは確定しない．値や条件が静的解析で決まらない場合も，危険・安全のラベルを付けない．

## まず見える五つの構造

各リポジトリを評価対象YAMLの直接の公式Action宣言で一つだけに分類した．両群の分母はそれぞれ100リポジトリで，各列は合計100となる．複数のArtifactの名前・run・パスを照合して経路を確定した分類ではない．

| 主分類 | 比較用100件 | 候補100件 | 実装上の着眼点 |
| --- | ---: | ---: | --- |
| 公式の保存・取得を直接宣言しない | 26 | 0 | セットアップ用Action等の内部に操作があるかを確認する |
| Cacheのみ直接宣言 | 21 | 2 | 検索条件，保存時点，復元ファイルと後続利用を共通化する |
| Artifactの保存のみ直接宣言 | 9 | 0 | 保存宣言から特権側の利用を推定せず，取得側が入力内に存在するかを確認する |
| Artifactの取得を直接宣言し，Cacheは直接宣言しない | 20 | 62 | run・名前・ID・メンバーの選択と，取得後の利用を接続する |
| ArtifactとCacheの両方を直接宣言 | 24 | 36 | 二つが独立して使われる場合と，中継する場合を分ける |

比較用100件の従来の30／2／33／35という分類は，収集時に選んだ主な信号の分類である．上表は取得したYAML全体を改めて分類したものであり，数が異なる．例えばCacheを理由に採用したリポジトリにもArtifactが含まれる．

## 共通処理を決めるための追加の軸

各行は該当する特徴を一つ以上持つリポジトリ数である．行同士は重複する．両群の分母はそれぞれ100リポジトリである．既に実装が扱う入力式も数えるため，特徴の件数を未対応件数と読み替えない．

| 特徴 | 比較用100件 | 候補100件 | この観測から確認すること |
| --- | ---: | ---: | --- |
| 未登録の公式保存・取得Action参照 | 48 | 7 | 名前だけで既知の版と同じ効果を与えず，参照先を確認して共通契約を登録できるか |
| セットアップ用ActionのCacheを明示的に有効化 | 42 | 29 | 個別リポジトリの専用処理ではなく，版と入力ごとの内部効果として扱えるか |
| 保存・取得の`with`に式がある | 59 | 61 | env・matrix・inputs・outputs等の共通の値評価で処理できるか |
| ローカル再利用workflow | 15 | 0 | 保存物・値・権限を呼出しの内外で接続できるか |
| 外部再利用workflow | 3 | 0 | 保存済みの参照先，入力，権限上限を同じ規則で扱えるか |
| needs出力からJSONを読むmatrix | 5 | 0 | JSONを生成する処理の有限候補と，選択条件を保持できるか |
| inputsからJSONを読むmatrix | 2 | 0 | 入力の有限領域を確認できるか |
| その他の式を含むmatrix | 6 | 0 | 既知の入力式で展開できるか，不明な領域が残るか |
| Artifact取得のpattern・merge-multiple・artifact-ids指定 | 13 | 11 | 名前だけの取得と分けて，取得する集合と展開先を保持できるか |
| 保存・取得pathのglob | 23 | 18 | 保存時のメンバー在庫と，後続処理が読む対象を対応付けられるか |
| permissionsを省略したjobがある | 75 | 52 | repository既定値やイベントによる実効権限を別の前提として残せるか |

未登録参照の例として，比較用群では`actions/upload-artifact@v7`が13リポジトリ，`actions/cache@v6`が12リポジトリ，`actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9`が10リポジトリに現れた．これらの数も重複する．タグ名やSHAの形だけで既存契約と等価とは判定しない．該当する保存済みAction原本と公式資料の確認は今後の作業である．

## 観測から得た仮説と，確認すべき反例

| 観測 | 現時点の仮説 | 仮説を確かめるための対照 |
| --- | --- | --- |
| 比較用100件中48件で未登録の公式参照がある | リポジトリ固有の構文よりも，版・参照の契約不足が広い範囲へ影響している可能性がある | 同じ入力構造のままレビュー済み参照と未確認参照を比べ，前者だけに対応する効果が生成されることを確認する |
| 直接宣言なし26件のうち21件に明示的なsetup Cache設定がある | 直接Actionだけの扱いでは，研究対象のCache操作がモデルへ現れない例がまとまって残る | 同じsetup ActionのCache有効／無効，既定値，ミス／ヒット，成功／失敗，終了時保存を対にする |
| 入力式が両群の半数以上で使われる | 値の評価と由来の追跡を共通化すれば，多数の構成へ適用できる可能性がある | 同じ保存物を選ぶ式と，式の一部だけを変えて別物を選ぶ式を比べる．変数ごとに独立な値を選ばせない |
| 候補群はArtifactの取得宣言を持つ構成に偏る | 候補群だけでは，Cacheや再利用workflowを含む全体の対応度を評価できない | 比較用群，各分類の人工的な陽性・陰性，未使用の実例を分けて評価する |
| 候補群の選択ファイルと全保存ファイルで特徴が異なる | 小さな候補シナリオの成績は，repository全体への対応度を示さない | 選択した203ファイルでの結果と，全1,963ファイルでの対応状況を別に示す |

これらは実データに現れた分布と，そこから導いた実装方針の仮説である．境界違反を成立・遮断する法則そのものの証明には，仕様の確認と状態遷移の対照実験が必要である．

候補群の全保存ファイルでは，ローカル再利用workflowが14リポジトリ，needs由来のmatrixが7リポジトリに現れるが，選択ファイルではどちらも0件だった．未登録の公式参照も選択ファイルでは7件，全保存ファイルでは17件になる．候補抽出時の選択が，実装しやすい構成へ評価を偏らせていないかを確認する必要がある．

## 実装と評価の順序

項目1の確認・実装・Xeonでの対照実験と55実例への適用は，[公式Action参照の確認・実装・実例への適用結果](action-contract-review-2026-12-02.md)に記録しました．本書の分布は変更前の観測記録として保持します．

1. **公式参照の契約を揃える．** まず未登録参照をリポジトリ単位ではなくAction・解決先単位へまとめる．同じ効果と確認できる参照は既存のUpload／Download／Cache操作へ接続する．版で異なる入力や挙動は分ける．完了条件は，レビュー済み参照の最小例で対象操作が生成され，未確認参照の診断が残ることとする．登録するだけで実効対応件数が48件増えるとは約束しない．
2. **セットアップ用Action内部のCacheを共通契約にする．** 対象は，原本から公式Cacheの効果を確認でき，入力と保存対象を有限に表せる組合せへ限定する．確認できない内部Shell全般の解釈へ広げない．完了条件は，有効／無効，復元／保存，パス・キー・版，終了時保存を既存Cache状態遷移へ接続し，対応外の組合せを診断することとする．
3. **動的な値と呼出しの残りを共通部分で処理する．** 現行版が扱うenv・Boolean input・有限JSON出力・再利用workflowを基礎に，残るmatrix生成と有限入力の契約を調べる．前回の変換失敗8構成のうち7構成は動的matrix関係，1構成は入力不正だった．専用処理が必要な例は，原本・有限候補・適用条件を明示した契約として分離する．入力不正を補正して成功扱いしない．
4. **取得集合と利用の接続を確かめる．** 名前指定以外のArtifact取得，globや複数path，別run・別jobの受渡しについて，既存の対応と未対応を診断に照合する．保存・取得・由来・利用・権限の各条件だけを変えた最小対照を追加する．単なる取得と内容利用，未知処理が読み得る近似を別々に評価する．
5. **各分類で独立に評価してから全体へ戻す．** 変更ごとにXeonで回帰テストと当該分類の実例を確認する．「構文を受理した」「研究対象の効果を生成した」「未対応診断が残る」「探索が完了した」「独立に判定した期待値に一致した」を別の列へ記録する．大規模モデルの未決は探索課題として残し，モデルに表現されていない操作を探索時間の追加で補えるとは考えない．

最優先は1と2である．保存・取得の効果が未生成の例では，探索以前に対象経路の表現が不足しているためである．3〜4は，分類に現れた機能を全て未対応扱いするのではなく，既存の診断と最小対照へ照合して差分だけを実装する．今回の分類作業ではRustコンパイラ本体を変更していない．

## 確認できたことと残る限界

XeonでPython 3.12.3と既存のPyYAML 6.0.1を使用した．入力の重複なし200件，比較用群の原本ハッシュ，YAMLの`on`の扱い，未登録参照，matrixの分類，文字列の`true`，危険なYAMLタグの拒否を確認した．同じ入力で二度実行し，分類出力一式がバイト単位で一致した．ホストへ依存を追加していない．

保存ファイル2,494件のうち，読取りエラーは2件だった．`vallabhatech/CareSync`の`greetings.yml`はYAMLの構文エラー，`YuChia-Wei/ArchPrecept`の`toc.yml`はmapping形式のworkflowではなかった．どちらも前回の評価対象に選ばれていない．この2件を消したり，分類成功として数えたりしていない．評価対象734ファイルの静的読取りエラーは0件だが，これはActionsの構文全体や実行の妥当性を検証した意味ではない．

今回のデータには選択の偏りがあるため，分類内の割合をGitHub全体へ一般化しない．自動抽出した宣言の分類は，個々の保存物の対応や危険性の人手確認を済ませた正解ラベルではない．候補群の元commitも未同定であり，保存済みファイルのハッシュと実際の実行条件の確定は分けて扱う．

機械可読な根拠は`outputs/case-classification-2026-12-02/final/`に保存した．`cases.jsonl`は200ケース，`workflows.jsonl`は2,494ファイルの特徴とハッシュ，`scenario-roots.jsonl`は226シナリオの起点である．226シナリオ全てで起点ファイルにpull_requestの宣言があることは確認できた．その他の起動条件や経路の成立は別途確認が必要である．`summary.json`には分類器・契約表・入力manifestのハッシュと集計を記録した．

分類器のSHA-256は`fc057de1b12a39ed213ed894f3233df78362f507ffe7cee57672a34e5bb8f28f`である．再現コマンドは，PyYAMLが利用できるXeonの環境で，リポジトリ直下から次を実行する．出力先は既存directoryを上書きしない．

```sh
python3 experiments/classify_workflow_cases.py \
  outputs/oss-sample-2026-12-01 outputs/risk100-2026-12-02 \
  assets/action-references.json outputs/case-classification-new
```

以下のケース別表は分類器の出力を転記した．機能の確認項目を一覧にしたものであり，各項目が未対応であるとは限らない．

<!-- generated cases: experiments/classify_workflow_cases.py -->

# 200ケースの宣言構造による分類

OSSは固定commitの比較用100件，CANDは検出候補100件を表す．いずれも元manifest順の番号である．
分類は評価に選ばれたYAMLの宣言から抽出した．同じ保存物の受渡し，実効write権限，危険性を判定した表ではない．
候補群の元commitは未同定である．根拠となる各YAMLのSHA-256はworkflows.jsonlに保存した．

| ケース | リポジトリ | 宣言された構造 | 実装確認に使う特徴 | 選択YAML数／保存YAML数 |
| --- | --- | --- | --- | ---: |
| OSS001 | zalando-incubator/cluster-lifecycle-manager | 公式の保存・取得を直接宣言しない | 上記の追加特徴なし | 1／1 |
| OSS002 | soil-kt/soil | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式 | 9／9 |
| OSS003 | weareprestatech/hotpdf | Cacheのみ直接宣言 | 保存・取得の入力式，権限未指定 | 3／3 |
| OSS004 | loft-sh/devpod | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 10／10 |
| OSS005 | portabilis/i-educar | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，ローカル再利用，保存・取得の入力式 | 3／3 |
| OSS006 | Edinburgh-Genome-Foundry/DnaChisel | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 3／3 |
| OSS007 | dymmond/ravyn | Cacheのみ直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 3／3 |
| OSS008 | texus/TGUI | Cacheのみ直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 1／1 |
| OSS009 | AndreaPontrandolfo/sheriff | Artifactの保存のみ直接宣言 | 未登録の公式参照，setupのCache指定，権限未指定 | 5／5 |
| OSS010 | josefarias/hotwire_combobox | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 1／1 |
| OSS011 | webstudio-is/webstudio | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，setupのCache指定，ローカル再利用，その他のmatrix式，保存・取得の入力式，権限未指定 | 16／16 |
| OSS012 | weppos/publicsuffix-go | 公式の保存・取得を直接宣言しない | 権限未指定 | 2／2 |
| OSS013 | geekgeekrun/geekgeekrun | Artifactの取得を直接宣言 | 保存・取得の入力式，複数取得・ID指定 | 1／1 |
| OSS014 | yamt/toywasm | Artifactの取得を直接宣言 | 保存・取得の入力式，権限未指定 | 1／1 |
| OSS015 | dry-rb/dry-monads | 公式の保存・取得を直接宣言しない | setupのCache指定 | 5／5 |
| OSS016 | kudobuilder/kuttl | 公式の保存・取得を直接宣言しない | 権限未指定 | 6／6 |
| OSS017 | wpengine/faustjs | Artifactの取得を直接宣言 | 未登録の公式参照，ローカル再利用，権限未指定 | 14／14 |
| OSS018 | draios/sysdig | Artifactの取得を直接宣言 | 外部再利用，保存・取得の入力式，複数取得・ID指定，権限未指定 | 7／7 |
| OSS019 | bjerkio/oidc-react | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 4／4 |
| OSS020 | sdorra/content-collections | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 3／3 |
| OSS021 | cybertec-postgresql/vip-manager | 公式の保存・取得を直接宣言しない | 権限未指定 | 4／4 |
| OSS022 | nbcraft-org/nbcraft | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，setupのCache指定，保存・取得の入力式，権限未指定 | 3／3 |
| OSS023 | Quramy/ts-graphql-plugin | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 2／2 |
| OSS024 | gambitproject/gambit | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，setupのCache指定，保存・取得の入力式 | 8／8 |
| OSS025 | arangodb/python-arango | Artifactの取得を直接宣言 | 未登録の公式参照，権限未指定 | 3／3 |
| OSS026 | couchbase/couchbase-net-client | Artifactの取得を直接宣言 | ローカル再利用，外部再利用，保存・取得の入力式 | 11／11 |
| OSS027 | iobroker-community-adapters/ioBroker.mihome-vacuum | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 3／3 |
| OSS028 | up-for-grabs/up-for-grabs.net | Artifactの保存のみ直接宣言 | 未登録の公式参照，setupのCache指定，権限未指定 | 7／7 |
| OSS029 | boozook/playdate | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，ローカル再利用，needs由来matrix，その他のmatrix式，保存・取得の入力式，権限未指定 | 14／14 |
| OSS030 | martinrotter/rssguard | Artifactの取得を直接宣言 | 未登録の公式参照，保存・取得の入力式，複数取得・ID指定，権限未指定 | 1／1 |
| OSS031 | bdwgc/bdwgc | Cacheのみ直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 16／16 |
| OSS032 | Synesthesias/PLATEAU-SDK-for-Unity | Cacheのみ直接宣言 | 未登録の公式参照，その他のmatrix式，保存・取得の入力式，権限未指定 | 2／2 |
| OSS033 | express-validator/express-validator | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 2／2 |
| OSS034 | fastapi/asyncer | Artifactの取得を直接宣言 | 未登録の公式参照，保存・取得の入力式，複数取得・ID指定 | 15／15 |
| OSS035 | damongolding/immich-kiosk | Artifactの保存のみ直接宣言 | 未登録の公式参照，権限未指定 | 8／8 |
| OSS036 | secureCodeBox/secureCodeBox | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式 | 11／11 |
| OSS037 | jruby/jruby-rack | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 1／1 |
| OSS038 | simsong/bulk_extractor | Artifactの取得を直接宣言 | 未登録の公式参照，ローカル再利用，保存・取得の入力式，複数取得・ID指定 | 8／8 |
| OSS039 | kayjan/bigtree | Cacheのみ直接宣言 | 保存・取得の入力式，権限未指定 | 4／4 |
| OSS040 | nfqws/nfqws-keenetic | Artifactの取得を直接宣言 | 複数取得・ID指定，権限未指定 | 2／2 |
| OSS041 | apache/hop | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，setupのCache指定，保存・取得の入力式，権限未指定 | 9／9 |
| OSS042 | doorkeeper-gem/doorkeeper-openid_connect | Artifactの保存のみ直接宣言 | 未登録の公式参照，setupのCache指定，保存・取得の入力式 | 3／3 |
| OSS043 | skiptools/skip | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 4／4 |
| OSS044 | shibing624/text2vec | Cacheのみ直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 3／3 |
| OSS045 | love1024/ngx-oneforall | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 2／2 |
| OSS046 | sir-dunxalot/ember-tooltips | Cacheのみ直接宣言 | 保存・取得の入力式，権限未指定 | 1／1 |
| OSS047 | mirumee/django-prices | Artifactの取得を直接宣言 | ローカル再利用，権限未指定 | 5／5 |
| OSS048 | oconnor663/blake3-py | Artifactの取得を直接宣言 | 未登録の公式参照，保存・取得の入力式，複数取得・ID指定，権限未指定 | 2／2 |
| OSS049 | SUPERCILEX/gnome-clipboard-history | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 1／1 |
| OSS050 | chromeos/chromeos.dev | Artifactの保存のみ直接宣言 | setupのCache指定，権限未指定 | 3／3 |
| OSS051 | ntop/n2n | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 3／3 |
| OSS052 | dmzz-yyhyy/LightNovelReader | Artifactの取得を直接宣言 | 保存・取得の入力式，権限未指定 | 6／6 |
| OSS053 | paketo-buildpacks/samples | Cacheのみ直接宣言 | 未登録の公式参照，needs由来matrix，保存・取得の入力式，権限未指定 | 30／30 |
| OSS054 | tinygrad/tinygrad | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 10／10 |
| OSS055 | roskakori/pygount | Cacheのみ直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 1／1 |
| OSS056 | magicdawn/Bilibili-Gate | Cacheのみ直接宣言 | 未登録の公式参照，setupのCache指定，保存・取得の入力式，権限未指定 | 3／3 |
| OSS057 | riscv-non-isa/riscv-rvv-intrinsic-doc | Artifactの取得を直接宣言 | 未登録の公式参照，権限未指定 | 4／4 |
| OSS058 | FuelLabs/fuel-vm | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 6／6 |
| OSS059 | Traewelling/traewelling | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，setupのCache指定，保存・取得の入力式，権限未指定 | 3／3 |
| OSS060 | dxx-rebirth/dxx-rebirth | Artifactの取得を直接宣言 | 未登録の公式参照，ローカル再利用，保存・取得の入力式，権限未指定 | 5／5 |
| OSS061 | oklahomer/go-sarah | 公式の保存・取得を直接宣言しない | 権限未指定 | 1／1 |
| OSS062 | matsadler/magnus | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 1／1 |
| OSS063 | oegedijk/explainerdashboard | Cacheのみ直接宣言 | 保存・取得の入力式，権限未指定 | 3／3 |
| OSS064 | mvantellingen/python-zeep | Artifactの取得を直接宣言 | 未登録の公式参照，保存・取得の入力式，複数取得・ID指定，権限未指定 | 2／2 |
| OSS065 | phoenixframework/phoenix_live_view | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 6／6 |
| OSS066 | netheril96/securefs | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，権限未指定 | 2／2 |
| OSS067 | firebase/firebase-js-sdk | Artifactの取得を直接宣言 | 未登録の公式参照，setupのCache指定，保存・取得の入力式 | 20／20 |
| OSS068 | ardatan/whatwg-node | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，外部再利用，保存・取得の入力式，権限未指定 | 6／6 |
| OSS069 | mkdocs/catalog | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 2／2 |
| OSS070 | danez/grunt-webpack | 公式の保存・取得を直接宣言しない | setupのCache指定 | 3／3 |
| OSS071 | AElfProject/AElf | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，権限未指定 | 4／4 |
| OSS072 | Mai-with-u/MaiBot | ArtifactとCacheの両方を直接宣言 | setupのCache指定，ローカル再利用，inputs由来matrix，保存・取得の入力式，複数取得・ID指定，権限未指定 | 18／18 |
| OSS073 | DarkaOnLine/L5-Swagger | Cacheのみ直接宣言 | 未登録の公式参照，保存・取得の入力式 | 1／1 |
| OSS074 | arrayfire/arrayfire | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，ローカル再利用，needs由来matrix，保存・取得の入力式，複数取得・ID指定 | 7／7 |
| OSS075 | jruby/joni | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 1／1 |
| OSS076 | badoo/RIBs | ArtifactとCacheの両方を直接宣言 | 権限未指定 | 1／1 |
| OSS077 | jgaa/restc-cpp | Cacheのみ直接宣言 | 保存・取得の入力式，権限未指定 | 1／1 |
| OSS078 | balena-os/balena-engine | ArtifactとCacheの両方を直接宣言 | ローカル再利用，needs由来matrix，その他のmatrix式，保存・取得の入力式，複数取得・ID指定 | 12／12 |
| OSS079 | Cvmcosta/ltijs | Artifactの保存のみ直接宣言 | setupのCache指定，権限未指定 | 2／2 |
| OSS080 | georgewfraser/java-language-server | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 2／2 |
| OSS081 | jekyll/jekyll-seo-tag | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 3／3 |
| OSS082 | hackmdio/codimd | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，複数取得・ID指定，権限未指定 | 3／3 |
| OSS083 | prostgles/ui | Artifactの保存のみ直接宣言 | 未登録の公式参照，setupのCache指定，権限未指定 | 12／12 |
| OSS084 | privatenumber/tsx | Cacheのみ直接宣言 | 未登録の公式参照，setupのCache指定，ローカル再利用，保存・取得の入力式 | 3／3 |
| OSS085 | talaia-labs/rust-teos | Cacheのみ直接宣言 | 保存・取得の入力式，権限未指定 | 2／2 |
| OSS086 | FasterXML/jackson-module-jsonSchema | 公式の保存・取得を直接宣言しない | setupのCache指定 | 3／3 |
| OSS087 | willmiao/ComfyUI-Lora-Manager | Artifactの保存のみ直接宣言 | setupのCache指定，権限未指定 | 4／4 |
| OSS088 | tahowallet/extension | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式 | 5／5 |
| OSS089 | citusdata/citus | Artifactの取得を直接宣言 | 未登録の公式参照，ローカル再利用，needs由来matrix，inputs由来matrix，その他のmatrix式，保存・取得の入力式，権限未指定 | 9／9 |
| OSS090 | soulfiremc-com/SoulFireClient | Artifactの取得を直接宣言 | 未登録の公式参照，ローカル再利用，保存・取得の入力式 | 9／9 |
| OSS091 | SMILEY4/ktor-openapi-tools | Cacheのみ直接宣言 | setupのCache指定 | 3／3 |
| OSS092 | originjs/vite-plugin-federation | Cacheのみ直接宣言 | setupのCache指定，保存・取得の入力式，権限未指定 | 4／4 |
| OSS093 | log2timeline/plaso | Artifactの取得を直接宣言 | 未登録の公式参照，setupのCache指定，複数取得・ID指定 | 7／7 |
| OSS094 | PsycheFoundation/nousnet | ArtifactとCacheの両方を直接宣言 | ローカル再利用，保存・取得の入力式，権限未指定 | 7／7 |
| OSS095 | simonwep/viselect | Cacheのみ直接宣言 | 未登録の公式参照，保存・取得の入力式 | 3／3 |
| OSS096 | tediousjs/tedious | Artifactの保存のみ直接宣言 | 未登録の公式参照，setupのCache指定，保存・取得の入力式 | 9／9 |
| OSS097 | fsharp/fsharp.org | 公式の保存・取得を直接宣言しない | setupのCache指定，権限未指定 | 2／2 |
| OSS098 | docusealco/docuseal | Cacheのみ直接宣言 | 保存・取得の入力式，権限未指定 | 2／2 |
| OSS099 | wojtekmach/req | Cacheのみ直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 1／1 |
| OSS100 | nextcloud/twofactor_totp | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，setupのCache指定，その他のmatrix式，保存・取得の入力式 | 18／18 |
| CAND001 | topsun-bot/Zero-Token-GUIAgent | Artifactの取得を直接宣言 | 保存・取得の入力式，複数取得・ID指定 | 2／168 |
| CAND002 | NOAA-PMEL/msp-dev | Artifactの取得を直接宣言 | 権限未指定 | 10／56 |
| CAND003 | GladysAssistant/v4-website | Artifactの取得を直接宣言 | 保存・取得の入力式 | 4／4 |
| CAND004 | spoonman136668-ai/FORGE | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式 | 10／155 |
| CAND005 | larrybesant-dev/mixy | ArtifactとCacheの両方を直接宣言 | setupのCache指定，保存・取得の入力式 | 1／7 |
| CAND006 | Ignis-lang/ignis | Artifactの取得を直接宣言 | 保存・取得の入力式，複数取得・ID指定 | 3／4 |
| CAND007 | onlydurodola/taskapp_backend | Artifactの取得を直接宣言 | setupのCache指定，保存・取得の入力式，権限未指定 | 2／2 |
| CAND008 | SRoyaltyy/fullscan | ArtifactとCacheの両方を直接宣言 | setupのCache指定，保存・取得の入力式，権限未指定 | 11／202 |
| CAND009 | Nexi-AI/Nexi-AI-Framework | Artifactの取得を直接宣言 | 保存・取得の入力式，権限未指定 | 6／6 |
| CAND010 | townsendmerino/goinfer | Artifactの取得を直接宣言 | 上記の追加特徴なし | 2／15 |
| CAND011 | shreyapohekar/Myfluentui | Artifactの取得を直接宣言 | setupのCache指定，保存・取得の入力式，権限未指定 | 10／18 |
| CAND012 | muzam1l/pnext | Artifactの取得を直接宣言 | 保存・取得の入力式 | 2／5 |
| CAND013 | TWTCloud/MyEasyToolkit | Artifactの取得を直接宣言 | 保存・取得の入力式，複数取得・ID指定 | 3／3 |
| CAND014 | andremichelle/opendaw-commons | Artifactの取得を直接宣言 | setupのCache指定，保存・取得の入力式 | 3／3 |
| CAND015 | ymatrix1/PortPS5 | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 8／8 |
| CAND016 | lunch-money/category-templates | Artifactの取得を直接宣言 | 保存・取得の入力式 | 3／3 |
| CAND017 | wwblodge1/tribe_agent | Artifactの取得を直接宣言 | 保存・取得の入力式，権限未指定 | 6／6 |
| CAND018 | aaronjullger-lgtm/PANaCEa | Artifactの取得を直接宣言 | setupのCache指定 | 1／25 |
| CAND019 | open-web3-stack/boka | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 7／7 |
| CAND020 | luisfsilveira9/Nexus- | Artifactの取得を直接宣言 | setupのCache指定 | 1／4 |
| CAND021 | typescript-eslint/typescript-eslint | Artifactの取得を直接宣言 | 保存・取得の入力式 | 3／13 |
| CAND022 | StreetLamb/tribe | Artifactの取得を直接宣言 | 保存・取得の入力式，権限未指定 | 6／6 |
| CAND023 | harshmriduhash/Agenttribe | Artifactの取得を直接宣言 | 保存・取得の入力式，権限未指定 | 6／6 |
| CAND024 | btraven00/hapiq | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式 | 1／6 |
| CAND025 | daedra000/Resonant-PS3 | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式 | 1／1 |
| CAND026 | maxsei/nixhorn | Artifactの取得を直接宣言 | 保存・取得の入力式 | 1／3 |
| CAND027 | chozabu/OurNet | Artifactの取得を直接宣言 | 権限未指定 | 1／1 |
| CAND028 | dot-ma801/taku-biyori | Artifactの取得を直接宣言 | setupのCache指定 | 1／3 |
| CAND029 | trycua/cua | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，複数取得・ID指定 | 2／174 |
| CAND030 | Kagandi/microharness | Artifactの取得を直接宣言 | 上記の追加特徴なし | 1／5 |
| CAND031 | macabdul9/Draft.md | Artifactの取得を直接宣言 | setupのCache指定 | 1／2 |
| CAND032 | project-everest/everparse | Artifactの取得を直接宣言 | 保存・取得の入力式，権限未指定 | 1／8 |
| CAND033 | etaia/Welding-Quality-Detection-Challenge | Artifactの取得を直接宣言 | 権限未指定 | 1／1 |
| CAND034 | nagare-project/nagare | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，複数取得・ID指定 | 1／4 |
| CAND035 | zhanimk/judo-arena | ArtifactとCacheの両方を直接宣言 | setupのCache指定，保存・取得の入力式，権限未指定 | 1／3 |
| CAND036 | postmark-town/postmark-office | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，複数取得・ID指定 | 1／6 |
| CAND037 | csrdelft/csrdelft.nl | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，setupのCache指定，保存・取得の入力式，権限未指定 | 1／5 |
| CAND038 | ethereum/ethereum-org-website | Artifactの取得を直接宣言 | 権限未指定 | 1／24 |
| CAND039 | mnashed13/Playwright-BDD-test-framework | ArtifactとCacheの両方を直接宣言 | setupのCache指定，保存・取得の入力式，複数取得・ID指定，権限未指定 | 1／1 |
| CAND040 | QUBIP/qryptotoken | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 1／2 |
| CAND041 | vincent/tarea | Artifactの取得を直接宣言 | setupのCache指定，保存・取得の入力式，複数取得・ID指定 | 1／2 |
| CAND042 | Provenance-Emu/Provenance | Artifactの取得を直接宣言 | 上記の追加特徴なし | 1／39 |
| CAND043 | oyboy/Jora | Artifactの取得を直接宣言 | setupのCache指定，権限未指定 | 1／1 |
| CAND044 | vallabhatech/CareSync | Artifactの取得を直接宣言 | setupのCache指定 | 1／19 |
| CAND045 | typesense/icu | Cacheのみ直接宣言 | 保存・取得の入力式 | 1／19 |
| CAND046 | mathursrus/AmplifyCares | Artifactの取得を直接宣言 | 権限未指定 | 1／3 |
| CAND047 | Skopaq-AI/argus-backend | Artifactの取得を直接宣言 | 権限未指定 | 1／8 |
| CAND048 | OtaiLotfi/RestAssuredTestNGGradle.SwaggerUIAPITest | Artifactの取得を直接宣言 | 権限未指定 | 1／2 |
| CAND049 | waynecamhub/skills-deploy-to-azure | Artifactの取得を直接宣言 | 権限未指定 | 1／10 |
| CAND050 | bohrium2b/graphie_builder | Artifactの取得を直接宣言 | 保存・取得の入力式，権限未指定 | 1／2 |
| CAND051 | etaia/renault-welding-use-case | Artifactの取得を直接宣言 | 権限未指定 | 1／1 |
| CAND052 | YuChia-Wei/ArchPrecept | Artifactの取得を直接宣言 | 上記の追加特徴なし | 1／5 |
| CAND053 | edumserrano/playwright-adventures | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式 | 1／4 |
| CAND054 | Vinden-NewAge/datalum-plugin | Artifactの取得を直接宣言 | 保存・取得の入力式 | 1／3 |
| CAND055 | guerro47/medusacoven | Artifactの取得を直接宣言 | setupのCache指定，権限未指定 | 1／1 |
| CAND056 | gustavo-pateti/rbac-app-frontend | Artifactの取得を直接宣言 | setupのCache指定，保存・取得の入力式，権限未指定 | 1／1 |
| CAND057 | krjordan/PulsePrint-Desktop | ArtifactとCacheの両方を直接宣言 | setupのCache指定，保存・取得の入力式 | 1／6 |
| CAND058 | Mq-b/Loser-HomeWork | ArtifactとCacheの両方を直接宣言 | setupのCache指定，権限未指定 | 1／7 |
| CAND059 | aiviarium/rookery | Artifactの取得を直接宣言 | 上記の追加特徴なし | 1／4 |
| CAND060 | adisaljusi/se2-mirror | Artifactの取得を直接宣言 | 上記の追加特徴なし | 1／3 |
| CAND061 | layton-brewer/Meowio | Artifactの取得を直接宣言 | 上記の追加特徴なし | 1／8 |
| CAND062 | devxziki/void | ArtifactとCacheの両方を直接宣言 | setupのCache指定，保存・取得の入力式 | 1／2 |
| CAND063 | ARM15C/ardupilot-flightdock | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 1／26 |
| CAND064 | eduardaramalho/buffet-management-system | Artifactの取得を直接宣言 | setupのCache指定 | 1／1 |
| CAND065 | OnurGumus/zero-csharp | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式 | 1／4 |
| CAND066 | Juanpintoselso33/cigob-informe-coyuntura | Artifactの取得を直接宣言 | setupのCache指定，保存・取得の入力式 | 1／6 |
| CAND067 | lambdaclass/lambdaworks | Cacheのみ直接宣言 | 保存・取得の入力式，権限未指定 | 1／9 |
| CAND068 | fechols/frustracer | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，権限未指定 | 1／1 |
| CAND069 | jwdb/Shipwright | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，保存・取得の入力式，権限未指定 | 1／3 |
| CAND070 | panoramicdata/PanoramicData.Os | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，権限未指定 | 1／1 |
| CAND071 | anypackage/anypackage | Artifactの取得を直接宣言 | 権限未指定 | 1／3 |
| CAND072 | AliRezaBeigy/paqetNG | Artifactの取得を直接宣言 | 権限未指定 | 1／1 |
| CAND073 | NeVeSpl/NTypewriter | Artifactの取得を直接宣言 | 権限未指定 | 1／1 |
| CAND074 | Bongo044152/little_chat_project | Artifactの取得を直接宣言 | 権限未指定 | 1／1 |
| CAND075 | NatLabRockies/GridAnalysisToolkit | ArtifactとCacheの両方を直接宣言 | setupのCache指定，保存・取得の入力式，権限未指定 | 1／6 |
| CAND076 | cpereiraweb/AvellFanControl | Artifactの取得を直接宣言 | 上記の追加特徴なし | 1／1 |
| CAND077 | oceangis/openusv | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，権限未指定 | 1／25 |
| CAND078 | EasyColorful666/VibrantbitLauncher.Avalonia | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，複数取得・ID指定 | 1／2 |
| CAND079 | data-integrations/database-delta-plugins | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，権限未指定 | 3／3 |
| CAND080 | Athari/Alba.Text.Json | Artifactの取得を直接宣言 | 保存・取得の入力式 | 1／2 |
| CAND081 | mateusvcsmoura/mova-backend | Artifactの取得を直接宣言 | setupのCache指定 | 1／1 |
| CAND082 | ganeshthakur370/omseek | Artifactの取得を直接宣言 | setupのCache指定 | 1／1 |
| CAND083 | Infinite-Chess/infinitechess.org | Artifactの取得を直接宣言 | setupのCache指定，権限未指定 | 1／3 |
| CAND084 | xm1221/MieLib | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式 | 1／5 |
| CAND085 | noslop-sh/noslop | Artifactの取得を直接宣言 | 権限未指定 | 1／4 |
| CAND086 | Safarveisi/multi-agent-system | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，権限未指定 | 1／1 |
| CAND087 | simeoncloud/IntuneAppBuilder | Artifactの取得を直接宣言 | 保存・取得の入力式，権限未指定 | 1／1 |
| CAND088 | pmibex/mermaid-test | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，複数取得・ID指定 | 1／19 |
| CAND089 | starkware-libs/cairo-vm | Artifactの取得を直接宣言 | 保存・取得の入力式 | 1／14 |
| CAND090 | hugo-tardiou/test2 | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，権限未指定 | 1／3 |
| CAND091 | hashcott/ghostline | Artifactの取得を直接宣言 | 上記の追加特徴なし | 1／4 |
| CAND092 | dev25bansal-ops/distributed-llm | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，権限未指定 | 10／25 |
| CAND093 | UniversoAnthares/anthares-kwai-runner | Artifactの取得を直接宣言 | 上記の追加特徴なし | 1／583 |
| CAND094 | davydfontourac/davydfontoura-dev | Artifactの取得を直接宣言 | setupのCache指定，権限未指定 | 1／3 |
| CAND095 | cloudfloo/cloudfloo.io | ArtifactとCacheの両方を直接宣言 | 未登録の公式参照，setupのCache指定，保存・取得の入力式，権限未指定 | 1／2 |
| CAND096 | tmoonlight/acecode | ArtifactとCacheの両方を直接宣言 | setupのCache指定，保存・取得の入力式，権限未指定 | 2／9 |
| CAND097 | worxbend/dotbot-scala | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，複数取得・ID指定 | 1／1 |
| CAND098 | kserve/kserve | ArtifactとCacheの両方を直接宣言 | 保存・取得の入力式，権限未指定 | 4／52 |
| CAND099 | carlosyslas/dot-files | Artifactの取得を直接宣言 | 権限未指定 | 1／1 |
| CAND100 | elyor644/skills-deploy-to-azure2 | Artifactの取得を直接宣言 | 権限未指定 | 1／10 |
