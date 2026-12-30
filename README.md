# GitHub Actions YAML→SMV変換器

**[Workflow Lens で一括検査](tools/visualizer/README.md)**　`docker compose -f compose.lens.yaml up -d --build` で起動し，[検査画面](http://127.0.0.1:8766/)で「権限差あり」→「検査を開始」を選ぶ．YAML，フォルダ，ZIPの読込みに対応．

[Workflow Lens で変換と経路を見る](docs/usage.md#web画面) ／ [1組のYAMLからPC・保存・復元を追う](examples/validated-transfer/README.md) ／ [Leanで証明した条件](experiments/provenance/v576/README.md) ／ [568設定での変換検証](experiments/provenance/v577/README.md)

**[研究の概要と評価結果](docs/provenance/receipt-results.md)**　権限差のある復元とその後の利用，保存時点での分岐，実OSSへの適用範囲を整理した．

[権限差を伴う復元の検出精度と，YAMLからSMVへの変換が保つ性質](docs/provenance/equivalence-and-accuracy.md)　実OSSの適用範囲と，管理下の外部forkでの検査結果を分け，等価性の条件と反例を示した．

[同じ保存直後から，復元しないで終わる余地があるか](examples/receipt-outcomes/README.md) ／ [初期条件を変えて別の反例を求める10例](experiments/provenance/v460/README.md)

[12時間で打ち切った6試行の再検査](experiments/provenance/v423/README.md) ／ [反例なしの測定](experiments/provenance/v420/README.md) ／ [メモリ使用量と検査時間を調整するCLI](experiments/provenance/v422/README.md)

**[同じ設定で起こるのか，保存した後でも変わるのか](experiments/provenance/v419/README.md)**　同じ世代がどちらに届くかを3例で比較する．

[保存に至らなかった入力を区別するJSON](experiments/provenance/v426/README.md) ／ **[保存世代ごとの復元を検査するCLI](experiments/provenance/v412/README.md)**　**[復元しなかった場合と，読取り側に届いた場合を分ける](experiments/provenance/v411/README.md)**　[検査する式を指定し，反例を残すCLI](experiments/provenance/v410/README.md)

**[全137変数の終了状態が同じでも，保存直後の分岐が異なる例](docs/provenance/dec25.md)**　送信側の依存関係を1行変え，同じ保存直後からどこへ復元できるかを比べた．

**[保存した時点で，復元先は決まっていたか](docs/provenance/dec24-night.md)**　YAMLの1行の違いと，同じ保存状態からの分岐を3例で比較する．

**[標準ポリシーの評価　同じ実行でも，違う成果物の権限を混ぜると誤る](docs/provenance/dec24-policy.md)**　保存元と復元先の権限差を，同じArtifactの受渡しに対して検査します．

**[12月24日　どの世代が届くか，保存後にも結果が分かれるか](docs/provenance/dec24.md)**　形式化規則，合成例の期待と実測，実OSSでの変換範囲，計算時間の比較をまとめた．

**[12月23日の研究結果　受け取らない成果物の名前で，なぜ復元結果が変わるのか](docs/provenance/dec23.md)**

**[外部PR由来の復元に関する再評価とデータの数え方](docs/provenance/placement-evidence.md)**　合成した2,192組のYAMLを使い，6,688種類の観測を検査した．このうち232件で対象の復元が可能だった．

外部PR由来のArtifactを別runで復元する経路を調べます．復元後の利用とCacheは補助評価です．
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
