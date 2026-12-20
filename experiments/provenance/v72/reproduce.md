# 変換と照合の再現

[第71回の固定標本](../v71/reproduce.md)を使う．個別の入力・試行，外部原本はGit管理外．XEONの専用ディレクトリ ~/tbv-v42-355564a/run/stage72/ に old，new，extra と scenarios.json を保存した．リポジトリの outputs/provenance-v72/ には入力別の inputs.csv，old-trials.json，new-trials.json，試験ログ等を置いた．Gitにはスクリプトと集計値のみを含めた．

## 小規模試験

Rust 1.91，NuSMV 2.7.0，Python 3.11を用いた．NuSMVがPATHに入っている状態でリポジトリのルートから実行する．検査は公開Workflowを実行しない．

~~~sh
set -eu
A=experiments/provenance/v72
cargo test --offline --locked --test regression input_matrix_cases
cargo test --offline --locked --test regression composite
cargo test --workspace --locked --offline -- --test-threads=14
cargo fmt --all -- --check
cargo clippy --offline --locked --workspace --all-targets -- -D warnings
python3 -m unittest discover -s "$A" -p 'test_*.py'
~~~

ライブラリ47，回帰638，その他1が通過，既存の無視指定2．位置照合のPython単体試験3件が通過した．

## オプションの使い方

生成元が prepare の generate stepで，出力名が os と kind の場合，次の形で与える．workflow_sha256 は主YAMLの実際のバイト列のSHA-256に置き換える．各セルはJSONを表す文字列とする．

~~~json
{
  "workflow_sha256": "<64桁のSHA-256>",
  "job": "prepare",
  "step": "generate",
  "rows": [
    {"os":"[\"linux\"]","kind":"[\"small\"]"},
    {"os":"[\"mac\"]","kind":"[\"large\"]"}
  ]
}
~~~

~~~sh
workflow-smv compile ./input.yml --output model.smv --matrix-domain domain.json
~~~

単一主入力，非matrixの生成job，明示idのある不透明なstepを対象とする．各列は直接の needs から job output を経てその step output を読む fromJSON を必要とする．1〜32行，1〜16列．列集合が一致しない場合，未使用列，別原本，重複行，スカラーのJSONは拒否する．明示的な条件付き検査であることを map.json の matrix-output-assumption で確認できる．

## 集計の再現

1. 実験用の空ディレクトリを用意する．旧版は第71回と同一の保存済みバイナリ，今回の版は本コミットのreleaseビルドを使う．双方のSHA-256は old.json と new.json の binary に記録した．
2. 追加のJSON候補の生成だけはホストのPyYAMLとrequestsが必要．読取り専用の取得記録を使う．取得記録がない場合のみ scenario.py に --fetch を追加すると固定コミットの公開JSONを問い合わせる．応答が変化した場合は停止する．
3. 変換の実験はネットワークを切ったコンテナ上で実施した．次の例では同じ絶対パスで入出力を参照できるものとする．実際のコンテナでは D は /out/stage72，DATA は /out/dataset71/dataset，OLD は /out/n66-frozen，NEW は /build/release/workflow-smv であった．

~~~bash
set -eu
export PYTHONDONTWRITEBYTECODE=1
A=experiments/provenance/v72
DATA="$PWD/outputs/provenance-v71/dataset"
D=$(mktemp -d)
: "${OLD:?absolute path to the frozen binary}"
: "${NEW:?absolute path to the new binary}"
: "${CACHE:?absolute path to the additional JSON cache}"
python3 "$A/scenario.py" "$DATA" "$CACHE" "$D/scenarios.json"
for name in old new; do
    options=()
    bin="$OLD"
    if test "$name" = new; then
        bin="$NEW"
        options=(--scenarios "$D/scenarios.json")
    fi
    for mode in '' --audit; do
        python3 "$A/run.py" "$bin" "$DATA" "$D/$name" "${options[@]}" $mode
    done
    python3 "$A/audit.py" "$DATA" "$D/$name" "$D/$name.json"
done
python3 "$A/compare.py" "$DATA" "$D"
~~~

実行した場所に依存する絶対パスは対応表に残る．再実行時は trials 内の対応表ハッシュなどが変わり得る．結果を照合するときは old.json と new.json の binary・trials 以外の各項目と comparison.json 全体を比較する．--audit は同じ実行ディレクトリの入力・オプション・生成物・ログを再集計する．

通常設定は各版1,000件，Composite追加は各版80件，さらに新版だけmatrix条件付き試行1件を記録した．各プロセスの仮想メモリ上限は12 GiB．同時8入力．コンパイルに個別の時間制限は設定せず，NuSMVでの読込み・階層展開は各120秒までとした．終了マーカーと変数数の出力を要求し，タイムアウトや異常を不達に含めない．
