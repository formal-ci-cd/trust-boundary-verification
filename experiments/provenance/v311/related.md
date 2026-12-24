# 第311回　既存研究で既にできることと，今回確かめること

**「GitHub ActionsのYAMLを形式化した」「Artifactの依存関係を扱った」「ワークフローと権限を分けてモデル検査した」の各点には先行例がある．** 差を検討する単位を，外部PRから別runへの復元でどの保存世代と送受信jobが対応するか，保存状態を固定しても結果が分かれるか，という具体的な問いに絞る．

## 1．最も近い比較

Horber・Sotiriadisの[Static validation for declarative service orchestration](https://doi.org/10.1016/j.future.2026.108584)（Future Generation Computer Systems 183，2026，108584）は，GitHub Actionsを具体例に，構文，スキーマ，レジストリ，実行グラフの4層で検査する．[§3.1，§3.4.4](https://www.sciencedirect.com/science/article/pii/S0167739X26002189)にワークフローの形式モデルと適用範囲がある．ジョブ集合，依存辺，設定，必要なArtifactと生成側の関係を表し，依存関係に循環がないか，到達可能か，必要な出力が宣言されているかを調べる．外部の再利用Workflowを含む呼出しグラフの解決は範囲外と明記する．843設定で評価した．

この研究でのArtifactはデータセットや学習済み重み等のデータ依存を含む．GitHubの公式Actionで同名の保存物を上書きしたときに，どちらの世代が別runの取得先に届いたかを問う今回の履歴とは粒度が違う．比較先の「到達可能性」は実行グラフでの検査を含むので，「静的解析には到達性が分からない」とは書けない．同論文の実装に対して今回の入力を流した結果でもない．

### 別runの復元，権限差，モデル検査を同時に扱う研究はあったか

今回照合した一次資料の範囲では，**GitHub Actionsの異なるrun間で，同じArtifact世代の保存元と復元先の実効権限差をモデル検査した例は確認できなかった**．隣接する成果を次のように区別した．

1. [Wangら，TaintAWI](https://arxiv.org/pdf/2605.07135#page=6)（プレプリント）の図3にはWorkflowを跨ぐ解析があり，13,392件のエージェント利用Workflowで評価している．論文が記述する再利用Workflowの呼出し側と呼出し先の値の受渡しは，先行runの保存状態を参照して後続runの公式取得操作に結び付ける規則と区別する．
2. [CodeQLのArtifact poisoning規則](https://codeql.github.com/codeql-query-help/actions/actions-artifact-poisoning-critical/)は，先行Workflowで生成した成果物を受信する場面を既に検査対象にしている．[GitHub Security Labの公表事例](https://securitylab.github.com/advisories/GHSL-2026-225_actions_attest/)には別runの成果物と権限差が両方現れる．これらの資料に，世代別の復元履歴をCTLで検査した記載までは確認できなかった．
3. [Armando・Ponta](https://doi.org/10.1016/j.cose.2013.10.002)はワークフローとアクセス制御の合成をモデル検査している．対象は業務プロセスである．単に権限と振る舞いを分けて記述する点には先例がある．

追加検索では `workflow_run`，`cross-workflow`，`artifact`，`privileged`，`model checking`，`NuSMV` を組み合わせ，出版社，学会，arXivの公開資料を照合した．用語の一致だけで対象単位の一致を判断していない．

## 2．比較軸

未確認は，参照した方法・評価から当該の検査を確認できなかったことを示す．機能が存在しないとの断定には用いない．

|一次資料|形式化・解析の単位|出所と復元の同一性|モデル検査|実証の対象|
|---|---|---|---|---|
|[Horber・Sotiriadis](https://doi.org/10.1016/j.future.2026.108584)|ジョブと依存辺，構成，Artifact依存|生成側と利用側の構造的対応．別runでの世代の履歴は未確認|DAGの検査．時間論理式による検査は未確認|GitHub Actions 843設定|
|[Muraleeら，ARGUS](https://www.usenix.org/system/files/usenixsecurity23-muralee.pdf)|Workflowの中間表現，Actionを含む段階的な静的汚染解析|入力から利用先への流れ．同名Artifactの世代別の復元は未確認|CTLでの分岐検査は未確認|約278万Workflow．コード注入が対象|
|[Tystahlら，COSSETER](https://enck.org/pubs/tystahl-sp26.pdf)|Actionの権限要求を解析しjobに必要な権限を集約|要求権限を求める．実際に同じ世代を受け取る2つのjobの権限差は未確認|時間論理での検査は未確認|既報1,842 Workflowと8,353 JavaScript Action等|
|[Guら，CAnalyzer](https://par.nsf.gov/servlets/purl/10522475)|Cache設定，権限，規則，変数・データフロー|Cacheの共有と内容を分析．公式Artifactの保存世代は別媒体|CTLでの分岐検査は未確認|3つのホスティング基盤上のCIの計測|
|[Armando・Ponta](https://doi.org/10.1016/j.cose.2013.10.002)|業務ワークフローとアクセス制御を分けて記述|タスクと実行者の認可．GitHubの保存世代は対象外|SATMCによる有界モデル検査|業務プロセスの認可要件，試作と実験|
|[Liuら，Kivi](https://www.usenix.org/conference/atc24/presentation/liu-bingzhe)|Kubernetesの設定，コントローラ，イベント|クラスタ状態遷移．GitHubの保存世代は対象外|プロセスの実行順序の組合せを探索|実際のコントローラを想定した事例|
|[Torres-Ariasら，in-toto](https://www.usenix.org/conference/usenixsecurity19/presentation/torres-arias)|供給工程の定義と実行証跡|実物の入出力の完全性と由来を照合|実行証跡を確認．可能な全実行のCTL検査は未確認|製品・オープンソースへの導入|
|[本研究](../../../docs/provenance/boundary-policy.md)|GitHub Actionsの実行条件と履歴をSMVへ変換|保存操作由来の世代，起動元，受信箇所，権限を1つの受渡しに束縛|NuSMVのCTLで到達，保存状態を共有する分岐等を検査|合成例での予測照合．実OSSは変換範囲を別に評価|

本研究が識別するのは有限モデル上の世代であり，実際のバイト列の一致や署名の完全性までは検査しない．強い権限の代理として使うのは実効 `contents: write` に限る．

## 3．主張を支える対照

- [第301回](../v301/README.md)では，送信元と受信先の条件が別の実行でもよい場合に773設定，同じ受渡しを要求して743設定が該当した．[第304回](../v304/README.md)では両方の復元が同時に可能でも78設定と74設定に分かれた．この差は履歴の対応関係を保持する効果である．
- [第283回](../v283/README.md)では，対象経路5,832のうち，同じ初期状態から復元あり・なしの両方に至る経路が1,792，同じ保存状態から両方に至る経路が1,704だった．保存前に決まる差を分離している．[第206回](../v206/README.md)にあるように，個別のケースによってはより弱い式でも結果が同じになる．
- 十分な状態を持つ明示グラフでも同じ検査が可能である．[第279回](../v279/README.md)と[第280回](../v280/README.md)での一致は，モデル検査の優位性の証明ではない．変換した状態と遷移を共通にし，履歴の束縛と判定の時点を変えて検査できることが説明しやすい．

## 4．比較の注意

[Faresらの比較研究](https://arxiv.org/abs/2601.14455)（v3，プレプリント）は9スキャナ，2,722 Workflowを対象に，検査の範囲と報告内容を分けている．[今回の実測](README.md)もスキャナの指摘と特定の世代の復元可否を分ける．警告の不変性は本研究と同じ問いの誤答を意味しない．

調査は2026年12月24日．英語・日本語のWeb検索とarXiv本文検索で，GitHub Actions，CI/CD，Artifact，inter-workflow，formal model，model checking，Petri net，authorization，provenance，ワークフロー，形式検証を組み合わせた．学術論文，著者公開稿，出版社・学会の公開資料に限定して上表を作成した．対象はパイプライン自体の分析と近接手法．CIでアプリケーションを検証するだけの研究は除いた．系統的レビューや，世界初であることの証拠には用いない．
