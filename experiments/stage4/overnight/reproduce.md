# 再現手順

この検査では，RustコンパイラにYAMLのファイル名を渡し，モデル検査器には生成したSMVを渡す．YAML内のコマンド，GitHub上のworkflow，Action本体は実行しない．

## 1．ソースだけで確認できる範囲

リポジトリのルートで実行する．Rust依存物が手元にあり，NuSMV 2.7.0がPATHにある環境を想定した．

~~~sh
n=experiments/stage4/overnight
a=experiments/stage4/assurance
e=experiments/public-cases/registry/evaluation
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$n:$e:$a"
cargo build --locked --offline
cargo test --offline --locked --workspace
cargo fmt --all -- --check
cargo clippy --locked --offline --workspace --all-targets -- -D warnings
python3 "$n/test_overnight.py"
scratch=$(mktemp -d)
python3 "$n/conditions.py" "$scratch/registered.json"
cmp "$scratch/registered.json" "$n/registered.json"
python3 "$n/oracle.py" "$scratch/shell.json"
python3 "$n/cache_controls.py" "$scratch/cache-plan.json"
python3 "$n/cache_trials.py" build target/debug/workflow-smv "$scratch/cache-plan.json" "$scratch/cache-x"
~~~

`test_overnight.py` は短い合成式で，追加がDEFINEだけであること，照会を省略しないこと，postの位置，ログ切断などを調べる．Rustの回帰テストにはNuSMVを使用する．Cache入力の構築は合成対照だけで完結する．

## 2．手元に保存したログの再集計

~~~sh
bash experiments/stage4/overnight/recheck.sh
~~~

作業領域は `outputs/overnight-5cd0c19-20261214T1422Z`．追加で `outputs/assurance-5eecbcd`，`outputs/xeon-recheck-20261214T1420Z`，`outputs/registry-eval-f8bd432/packet` を参照する．これらのログと入力一式はGitに含めていない．既存ログは変更せず，新しい一時領域で表を作り直し，results以下の原本と照合する．表には実測時間や生ログのSHAも含まれるので，別マシンでの再実行にバイト一致は要求しない．

今回の入力は次のとおり．

|対象|作業領域内の参照先|
|---|---|
|成果物の命令列|shell.json，sh0-raw，sh1-raw|
|既存の対照|legacy，gridfinal-raw，gridfinal-models.tgz，predictions.json，public-results-raw|
|7ファイルの感度検査|sensitivity，s1-results-raw，proof1，proof1-results-raw|
|補助条件の選択|auto2，auto-results-raw，auto3，expanded-results-raw|
|別の合成Cache入力|cache-plan.json，cache-x，cache-results-raw，post-x，post-results-raw|
|先行する長時間検査|context-final-raw，bdd-final-raw，retry-final-raw|

## 3．XEONで個別に追試する場合

[前回と同じ実行環境](../assurance/reproduce.md)の専用領域，固定したNuSMVとDockerイメージが必要．端末側で以下の変数を用いる．`launch.sh` は既存実験のLinux用補助プログラムとsolverを読取り専用で参照する．Shellの対照はRustを同梱しオフラインでビルドする．コンテナ起動後はネットワークを無効化している．各プログラムは入力の準備と実行を分離する．

~~~sh
old=outputs/assurance-5eecbcd
bin=target/debug/workflow-smv
w=$scratch
python3 "$n/sensitivity.py" build "$bin" "$old/full-context" "$w/sensitivity"
python3 "$n/package.py" "$w/sensitivity" "$w/s1.tgz"
python3 "$n/deep.py" prepare "$w/sensitivity" "$w/deep.tgz"
python3 "$n/paired_depth.py" pack "$w" "$w/paired-depth.tgz"
python3 "$n/automatic.py" prepare "$old" "$w" "$w/auto2"
python3 "$n/expanded.py" "$old" "$w" "$w/auto3"
python3 "$n/cache_trials.py" pack "$w/cache-x" "$w/cache-x.tgz"
python3 "$n/post.py" "$w" "$w/post-x"
for pair in 5cd0c19:shell0 7a3260a:shell1; do
    tag=${pair#*:}
    mkdir "$w/$tag-src"
    git archive "${pair%:*}" Cargo.toml Cargo.lock src assets | tar -x -C "$w/$tag-src"
    python3 "$n/shell_checks.py" pack "$w/$tag-src" "$w/shell.json" "$w/$tag.tgz"
done
~~~

個々のアーカイブを一つずつ新規のディレクトリで起動する例．`s1` 終了後は，回収した `s1-results-raw` で `python3 "$n/strength.py" "$w" "$w/proof1"` を実行すると，未決用の `proof1.tgz` ができる．

~~~sh
batch="replay-$(date -u +%Y%m%dT%H%M%SZ)"
base=tbv-xeon-20261213-e9398d5/run01
ssh Olab-XEON "set -eu; cd $base; umask 077; mkdir $batch; cd $batch; tar xzf -; bash source/launch.sh" < "$w/s1.tgz"
ssh Olab-XEON "docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' tbv-run01-$batch"
~~~

終了を確認してから回収する．`sh0-raw`，`sh1-raw` 用はSMV自体の比較を行うため，次の例から `--exclude='*.smv'` を外す．

~~~sh
mkdir "$w/s1-results-raw"
ssh Olab-XEON "cd $base/$batch/data/run && test -s end.json && tar czf - --exclude='*.smv' ." > "$w/s1-results.tgz"
tar xzf "$w/s1-results.tgz" -C "$w/s1-results-raw"
~~~

検証用のスクリプトは各バッチの終了を確認後，対応する `-raw` ディレクトリと照会・SMVから結果を作る．照合順は `recheck.sh` に記載した．モデル生成時の環境差がある場合は，探索より先に入力，コンパイラ，SMVのハッシュを確認する．
