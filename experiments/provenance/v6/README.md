# 第6回　生成物はどのような経路で伝わるか

[事前の予測と事後に追加した検査](plan.md)．使用版は b699429．この回の単位は，合成例では入力値だけを変えた2実行の組，履歴標本ではリポジトリ1個につきYAML 1件，Actionの記述についてはstep 1個．分母を混ぜない．

## 何が分かったか

1. **受信，読取り，出力への影響を区別できる．** ArtifactとCacheで長さ1～3の全14列を作った．1実行に収めるか，途中で一度だけ別の実行に移るかを全て試すと48通り．末端の3処理と2種類の権限で288組になる．入力値が異なる2実行に同じ外部選択を与え，両方が末端まで届くかを先に検査した．
2. **当初の想定に反し，72組は末端まで届かなかった．** 残る216組では，受信後にローカルで作り直す72組は元の由来が消え，そのまま読む144組は残った．後者のうち固定値を出力する72組は出力不変，読む値を出力に使う72組は出力が変わった．その72組のうち36組で contents の書込み許可も同時に成立した．観測したのはローカルファイルの出力と許可．外部への書込みを実行していない．両方式の回答と入力の照合は [synthetic.json](synthetic.json)．
3. **72組では，Cacheへの保存stepが成功しても保存物が存在しない．** 既定ブランチの workflow_run に移った後の最初のCache保存に該当した．[公式の既定権限](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#controlling-cache-access-with-cache-mode)を参照．後から追加した比較では同じ入力で旧設定にすると保存・受信まで進んだ．初回の72組は成功に数えない．
4. **保存と取得の順序だけで受信結果が変わる例があった．** 第5回で受信例があった49件の最初の受信を調べると，Artifactで直接依存25，間接依存4，Cacheで直接依存1，依存順なし19だった．最後の19件で隣り合う保存と取得を交換したところ，19件とも保存後の取得では受信でき，先に取得すると受信しなかった．同一の観測付きSMVを2つ並べ，入替え直前まで計310状態，266,342変数値の等しさを確認した．在庫に従う選択と順位の補助入力に限り，交換中の差を許した．cache-hit は空文字から true に変わるものが18件，false に変わるものが1件．選んだ19件は受信の存在を知った後の標本であり，頻度の推定には使わない．[元の分類](previous.json)・[交換の結果](order-swap.json)．
5. **121 job の1件で残っていた順序の検査が完了した．** 第5回の観測用SMVで初期状態の存在と順序の不変条件を直接検査し，627秒，観測したVmHWMは最大23,379,228 KiBだった．[第5回](../v5/README.md)の保存117，保存物の受信51，ファイルの受信6の整合性は，この追加検査を含めて174/174項目で直接確認できた．対象は重複を除くと117件のYAMLである．[直接検査の記録](order.json)．

## 開発用と確認用

同じ履歴資料の52,955リポジトリから固定順で選んだ．開発用は過去の500リポジトリで，主YAMLの内容は498種類．確認用はその次から，既に使った748個のハッシュと確認用内の重複を除いた500リポジトリ．確認用内の重複で1件を飛ばした．[選択の記録](sample-counts.json)．解析できなかったファイルを良いものに差し替えず，空ファイルも母数に残した．

|何を数えたか|開発用|確認用|
|---|---:|---:|
|単体でSMV生成後，NuSMVが読込みと平坦化に成功|468/500|466/500|
|生成できたうち，変換器が意味を全て扱えたと保証したもの|0/468|0/466|
|保存位置の対応（対象stepを直接記述）|266/363|290/399|
|取得位置の対応（対象stepを直接記述）|178/239|212/270|
|保存候補を持つYAML|111|134|
|受信候補を持つYAML|46|46|
|連続する候補があるYAML|24|17|

保存位置は対象のstepが各展開先で保存候補を持つこと，取得位置は各展開先で取得操作が表現されたことを数える．全ファイルの一致，経路の成立，実際の危険度はこの表からは分からない．両群とも単体で扱い，第5回の付属ファイル込みの測定と区別した．全件の変換で時刻の上限を設けていない．第7回の修正前の値を固定している．

パスは記述なし，固定，式，glob，複数行，除外の有無を組み合わせて分類した．開発用で見た保存9種類，取得6種類のほかに，確認用で保存1種類，取得2種類が加わった．取得位置の対応率は全step合算で74.5%と78.5%，各リポジトリを等重みで平均すると76.6%と76.2%である．[リポジトリ単位で復元抽出した範囲](population.json)は，選択に伴う偏りを補正しない．確認用の1ファイルでは，アンカーで定義したstepを83か所で再利用していた．参照位置で展開して数えると取得は[220/296](aliases.json)となる．

## 再検査

Python 3.12以降，Ruby/Psych，NuSMV 2.7.0．リポジトリ直下で B を b699429 の workflow-smv の絶対パスに設定．D は新規出力先．既存の記録に上書きしない．合成例の検査に履歴資料は不要．

```sh
set -eu
P=experiments/provenance/v6
D=$(mktemp -d)
python3 "$P/design.py" "$D/relay"
python3 "$P/study.py" "$B" "$D/relay/design.json" "$D/first" full
python3 "$P/policy.py" "$B" "$D/relay/design.json" "$D/policy"
python3 "$P/sides.py" "$D/first" "$D/sides" "$D/relay/design.json"
python3 "$P/swap_inputs.py" "$D/swap"
python3 "$P/swap.py" "$B" "$D/swap/design.json" "$D/swap2"
python3 "$P/synth_audit.py" "$D"
python3 "$P/bench.py" "$D" "$D/balanced" prepare
python3 "$P/run_batch.py" "$D/balanced" --timeout 1200
python3 "$P/bench.py" "$D" "$D/balanced" finish
```

外部ツールの比較には [static_cases.py](static_cases.py) の prepare，zizmor，後述のCodeQL，最後に contrast.py を用いる．各組の左右のYAMLだけを別々に渡し，実行前提と検査命題は渡さない．

履歴標本は第1回の資料・選択と第2・3回の付属ファイルをローカルに要する．収集したYAMLは同梱しない．

```sh
python3 "$P/cohorts.py" "$B" "$D" "$D/control" control
python3 "$P/holdout.py" "$D/holdout"
python3 "$P/cohorts.py" "$B" "$D" "$D/bench" full
python3 "$P/aliases.py" "$B" "$D" "$D/aliases"
for g in dev confirm; do
  for k in load save object; do
    case "$k" in load) t=1200;; save) t=32100;; object) t=33300;; esac
    python3 "$P/run_batch.py" "$D/bench/$g/$k" --timeout "$t"
    python3 "$P/records.py" "$D/bench/$g" "$k"
  done
done
python3 "$P/population.py" "$D" "$D/population.json"
```

実測では [xeon.sh](xeon.sh) でLinux版NuSMVを使用．同梱する [run_batch.py](run_batch.py) は自分で生成した入力専用のローカル実行例．NuSMVのコマンドファイルを実行するので，第三者作成のバッチは渡さない．ローカル版はRSSを取得しない．同じ入力でも検査時間，探索で最初に見つかる経路，時間内に回答できる範囲は環境に依存する．

### CodeQL と zizmor

旧比較用の .tools 配下にオフラインの CodeQL 2.27.6，Actions queries 0.6.41，zizmor 1.33.1 が揃い，ローカルに対象イメージがある場合の実測と同じコマンド．ARM64 Macでは2群を別々のコンテナで実行した．Dには上の first と relay を用意する．

```sh
python3 "$P/static_cases.py" prepare "$D" "$D/static"
python3 "$P/static_cases.py" zizmor "$D/static"
for part in 0 1; do
  docker run --rm --network=none --pull=never --memory=5g --cpus=2 --platform linux/arm64 \
    -e PART="$part" -e FINISH_BY=$(($(date +%s)+43200)) \
    -v "$PWD/.tools:/opt/tools:ro" -v "$D/static/inputs/$part:/inputs:ro" \
    -v "$PWD/$P/codeql.sh:/codeql.sh:ro" -v "$D/static/codeql:/results" \
    debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
done
python3 "$P/contrast.py" "$D" "$D/contrast.json"
```

### 既存の証跡を要する追加検査

第5回の入力，コンパイラと生ログが揃う環境だけで実行できる．順序検査 order.json の時間は秒単位（初期の実行スクリプト）．現行の xeon.sh はミリ秒単位なので直接比較しない．

```sh
python3 "$P/previous.py" outputs/provenance-v5 "$D"
python3 "$P/order_effect.py" controls "$B" "$D/order-controls" "$D/swap2"
python3 "$P/order_effect.py" prepare "$D" "$D/swap-oss"
python3 "$P/run_batch.py" "$D/swap-oss" --timeout 3600
python3 "$P/order_effect.py" finish "$D/swap-oss"
```

同じ121 jobの順序検査だけを再現する場合はメモリとスタックに余裕のあるマシンを使う．旧ログ専用の finish と区別し，ミリ秒を記録する現行の実行器には finish-ms を使う．

```sh
python3 "$P/long_order.py" outputs/provenance-v5 "$D/order" prepare
python3 "$P/run_batch.py" "$D/order" --timeout 36000
python3 "$P/long_order.py" outputs/provenance-v5 "$D/order" finish-ms
```

### 静的手法との比較結果

[集計](contrast.json)．合成した288組の左右を別入力として解析した．処理が同じでも初期値が違えば別入力となるため576入力である．処理以外（媒体列，実行の区切り，権限，初期値）を固定した3入力を1組とすると，3処理の比較は192組になる．

|入力と観測|CodeQL 既定17規則|CodeQL 拡張27規則|zizmor regular|
|---|---:|---:|---:|
|解析の成功|576/576|576/576|576/576|
|警告があった入力|0|0|576|
|中継の成立時に，末端の3処理で規則・件数・ファイル名と行範囲が同一|144/144|144/144|144/144|
|中継が成立しなかった場合に同一|48/48|48/48|48/48|

zizmorの指摘は unpinned-uses が2,976箇所，dangerous-triggers が408箇所．初期値の違いだけでも，3方式とも全288組でこの観測は変わらなかった．一方，両実行とも末端に届く組での「元の由来を読んだか，出力が変わったか」は，受信した値を出力したとき（はい，はい），値を読んでも定数を出力したとき（はい，いいえ），読取り前に作り直したとき（いいえ，いいえ）に分かれた．

この比較が示すのは，選んだ警告の情報だけからはこの3処理を識別できず，検査命題を指定した状態遷移モデルからは識別できたことである．CodeQLに専用クエリを実装した比較ではない．YAML以外に使った前提，検査対象，規則の目的も異なるので，誤検知率・見逃し率の比較には使えない．

### 同じ命題でBDDとSATを比較した時間

各経路・区切りの48例（末端が入力値を出力し，contents の書込み許可あり）について，同じSMVで初期集合と9命題を検査した．検査順を入れ替えて各方式4回ずつ測定した．Linuxでの384回はMacで得た回答とそれぞれ一致した．[集計結果](balanced.json)．

|保存から復元の回数|比較した例数|BDD（秒）|SAT（秒）|各例のSAT/BDDの中央値|
|---|---:|---:|---:|---:|
|1|4|0.435|0.959|2.28|
|2|12|1.876|4.581|2.42|
|3|32|6.752|26.157|3.68|

各例で4回の中央値を取り，回数別にさらに中央値を取った．右端は各例の中央値どうしの比を集計したので，表中の秒数の比とは一致しない．今回の48例では全てBDDの方が短かった．SATは zigzag による帰納法で上限48，BDDは check_invar．NuSMVの起動から終了までを測った．YAMLの変換時間は含めず，他の検査も同時に動いていた．この規模の小例から大規模なSMVでの時間，メモリや両方式の優劣は推定できない．
