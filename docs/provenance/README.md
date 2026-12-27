# CI/CDパイプラインにおける信頼境界違反の形式的検証

**[最新の結果　外部forkの実機12組とモデル検査の比較](fork-evaluation.md)** ／ [測定表](../../experiments/provenance/v564/comparison.tsv) ／ [実OSSの未比較47組](../../experiments/provenance/v565/README.md) ／ [静的解析と計算費用](../../experiments/provenance/v566/README.md)

**[検証に必要な最小の観測と，実行を再現できない場合の評価](observation-study.md)** ／ [実機8組](../../experiments/provenance/v561/README.md) ／ [権限差の対応と反例](../../experiments/provenance/v562/README.md) ／ [実OSSの独立採点](../../experiments/provenance/v563/README.md)

**[方式Aの検証結果　どの条件なら復元と権限差まで判定できるか](transfer-validation.md)** ／ [合成84条件](../../experiments/provenance/v558/README.md) ／ [実装変更後の再評価](../../experiments/provenance/v560/README.md)

**[組単位の初回評価　改善用100組と別の302組，保存領域の実機照合](paired-evaluation.md)** ／ [第552回の内訳](../../experiments/provenance/v552/README.md) ／ [文字クラスの回帰検査](../../experiments/provenance/v547/README.md)

**[論文執筆前の評価整理　5つの研究の問いと，結果から言えること](evaluation.md)** ／ [OSSの構造100組](../../experiments/provenance/v538/README.md) ／ [合成384設定](../../experiments/provenance/v539/README.md) ／ [ジョブ数と計算費用](../../experiments/provenance/v540/README.md)

**[方式Aの実行適合性　GitHubで実測した15組と，外部forkを仮定した照会](method-a.md)** ／ [実測と既存ツールの対応表](../../experiments/provenance/v531/pairs.tsv) ／ [固定標本の再測定](../../experiments/provenance/v536/README.md)

**[12月27日　権限だけを変えた場合と，復元を止めた場合の比較](dec27.md)** ／ [634組の同一送信経路の再生](../../experiments/provenance/v525/README.md) ／ [検査時間を延長した結果](../../experiments/provenance/v527/README.md)

**[12月26日　信頼境界の判定と保存後の分岐，評価の分母](receipt-results.md)** ／ [取得しないメモが行き先を変える実演](../../examples/receipt-contention/README.md) ／ [調べた合成入力の内訳](../../experiments/provenance/v498/README.md)

[12月25日の比較　終了時は全137変数の組が同じでも，保存直後の分岐が異なる例](dec25.md)

**[保存した時点で，復元先は決まっていたか](dec24-night.md)**　YAMLの1行の違いと，同じ保存状態からの分岐を3例で比較する．

**[標準ポリシーの評価　同じ実行でも，違う成果物の権限を混ぜると誤る](dec24-policy.md)**　保存元と復元先の権限差を，同じArtifactの受渡しに対して検査します．

**[12月24日　受渡しの形式化，既存ツールとの比較，実OSSでの変換範囲と計算時間](dec24.md)** ／ [5例の再実行と全体の検算](../../experiments/provenance/v288/README.md)

**[対象経路の形式化規則と実装の対応](route-contract.md)** ／ [3種類の初期状態・保存状態の比較](../../experiments/provenance/v269/README.md) ／ [主入力と参照先の変換評価](../../experiments/provenance/v270/README.md) ／ [世代別判定と警告の比較](../../experiments/provenance/v273/README.md)

**[12月23日 追加検証　どの世代が，どこに届いたのか](dec23-evening.md)** ／ [上書き1行の実演](../../examples/receipt-policy/README.md) ／ [同じ実行でも分岐が変わる例](../../experiments/provenance/v265/README.md)

**[12月23日 追試　保存した時点で復元の有無はもう決まっていたか](dec23-day.md)** ／ [1行の違いを実演](../../examples/receipt-timing/README.md) ／ [再現手順](../../experiments/provenance/v244/README.md)

**[12月23日の研究結果　受け取らない成果物の名前で，なぜ復元結果が変わるのか](dec23.md)**

**[第185回　合成36組の復元判定と既存ツールの警告](../../experiments/provenance/v185/README.md)**

