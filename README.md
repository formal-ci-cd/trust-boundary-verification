# GitHub Actions YAML→SMV変換器

**[12月24日　どの世代が届くか，保存後にも結果が分かれるか](docs/provenance/dec24.md)**　形式化規則，合成例の期待と実測，実OSSでの変換範囲，計算時間の比較をまとめた．

**[12月23日の研究結果　受け取らない成果物の名前で，なぜ復元結果が変わるのか](docs/provenance/dec23.md)**

**[外部PR由来の復元に関する再評価とデータの数え方](docs/provenance/placement-evidence.md)**　合成した2,192組のYAMLを使い，6,688種類の観測を検査した．このうち232件で対象の復元が可能だった．

PR由来のArtifact／Cacheを，write権限を持つjobが取得・利用する経路を調べます．
Rustで有限状態モデルを生成し，NuSMVで探索します．入力workflowは実行しません．

**研究の現状と次の課題は，[docs/README.md](docs/README.md)にまとめています．**

**[外部PRで保存したファイルが別のWorkflowに復元されるか](docs/provenance/pr-placement.md)** を，起点，保存，復元，受信時の権限の4段階で調べられます．[6例のデモ](experiments/provenance/v117/README.md)と[再現手順](experiments/provenance/v141/README.md)があります．

評価結果は[outputs/00_確認用](outputs/00_確認用/)から開けます．

| 確認したいこと | 資料 |
| --- | --- |
| 生成物の由来と権限付き利用の検査 | [研究の評価と再現手順](docs/provenance/results.md) |
| 研究目的・進捗・次の作業 | [研究の現状](docs/README.md) |
| Docker・CLI・Web画面の操作 | [使い方](docs/usage.md) |
| YAMLをどう解釈し，何を扱えるか | [実装](docs/implementation.md) |
| データセット・結果・正解ラベル | [評価](docs/evaluation.md) |
