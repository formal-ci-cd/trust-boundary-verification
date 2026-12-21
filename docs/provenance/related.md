# 先行研究との比較で確認したい点

2026年12月18日更新．GitHub Actions の公式Artifact・Cacheを対象に，保存と取得をまたぐ生成物の由来，特定の権限を持つ処理での利用，入力値による操作の差を分けて調べる．既存研究が存在しないという主張を置かない．

## どこに既存の方法があるか

|比較する仕事|既に扱われている内容|本研究で比較する単位|
|---|---|---|
|[Gu らのCAnalyzer](https://par.nsf.gov/servlets/purl/10522475)|CIサービスでのCache共有や分離に起因する問題を調べる．特に近い研究である|選択された保存物の取得から，利用直前の上書きや削除までを含む実行列|
|[Muralee らのARGUS](https://www.usenix.org/conference/usenixsecurity23/presentation/muralee)|GitHub Actions のWorkflowとActionをまたぐ静的な汚染追跡でコード注入の問題を調べる|同じ保存物の由来を保持するかどうかと，同じ利用地点での権限|
|[Tystahl らのCOSSETER](https://enck.org/pubs/tystahl-sp26.pdf)|Actionを静的に解析して必要な権限を調べ，過剰な権限の軽減を支援する|現在の権限条件を固定したときに対象由来の利用が成立するか|
|[Fares らによる9スキャナの比較](https://arxiv.org/abs/2601.14455v3)|2,722のWorkflowで，検査対象の違いと検出結果を比較する|同じ規則・位置の警告が出た条件でも，実行可能な経路と遮断箇所を区別できるか|
|[CodeQL のActions向けクエリ](https://codeql.github.com/codeql-query-help/actions/)と[zizmorの監査規則](https://docs.zizmor.sh/audits/#cache-poisoning)|ArtifactやCacheの問題を扱う規則が存在する|特定の起点・受信・残存・利用の組と，規則が指す事実を別々に評価する|

「静的解析では実行順やデータフローを考慮できない」とは言えない．モデル検査もコードを動かさずに行う解析に含まれ得る．比較する単位をツールの方式名だけで決めると，問いの違いと精度差を混同してしまう．たとえばCacheの保存側の警告は，後でその値が上書きされても保存時点の条件については正しい可能性がある．

## モデルを構成して検査する点

[CI/CDの確率的Petriネットモデル](https://ieeexplore.ieee.org/abstract/document/9985150)では，期限内に機能を届けられる確率を扱う．[Teumert・Tegeler のRig](https://eceasst.org/index.php/eceasst/article/download/2680/2785)では，CI/CDのモデルから設定のYAMLを生成する方向がある．[Kivi](https://www.usenix.org/conference/atc24/presentation/liu-bingzhe)では，異なる領域であるクラスタ管理の設定と動的な振舞いをモデル検査する．CI/CDのモデル化，YAMLを扱うこと，非決定的なイベントをモデル検査することは，それぞれ先例と区別して記述する．

L2は単一の実行列の履歴で検査する．一方，L3で入力値の差に対応する操作の差を調べるときは，揃えた2つの実行を扱う．この考え方には [Bartheらの自己合成](https://www.cambridge.org/core/journals/mathematical-structures-in-computer-science/article/abs/secure-information-flow-by-selfcomposition/E4DE2A8A9B914434160A4AAFA8A5FB7B)や[複数の実行列を扱う時間論理](https://arxiv.org/abs/1401.4492)という先行研究がある．本研究で実装したのは固定した入力対の差を調べる有限モデルである．任意の実行列の集合について非干渉性を証明したとは言えない．

## 研究で追加する説明

1. **同じ実行での由来の接続**．未信頼の起点の値が保存され，対象の受信後にその由来の内容が残り，当該命令で実効権限も立つかを問う．[受渡しと利用](../../experiments/provenance/v30/README.md)．
2. **判定時点の違い**．途中で内容を読んだ事実とstepやjobの成功を分け，後続の失敗で失われる検出を調べる．[失敗位置の比較](../../experiments/provenance/v32/README.md)．
3. **未知処理の仮定への依存**．同じ処理位置で読取りだけを変える場合と，新しい出力がその入力に依存するかだけを変える場合を検査する．[実行対](../../experiments/provenance/v27/README.md)・[表現できる由来集合](../../experiments/provenance/v33/README.md)．

既存ツールで区別できなかった事実は同じ入力での実測範囲に限る．[第20回](../../experiments/provenance/v20/README.md)と[第30回](../../experiments/provenance/v30/README.md)はいずれもシナリオ情報の非対称性がある．公開修正例は[事例研究](../../experiments/provenance/v29/README.md)とし，正解を独立に固定していないため精度を算出しない．

## 調査範囲

GitHub Actions，CI/CD pipeline，YAML，formal verification，model checking，dependency cache，artifact，taint analysis，provenance，self-composition を組み合わせ，英語と日本語で検索した．題名と要旨で，CIで任意のアプリケーションを検証する研究と，CIの設定そのものを検証する研究を区別した．主要文献と公式の規則説明の再確認であり，査読論文を網羅して不在を証明する調査ではない．

## 外部PRに由来する復元を検査する場合の比較

[Macaron](https://oracle.github.io/macaron/pages/macaron_action.html)ではDatalogでポリシーを扱う．[CI/CD Cacheの利用に関する実証研究](https://arxiv.org/abs/2604.13129)は952リポジトリでCacheの利用や構成の変化を分析した．規則の記述，利用状況の調査，特定の設定での経路の検査は評価単位が異なる．本研究の主評価は，外部PRに由来する保存物が，固定した受信側の指定箇所で復元され得るかである．その後の利用や侵害の成立には追加の根拠を要する．

[直列の対照](../../experiments/provenance/v156/README.md)と[並行の対照](../../experiments/provenance/v157/README.md)では，辺の有無，局所条件，固定順での実行，全順序の探索に分けた．ファイル状態や結論，受信の履歴を含む有限状態グラフならば，幅優先探索でも到達性は求められる．本研究が提案するのは，YAMLと明示的な仮定からその状態と遷移をどう構成し，同じ保存物の復元をどの履歴で確認するかである．静的解析との比較では，各ツールが実際に問う性質と復元の可否を分ける．
