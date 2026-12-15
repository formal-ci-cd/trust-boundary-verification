# 再現手順

リポジトリ直下から実行する．測定時の変換器と合成評価器は `c5c98d2`，同じ版のソースを含む本ディレクトリの追加スクリプトは後続の版にある．NuSMV 2.7.0，Rustの依存キャッシュ，Python 3.10以上が必要．既存の出力先は再利用しない．テスト用のYAMLとShellはデータであり，実行しない．

## 合成例

~~~bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
P=experiments/provenance
D=$(mktemp -d)
echo "$D"
export CARGO_TARGET_DIR="$D/target"
cargo build --locked --offline
B="$CARGO_TARGET_DIR/debug/workflow-smv"
cargo fmt --all -- --check
cargo clippy --offline --locked --all-targets -- -D warnings
cargo test --offline --locked --workspace
python3 "$P/test_evaluation.py"
python3 "$P/levels.py" "$B" "$D/levels4"
python3 "$P/crosscheck.py" "$D/levels4" "$D/cross2"
python3 "$P/selection.py" "$B" "$D/twins1"
~~~

`levels.py` は [baseline.json](baseline.json) にある48組の入力名とハッシュ，観測追加前のSMVハッシュを検査する．次に観測追加後から観測変数自身の宣言と更新だけを除去し，元のモデルと比較する．それ以外の式が追加変数を参照すれば不一致になる．変更後に基準を更新する場合は旧結果との比較を残す．

NuSMVへの照会は元のSMVのコピーにDEFINEを足したprobes.smvに対して行う．BDDは初期集合と全域性，照会の印，式と回答を照合し，AG !Pが偽のときにPへの到達とする．SATは同じモデルの単一状態述語だけを再検査する．未決は一致に数えない．

### XEON側での照合

ネットワークを切った既存のLinuxコンテナ内で上記の合成例と同じコマンドを実行した．使用イメージは `sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48`，Rust 1.91.1，別途マウントしたNuSMV 2.7.0 Linux版．ソースを読取り専用でマウントし，作業ディレクトリだけに書き込む．以下の `X` は空の実験用ディレクトリ．

~~~bash
export PYTHONDONTWRITEBYTECODE=1
P=experiments/provenance
X=$(mktemp -d)
export CARGO_TARGET_DIR="$X/target"
cargo build --locked --offline
B="$CARGO_TARGET_DIR/debug/workflow-smv"
python3 "$P/levels.py" "$B" "$X/levels"
python3 "$P/crosscheck.py" "$X/levels" "$X/sat"
python3 "$P/paired.py" "$X/levels" "$X/timing"
tar czf "$X/xeon-json.tar.gz" -C "$X" levels/results.json sat/sat.json
~~~

計測終了後，`xeon-json.tar.gz` をローカルの `$D/` に，`timing/timings.json` を `$D/xeon-timings.json` にコピーする．ログのバイト一致は要求せず，照会ごとの真偽と入力・モデル・対応表を比較する．

## 既存ツールとの合成対照

既存実験の [配置とツール](../stage4/holdout/README.md) を使う．既定の17規則，拡張27規則とzizmor regularの合成例を比較する．マウント対象は生成済み合成例だけに限定する．

~~~bash
python3 "$P/tools_comparison.py" prepare "$D/levels4" "$D/tools"
python3 "$P/tools_comparison.py" zizmor "$D/levels4" "$D/tools"
docker run --rm --network=none --pull=never --memory=4g --cpus=2 --platform linux/arm64 \
  -v "$PWD/.tools:/opt/tools:ro" -v "$D/tools/inputs:/inputs:ro" \
  -v "$PWD/experiments/stage4/holdout/codeql.sh:/codeql.sh:ro" \
  -v "$D/tools/codeql:/results" \
  debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
python3 "$P/tools_comparison.py" collect "$D/levels4" "$D/tools"
~~~

## 一般標本

Guillaume Cardoen, [A dataset of GitHub Actions workflow histories](https://doi.org/10.5281/zenodo.20340547)，2026年5月更新，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)．履歴の選択，ハッシュ化と集計を行った．元の著者情報やYAML本文はリポジトリに含めない．配布物の `workflows.csv.gz` と `workflows.tar.gz` を `$D/archive` に置く．二重圧縮時は外側のgzipだけを外し，配布元のダイジェストと照合する．

~~~bash
python3 "$P/sample.py" select "$D/archive"
python3 "$P/sample.py" unpack "$D/archive"
python3 "$P/structure.py" "$B" "$D/archive" "$D/cohort" \
  --previous outputs/public-policy-2026-12-03/sample-dataset/snapshots.jsonl
~~~

前回標本がない場合は `--previous` 以下を省くと重複数のみ未集計になる．抽出した `inputs` と `selection.json` をLinux側の `$X/archive` に移し，同じコンテナで下記を実行する．第三者入力ではNuSMVの構文読込みと階層展開までとし，実際のCI操作や個別の性質照会は行わない．

~~~bash
python3 "$P/structure.py" "$B" "$X/archive" "$X/loaded" --check-syntax
~~~

`$X/loaded` をローカルの `$D/loaded` に移し，ローカルで `python3 "$P/audit.py" "$D" "$D/reviewed"` を実行する．ローカルの初回測定は `ac69fd3` のstructure.pyを使用した．後続版の追加列と経過時間を除き，各入力の照合条件は同じである．合成例の回答と実験条件を照合し，実測時間や環境ごとの実行物ハッシュは再実行で変わり得る．
