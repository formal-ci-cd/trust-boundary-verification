# 第156回　何を保存と数えるか．復元はいつ違反か

**保存の対象を絞らないと，256条件中48件でP1の答えが変わった．** 既存の4,960条件にはこの違いを区別する入力がなかった．[事前計画](plan.md) ／ [結果](results.json) ／ [並列jobへの拡張](../v157/README.md)

## 1．反例と修正

外部forkのPRが archive を保存し，receipt の保存はスキップする．固定した受信側が取得するのは receipt だけ，という合成例 A11000011 が反例になる．[第154回のRust](../../../src/compiler/run_pair.rs) は受信候補から保存元を逆引きしていた．第155回の参照実装はファイルを含む保存物が何か一つあれば保存と数えていた．

|観測|256条件で到達|反例 A11000011|
|---|---:|---|
|上流で何かを保存した P1-all|80|成立|
|取得対象の候補を保存した P1-target|32|不成立|
|同じ保存物を復元した P2|12|不成立|
|その受信jobにcontents書込みがある P2w|6|不成立|

P1-target を4段階の指標として維持し，[参照計算](../v155/reference155.py)を対応させた．この参照計算の対象は固定の単一名とCacheキーを用いる合成文法である．受信候補が全くなければ未表現．P1-all は今回の実験用の補助式．同じ実行のある時点で P1-all だけが真になる例は64条件で，この中には対象も後で保存する16条件を含む．最終的な到達可否に差がある48件とは区別した．

第155回の全条件では取得名の集合に全ての保存候補が含まれていた．修正後もXEONのGNU Make 4.3で再構成した参照表は旧版とバイト一致した．従来の実験を汎用の保存判定と見なせないことは残る．

## 2．単純な探索との比較

[生成器](fixtures156.py)で8個の真偽値を全列挙した．スキップ，対象の削除，上流の失敗，起動条件，実効権限などを変化させた．第155回に含まれない2保存の構造だが，開発者が参照規則を作った診断用の合成対照である．対象名と受信名は全行で同じにしてある．[比較器](compare.py)はこの文法専用．全手法で同じ外部forkの前提を使用した．

|P2の判定方法|正しく到達|正しく不達|誤検出|見逃し|
|---|---:|---:|---:|---:|
|保存と取得の記述有無|12|128|116|0|
|名前で辺を結んだグラフの幅優先探索|12|128|116|0|
|保存・取得stepの実行条件で辺を選別|12|224|20|0|
|この小例専用の逐次解釈|12|244|0|0|
|提案手法|12|244|0|0|

局所条件付きの探索が復元可能とした32件のうち，16件は保存前にファイルが削除され，4件は保存後に上流が失敗して受信jobが成功条件を満たさなかった．同じ名前で接続できても実行可能とは限らない．一方，直列の例では，ファイル状態と結論を持つ専用の解釈器も正解できた．モデル検査の必要性や，任意の静的解析に対する優位性は示していない．CodeQL・zizmorの警告はこの表の正誤分類に混ぜない．

## 3．意図とポリシー

対象となる受渡しの禁止条件は運用側から明示的に与える．YAMLだけから開発者の意図を推定しない．[判定関数](compare.py)で，同じモデル検査の回答を異なる仮定の下で読んだ．規則未指定なら256件とも保留，この受渡しを許可するなら256件とも許可．復元自体を禁止するなら12件，書込み権限のある受信jobでの復元だけを禁止するなら6件がモデル内で違反可能となる．後者6件で権限が行使されたとは限らない．この例は一つの受信指定に一つの規則を与えたもの．許可と禁止が同居する複数受信先には受信箇所ごとの式が必要．

## 4．Cacheの保存権限と共有範囲

GitHubは[2026年6月26日](https://github.blog/changelog/2026-06-26-read-only-actions-cache-for-untrusted-triggers/)に，低信頼イベントと既定ブランチの共有文脈が重なる場合の既定の書込みを制限した．[9月10日](https://github.blog/changelog/2026-09-10-control-github-actions-cache-access-with-cache-mode/)に workflow・job ごとの cache-mode を導入した．通常の pull_request で作成したCacheをmainに戻せない理由は，別の[マージ参照の可視範囲](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#restrictions-for-accessing-a-cache)にある．

両側で指定なし，read，write，write-only，none の5通りずつを組み合わせた．同じキー・パスとOSでの小例．下表は**媒体自体の保存・復元**の対照であって，外部PR違反の集計ではない．

|生成イベント|条件数|保存成立|main側で復元成立|
|---|---:|---:|---:|
|push|25|15|9|
|pull_request|25|15|0|
|pull_request_target|25|10|6|

全75件で事前の期待と一致．同じCache経路でも保存できたか，受信側に見えるか，読取り可能かは別の条件である．pull_request_target を pull_request の陽性に足さない．

## 5．実装と測定

値なしCLIフラグ31種の分岐を整理し，固定正規表現の繰り返しコンパイルをなくした．[合成4,960件の再検査](regression.json)で従来版 22e0f4a とSMV，対応表，段階別BDDの4回答，通常CTLの対照244件と反例の要約が一致．今回の331条件も変更前後でSMV，対応表と回答が一致した．

[CLI変換の測定](bench.json)は4系列×1，16，128，256 step．各組を交互順に6回実行し，初回を除く5回の中央値を比較した．初回試作では既定上限64で拒否されたため，両版とも step-limit を256とした．256 stepで固定語2.47倍，変数3.25倍，メタデータ34.17倍，スクリプト25.37倍．1 stepではほぼ同じ．NuSMVの時間を含まない．

## 再現

合成入力のみ．Python 3.11以降，PyYAML，NuSMV 2.7.0とRustを使う．旧版の実行物は22e0f4aの別ビルドを用意する．この試行の手元の旧版は outputs/provenance-v156/base に保持した．

~~~sh
V=experiments/provenance/v156
D=outputs/repeat156
mkdir "$D"
cargo build --release --locked --offline
python3 -B "$V/fixtures156.py" "$D/plan.json"
python3 -B "$V/check.py" outputs/provenance-v156/base "$D/plan.json" "$D/first"
python3 -B "$V/check.py" target/release/workflow-smv "$D/plan.json" "$D/after"
python3 -B "$V/compare.py" "$D"
python3 -B "$V/test156.py"
python3 -B "$V/bench.py" outputs/provenance-v156/base target/release/workflow-smv "$D/bench"
~~~

第155回の手順で生成した新旧 confirmed の2ディレクトリは audit.py に旧・新の順で渡す．提出時の記録は outputs/provenance-v155/confirmed と outputs/provenance-v156/regression にある．
