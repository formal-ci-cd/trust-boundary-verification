# 第307回　修正前後で何が変わったといえるか

**保留3件のうち，1件で受信前の条件の変更を確認できた．もう1件は修正候補，残る1件は対応関係が不明だった．** [第295回](../v295/README.md)の11件を維持する．ここでは報告書と公開された修正の説明・差分を照合した．実リポジトリの現状や他の経路は調べていない．

|事例|確認できた事実|研究での扱い|
|---|---|---|
|actions/attest|報告書が修正PRを明記．生成元を照合する条件を受信側に追加．メタデータの入手先も変更|照合条件に限った条件付き判定ができる|
|docker-mailserver|公開PRの内容は報告に関連する．報告の修正日とPRの日付が一致しない|候補として残し，同じ修正と決めない|
|Quarkus|同じ報告書で二つの問題が扱われている．取得手段と修正の対応を確定できない|保留を維持|

## 1．actions/attest

[GHSL-2026-225](https://securitylab.github.com/advisories/GHSL-2026-225_actions_attest/) と [修正PR #488](https://github.com/actions/attest/pull/488) は対応が明示されている．[変更前後](https://github.com/actions/attest/pull/488/files)の記録は既存の[公開事例台帳](../../public-cases/registry/cases.json)の2版とも一致した．

**前回の説明を補足する．** メタデータの入手先の変更だけからは，共通の配布物の受渡しまで変わったかは判断できなかった．今回，受信jobの実行に，起動元のリポジトリ名と現在のリポジトリ名の一致が必要になったことを確認した．この条件は復元後の使い方の変更とは別に働く．

外部PRで両名が異なり，対象の受信がこのjobの実行を必要とするならば，等値条件が偽なので他の条件にかかわらずこの受信には至らない．この含意を[合成対照](../v306/README.md)で検査した．同一リポジトリなら，この条件だけは通る．他の条件や実行の成功まで保証しない．

報告が想定するPR側で変更された生成定義と，記録した修正直前の生成定義では実行者の前提が異なる．報告の記述をそのまま記録済みYAMLに対する正解ラベルにできない．また特定のjobが動かないことから，リポジトリ内の全経路について違反が起きないとはいえない．

## 2．docker-mailserver

[GHSL-2024-255](https://securitylab.github.com/advisories/GHSL-2024-255_docker-mailserver/) は2024年10月30日に修正と記載する．[PR #4244](https://github.com/docker-mailserver/docker-mailserver/pull/4244) はUTCで11月1日に作成・マージされた．時刻差の原因は確認できていない．[公表された差分](https://github.com/docker-mailserver/docker-mailserver/pull/4244/files)ではメタデータの取得元を変更しており，公式の保存・取得Actionの記述は残る．保存と取得の両方の記述が残ることと，同じ世代が復元されることは別に確認する必要がある．

## 3．Quarkus

[GHSL-2024-125](https://securitylab.github.com/advisories/GHSL-2024-124_GHSL-2024-125_quarkus/) の記載を見直した．同じ報告のGHSL-2024-124には第三者Actionの取得例がある．これを根拠に125の対象経路全体も第三者Actionだと断定しなかった．修正前後の公式機能による受渡しを特定できる組としては扱わない．

## 4．採点と再現性

[記録](evidence.json)のbeforeとafterは両版の固定入力について独立に採点できるかを表す．conditional_resultは個別の条件から分かることだけを表す．**独立に採点可能な前後の組は今回も0件**であり，公開事例に対する適合率・再現率は算出しない．

```sh
python3 -B experiments/provenance/v307/check307.py
```

既存の3件，既報事例台帳にある版，日時，採否の整合性を照合する．手元に[attestのPR情報](https://api.github.com/repos/actions/attest/pulls/488)と[docker-mailserverのPR情報](https://api.github.com/repos/docker-mailserver/docker-mailserver/pulls/4244)のJSONがある場合は同じコマンドの末尾に順番にパスを渡せる．この場合は説明文のUTF-8に対するSHA-256等も照合する．差分の解釈は資料の読取りによる．PR情報には後から編集され得る項目があり，説明文の指紋の変化を実装の変更とみなさない．