**[第184回　上書きの失敗と実行順の影響を分ける](../../experiments/provenance/v184/README.md)** ／ [第183回　MacとLinuxの比較](../../experiments/provenance/v183/README.md)

**[第181回　同じ保存状態からどちらの世代も受信できるか](../../experiments/provenance/v181/README.md)** ／ [第182回　同じ状態に揃えた2本の反例](../../experiments/provenance/v182/README.md)

**[第178回　同じYAMLでビルド結果が変わる場合](../../experiments/provenance/v178/README.md)** ／ [第179回　復元しない終了との比較](../../experiments/provenance/v179/README.md) ／ [第180回　隠しファイルによる不一致の追試](../../experiments/provenance/v180/README.md) ／ [第170回　順序を変えて時間を比較](../../experiments/provenance/v170/README.md)

**[12月22日の研究室用まとめ](dec22.md)** ／ [Gitから主要な実験を再現する](../../experiments/provenance/v177/README.md) ／ [1回の変換で3通りの仮定を検査する実演](../../experiments/provenance/v176/README.md)

**[第173回　1本のSMVで3つの前提を比較する](../../experiments/provenance/v173/README.md)** ／ [第174回　合成2,336設定の再検査](../../experiments/provenance/v174/README.md) ／ [第175回　初期状態と到達可能性の解釈](../../experiments/provenance/v175/README.md)

[第171回　前提を置く場所で判定が変わる例](../../experiments/provenance/v171/README.md)と[第172回　復元できる分岐だけが消える例](../../experiments/provenance/v172/README.md)で，仮定なしの結果との照合が必要な理由を確認した．

[第169回　同名の保存物の世代を区別する](../../experiments/provenance/v169/README.md) ／ [第164回　長い5件の時間上限を延長した結果](../../experiments/provenance/v164/README.md)

**[第168回　受信条件だけを変えた4対と既存ツールの警告](../../experiments/provenance/v168/README.md)** ／ **[第167回　実OSS資料23組の重複と独立性](../../experiments/provenance/v167/README.md)**

**[第164回　今回の研究の完成条件](../../experiments/provenance/v164/plan.md)** ／ **[第165回　合成1,000条件の再検査](../../experiments/provenance/v165/README.md)** ／ **[第166回　保存後の受信条件](../../experiments/provenance/v166/README.md)**

第165回では保存可能な508条件のうち98件で復元が不達だった．第166回は全条件で対象が保存できる例を別途用意し，依存先の失敗と上流runの失敗を切り分けた．

**[第163回　合成例の数え方と分割](../../experiments/provenance/v163/README.md)**　主評価872条件と記載順の対照128件．同じファイルを共有するものをつなぐと5群にまとまる．

**[第162回　グラフ探索とモデル検査](../../experiments/provenance/v162/README.md)**　同じ受信側でなくてもよい場合と，受信先と世代を指定した場合を区別した．

**[第161回　許可した受信先と禁止した受信先](../../experiments/provenance/v161/README.md)** ／ **[第160回　入力の存在を仮定する範囲と反例](../../experiments/provenance/v160/README.md)**

**[第159回　長い合成入力での後向きBDD](../../experiments/provenance/v159/README.md)**　同一の132件で検査に関係する変数に絞る場合と絞らない場合を比較した．

**[第158回　高速化と不変条件の確認](../../experiments/provenance/v158/README.md)**　合成4,960条件を通常CTLと後向きBDDの両方で再検査した．

**[第156回　保存対象・受入れ規則とグラフ探索](../../experiments/provenance/v156/README.md)** ／ **[第157回　並列jobの順序を固定した場合の反例](../../experiments/provenance/v157/README.md)**

**[第155回　実OSSでの評価に入る前の確認](../../experiments/provenance/v155/README.md)**　保存物単位で合成4,960条件を検査し，復元可能な220条件の反例を確認した．OSS標本の適用範囲と独立の正解が必要な範囲を分けた．

**[第154回　ファイル名を指定せずに保存物単位で復元を検査する](../../experiments/provenance/v154/README.md)**　生成側と受信側を指定して，同じ保存物が両者の間で復元されるかを調べる．特定のファイルを追う検査も残した．

