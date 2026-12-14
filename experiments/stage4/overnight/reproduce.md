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
|深さ128の取得時点の記録|depth-report|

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

## 4．長時間の比較を途中で読み取る

[深さ128の計画](deep.md)に[設定別の比較](paired-depth.md)を追加した．同じ4模型を使用する．`deep.tgz` が COIありのdual forward，`paired-depth.tgz` が残り3設定．次は既存の2実験を読み取るだけの例である．再実行した場合は `snapshot_depth.py` の2個のディレクトリ名を新しいものに合わせる．

~~~sh
w=outputs/overnight-5cd0c19-20261214T1422Z
d=$(mktemp -d)
ssh Olab-XEON "cd $base && python3 -" < "$n/snapshot_depth.py" > "$d/depth.tgz"
mkdir "$d/raw"
tar xzf "$d/depth.tgz" -C "$d/raw"
python3 "$n/report_depth.py" "$w" "$d/raw" "$d/state.csv"
~~~

`running` は取得直前90秒以内に試料が届き，終了記録がまだなかったことを表す．最後にログに出た未証明の深さは，現在探索している深さとは限らない．完了分には照会名，SMV，実行指示，出力，終了状態，初期非空の検査を適用する．比較用の1・2・4時間欄はそれぞれの経過時間を過ぎた実行に限り，境界の20秒以内かつ境界以前の最後の累積ピークを採る．時間が短いものは空欄にする．

### 今回の資源調整

2026年12月15日06時36分13秒（日本時間）にXeonの利用可能メモリは約14 GiB，空きスワップは約17 MiBになった．追加比較のコンテナにCPU合計0.5コア相当の上限を一時設定した．06時37分から，この2個の試行用コンテナに限り，30秒ごとに利用可能メモリを見てCPU割当てを調整する．同時に起動した検査数と，各プロセスの12時間の実時間上限は変更していない．

|利用可能メモリ|追加比較のコンテナ|先行4条件のコンテナ|
|---|---:|---:|
|32 GiB以上|解除|解除|
|25 GiB以上32 GiB未満|3|解除|
|19 GiB以上25 GiB未満|1.5|解除|
|12 GiB以上19 GiB未満|0.5|解除|
|8 GiB以上12 GiB未満|0.12|1|
|8 GiB未満|0.06|0.12|

表の値はコンテナ全体で使えるコア数相当．メモリが戻れば再び増やす．CPU割当ての変更はメモリを直ちに解放せず，枯渇の防止を保証しない．終了したコンテナは設定を解除して監視対象から外す．手動で割当てを変更した場合も該当コンテナの監視を終了する．今回の一時処理は両方が終了するか，遅くとも同日13時45分の終了判定で停止する．Xeonの実験領域の `night-depth-monitor/monitor.log` に変更を記録する．この調整を始めた時点で全設定の4時間比較区間は終了していた．調整後の所要時間は無制限で並列に動かしたときの所要時間とは区別する．
