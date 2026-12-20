# 再現と照合

## 実行

リポジトリのルートで，Rust 1.91，Python 3.11，NuSMV 2.7.0 を用いた．実行物のSHA-256は [summary.json](summary.json) にある．NuSMVをPATHに入れ，Cargoの依存を用意しておく．全工程の一括再実行には未使用の出力先を指定する．

~~~sh
cargo build --release --locked --offline
cargo test --workspace --locked --offline -- --test-threads=12
sh experiments/provenance/v75/repro.sh "$PWD/target/release/workflow-smv" "$PWD/outputs/replay-v75"
~~~

実験時はXEONのネットワークを遮断したコンテナを使用し，各系列の小規模検査後に本試験を行った．今回の補足対照は初期の観測後に別途作成した．一括スクリプトは確定した入力を最初に作成する．各条件の生成・検査を独立に並行できる．ログに時刻や資源量を含む旧系列はファイルハッシュが実行ごとに変わり得る．再現時はハッシュの自己整合性と，回答・件数・差分の一致を分けて確認する．

## 期待と結果の単位

- [design.py](design.py) が主系列のYAMLと具体値ごとの期待を生成する．未知コマンドの実行結果を得たものではない．仮想の生成元が指定した値を出力し，対応するファイルが保存可能な場合を扱う．具体化では参照部分を文字列に置換し，生成コードの動作そのものは検査しない．
- [check.py](check.py) が期待表のハッシュを要求する．blue と red の両方を同じ記号で表せる入力は，YAML，未知読取りの有無，記号化の有無を照合して実行を共有する．ソース種別はYAML内で区別している．生成側と受信側は別jobで直接の needs を指定．通常の操作成功を選び，fork は false，権限は contents 書込み・読取り・issues 書込みを切り替える．
- [follow.py](follow.py) は末尾に動かない読取りを追加する．[disjoint.py](disjoint.py) は名前とCacheのパスを確実に分離するか，2値から外す補足対照を作る．二つの表には主系列と異なる固定ハッシュがある．
- [evaluate.py](evaluate.py) は全体転送と個別受信を区別する．初期在庫なし，保存・受信各1か所であるため，対象のメンバーが表現された場合は全体転送と個別受信が同じ到達判定になることも要求する．実行ごとに同じ2方式の回答を照合し，初期集合と完了状態を確認する．[追加の反例](witness.json)は対象とする変数をまとめた式で再照会した．
- 主系列の検査では，初期集合，保存，全体転送に加え，メンバーを指定できたときは受信，由来，権限，読取り，L2と終了状態の組合せ等を調べる．必要な項がない場合は照会しない．SATはNuSMVの帰納法 zigzag（新規系列は上限32），BDDは後向き探索．新規系列では各実行上限90秒．制限内の反例なしのみで不達にはしない．

## 保管場所

XEONの ~/tbv-v42-355564a/run/stage75/ に生成したYAML，plan.json，SMVと対応表，NuSMVへの命令，ログ，集計を保存．ローカルの outputs/provenance-v75/ には各試行の記録と検査ログの抜粋がある．Git管理するのは実験コード，集計，例示用の合成入力と反例の変化部分である．例の .yml はコンパイラへの入力専用で，Workflowとして実行しない．

再集計だけを行う場合，コンテナ内の元の絶対パスを使用する．以下は初回に生成した結果との一致を要求する．

~~~sh
A=experiments/provenance/v75
D=/out/stage75
python3 "$A/evaluate.py" "$D"
python3 "$A/examples.py" "$D"
~~~