**[第153回　実際のOSSで，別の実行に復元されたかを調べられるか](../../experiments/provenance/v153/README.md)**　23組中21組で2実行のモデルを展開できた．公開修正例の採点条件と，合成例で同じ警告から復元結果が分かれた理由を整理した．

**[外部PR由来の復元に関する再評価とデータの数え方](placement-evidence.md)**　合成した2,192組のYAMLを使い，6,688種類の観測を検査した．このうち232件で対象の復元が可能だった．

**[今回の研究の全体像と評価の読み方](pr-placement.md)** ｜ [脅威モデル](threat-model.md) ｜ [再現手順と集計の点検](../../experiments/provenance/v141/README.md)

**[第113回　起点，保存，復元，権限の4段階を後向きBDDで検査する](../../experiments/provenance/v113/README.md)**　通常検査が長い入力向けに検査範囲を明示して切り替えられる．[行き止まりの確認](../../experiments/provenance/v111/README.md)と[同じ生成物の保存履歴](../../experiments/provenance/v109/README.md)は別の実験で点検した．

**[第101回　外部PRの起点から復元までを確認する](../../experiments/provenance/v101/README.md)**　6例のデモ，段階別の式と7,200対象の照合結果．[第103・104回](../../experiments/provenance/v103/README.md)では入力の存在を仮定しても除外後に空になる場合を確認した．

**[第100回　同名Artifactの再保存](../../experiments/provenance/v100/README.md)**　旧版か新版が届く100入力のうち12入力では，どちらが届くかが実行によって変わった．

**[第99回　4 jobでの追試](../../experiments/provenance/v99/README.md)**　96条件で権限不問なら42件，書込み権限付きなら24件で配置に到達．[第96・97回の補助検査](../../experiments/provenance/v97/README.md)を新しい組合せで再検査した．[2 jobでの測定](../../experiments/provenance/v90/README.md)は別実験．

**[第98回　外部PRからの復元を示す反例](../../experiments/provenance/v98/README.md)**　64入力のCTL反例96本の状態を照合した．[第93・94回](../../experiments/provenance/v93/README.md)では，長い2 jobの216判定を比較した．

**[第95回　復元したjobの権限を識別する](../../experiments/provenance/v95/README.md)**　2つの生成側job，2つの受信側jobを持つ384群を検査．受信側全体の権限で数えた42候補のうち12候補は，復元先とは別のjobにだけ書込み権限があった．

**[第92回　外部PRからの復元を直接検査する](../../experiments/provenance/v92/README.md)**　`--trace-pr-placement` で外部PR由来の配置と受信時の書込み権限を区別．6例のデモと3,744入力での照合結果を掲載した．

**[第89回　保存領域と対象ファイル](../../experiments/provenance/v89/README.md)**　同じ保存物にある別のファイルだけが配置された96条件を区別した．[第88回](../../experiments/provenance/v88/README.md)では，上流の失敗と保存時点を分けた．

**[第87回　長さを変えた追試](../../experiments/provenance/v87/README.md)**　144条件で短いSAT帰納検査と状態列の再生を組み合わせ，BDDと照合．[第91回](../../experiments/provenance/v91/README.md)では第85回版の再変換で4系列7,998行のSMVと対応表が一致した．

**[第86回　方式Bの有限モデル](../../experiments/provenance/v86/README.md)**　受信側を固定した1,920群で，生成側だけを切り替える4候補を1つのSMVにした．472群で選択により復元の可否が変化．

**[第85回　特定の生成物の復元を指定する](../../experiments/provenance/v85/README.md)**　同じ宛先への復元を保存元別に検査した．12,288照会のうち792件は別の保存物だけが到達した．[既定の合成デモ](../../experiments/provenance/v85/demo.py)で違いを確認できる．

**[第84回　Artifactの選択条件](../../experiments/provenance/v84/README.md)**　名前と取得元が一致する対象がある場合の未選択を分離した．既定の7,680入力で以前のSMVと対応表を再現した．

**[第80回　長いjobでの配置](../../experiments/provenance/v80/README.md)**　最長258 stepの174条件で，延長後のBDDは到達58件，不達116件．[第82回の有限長探索](../../experiments/provenance/v82/README.md)と[第83回の状態列再生](../../experiments/provenance/v83/README.md)で到達例を点検した．

