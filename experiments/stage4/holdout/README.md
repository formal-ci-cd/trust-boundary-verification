# ③・④　異なる保存先を中継する経路の評価

[研究上の結論](../../../docs/relay-evaluation.md) ／ [事前計画](plan.md) ／ [9項目の期待](expected.json) ／ [再集計](results/audit.json)

対象実装 `97f6de9`．先に `3744a3a` で生成器，入力SHA-256，計画，期待を固定した．検証器は変更していない．このディレクトリの「再現成功」は**不一致と未決も含めて同じ結果を得た**ことを指す．

## 修正後の回帰検査

リポジトリ直下で実行する．Git履歴，RustとCargoの依存キャッシュ，Python 3.10以上，PATH上のNuSMV 2.7.0を使う．

~~~bash
bash experiments/stage4/holdout/regression.sh "$(mktemp -d)/check"
~~~

[regression.sh](regression.sh) は修正前 `9b64195` と修正後 `56e05e1` を別々にビルドする．[regression.py](regression.py) が旧照会と新照会で各版を検査し，生ログと模型・照会のハッシュ，初回回答，変更された模型，未実行stepの影響を照合する．最後に [regression.json](regression.json) との完全一致を要求する．`matrix` は4通りの集計，`physical` は保存済みのローカル記録との比較，`fixed` は修正後の回答，`controls` は追加検査．CodeQL・zizmor・実workflowは起動しない．

## 初回評価の再現

`repro.sh` では `check.py --legacy` を使い，③④の位置だけを指定した元の照会を維持する．

リポジトリ直下から実行する．出力先はまだ存在しないディレクトリを指定する．実workflowとYAML内のコマンドは実行しない．

~~~bash
bash experiments/stage4/holdout/repro.sh "$(mktemp -d)/check"
~~~

Python 3.10以上，RubyのYAML・JSON標準ライブラリ，Git履歴，RustとCargoの依存キャッシュ，PATH上のNuSMV 2.7.0，[既存のツール配置](../README.md)を使用．手元ではPython 3.14.7，Ruby 2.6.10，zizmor 1.33.1，CodeQL 2.27.6とActions 0.6.41．CodeQLだけDockerを使い，固定したlinux/arm64イメージ，ネットワークなし，読取り専用入力で解析．NuSMVは逐次実行．SMVの変換・照会はそれぞれ60秒，CodeQLのDB作成・解析は工程ごと180秒の上限．

同じCodeQL生ログがある場合は，次の短縮手順で解析済みのファイルのハッシュ，規則数，成功状態，対象ファイル数，SARIFを再検査できる．CodeQLは再起動せず，Rustの再ビルド，NuSMV，ローカル再現，zizmor，集計を再実行する．

~~~bash
bash experiments/stage4/holdout/repro.sh "$(mktemp -d)/check" outputs/rq23-97f6de9/codeql
~~~

## 根拠を追う手順

1. [inputs.py](inputs.py) は16条件を出力して [inputs.json](inputs.json) の40ファイルと照合する．acは2 YAMLと条件JSON，caは1 YAMLと条件JSON．splitは同系列のpassと同じ入力で，照会時の条件だけ異なる．
2. [check.py](check.py) は9式と補助5式を発行．[元の結果](results/models.json)の `actual` は計画順の到達性．`models/<条件>/queries.json` に式，`probe.out` に回答と反例，`probe.err` に診断を保存．`AG !(Q)` が偽ならQに到達可能．初期状態，遷移全域性，終了状態，マーカー，型，回答数は[共通処理](../run.py)で確認．1式でも欠ければその一組を未決とする．
3. [diagnose.py](diagnose.py) は再生成時の取消・先行失敗，別ファイル生成時の未実行参照を事後に切り分ける．[追加検査](results/diagnosis.json)は本集計に加えない．試行中，digestの遷移入力をCTLで直接参照する式をNuSMVが拒否した．この試行を採らず，状態変数のstep結果と反例の遷移入力を区別した．
4. [local.py](local.py) は固定入力に対し，別々の一時領域で実際にファイルを書き，ZIPとTARの各1ファイルを作成して別領域へ読み出す．[記録](results/local.json)の `previous` は書込み直前のSHA-256．キーとversionの照合，stepの実行可否は簡略化した入力条件．Actionsやサービスのエミュレータではない．
5. [codeql.sh](codeql.sh) と [compare.py](compare.py) は14組のYAMLで静的解析し，[全指摘の規則と位置](results/scans.json)を保存．`locations` は主位置，関連位置，codeFlows内を再帰的に集めたファイルと開始・終了行．同じ位置の重複を警告数に足さない．1 resultの範囲に両方の対象行が入る場合を `both` とする．[audit.py](audit.py) が生ログを再読し，初回の9項目，補助照会，ローカル記録，集計結果を照合する．

## 保存済み実例の別集計

TanStackは今回の未使用入力に含めない．検証済みの旧実験一式がローカルにある場合，次の手順で旧SMVと入力のハッシュ，版ごとの回答，既存ツールのSARIFから比較表を再構成できる．今回行ったのはこの再集計である．

~~~bash
set -eu
e=experiments/stage4/composite
d=$(mktemp -d)
k="$PWD/outputs/composite-recheck-9f5fe5d"
ln -s "$k/final/inputs" "$d/inputs"
ln -s "$k/scanner" "$d/scanner"
python3 -B "$e/compare.py" "$d" "$k/final"
cmp "$d/comparison.json" "$e/comparison.json"
~~~
