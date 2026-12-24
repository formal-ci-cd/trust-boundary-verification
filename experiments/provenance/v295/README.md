# 第295回　公開修正の何を，復元の正解にできるか

**既存9事例から，修正前後のP2wの正解を独立に確定できた組は0件だった．** これは検出数ではない．採点できる組がないため，適合率・再現率は算出しない．別に，修正が公表された2件を文献の対照として追加した．

[採否の基準](plan.md) ／ [事例別の根拠と前後の判定](cases.csv) ／ [照合手順](recount.py) ／ [対象とする受渡し](../../../docs/provenance/route-contract.md)

## 1．分母をどう絞ったか

ここで調べたいのは，外部forkのPRに由来するある世代のArtifactを，同じリポジトリの管理者が固定した受信側で復元できるか（P2），その取得jobに実効 `contents: write` もあるか（P2w）である．標準ポリシーでは，生成側より強い権限への移動も確認する．

|対象|件数|数えているもの|
|---|---:|---|
|[候補台帳](../../public-cases/registry/cases.json)|9|事故・開示の件数．派生実験やファイルを加算しない|
|うちArtifact|5|Cacheの4件は背景資料|
|うち前後の版の記録あり|4|[第153回](../v153/README.md)の既知の6組のうちArtifactに該当する組|
|両版で公式の保存・取得，対象イベントの名前が記録済み|1|actions/attest．各版の複数ファイルに現れた名前の集合を使った絞込み|
|前後のP2wを独立に確定|0|受信側の復元まで同じ実行でつながることの照合が必要|

全9件では対象外7，保留2．前後入力の固定がない場合も行を残した．`outside` の前後は `na`，`pending` は `unknown`．いずれも不達と数えない．過去の「具体的なファイル名が分からない」という理由だけでは，保存物単位で調べる現在のP2を対象外にしない．

## 2．Artifactの5件

|公開資料|前後の違いと採否|
|---|---|
|[actions/attest，GHSL-2026-225](https://securitylab.github.com/advisories/GHSL-2026-225_actions_attest/)|**保留**．報告上は外部PRで変更された生成側から，管理者側の書込み権限付きjobが受信する．台帳の修正直前の生成定義には実行者の条件があり，報告が想定した変更済みの入力と区別する．[既存の条件付き比較](../../public-cases/registry/evaluation/boundary.md)で確認したのはメタデータ参照の変更．共通の配布物の復元まで停止したという根拠にはならない．|
|[RSSHub，GHSL-2024-178](https://securitylab.github.com/advisories/GHSL-2024-178_RSSHub/)|**対象外**．取得は第三者Action．[修正](https://github.com/DIYgod/RSSHub/commit/64e00e743aba2a239508fea97825994e3d687ecc)は展開先の分離であり，後続処理への影響が消えても受渡し自体は残り得る．|
|[SPIRE，GHSL-2026-204](https://securitylab.github.com/advisories/GHSL-2026-204_spiffe_spire_repository/)|**対象外**．生成側イベントは `pull_request_review`．報告の受信jobの `contents` は読取りで，別の権限に書込みがある．「権限が強い」を一律に `contents: write` に置き換えると誤分類する．[以前の比較](../../public-cases/registry/evaluation/README.md)で展開先の変更を確認した．|
|[rustc_codegen_gcc，開示元](https://www.legitsecurity.com/blog/artifact-poisoning-vulnerability-discovered-in-rust)|**対象外**．別リポジトリから第三者Actionで取得する．[修正](https://github.com/rust-lang/rustc_codegen_gcc/commit/d9edc8e8691d3b65665a9fb12d4dcd1a3fe4cab6)前後の記録に生成側がない．|
|[Quarkus，GHSL-2024-125](https://securitylab.github.com/advisories/GHSL-2024-124_GHSL-2024-125_quarkus/)|**保留**．前後の入力を固定できていない．同時に開示された別の問題を合算しない．|

actions/attestとSPIREについては公開報告上の修正記載と，既存台帳で固定した変更前後の情報を参照した．今回，修正PR本文を再取得できていない．前後の期待を再判定するには，公開報告における生成側の条件と固定入力に含めた条件を明示し，受信側が保存物を選ぶ条件と実効権限を，同一の版・実行条件で確認する必要がある．

## 3．TanStackはどこに位置付けるか

[TanStackの事後報告](https://tanstack.com/blog/npm-supply-chain-compromise-postmortem)と[アドバイザリ](https://github.com/TanStack/router/security/advisories/GHSA-g7cv-rxg3-hmpx)が説明するのは，Cacheを介した別実行への伝搬である．[固定した2版](../../public-cases/tanstack/manifest.json)では，当時の外部Actionのリビジョンを履歴から推定している．[既存の対照](../../stage4/composite/README.md)で見た前後の変化には，当時のCacheの共有条件などの仮定がある．この事例は由来を追う動機として用い，今回の公式Artifactの正解数には加えない．

ほかの3件もCacheに関する資料である．[Ultralytics](https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/)は初回と別経路の後続事象を分ける．[Cline](https://cline.ghost.io/post-mortem-unauthorized-cline-cli-npm/)は起点と資格情報の種類が異なる．[Cilium](https://securitylab.github.com/advisories/GHSL-2024-226_GHSL-2024-227_Cilium/)のうち対象はGHSL-2024-227であり，Cacheへの波及可能性の記述を復元の実測にしない．

## 4．別枠で追加した文献の対照

既存9件とは別に，修正が明記された公開報告を目的抽出した．この2件を既存の評価母数や独立な精度評価には加えない．

|出典|一致する点|採用しない理由|
|---|---|---|
|[docker-mailserver，GHSL-2024-255](https://securitylab.github.com/advisories/GHSL-2024-255_docker-mailserver/)|PR起点の生成物の受信と，受信側の `contents: write` が報告されている．2024年10月30日に修正と記載|**保留**．前後の同じ経路を固定できておらず，どの条件が変化したかを採点できない|
|[arduino-esp32，GHSA-h52q-xhg2-6jw8](https://github.com/espressif/arduino-esp32/security/advisories/GHSA-h52q-xhg2-6jw8)|報告にPR由来の受信，受信側の書込み権限，修正コミットがある|**対象外**．報告の取得は第三者Actionを使用している|

## 5．再現と限界

```sh
python3 -B experiments/provenance/v295/recount.py
```

オフラインで台帳，TanStackの記録，第29回のファイル指紋，第153回の集計を照合する．既知6組12版を対応付け，入力に必要な操作名・イベント名，対象外と保留の内訳，未確認行に誤って真偽が付いていないことを検査する．実際のYAMLを複製・実行しない．この処理で公開記事の記述，現実の権限，運用上の許可・禁止の妥当性は確認できない．

実験上の対照としては，同じ無害な保存物に対し，展開先だけを変える，受信側の書込み権限だけを外す，取得そのものを行わない，の3条件を分けるとよい．期待する変化は順にP2とP2wを維持，P2を維持してP2wのみ不成立，P2とP2wの両方が不成立となる．[第153回の合成対照](../v153/README.md)で既に扱った条件であり，公表事例の新規の正解には数えない．