**[第81回　複数の保存物が同じ場所に届く場合](../../experiments/provenance/v81/README.md)**　合成6,144条件で異なるrun間の配置を検査．初回の期待との差72条件を，削除に失敗して後続の取得に進まない対照で確認した．

**[第79回　別runへの配置を検査する](../../experiments/provenance/v79/README.md)**　保存元と受信先を指定し，受信先の具体的なファイル更新を検査できるようにした．合成1,536条件のうち外部forkの印を伴う配置は16条件，そのうち受信時のcontents書込みも成立したものは8条件．

**[第78回　外部PRと固定された受信側の脅威モデル](threat-model.md)**　PRの変更が反映される範囲と，GitHubが強制する制約を分けた．まず同じ生成物の復元（P2）を検査し，権限付き処理への到達・利用・影響を別に調べる．[合成対照と実装との差](../../experiments/provenance/v78/README.md)．

**[第77回　④ OSSでのモデル検査と判定範囲](../../experiments/provenance/v77/README.md)**　受信候補114件で到達97，不達6，未判定11．名前のある受信と後続の明示読取りを同一jobで結び付けられた入力は0件．現行L2の適用範囲と合成対照の結果を分けて記録した．

**[第76回　③ 名前照合と観測対象の修正・再評価](../../experiments/provenance/v76/README.md)**　前回の期待を固定した1,216条件で，L2を照会できた条件が812件から1,208件に増えた．値を個別に指定すると，到達を期待した80件すべてで到達した．残る8件は転送不達・L2未表現．

**[第75回　③ 形式化規則の妥当性評価](../../experiments/provenance/v75/README.md)**　既存の合成6,144条件では参照計算と一致．未知の名前を扱う追加試験でArtifactの受渡しを落とす例，Cacheの余分な受渡し，メンバーを照会できるかどうかが実行されないstepにも依存する例を確認した．[第72回](../../experiments/provenance/v72/README.md)・[第73回](../../experiments/provenance/v73/README.md)・[第74回](../../experiments/provenance/v74/README.md)の変換件数とL2の正しさを区別する．

**[第71回　主YAMLと参照先をまとめて評価する](../../experiments/provenance/v71/README.md)**　1,000入力のまま，確定できる再利用Workflowを補って952件，取得時点の外部参照も加えて971件を変換した．直接の対象操作を持つ入力数は再集計で316から319に訂正した．

**[12月20日　生成物の由来と実行順の検査](dec20.md)**　受信名を表現できた範囲，4,352モデルと52本の反例，長いjobと大きなCacheでの違いをまとめた．

**[公式Actionの機能別評価](../../experiments/provenance/v40/README.md)**　対象を直接呼ぶ316入力のうち，293入力を変換し，213入力で記述した保存・取得の全位置をモデルに照合できた．

**[12月19日　権限付き利用を主評価とした結果](results.md)**　同じ保存物を2回受信した例，利用前後の上書き，既存手法との比較，OSSでの観測範囲をまとめた．

**[12月17日の評価と5例のデモ](current.md)**　合成例での出力差と，単体YAMLの開発用500件・確認用500件での適用範囲を分けて整理した．

[第5回　保存対象の識別，受信例の探索と，入力の変化が出力に及ぼす影響](../../experiments/provenance/v5/README.md)

[第4回　公式Actionの記述箇所と，生成物の保存・受信の検査](../../experiments/provenance/v4/README.md)

[研究結果と主張できる範囲](findings.md)

[追加検査　保存元の成功と受信の順序](../../experiments/provenance/v3/transfer-checks.md)

[第3回　操作結果の独立した実装による照合とJob開始の検査](../../experiments/provenance/v3/README.md)

[追加評価　再保存後の由来・操作の引数・同一コミットの関連ファイル](../../experiments/provenance/v2.md)

2026年12月16日，研究計画 v1．出発点は `006fe79`．[共通規則](semantics.md)と[GitHub Actionsへの対応](github-actions.md)を分ける．[実験計画](../../experiments/provenance/plan.md)を先に固定し，結果を確認した後の変更は新しい版で記録する．論文本体の執筆は範囲外とする．

