# 第533回　受信側の権限と起動条件を変えたときに警告は変わるか

**構造0124の権限縮小では CodeQL と zizmor の指摘位置に変化がなかった．失敗側の受信を止めると，zizmor で受信側の `unpinned-uses` が1件減った．** 警告の有無と，復元の到達可能性を別々に集計した．

[実験範囲](plan.md) ／ [合成入力の指紋](inputs.json) ／ [規則・指摘位置・SARIFの指紋](records.json) ／ [照合表](summary.json)

## 1．送信側を揃えた構造0124

[送受信の例](../../../examples/receipt-receiver/README.md)で送信9ジョブの定義を固定し，失敗時の受信ジョブだけ変更した．2本のYAMLを1組として各組を別のDBに抽出した．CodeQL既定17規則・拡張27規則とzizmor regularの全9回で双方のファイルの処理と解析完了を確認した．モデル欄は[第524回の保存済みの回答](../v524/README.md)を入力の指紋で照合した．この回にモデル検査をやり直していない．

|受信条件|モデル内の権限差ありの復元|失敗側で復元|成功側で復元|CodeQL既定|CodeQL拡張|zizmor|
|---|---|---|---|---:|---:|---:|
|base　元のまま|到達|到達|到達|0|0|12|
|read　書込みを読取りに変更|不達|到達|到達|0|0|12|
|skip　失敗側の if を false に変更|不達|不達|到達|0|0|11|

各到達の欄は，その条件に該当する経路があるかを個別に表す．成功側と失敗側が同時に受け取ることを意味しない．

- zizmor は全3組で `dangerous-triggers` を受信側3行目に1件ずつ報告した．ほかは `unpinned-uses` で，送信側9件ずつ，受信側が順に2，2，1件．skip のみ [reader.yml の23行目](../../../examples/receipt-receiver/reader.yml#L23)の指摘がなかった．比較したのは規則ID・ファイル・開始行・終了行の多重集合である．
- 第524回では上書き時の削除を自由にする場合と成功に固定する場合の2条件がある．上表の3つの復元判定は両条件で同じだが，a の世代に限定すると，削除自由の場合にだけ base で権限差あり，read で権限差なしの復元が可能だった．設定以外のYAMLは同一なので，静的解析は3組だけに実施した．
- ツールには設定ファイルや権限の実行記録を与えていない．両ツールの規則が評価する性質はこのモデルの主式と異なる．今回の0件や警告の変化を，見逃し件数・誤警告件数・実際の安全性とは解釈しない．

## 2．固定SHAでの比較

[実行適合性評価用の11組](../v531/plan.md)では，外部ActionはコミットSHAを指定している．各組を別DBで解析し，call では呼出先の `library.yml` も同じDBに含めた．全23本で両ツールの処理を確認し，11組×3条件の33試行が完了した．

|対象|組数|CodeQL既定・拡張（各組）|zizmor（各組）|
|---|---:|---|---|
|base，read，guard，absent|4|各0件|受信側3行目で dangerous-triggers 1件|
|overwrite，empty，collision，failure，matrix，parallel|6|各0件|同じ1件|
|call|1|各0件|同じ1件と，送信側7行目で self-repository 1件|

[入力の指紋](fixed-inputs.json) ／ [全11組の照合記録](fixed-records.json)．受信側は全て `workflow_run` を使うため共通の指摘がある．この範囲では権限や起動条件の違いによる警告の差は観測されず，外部Actionの `unpinned-uses` は0件だった．構造0124とはYAML自体が異なり，差をSHA指定だけに帰属することはできない．また，同一リポジトリのPRを使う第531回の条件は外部forkの脅威モデルとは別である．この表は実サービスの実行結果やポリシー違反の正解ラベルを含まない．

## 3．保存済みの公開修正記録

[過去の比較表](../../public-cases/registry/evaluation/comparison-induction.csv)の合計警告数だけを再集計した．公開事例のYAMLの取得や再解析は行っていない．

|事例|CodeQL既定　前→後|zizmor　前→後|
|---|---:|---:|
|RSSHub|1→1|18→18|
|SPIRE|1→0|1→1|
|actions/attest|4→0|8→4|
|rustc_codegen_gcc|2→0|18→15|
|Cilium|2→2|12→10|
|TanStack（別枠の既知例）|1→1|16→15|

[当時の検査](../../public-cases/registry/evaluation/induction.md)では，主な対象は復元後の利用で，公開修正5組の前後で既定の2性質が変わった組は0組だった．[別の仮定を加えた読取り候補の検査](../../public-cases/registry/evaluation/boundary.md)でも，そのまま第524回の「同じ世代を権限差ありで復元」の真値としては使えない．TanStackはCacheの既知例で固有の仮定を用いた．この6行から方式Aの適合率や再現率は求めていない．

## 4．照合と再実行

リポジトリ直下で行う．通常の照合は保存済みの正規化データを使用する．`test533.py` は測定した指摘位置の確認に加え，模擬ログで入力変更，抽出漏れ，完了ログ欠落，SARIF異常を拒否することを検査する．

```sh
p=experiments/provenance/v533
python3 -B "$p/check533.py"
python3 -B "$p/test533.py"
```

ツールを再実行する場合のみ，[第443回の実行環境](../v443/README.md)を使う．CodeQL 2.27.6，Actions 0.6.41，zizmor 1.33.1．ローカルDockerはネットワークなし，イメージ取得なし，CPU 2，メモリ5 GiB．CodeQL DB生成と各スイートはそれぞれ180秒上限．zizmor はmacOSの sandbox-exec で通信を禁止し，隔離したHOMEで設定ファイルを使わず各90秒上限．ワークフロー内の処理は実行しない．ラベルは未使用のものを選ぶ．

```sh
p=experiments/provenance/v533
python3 -B "$p/offline533.py" run trial2
python3 -B "$p/offline533.py" check trial2
python3 -B "$p/fixed533.py" run trial2
```

測定時の生記録は `outputs/v533-tools-first/` と `outputs/v533-fixed-first/` に置いた．`check first` ではその場所のログ，SARIF，抽出した各YAMLの指紋を再照合する．再実行先のSARIFは時刻・パスに依存するので全ファイルの指紋の一致は要求しない．解析が失敗した組を警告0として集計しない．
