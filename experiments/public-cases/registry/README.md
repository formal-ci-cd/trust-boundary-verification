# 公開報告に基づく評価データの候補　v0.1

[変換と修正前後の評価](evaluation/README.md) ／ [提案手法・CodeQL・zizmor・参照判定の比較表](evaluation/comparison.csv)

**最初に測るのは，第三者の説明がある変更で，どの段階まで判定の根拠を示せるか．** 公開事例の9件を正解付きの陽性9件として採点しない．これは2026年12月13日時点の候補台帳である．

[出典・コミット・SHA-256](cases.json) ／ [抽出と判定の規則](protocol.md) ／ [比較用10件の固定表](pilot.json) ／ [判定票の原紙](annotation.csv)

## 1．どんな資料が使えるか

|区分|事例と出典|扱い|
|---|---|---|
|侵害報告・Cache|[TanStack](https://tanstack.com/blog/npm-supply-chain-compromise-postmortem)|既に開発・評価に用いた参照例．[既存の仮定と限界](../../stage4/composite/README.md)を引き継ぎ，新規試験から外す|
|侵害報告・Cache|[Ultralytics / PyPI](https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/)|初回の公開と後続の別経路を区別する．事故時点の一式と対応する修正ペアは未固定|
|侵害報告・Cache|[Clineの事後報告](https://cline.ghost.io/post-mortem-unauthorized-cline-cli-npm/)・[GHSA](https://github.com/cline/cline/security/advisories/GHSA-9ppg-jx86-fqw7)|不正公開は公表済み．Cache経路は事後報告による説明．認証情報の運用や外部エージェントも関わり，YAMLだけで全段階は確定しない|
|公開修正・Artifact|[RSSHub](https://securitylab.github.com/advisories/GHSL-2024-178_RSSHub/)・[SPIRE](https://securitylab.github.com/advisories/GHSL-2026-204_spiffe_spire_repository/)|各2ファイル×前後．展開先を分けた対照．同じ対策方式に属する|
|公開修正・Artifact|[actions/attest](https://securitylab.github.com/advisories/GHSL-2026-225_actions_attest/)|2ファイル×前後．メタデータの由来が変わる．利用の定義が対象操作と一致するか確認する|
|公開修正・Artifact|[rustc_codegen_gcc](https://www.legitsecurity.com/blog/artifact-poisoning-vulnerability-discovered-in-rust)|1ファイル×前後．取得対象の選択が関係する．外部の保存側はこのペアに含まれない|
|関連する修正・Cache|[Cilium](https://securitylab.github.com/advisories/GHSL-2024-226_GHSL-2024-227_Cilium/)|1ファイル×前後．報告はCacheへの波及可能性を含む．復元・利用を裏付けるペアとしての採用は保留|
|報告のみ・Artifact|[Quarkus](https://securitylab.github.com/advisories/GHSL-2024-124_GHSL-2024-125_quarkus/)|GHSL-2024-125に対応する変更を確認できず保留|

調査では，公開済み事後報告とGitHub Security Labの開示を起点に，報告側が示す修正とその親コミットを照合した．対象はGitHub ActionsのArtifactまたはCacheが関係する履歴．同名の一般的なキャッシュ問題，依存パッケージの版だけの指摘，パッケージ数の重複は除いた．網羅的な件数調査ではない．

### 評価する命題をそろえる

修正が行われても，未信頼ファイルを受け取るだけの操作は残り得る．例えば，展開先を分けた事例では「未信頼の内容を何か一つでも読む」と「その内容が特定の権限付き操作に影響する」が異なる．先に対象ファイルと利用箇所を定め，既存の命題で直接表現できないものは未決とする．報告を読んだ後で期待に合うよう命題を変更した場合は，開発用に回す．

過去の事例には事故時点の仕様を記録する．2026年の[6月の読取り専用化](https://github.blog/changelog/2026-06-26-read-only-actions-cache-for-untrusted-triggers/)にはイベント・共有範囲の条件があり，[9月のcache-mode導入](https://github.blog/changelog/2026-09-10-control-github-actions-cache-access-with-cache-mode/)で明示指定も可能になった．今日の既定値で過去の観測を上書きしない．不明な条件は仮定を分ける．

## 2．試行セットの内訳

|用途|入力単位|延べYAML|判定の位置付け|
|---|---:|---:|---|
|公開修正の前後|4件×2版|14|事例説明に対応する箇所が表現可能かを先に判定|
|関連する修正の前後|1件×2版|2|適用限界を記録する参考群|
|従来の比較群からの抽出|10件×1版|55|対応範囲と人手判定の一致を確認．安全・陰性という仮定なし|

判定票は20行，15プロジェクト，延べ71ファイル（内容は69種類）．空欄は未採点．同じ事例の修正前後を別の独立標本に数えない．旧比較群の531ファイルすべてを元のハッシュで再確認した．比較用10件は別runのArtifact 2，同一runのArtifact 3，直接Cache 3，setup経由のCache 2．グループは収集時の分類を使用しており，対象経路が実在する保証はない．

## 3．既存研究のデータセット

|データ|使える情報|本研究での扱い|
|---|---|---|
|[ActionsBench v0.2.0](https://github.com/NeesimEra/ActionsBench/tree/v0.2.0)（Aliu Tijani，コーパスは[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)）|44件の手作りケース．公開版のラベルはAIによるレビュー済み|取得した固定版のART 2件は，保存時の情報混入と配布物の整合性を扱う．PR由来の保存から権限付き利用までの正解には転用しない|
|[Unpacking Security Scanners for GitHub Actions Workflows](https://github.com/sparkrew/github-actions-security)・[論文](https://arxiv.org/abs/2601.14455)|2,722 workflowとスキャナの比較資料|比較方法の参考．スキャナの多数決を正解にしない|
|[A dataset of GitHub Actions workflow histories](https://zenodo.org/records/20340547)|履歴や旧版と新版のファイルハッシュを含む．2026年3月収集版|別期間の標本や変更履歴に使える．収集時の条件と期間を引き継ぐ|
|[GHALogs](https://zenodo.org/records/14796970)|実行メタデータとログ|成功・失敗や処理順の補助資料．ログから未観測経路の不達を推定しない|

今回確認した範囲で，本研究の同一実行上の6段階の正解をそのまま提供する公開データは確認できなかった．調査対象のうちActionsBenchはリリースのファイルを確認し，残りの研究データは公開説明の確認に留めた．

## 4．ローカル検査

~~~bash
p=experiments/public-cases/registry
python3 "$p/review.py"
python3 "$p/review.py" \
  --sample outputs/public-policy-2026-12-03/sample-dataset \
  --snapshots outputs/public-registry-28b18ee \
  --packet "$(mktemp -d)/packet"
~~~

Python 3.10以上．最初のコマンドはGit内の台帳・TanStack原本・試行リストの構成・判定票の空欄を確認する．2つ目は手元の取得済み履歴に対してハッシュと抽出結果を再検査し，新しいフォルダにテキストの写しと評価者別の空欄票を作る．抽出規則と公開事例台帳は `9b5b455` で固定．前後の履歴は各項目の `project`・`parent / fix`・`path`・SHA-256で識別する．取得先の内容は外部の著作物で，追加したYAML原本や評価者用の写しはGitに含めない．

ローカルの `outputs/public-registry-28b18ee/packet/` に試行セットを用意した．拡張子は `.txt` で，入力のコマンドや実workflowは実行していない．以前の解析の判定値は含まない．テキストから出典が分かる場合があり，匿名化済みではない．同じ人が二人分の票を埋めても独立判定に数えない．
