# 公式Artifact／Cacheの信頼境界パターン

対象はGitHub Actionsの公式機能でファイルを保存・取得する構成である。公式Actionの単独・組合せに加え、実行元、取得先、下流の利用の違いを含める。現行Rust版の契約は登録済みv4が中心で、Actionの版と適用するCacheポリシーは入力ごとに記録する。[Artifactの公式資料](https://docs.github.com/en/actions/concepts/workflows-and-actions/workflow-artifacts) · [Cacheの公式資料](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching) · [Rust版の契約](semantics.md)

具体的なYAMLを起点に調べる場合は、[§7 公式機能を呼び出す最小YAML](#7-公式機能を呼び出す最小yaml)を参照する。

保存済み200リポジトリの実例を分類し，共通処理の実装順序を検討する資料は，[実例の分類から決めるRust版の実装計画](observed-case-families.md)を参照する．本表の成立・遮断パターンと，実データに現れる機能の分布は区別する．

## 1. 境界違反が成立する条件

次の五つが**同じ経路で、同じファイルまたはその派生データについて**成立した場合に、研究対象の境界違反に到達したと扱う。

| 条件 | 観測すること | この条件で止まる例 |
| --- | --- | --- |
| 保存 | 対象ファイルが存在し、保存が成立する | ファイルがない。先行失敗で保存されない。Cache書込みが禁止されている |
| 取得 | その保存物が選ばれ、対象ファイルが取得先に置かれる | run・名前・スコープ・キー・版が合わない。取得時点に保存物がない |
| 由来 | PR等の未信頼入力が内容・選択・生成に影響し、その由来が利用時点まで残る | 生成元が信頼境界内に限定される。取得後に独立した信頼済みデータで完全に置き換える |
| 利用 | 取得した内容、またはそれに依存する値・条件を後続処理が使う | 取得のみ。対象外のファイルだけを使う。照合不一致が後続利用の前に止まる |
| 権限 | 利用jobにモデルが対象とする実効write権限がある | 利用をread権限のjobに隔離し、未信頼な派生値もwrite側に渡さない |

候補が複数ある構成では、遮断を対象となる全経路で確認する。出力は「到達」「有限モデル上の不達」「未対応による判定保留」「探索未完了」を分ける。取得だけの到達、write権限を持つjobでの利用、実際の書込み成功も別の事実である。[観測する性質](verification-scope.md)

### 保存元・順序・権限に共通する分岐

| 分岐 | 比較する状態 |
| --- | --- |
| 入力の由来 | PR等が生成元に影響できる場合と、独立して信頼済み入力から生成する場合。同じイベント名でも入力の由来を確認する |
| runの起動 | 同じrunの別job、後続run、明示的に選んだ別run。外部runの存在や起動条件を確定できなければ保留 |
| stepの成否 | 成功、失敗、スキップ、取消。エラー後や取消後にも動く明示分岐を別に確認する |
| 実行順 | 保存後に取得する順序が存在する場合と、対象の取得時点ではどの保存も成立していない場合 |
| 実効権限 | read／writeを比較する。workflow・jobの指定、リポジトリ既定値、イベントによる制約を反映する。別の認証情報やOIDCによる権限は根拠が揃うまで保留 |

[workflow_runの公式仕様](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run) · [GitHubの権限仕様](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions)

## 2. Artifact固有のパターン

| 分類 | 経路が成立する条件または確認すべき違い | 遮断条件・対照 |
| --- | --- | --- |
| 保存ファイルの選択 | 単一ファイル、ディレクトリ、複数指定、globで保存物の中身が変わる。隠しファイルの扱いも版や設定で変わる | 利用対象が保存物に含まれない。対象ファイルなしのstep成功と、保存物の作成を区別する |
| 同じrunで取得 | 同run内の別jobが保存した物を取得し、利用する | 名前、実行順、ファイルのいずれかが合わず、他候補もない |
| 同じリポジトリの別runから取得 | 上流runや明示されたrunが選ばれ、対象に対する読取りが可能である | 意図したrunに限定する。runの不一致、認証不成立、他候補への切替を対照にする |
| 別リポジトリから取得 | リポジトリとrunの指定、対象への読取り認証が成立する | 許可したリポジトリ・run・生成元に限定する。実効アクセスを確認できない場合は保留 |
| 名前・ID・パターン・全件取得 | 指定方法によって候補集合が変わる。IDで同一物を選んでも、その生成元の信頼性は残る確認事項 | 許可した生成元と対象ID・名前を結び付け、使うファイルも限定する |
| 同名の保存・置換 | v4の保存物は作成後不変。同名置換では旧保存物を削除し、新しく作成する | 名前に加えてID・由来を照合する。置換成功、削除後の新規保存失敗、置換より前に取得済みのケースを分ける |
| 複数の展開・公式merge | まとめて展開や再保存をすると、利用対象の由来が複数入力に依存し得る | 保存物を分けて展開し、対象ファイルと由来を個別に確認する。衝突したパスの最終内容が不明なら保留 |
| 展開先・作業ディレクトリ | 後続stepの参照先と展開先が一致する場合に、取得したファイルに接続する | 利用場所を分け、コピーや出力経由でも取得物を使わないことを確認する |
| 保持期限・削除 | 取得時点で利用可能な保存物が候補になる | 在庫から対象が外れ、他候補がない。削除前に取得済みのローカルファイルは別途追う |

Rust版が直接扱う中心は、登録済みv4の単一静的ファイル・領域、同runと対応済み上流runからの名前指定、保存時の内容・由来、同名置換、展開先と読取りの対応である。一般の複数・glob、全件・パターン・ID指定、別リポジトリ、入力外の在庫、公式merge内部は対応を確認できるまで保留する。[upload-artifact v4](https://github.com/actions/upload-artifact/tree/v4) · [download-artifact v4](https://github.com/actions/download-artifact/tree/v4) · [公式merge](https://github.com/actions/upload-artifact/tree/v4/merge) · [Rust版のArtifact契約](semantics.md#artifact)

Artifactは、公式ActionのほかREST APIやGitHub CLIから取得する方法もある。同じ研究上の経路に入れる場合は、取得元のrun・Artifact・認証・展開後のファイルと後続jobを別に照合する。手動で閲覧・取得しただけの事例は、後続jobの利用が観測されない。一般のCLI/API呼出しは現行Rust版のAction契約外なので、その経路の判定は保留する。[Artifact REST API](https://docs.github.com/en/rest/actions/artifacts) · [GitHub CLIのArtifact取得](https://cli.github.com/manual/gh_run_download)

## 3. Cache固有のパターン

| 分類 | 経路が成立する条件または確認すべき違い | 遮断条件・対照 |
| --- | --- | --- |
| 保存方法とタイミング | 明示保存と、一体型Actionの終了時保存がある。保存されるのは当該時点のファイル | 保存を行わない。終了時保存が発火しない。復元時点にはまだ保存されていない |
| 実効Cacheモード | 保存側に書込み、取得側に復元が許可される。リポジトリへのwrite権限とは別 | 未信頼側はreadまたはnoneに絞る。取得側が復元しない設定では、そのjobへの取得を遮断できる。job指定、適用ポリシー、既存在庫も確認する |
| スコープ | 同じリポジトリでも現在ブランチ、既定ブランチ、PRのベース側等で可視性が異なる。タグも分離される | 通常のPRがmerge refに保存したCacheは、そのPRの再実行に限って復元可能。ベース側の取得ではその保存物が見えない |
| 主キー完全一致 | 可視性と版も合う候補が完全一致する場合に復元できる | 保存を成立させたうえでキーだけを変え、代替候補も検索条件に一致しないことを確かめる |
| 前方一致・代替キー | 完全一致がなくても、主キーや代替キーの前方一致で復元され得る | 可視候補がどの検索条件にも一致しない。完全一致の不在だけでは取得不成立にしない |
| Cacheの版 | キーが同じでも、パスや圧縮方式等から決まるサービスの版が関わる | 版の不一致で復元されない。Rust版の有限同値類の結果は実サービスの版と区別する |
| 複数候補と保存順 | 可視性、検索順位、保存時刻により選択が変わる。同一Cacheの内容は更新されない | 未信頼な候補がどの順序でも選ばれない。先行する信頼済み在庫に依存する対策は、在庫の存在も前提に置く |
| 検索のみ・ミス | lookup-onlyの一致、前方一致の復元、ミスで結果が異なる。前方一致でもcache-hitが偽になり得る | 検索のみでファイルが置かれないことを確認する。ミス後の失敗・継続・分岐は復元結果と別に検査する |
| 別run・再実行 | 同一workflowの繰返しも含め、先行runで保存した在庫が取得時点に残り得る | run数、順序、保存場所、入力外在庫を明示する。1回のrunで不達でも後続runの不達には数えない |
| 外部Actionやセットアップ処理の内部 | 外部Action内部の公式Cache操作やセットアップ処理のCacheは、外側のYAMLだけでは特定できない場合がある | 参照版と対応する効果を確認する。展開できない場合は判定保留 |

cache-hitの値だけを使う分岐と、復元したファイルを後続で使う処理は別々に評価する。動的キー・複数パス・入力外在庫・期限や競合が結論に関わる場合も、モデリングの範囲を確認する。古い事例に現在のポリシーを適用した結果は、当時の結果と別に記録する。[GitHubのCache検索・スコープ・モード](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching) · [actions/cache v4](https://github.com/actions/cache/tree/v4) · [Rust版のCache契約](semantics.md#cache)

## 4. 利用・防御のパターンとA1〜A5

| 対照 | 取得 | 後続利用・権限の期待値 |
| --- | --- | --- |
| A1の構造を使う陽性 | 到達 | 未照合の内容をwrite権限jobが使う場合に、対象の利用へ到達 |
| A2・信頼済み期待値と不一致 | 到達 | 照合後の利用は不達。検証のためのダイジェスト計算は別 |
| A2・信頼済み期待値と一致 | 到達 | 許可された内容の利用には到達し得る。内容の許可と生成元の由来を別に記録 |
| A3・取得のみ | 到達 | ファイルやその派生値の利用は不達 |
| A4・read権限のjobで利用 | 到達 | 利用は到達。関連する値をwrite側にも渡すなら、そのjobの利用も検査 |
| A5・ファイルに含まれるメタデータの利用 | 到達 | 値が後続処理や分岐に与える影響を追う。元の実験の模擬更新と、実効権限を設定した対照を分ける |
| コピー・変換・再保存・中継 | 各受渡しを確認 | 同種の保存、ArtifactからCache、CacheからArtifact、job出力を介する利用でも、依存する由来を追う |
| 独立した信頼済みデータで置換 | 到達 | 完全置換後は元の未信頼な取得物由来の利用が不達。部分的な置換や置換前の利用は別 |
| 対応外Actionの読取り | 到達し得る | 読み得る場合と実際に内容を読むとモデル化できた場合を分ける。対応外のため判定保留 |

A2のような照合で遮断を主張するには、期待値が独立した信頼済み入力であり、検証が利用より先で、不一致時に止まり、**実際に使う内容**が検証対象に含まれることが必要である。未信頼側から一緒に受け取った期待値、警告のみ、検証後の差替え、一部メンバーだけの照合では、この遮断条件を満たさない。出所証明を使う場合は、署名、許可した生成元、利用するファイルの一致も確認する。登録済みdownload v4の配送時ダイジェスト不一致は警告で、A2の期待値照合とは保証範囲が異なる。[A2の既存評価](semantics.md) · [配送時の検証](https://docs.github.com/en/actions/tutorials/store-and-share-data#validating-artifacts) · [出所証明の検証](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations)

## 5. 既存結果との対応と網羅の基準

- A1〜A5の旧版実測は、模擬更新への経路でA1・A5到達、A2〜A4不達だった。元の取得側YAMLの権限と、write権限を付けて確かめる対照は区別する。[Rust版での読取り方](semantics.md)
- ローカルLLMのCache実験（aaea80c、bc42c28）では、書込み制約での遮断、保存成立、完全一致、復元のみ、保存成立後のキー不一致を分けた。利用の陽性は外部Actionの「読み得る」経路なので、明示的な読取り陽性とは別に記録する。[Cacheの段階別結果](../benchmarks/results/ladder/README.md)
- analytics-agentとunity-builderの原本評価は正常な受渡しの確認に使う。TanStackの前後は、外部Action内のCacheを解析できるまで研究対象経路を判定保留とする。[OSS原本の評価](../experiments/public-cases/README.md)

全条件が同時に成立する対照と、それぞれの条件だけが成立しない対照をArtifactとCacheで揃える。キー不一致の対照では保存までは成立していること、利用なしの対照では取得までは成立していることを確認する。名前やキーの選択、複数候補、再保存、中継、検証後の変化など、条件同士が相互作用する場合は追加する。各ケースについて、期待する経路、止まる箇所、Action・ポリシー版、対象の性質、判定保留の理由を実行前に記録する。

この分類の網羅性は、公式の保存・取得から対象の利用までを判定する条件に対するものとする。すべてのYAMLの組合せや、実環境での安全性の保証には広げない。

## 6. 条件の組合せで結果が分かれる25項目

§1〜5の38行は成立条件と構成の分類である。以下は、そのうち複数の条件が組み合わさるときに、どの差によって結果が変わるかを確かめる25組の評価対照である。各行の左右は、それぞれ固定すべき前提と観測点を示す。回帰テスト欄は現行ソース上のアサーションの範囲を示す。「未確認」は、その差を単独で確かめる評価を本表では確認できていないことを表す。

### 6.1 Artifactの選択と展開

| ID | 比べる二つの構成 | 別々に確認する結果 | 既存の根拠| 被覆状況（2026-11-29） |
| --- | --- | --- | --- | --- |
| I01 | 同じ名前のArtifactが別runにあり、指定するrunだけが異なる | 両方で取得。選ばれた保存元によって未信頼由来が変わる | [runの選択](../tests/regression.rs#L2318)| テストで被覆 |
| I02 | 同じ取得指定で、対象runへの読取り権限がある／ない | runの特定とダウンロードの可否を分ける。write権限があっても対象リポジトリでの読取り可否を別に確認する | 未確認。特に別リポジトリ| 部分（PAT-TOKEN）。別リポジトリ案例は未確認のまま |
| I03 | 同名の置換が成立し、取得が置換より前／後に起きる | 取得済みファイルは元の保存物に対応する。後の取得は新しい保存物に対応する | [同名保存の成否](../tests/regression.rs#L2114)を確認。取得時刻との組合せは未確認| テストで被覆（interaction_i03_download_after_same_name_replacement_serves_new_save）。旧保存物への取得が利用に届かないことまでアサート |
| I04 | 保存元の作業ファイルを書き換え、書換えが保存より前／後に起きる | 保存時点の内容が変わる。取得後の照合はその内容を対象にする | [保存後の書換え](../tests/regression.rs#L2101)を確認| テストで被覆 |
| I05 | 複数のArtifactを別々に展開する／同じ展開先に同名メンバーを展開する | 分離時は利用ファイルを個別に追える。衝突時に最終内容を確定できなければ保留 | 未確認| テストで被覆（interaction_i05_same_named_member_in_one_destination_resolves_to_last_download）。実装は衝突を保留にせず後勝ち確定で追跡可能 |
| I06 | 取得時点で、対象Artifactに利用対象のメンバーがある／別メンバーだけがある | Artifactの取得は両方で到達し得る。対象メンバーの取得と利用は別に判定する | 単一ファイルの[パス解決](../tests/regression.rs#L122)を確認。複数メンバーは未確認| コーパスで被覆（PAT-MEMBER-FILTER） |

### 6.2 Cacheの候補選択と利用可否

| ID | 比べる二つの構成 | 別々に確認する結果 | 既存の根拠| 被覆状況（2026-11-29） |
| --- | --- | --- | --- | --- |
| I07 | 可視の完全一致がある／完全一致がなく可視の前方一致がある | 両方でファイルは復元され得る。完全一致の出力値と、復元ファイルの由来を別に追う | [完全一致・前方一致の出力](../tests/regression.rs#L560)| コーパス・テストで被覆（PAT-RANK-PREFIX） |
| I08 | 近いスコープに前方一致があり、別の可視スコープに完全一致がある／近いスコープに候補がない | キーの順位とスコープの検索順を混同せず、実際に選ばれる保存物を確認する | 未確認。異なるスコープ間の候補競合| コーパスで被覆（PAT-SCOPE-PRI） |
| I09 | 同じ前方一致候補に対して、代替キーの順位で決まる／同じ順位のため保存時刻で決まる | 最終的に選ばれる候補と由来が変わる。キー一覧と在庫の時刻を両方記録する | [順位と保存時刻の対照](../tests/regression.rs#L1216)| コーパスで被覆（PAT-RKEYS-LATE/EARLY/RACE） |
| I10 | 同じキー・スコープ・版の在庫がすでにある／取得までに新規保存可能な初期状態から始める | 先行在庫がある場合は上書きできない。在庫なしの場合は新しい保存が成立し得る | [同一識別子の競合](../tests/regression.rs#L1216)。実サービスの期限・削除は未確認| コーパス・テストで被覆（PAT-NOOVERWRITE）。実サービスの期限・削除はスコープ外 |
| I11 | 同じキーとスコープで、サービスの版も一致する／版が異なり他候補がない | 検索に成功するかが変わる。パス・OS・圧縮方式の差を扱う際は実サービスの版とモデル上の版を照合する | [有限モデルの版の対照](../tests/regression.rs#L375)| コーパス・テストで被覆（PAT-VER-MISMATCH） |
| I12 | 候補は同じで、検索のみを行う／ファイルを復元する | 検索結果と、復元ファイルの利用を別に判定する | [検索のみのファイル不在](../tests/regression.rs#L951)| テストで被覆 |
| I13 | 前方一致で復元できる／候補がなく、ミス時に失敗する設定である | 前方一致は復元あり、ミスは復元なし。さらにエラー継続の設定で後続stepの到達が変わる | [ミスとエラー継続の対照](../tests/regression.rs#L883)| テストで被覆 |
| I14 | 内容が同じで、復元前に明示保存が完了している／一体型Actionの終了時保存がまだ発火していない | 復元時点の在庫が変わる。job完了後の別jobでの可視性も分ける | [終了時保存後の可視性](../tests/regression.rs#L773)・[同じjob内の先行保存](../tests/regression.rs#L813)| テストで被覆 |
| I15 | 新規保存が許可される／拒否される。同じ条件で初期在庫の有無も変える | 保存が拒否されても、既存在庫を選べる場合は別経路として残る。キー不一致とは止まる段階が異なる | [モードによる保存制約](../tests/regression.rs#L1264)。既存在庫との組合せは未確認| コーパスで被覆（LADDER-save/save-open・PAT-NOOVERWRITE） |

[GitHubのCache検索順](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#cache-key-matching) · [公式Cache Action](https://github.com/actions/cache/tree/v4)

### 6.3 取得後の照合・置換・中継

| ID | 比べる二つの構成 | 別々に確認する結果 | 既存の根拠| 被覆状況（2026-11-29） |
| --- | --- | --- | --- | --- |
| I16 | 信頼済み期待値を固定し、利用する内容が照合に一致する／一致せず処理が止まる | 取得は両方で到達。一致時は内容が許可されても、モデル上の生成元の由来は残る | [A2の一致・不一致](../tests/regression.rs#L1990)| コーパス・テストで被覆（artifact-a2） |
| I17 | 利用対象と同じ内容を照合した結果が有効なまま／照合後に利用対象の内容が変わる | 照合結果がどの時点のどの内容に対応するかを確かめる。照合対象外のファイルを使う場合も同じ検査を行う | 未確認| コーパスで被覆（GAP-TAMPER / GAP-TAMPER-DERIVED）。literal 上書きは `_shared` を消すため利用系は不達。派生由来は利用系 3 旗が到達 d6 |
| I18 | 期待値を独立した信頼済み入力から取得する／対象内容と同じ供給元から取得する | 一致の観測は両方で可能。許可済み内容との照合という結論には期待値の由来が必要 | 未確認| コーパスで被覆（GAP-DIGEST-SOURCE-a/b）。期待値 slot の由来は追跡される（aux: slot 汚染 d6）が、digest 分岐は値一致のみで 7 旗列は両構成同一 |
| I19 | 取得後の利用前に、独立した値で完全に置き換える／取得した内容を使って値を作り直す | 前者では置換後の値の由来が切れる。後者では派生値の依存が残り得る | [独立値を使うCacheの対照](../tests/regression.rs#L1216)。同じ取得先での派生値との直接比較は未確認| コーパスで被覆（GAP-REPLACE-replace/-derive）。独立値で完全置換は `_shared` を消して利用不達、派生値は由来が残って到達 d6 |
| I20 | read権限のjobで処理が完結する／その結果をwrite権限のjobが使う | 後者では、job出力を通る同じ由来の値についてwrite権限下の利用を検査する | [read側で完結する対照](../tests/regression.rs#L114)・[job出力を使う対照](../tests/regression.rs#L2460)| テストで被覆 |
| I21 | 取得したファイルを直接使う／それに依存する条件の結果だけを後続処理が使う | ファイル読取りと、判断に及ぼす間接的な影響を別に記録する | ローカルLLMの条件対照2件には探索ログがある。write権限下の利用はいずれも不達| コーパスで被覆（PAT-COND-FIRE/NEG） |
| I22 | 保存形式をまたいで中継した後に元のデータを利用する／中継先には独立したデータだけが渡る | 保存と取得の各段階を確認し、最終利用まで残る依存を判定する。Artifact→CacheとCache→Artifactを個別に試す | [Artifact→Cacheの既存実験](../benchmarks/results/ladder/README.md)。Cache→Artifactとの同条件比較は未確認| コーパスで被覆（GAP-CACHE2ART-pr/open）。逆向き中継は scope 隔離で cache ホップが切断（aux: relay-object-never is true）。artifact 脚の到達は骨格どおり |

### 6.4 別経路・実行順・判定保留

| ID | 比べる二つの構成 | 別々に確認する結果 | 既存の根拠| 被覆状況（2026-11-29） |
| --- | --- | --- | --- | --- |
| I23 | 一つ目の取得経路で止まり、代替経路も不成立／代替経路だけ成立する | 最初の経路の遮断を確認し、別の経路から同じwrite権限下の利用に到達できるかを調べる | [Cache候補内の順位](../tests/regression.rs#L1216)。ArtifactとCacheをまたぐ代替経路は未確認| 部分（候補内代替=RKEYS/EPOCH、跨チャネル到達=POS/hazmat）。専用対は未確認 |
| I24 | 保存後に取得が起きるrun順序が許される／その順序が到達可能な実行に含まれない | 到達した順序を証拠に残す。run数を増やした場合に結論が変わるかは別に記録する | [終了時保存と後続job](../tests/regression.rs#L773)。別runの順序・回数との組合せは未確認| 部分。run数・順序の多世代版は G7 として範囲外宣言 |
| I25 | 閉じた在庫と探索範囲で経路不達を確認できる／外部在庫・外部Actionまたは探索未完了が結論に関わる | 有限モデル上の不達と、入力・対応範囲・計算による判定保留を区別する | [検証範囲と実測の限界](verification-scope.md)| verification-scope.md で被覆 |

ローカルLLMの評価セットには、キー順位、保存時刻、スコープ、版、メンバー、認証とrunの対応、条件分岐を含む12件の期待値がある。保存済み探索ログでは12件すべてで7性質の結果が出ており、write権限下の未信頼利用は明示利用・利用可能性ともに不達だった。これらは条件を固定したモデルの結果である。途中段階の期待値と観測点が一致するかは別途突き合わせる。この12件は本節と重なるため、25組に加算しない。期待値は `benchmarks/results/corpus_pat_labels.tsv`、照合したログは `outputs/rust/corpus-pat/*.probe.log` にある。

## 7. 公式機能を呼び出す最小YAML

通常のArtifact保存は `actions/upload-artifact` で識別できます。Cacheは `actions/cache`、`actions/cache/save`、`actions/cache/restore` のどれかで、保存・復元のタイミングまで区別できます。コンパイラで操作を一意に選ぶ第一段階には **Action名・サブパス・バージョン** を使います。その後で `with` と実行時の文脈を読み、どのファイルが実際に保存・取得されるかを決めます。たとえば、同じCache復元のYAMLでも、在庫が変われば完全一致、前方一致、ミスのいずれにもなり得ます。

以下はGitHub.com向けの自作例です。`- uses:` と `- run:` で始まる断片は `steps:` の中に置きます。run・ArtifactのIDや別リポジトリ名は例示用です。例の対応状況は前節の評価結果や[Rust版の契約](semantics.md)で確認できます。公式仕様にあっても解析できない操作は判定保留にします。

| `uses` のAction名 | 操作 |
| --- | --- |
| `actions/upload-artifact` | Artifactに保存する |
| `actions/download-artifact` | Artifactを取得する |
| `actions/upload-artifact/merge` | 既存のArtifactを取得し、まとめて再保存する |
| `actions/cache` | Cacheを復元し、条件を満たしたときにjobの終了時に保存する |
| `actions/cache/save` | Cacheにその場で保存する |
| `actions/cache/restore` | Cacheを復元する |

圧縮レベルなど、保存先の識別や取得後に使うファイルを変えない指定は、独立した操作として数えません。Cacheの版を変え得る圧縮方式の違いは復元の条件に含めます。

### 7.1 Artifactを保存する

#### 単一ファイルを保存する

```yaml
- uses: actions/upload-artifact@v4
  with: {name: report, path: report.txt}
```

名前を省略すると `artifact` になります。`path: reports/` ならディレクトリを対象にします。

#### 複数のパス・除外を指定する

```yaml
- uses: actions/upload-artifact@v4
  with:
    name: reports
    path: |
      reports/*.txt
      summary.json
      !reports/draft.txt
```

ここで変わるのは、保存物に入るメンバーとアーカイブ内の相対パスです。

#### 隠しファイルを対象に含める

```yaml
- uses: actions/upload-artifact@v4
  with: {name: reports, path: reports/, include-hidden-files: true}
```

#### ファイルがなければ失敗する

```yaml
- uses: actions/upload-artifact@v4
  with: {path: report.txt, if-no-files-found: error}
```

`warn` と `ignore` では対象ファイルがなくても、保存物ができないまま処理が進み得ます。

#### 同名の保存物を置き換える

```yaml
- uses: actions/upload-artifact@v4
  with: {name: report, path: report.txt, overwrite: true}
```

同名の旧Artifactを削除してから新しいIDで作ります。

#### 保持期間を指定する

```yaml
- uses: actions/upload-artifact@v4
  with: {path: report.txt, retention-days: 1}
```

#### 既存のArtifactを結合し、新しく保存する

```yaml
- uses: actions/upload-artifact/merge@v4
  with: {name: reports, pattern: 'report-*', separate-directories: true}
```

このサブアクションは既存のArtifactを取得して再保存します。`separate-directories: false` なら同じ階層にまとめ、`delete-merged: true` なら元のArtifactを削除します。後者は取得候補の在庫も変えます。

#### ZIPにせず単一ファイルを保存する

```yaml
- uses: actions/upload-artifact@v7
  with: {path: report.txt, archive: false}
```

保存名はファイル名です。この入力は登録済みv4契約の外にあります。[v4の入力定義](https://github.com/actions/upload-artifact/blob/v4/action.yml) · [結合用Action](https://github.com/actions/upload-artifact/tree/v4/merge) · [v7の変更](https://github.com/actions/upload-artifact/releases/tag/v7.0.0)

### 7.2 Artifactを取得する

#### 同じrunから名前で取得する

```yaml
- uses: actions/download-artifact@v4
  with: {name: report, path: incoming}
```

同じrunの別jobから取得するときは、jobの `needs` などで保存と取得の順序を確認します。`path` の省略時はワークスペースに展開します。

#### IDで取得する

```yaml
- uses: actions/download-artifact@v4.3.0
  with: {artifact-ids: '12345', path: incoming}
```

複数指定は `'12345,67890'` です。v4の単一ID取得ではArtifact名のサブディレクトリに展開され、v5では指定先へ直接展開されます。

#### 名前のパターンで取得する

```yaml
- uses: actions/download-artifact@v4
  with: {pattern: 'report-*', path: incoming}
```

#### そのrunのArtifactを全件取得する

```yaml
- uses: actions/download-artifact@v4
  with: {path: incoming}
```

#### 複数を同じディレクトリへ展開する

```yaml
- uses: actions/download-artifact@v4
  with: {pattern: 'report-*', path: incoming, merge-multiple: true}
```

既定ではArtifactごとにサブディレクトリを作ります。同じ場所に展開する場合はファイル名の衝突を追います。

#### 同じリポジトリの別runから取得する

```yaml
- uses: actions/download-artifact@v4
  with:
    name: report
    run-id: '123456789'
    github-token: ${{ github.token }}
```

この例ではトークンに対象リポジトリの `actions: read` が必要です。

#### 別リポジトリのrunから取得する

```yaml
- uses: actions/download-artifact@v4
  with:
    name: report
    repository: example-org/example-repo
    run-id: '123456789'
    github-token: ${{ secrets.ARTIFACTS_READ_TOKEN }}
```

トークンが指定したリポジトリを読み取れることを別途確認します。

#### 展開せず保存する

```yaml
- uses: actions/download-artifact@v8
  with: {name: report, path: incoming, skip-decompress: true}
```

#### 配送時のダイジェスト不一致で失敗する

```yaml
- uses: actions/download-artifact@v8
  with: {name: report, digest-mismatch: error}
```

v8では `error` が既定です。比較対象はGitHubから受け取るダイジェストです。A2で使う独立した信頼済み期待値は、これとは別に確認します。[v4の入力定義](https://github.com/actions/download-artifact/blob/v4/action.yml) · [v5の展開先変更](https://github.com/actions/download-artifact/releases/tag/v5.0.0) · [v8の変更](https://github.com/actions/download-artifact/releases/tag/v8.0.0)

### 7.3 Cacheを保存・復元する

#### 復元と終了時の保存を一体で行う

```yaml
- uses: actions/cache@v4
  with: {key: report-v1, path: reports/}
```

step実行時に復元します。完全一致がなくjobが成功した場合など、保存条件を満たすと終了時に保存します。

#### 指定したstepで保存する

```yaml
- uses: actions/cache/save@v4
  with: {key: report-v1, path: reports/}
```

#### 復元だけを行う

```yaml
- uses: actions/cache/restore@v4
  with: {key: report-v1, path: reports/}
```

この指定でも、主キーの完全一致のほか主キーの前方一致が候補になります。

#### 代替の検索キーを指定する

```yaml
- uses: actions/cache/restore@v4
  with:
    path: reports/
    key: report-linux-v2
    restore-keys: |
      report-linux-
      report-
```

候補のスコープとCacheの版が合うことも必要です。複数候補からどれが選ばれるかは在庫に依存します。

#### 一致を調べ、ファイルは復元しない

```yaml
- uses: actions/cache/restore@v4
  with: {key: report-v1, path: reports/, lookup-only: true}
```

`actions/cache` にも同じ指定があります。その場合、`lookup-only` は終了時の保存条件を変更しません。

#### 一致する候補がなければ失敗する

```yaml
- uses: actions/cache/restore@v4
  with: {key: report-v1, path: reports/, fail-on-cache-miss: true}
```

前方一致は候補ありとして扱います。利用側が失敗を受けて停止するかには、stepのエラー継続と後続の条件式も関わります。

#### 複数の保存パスと動的なキーを指定する

```yaml
- uses: actions/cache@v4
  with:
    path: |
      reports/
      summaries/
    key: report-${{ runner.os }}-${{ hashFiles('reports.lock') }}
```

キー文字列とサービスのCacheの版を別々に追います。版には保存パスと圧縮方式が関係します。

#### OS間で互換のあるアーカイブを使う

```yaml
- uses: actions/cache@v4
  with: {path: reports/, key: report-shared-v1, enableCrossOsArchive: true}
```

`enableCrossOsArchive` はWindowsランナーを含むOS間の互換性に関わる指定です。キーやスコープの一致は引き続き必要です。

#### 検索の主キーを後続の保存でも使う

```yaml
- id: restore
  uses: actions/cache/restore@v4
  with: {key: report-v2, path: reports/, restore-keys: report-}
- uses: actions/cache/save@v4
  if: steps.restore.outputs.cache-hit != 'true'
  with:
    key: ${{ steps.restore.outputs.cache-primary-key }}
    path: reports/
```

`cache-hit` は完全一致なら `'true'`、前方一致なら `'false'`、ミスなら空文字列です。成果物生成はこの断片の外にあります。[Cache Actionの入力と出力](https://github.com/actions/cache/tree/v4) · [restoreの出力](https://github.com/actions/cache/tree/v4/restore) · [公式の検索順](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#cache-key-matching)

#### jobにCacheへのアクセスを許可する範囲を指定する

次の4行はそれぞれ別のjobを表す設定断片です。各jobには別途 `steps` が必要です。`cache-mode` はworkflowにも置けます。明示したjobの設定が優先されます。

```yaml
jobs:
  restore: {runs-on: ubuntu-latest, cache-mode: read}
  save: {runs-on: ubuntu-latest, cache-mode: write-only}
  both: {runs-on: ubuntu-latest, cache-mode: write}
  neither: {runs-on: ubuntu-latest, cache-mode: none}
```

省略時はイベントなどに応じて既定が決まります。ブランチ・タグ・PRの参照先による在庫の可視性や、リポジトリへの `permissions` は別の条件です。[Cacheアクセスの公式仕様](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#controlling-cache-access-with-cache-mode)

### 7.4 別のAction内で公式の保存・取得が動く

次は外側の呼び出し名から内部の保存・取得を識別する必要がある例です。GitHubの依存関係Cache資料に掲載される6種類と、GitHub Pagesの専用Actionを示します。個々の参照版の仕様で、保存パス・キー・タイミングを確認します。[GitHubの依存関係Cache資料](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#setup--actions-for-specific-package-managers)

#### Node.jsの依存関係Cache

```yaml
- uses: actions/setup-node@v7
  with: {node-version: '24', cache: npm}
```

npm、Yarn、pnpmを指定できます。v7では `cache` がなくても、`package.json` の設定によってnpmのCacheが有効になります。

```yaml
- uses: actions/setup-node@v7
  with: {node-version: '24', package-manager-cache: false}
```

後者は自動有効化を止める例です。[setup-node](https://github.com/actions/setup-node#caching-global-packages-data)

#### Pythonの依存関係Cache

```yaml
- uses: actions/setup-python@v7
  with: {python-version: '3.13', cache: pip}
```

`pipenv`、`poetry` も指定でき、保存パスが変わります。[setup-python](https://github.com/actions/setup-python#caching-packages-dependencies)

#### Javaの依存関係・JDKのCache

```yaml
- uses: actions/setup-java@v6
  with: {distribution: temurin, java-version: '25', cache: maven}
```

`gradle`、`sbt` も指定できます。依存関係のCacheを有効にするとJDKのCacheも既定で有効になります。

```yaml
- uses: actions/setup-java@v6
  with: {distribution: temurin, java-version: '25', cache-jdk: true}
```

後者はJDKのみを対象にする例です。`cache-read-only: true` は復元を残して保存を止めます。[setup-java](https://github.com/actions/setup-java#caching-packages-dependencies)

#### Goの依存関係・ビルド出力のCache

```yaml
- uses: actions/setup-go@v6
  with: {go-version: '1.25'}
```

Cacheが既定で有効になる例です。`cache: false` で無効にします。[setup-go](https://github.com/actions/setup-go#caching-dependency-files-and-build-outputs)

#### .NETのNuGet Cache

```yaml
- uses: actions/setup-dotnet@v6
  with: {dotnet-version: '8.0.x', cache: true}
```

通常は `packages.lock.json` が必要です。[setup-dotnet](https://github.com/actions/setup-dotnet#caching-nuget-packages)

#### RubyのBundler Cache

```yaml
- uses: ruby/setup-ruby@v1
  with: {ruby-version: '3.4', bundler-cache: true}
```

GitHubの公式資料が案内するRubyコミュニティのActionです。[setup-ruby](https://github.com/ruby/setup-ruby#bundler)

#### GitHub Pages用のArtifactを保存する

```yaml
- uses: actions/upload-pages-artifact@v3
  with: {path: _site/}
```

内部で公開用ファイルをパッケージ化してArtifactとして保存します。取得側に相当する `actions/deploy-pages` は、PagesのサービスにArtifactを渡す利用経路です。[upload-pages-artifact](https://github.com/actions/upload-pages-artifact) · [deploy-pages](https://github.com/actions/deploy-pages)

```yaml
- uses: actions/deploy-pages@v4
  with: {artifact_name: github-pages}
```

上はAction呼び出しだけを示す断片です。Pagesへのデプロイに必要な権限や環境は、通常のArtifact取得とは別に扱います。

### 7.5 公式CLI・REST APIから取得する

#### GitHub CLIでrunを指定して取得する

```yaml
- run: gh run download 123456789 --name report --dir incoming
  env:
    GH_REPO: ${{ github.repository }}
    GH_TOKEN: ${{ github.token }}
```

#### REST APIでIDを指定し、ZIPを取得する

```yaml
- run: gh api repos/example-org/example-repo/actions/artifacts/12345/zip > report.zip
  env:
    GH_TOKEN: ${{ secrets.ARTIFACTS_READ_TOKEN }}
```

この断片が置くのはZIPファイルです。アーカイブ内のメンバーを使う場合は、その後の展開と利用を別に追います。公開REST APIでのCacheの一覧・削除は在庫管理です。Cacheデータの保存・復元は公式Actionや、対応するサービスを呼び出すツールキットの処理として調べます。再利用ワークフローや独自Actionの中から公式機能を呼ぶ場合は、参照先で上記の操作に対応付けます。呼び出し先を展開できない場合は判定保留にします。[GitHub CLI](https://cli.github.com/manual/gh_run_download) · [Artifact取得API](https://docs.github.com/en/rest/actions/artifacts#download-an-artifact) · [Cache管理API](https://docs.github.com/en/rest/actions/cache) · [Actions Toolkit](https://github.com/actions/toolkit)
