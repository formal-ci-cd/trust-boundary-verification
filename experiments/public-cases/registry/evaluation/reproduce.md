# 再試行と集計の確認

## 時間切れ10件を後で再試行する

この作業環境のリポジトリ直下で実行．制限を1工程600秒に延長する例．入力やモデルが変わったらNuSMVの前で停止する．保存先は毎回新規．同時2本以下．

~~~bash
set -e
export PYTHONDONTWRITEBYTECODE=1
e=experiments/public-cases/registry/evaluation
r=outputs/registry-eval-f8bd432
out=$(mktemp -d "$r/long-XXXXXXXX")
python3 "$e/check.py" "$r/packet" "$r/workflow-smv" "$out/run" 600 "$r/verified/retry.json"
echo "$out/run/runs.json"
~~~

今回は3秒で再試行処理を検査し，対象10件のSMVのSHA-256が初回と一致した．初回集計の差し替えはしていない．初期状態・全域性の確認が終われば，公開修正の2版は7性質に進む．比較用の8件は初期状態・全域性の確認まで．公開修正で照会に回答が出ても，未表現の取得や入力外の保存元は残る．

## 保存済み証拠の再集計

~~~bash
set -e
export PYTHONDONTWRITEBYTECODE=1
e=experiments/public-cases/registry/evaluation
r=outputs/registry-eval-f8bd432
out=$(mktemp -d)
python3 "$e/collect.py" "$r" outputs/oss100-compare-2026-12-01 "$out/run"
cmp "$out/run/results.json" "$e/results.json"
cmp "$out/run/controls.csv" "$e/controls.csv"
cmp "$out/run/retry.json" "$r/verified/retry.json"
~~~

[比較表](comparison.csv)の関連性は手動分類．集計器は各版の入力・SMVのSHA，NuSMV出力と照会，静的解析の完了と集計数，既知例の入力・照会・回答，合成対照の3つの結果ファイルを照合する．TanStackの反例の状態番号は再探索時に変わり得る．今回の状態番号は18→19→20．

## 変換を最初から繰り返す

Python 3.10以降，NuSMV 2.7.0，Rustのオフライン依存キャッシュを使用．取得済みの外部YAML，実行物，静的解析生ログはGit外．他環境への移動には[入力の再構成](../README.md)が必要．

~~~bash
set -e
export PYTHONDONTWRITEBYTECODE=1
e=experiments/public-cases/registry/evaluation
p=experiments/stage4/transfer
out=$(mktemp -d)
mkdir "$out/build"
git archive f8bd432 Cargo.toml Cargo.lock src assets | tar -xf - -C "$out/build"
(cd "$out/build" && CARGO_TARGET_DIR="$out/build/target" cargo build --locked --offline)
bin="$out/build/target/debug/workflow-smv"
python3 "$e/../review.py" --sample outputs/public-policy-2026-12-03/sample-dataset \
  --snapshots outputs/public-registry-28b18ee --packet "$out/packet"
python3 "$e/check.py" "$out/packet" "$bin" "$out/first" 30
python3 "$e/check.py" "$out/packet" "$bin" "$out/extended" 30 extended
mkdir "$out/synthetic"
python3 "$p/fixtures.py" "$out/synthetic/inputs"
python3 "$p/measure.py" "$bin" "$out/synthetic"
python3 "$p/local.py" "$out/synthetic"
python3 "$p/audit.py" "$out/synthetic"
python3 experiments/stage4/composite/check.py --binary "$bin" --out "$out/tan"
~~~

公開修正は登録順で同一版の全入力を渡す．公開リポジトリ，forkのwrite送付なし，既定write未固定．Ciliumのみ過去のCache政策，ほかは既定．追加入力は与えず，ワークフローごとに有限の1 runを用いる．静的解析にはこの実行条件を渡していない．変換上限は60秒．既存の別枠検査では合成対照がNuSMV 60秒，TanStackが各照会100秒．

静的解析はオフラインで公開修正の版ごとに実施した．ローカルの `outputs/registry-eval-f8bd432/inputs/` に版別に配置し，既存の[CodeQL手順](../../../stage4/holdout/codeql.sh)で入力の拡張子を両方含めた．使用したスクリプトは同出力先の `codeql.sh`．zizmorはregular，設定ファイルなし，SARIF出力．解析のためのコンテナはネットワークを無効化した．外部YAMLの処理やAction自体は実行していない．
