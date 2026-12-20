# 第73回の再現手順

## 1．合成例

Rust 1.91，NuSMV 2.7.0，Python 3.11で確認する．依存パッケージを用意し，NuSMVをPATHに入れる．

~~~sh
cargo test --locked --offline --test regression directory_query
cargo test --locked --offline --workspace -- --test-threads=14
cargo fmt --all -- --check
cargo clippy --locked --offline --workspace --all-targets -- -D warnings
cargo build --release --locked --offline
~~~

[試験](../../../tests/regression/path_inputs.rs)の QUERY が最小の入力例．パスが空である可能性，skip・失敗，異なる照会，後続stepでの更新を含めた．各到達判定は条件を満たす初期値が一つでも存在するかを AG !条件 の反例で調べた．受信側にも照会を置いた試験では，両側の結果が有効な場合に受信できる経路があり，片方でも欠ける経路で受信できないことを確認した．異なるCacheキーの対照では受信候補が作られない．

~~~sh
workflow-smv compile ./input.yml --output normal.smv
workflow-smv compile ./input.yml --abstract-cache-dirs --output conditional.smv
~~~

出力の対応表で cache-directory-query，DirectoryQuery，SMVの cache_directory_available_j… と path_ready_j… を確認する．オプションを省略するとこの仮定を使用しない．原本のコマンドを起動しない．

## 2．固定標本

[第72回](../v72/reproduce.md)の環境と同じ絶対パスで実行する．公開原本を収めた第71回のデータセットと，第72回の new ディレクトリが必要．前回の results.json のハッシュを固定しており，別のマウント位置で再生成した対応表では停止する．次の例はXEONの実験用コンテナ内で，未使用の出力先を用いる．入力を外部に送信しない．

~~~bash
set -eu
export PYTHONDONTWRITEBYTECODE=1
A=experiments/provenance/v73
D=/out/stage73/replay
DATA=/out/dataset71/dataset
B=/build/release/workflow-smv
mkdir "$D"
for name in static query; do
    flags=()
    if test "$name" = query; then flags=(--abstract-cache-dirs); fi
    for mode in '' --audit; do
        python3 "$A/run_paths.py" "$B" "$DATA" "$D/$name" "${flags[@]}" $mode
    done
done
python3 "$A/measure.py" "$DATA" /out/stage72/new "$D"
~~~

入力，オプション，生成物，ログの照合には --audit を用いる．各設定1,000件と追加のComposite 80件を個別に試行する．上限は同時8入力，仮想メモリ12 GiB/プロセス，NuSMVの読込みと階層展開は各120秒．公開標本でのCTLによる安全性検査は含めない．

## 3．位置の分類

PyYAMLのCBaseLoaderが利用できるホストで，前の手順と同じ内容をマウントしたディレクトリを指定する．

~~~sh
python3 experiments/provenance/v73/classify.py "$DATA" "$D"
~~~

主入力キーとグラフの辺番号で照合した95行の positions.csv と，分類結果 classification.json を得る．一つの入力に複数の操作があり得る．同じ位置に複数の式がある場合は，ディレクトリ問い合わせ，join，steps，needs，env，inputs，github，matrix の順で最初のものに割り当てる．式のないものはドライブ指定・親参照・その他に分ける．実行時の失敗原因を一意に特定したという意味はない．

公開集計の照合対象は summary.json の totals，positions，grades，changes，inputs と classification.json の各項目．異なる出力先で再生成した場合，対応表に入る絶対パスが変わるため，新しい試行のファイルハッシュは別になる．

実験時の保存先はXEONの ~/tbv-v42-355564a/run/stage73/result/ である．前段の試行はその親に残した．リポジトリの outputs/provenance-v73/ に位置表・試行台帳・試験ログを保存し，個別記録はGitに含めない．