[結果と主張の範囲](../../experiments/provenance/README.md) ｜ [再現手順](../../experiments/provenance/reproduce.md)

## 決定事項

|項目|今回の選択と境界|
|---|---|
|対象 A|GitHub Actions の Artifact と Cache．他基盤への移植性は設計上の仮説で，GitLab での実証は含めない．|
|検証する範囲|[第78回の脅威モデル](threat-model.md)から，P2（固定した受信側への復元）までを必須の評価とする．復元，利用，ポリシー違反を区別する．従来の[L2・L3の判定規則](policy.md)は利用と影響の追加評価に使う．|
|未知処理|読取りと出力の依存を非決定的に選ぶ．未知の読取りを仮定して初めて成立する場合は主評価と別に報告する．|
|規模 B|一般OSS 500リポジトリを目標に適用範囲を測る．既知の修正例と合成例は別集計する．|
|停止条件 C|研究課題ごとに支持できる範囲・反例・残る限界・再現手段が揃った時点で執筆へ引き渡す．有利な結果が出るまで実験を続けない．|

## 研究上の問いと必要な証拠

1. **RQ1 形式化の妥当性**．同じ実行で，指定した保存物の由来を復元時点まで，さらに観測可能なら読取り時点まで追えるか．操作ごとの規則，状態の対応関係，独立に期待を決めた小例と失敗例を示す．
2. **RQ2 成立と遮断**．権限，選択，書換え，操作への依存を一つずつ変え，どの段階から経路が途切れるかを識別できるか．元の経路の成立と，対照の実行可能性も確認する．
3. **RQ3 有効性と適用範囲**．同じ情報を与えたとき，既存手法の警告に対しどんな追加の説明を与えられるか．通常のOSSには変換・時間・未対応の分母，修正例には対象経路の前後，合成例には独立の期待を用いる．

## 工程と完了条件

|段階|執筆前に揃えるもの|
|---|---|
|1 共通規則|状態，遷移，対象経路，権限，段階，近似の方向，未決の定義|
|2 個別規則|YAMLから中間表現への対応と必要な前提．扱わない入力・外部状態の明示|
|3 実装照合|既存の観測と新しい命題の差分表．修正時には再現入力，期待，前後の回答と回帰テスト|
|4 妥当性|両媒体の陽性・陰性・不明の対照．入力と照会の識別，非空性，成立と遮断を再現できるログ|
|5 データ|標本抽出規則，識別子，重複と除外，版・ハッシュ．調整に用いた標本を最終評価で未見と呼ばない|
|6 比較|既知の修正例と合成例で判定位置，前提差，既存ツールの規則別回答を対応付ける．正解が付かない例は適用範囲だけを評価|
|7 計算量|同じSMVと同じ性質でBDDとSATを比較．補助検査，COI，実時間，プロセスの最大RSS，打切りを分離|
|8 研究成果の整理|問いごとの主張・根拠・限界の表，再集計手順，採用した版，解決していない項目．論文の草稿は作らない|

## 運用

Rustは状態と更新式を生成し，NuSMVが経路の存在を判定する．付随する集計処理で未決を陰性に変えない．PCを保持するモデルを基準とし，モデル縮約は同一性質の差分と保存条件を確認してから採用する．

既存の[妥当性検討](../validity.md)，[中継実験](../transfer-evaluation.md)，[公開修正の追加検査](../../experiments/public-cases/registry/evaluation/boundary.md)，[Cacheと計算量の実験](../../experiments/stage4/overnight/README.md)は旧版の証拠として扱う．新しい段階の名称を旧版の数値に付け直すだけでは再検証にならない．

- 長時間検査はXEONを使用し，原則1プロセス12時間を上限とする．メモリ不足と時間切れを区別する．短い回帰検査と資料の再集計はローカルで行える．
- 研究用データはオフラインで扱い，取得したYAML，Shell，Actionを実行しない．公開するのは方法，合成対照，集計結果．第三者リポジトリ別の危険度一覧は作らない．
- 計画を変えた場合，動機・対象・結果を見た後かどうかを残す．実例の正解は[既存の独立判定手順](../../experiments/public-cases/registry/protocol.md)に従う．独立判定を実施できなければ検出率を主張しない．
