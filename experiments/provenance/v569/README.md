# 公開された実行データと正解ラベルで実OSSの検出精度を測れるか

**調べた公開資料8件のうち，標準ポリシーBの正解付きでそのまま採点に使えるものは0件だった．** これは資料単位の受入判定であり，実OSSでの違反数，検出数，精度は未算出である．資料に列挙されていない項目を，配布データにも存在しないとは判定しない．

## 1．採点したい単位

[標準ポリシー](../../../docs/provenance/boundary-policy.md)に合わせて，同じ入力条件の下で，次の証拠が一つの経路について揃うか調べた．受信を禁止するという研究上の前提を置く．実際の管理者の意図や侵害成立を採点しない．

|記号|必要な証拠|これだけでは判定できない例|
|---|---|---|
|F|外部fork由来のPRで，その実行で保存した未信頼の生成物である|イベントが pull_request，実行者が異なる|
|I|保存したArtifactのIDと実際に復元したIDが同じ世代を指す|同名，ログアーカイブのハッシュ，取得stepの成功だけ|
|L|上流と下流のrun，試行，対象jobとstep，取得元の対応が取れる|同じSHA，時刻が近い，workflow_runが起動した|
|W|保存jobに実効的な contents 書込み権限がなく，その復元jobにある|YAML上の要求，実際に使った権限，別jobの権限|
|B|上記を根拠に提案手法から独立に定めた，判定対象と量化範囲の一致する正解|一般的な警告，修正の有無，提案手法自身の反例|

## 2．実行データの文書を比較した結果

英語の GitHub Actions dataset，workflow_runs，jobs，logs，cross-workflow artifact transfer，permissions，manual labels，ground truth 等を組み合わせ，公開論文，著者公開版，Zenodoのデータ説明，配布目録を調べた．以下は確認した版の範囲での比較であり，網羅的な文献レビューではない．実在プロジェクトのコード，生ログ，個別の検出結果は収集していない．

|資料と確認箇所|文書で確認できた情報|採点に不足する証拠|
|---|---|---|
|[GitHub Workflows in Open Source Repositories](https://zenodo.org/records/18163515) の workflow_runs と jobs_of_runs|run ID，イベント，ブランチ，SHA，PR関連，run内のjobとstepの結果|FとLの手掛かりに留まる．主要フィールドの説明では外部fork判定，別run間の受渡し，I・W・Bを確認できない|
|[GHALogs，MSR 2025 §IV C–D](https://www.s3.eurecom.fr/docs/msr25_moriconi.pdf#page=4)，[配布版1.0.0](https://zenodo.org/records/10154920)|workflow当たり5実行を目標に収集した513,492実行のログと実行メタデータ|送受信が揃う選定条件がない．収集対象のforkリポジトリ除外から，親側での外部PRの有無は決まらない．I・Wの両側の記録とBは保証されない|
|[GH-AWTrace，プレプリント §III，図2，表I](https://arxiv.org/pdf/2611.06866#page=3)|run IDと試行番号で実行メタデータとログを対応付ける．空でないアーカイブには pull_request が61,224件，workflow_run が18,944件ある|両イベントの件数はLを満たす組数ではない．記載のSHA-256はログのもの．I・W・Bは確認できない．対象もgh-aw利用例に限る|
|[Bouzenia・Pradel，ICSE 2024 §3.1](https://software-lab.org/publications/icse2024_workflows.pdf#page=3)|952リポジトリの約130万実行について，ブランチやコミット，jobの状態，時刻等を収録|収集は2023年2月まで．[Artifacts v4の一般提供](https://github.blog/changelog/2023-12-14-github-actions-artifacts-v4-is-now-generally-available/)より前で，v4の世代追跡の裏付けに使えない．L・W・Bも未確認|
|[Beyond the YAML File，EASE 2026 図1，表4(a)](https://azaidman.github.io/publications/khatamiEASE2026.pdf#page=3)|上記調査のリポジトリ群を再調査．bot除外後の213,640実行中，workflow_run は2,174実行|イベント集計からLを復元できない．論文の記載ではF・I・W・Bの組を確認できない．前行と独立な標本として合算しない|

## 3．独立した正解を持つ評価との違い

|資料と確認箇所|実際に採点したもの|Bにそのまま使えない理由|
|---|---|---|
|[Unpacking Security Scanners，RQ3，表VI](https://arxiv.org/pdf/2601.14455#page=7)，[配布目録](https://github.com/sparkrew/github-actions-security#repository-structure)|2,722定義のうち54件を2名が独立に確認し，不一致は3人目が裁定|YAMLごとの問題種別のラベル．送受信の組やArtifact世代を単位とするBの正解ではない|
|[Cosseter，評価用データの説明 p.11](https://enck.org/pubs/tystahl-sp26.pdf#page=11)|254件のJavaScript Actionに対する権限注釈を起点に，個々のActionが必要とする権限を評価|Actionが必要とする権限から，その実行で両jobに付与されたWは決まらない|
|[Granite，評価 p.10](https://arxiv.org/pdf/2512.11602#page=10)|39 job，178組のjobとActionで，使用権限を観察|書込みを使わなかったjobも書込みを許可されている場合がある．使用記録だけでWの否定はできない．F・I・Lに結び付いたBも未確認|

## 4．精度の分母を成立させるには

1. **実行ごとの一致率**を問うなら，管理者から提供を受けた匿名化済みの対応表で，入力版，F・I・L・Wと記録の完全性を確かめる．実行の選択条件を固定し，検査結果を伏せた2名が採点する．食い違いは第三者が裁定する．成立しない根拠がある行と記録欠落を分ける．
2. **起こり得る経路の検出精度**を問うなら，入力版と許容条件を固定して別の正解を用意する．条件内でBが一度観測されれば到達可能性の証人になる．一度復元されなかっただけでは，他の許容実行での到達を否定できない．陰性には全候補についての独立な除外根拠が要る．
3. 凍結した標本全体，正解確定数，検査成功数，両者の共通部分を併記する．共通部分でのみ混同行列を作り，適合率と再現率の分母が空なら未定義とする．未確定行は理由別に残す．既知の陽性事例だけから母集団の適合率を推定しない．

[既報の照合](../v555/README.md)と[管理下の外部forkでの12組の合成対照](../v564/README.md)は別の評価である．後者はF・I・L・Wを対応付けた実測の例として使える．実OSSにおける独立な12標本には加えない．
