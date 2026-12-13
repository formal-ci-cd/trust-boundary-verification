# 同名ファイルの中継を検査する

[評価と解釈](../../../docs/transfer-evaluation.md) ／ [実行前の計画](plan.md) ／ [期待値](expected.json) ／ [各条件の回答](results/models.json) ／ [ローカルの操作記録](results/local.json) ／ [集計と反例の状態番号](results/audit.json)

## 再現

リポジトリのルートから，新しい出力先を指定する．

~~~bash
out="$(mktemp -d)/check"
bash experiments/stage4/transfer/repro.sh "$out"
python3 -B experiments/stage4/transfer/controls.py "$out"
~~~

前提はGit履歴，Rust，Cargoの依存キャッシュ，Python 3.10以上，Ruby標準のYAMLとJSON，PATH上のNuSMV 2.7.0．[repro.sh](repro.sh) は `55a3dba` の計画・生成器・入力ハッシュ・期待との同一性を検査し，`ef48c48` のRustを別領域でオフラインビルドする．変換とNuSMVは逐次，各条件でそれぞれ上限60秒．実サービス，workflow内のコマンド，静的解析ツールは起動しない．

1. [fixtures.py](fixtures.py) が20条件のYAMLとシナリオを生成し，[入力50件のハッシュ](inputs.json)を確認する．
2. [measure.py](measure.py) が各条件につき12項目と補助2式を照会する．`models/<条件>/` にSMV，map，照会，コマンド列，標準出力と標準エラーを残す．`seed` は同一Cache versionの充足，`joint` は同一実行での順序付きの証人を調べる．照会は `AG !(条件)` の反例を求め，偽なら到達とする．
3. [local.py](local.py) は入力を読み，個別の作業領域でファイルを操作する．ZIPとTARの書込み・展開・読取りごとにSHA-256を記録する．
4. [audit.py](audit.py) は生ログの回答と照会列，SMV・照会のハッシュを再照合する．`LEFT_joint` の区間にある差分形式の反例から状態を復元し，両ファイルについて初回復元，第二の保存物，最終復元，読取りのバイト列をローカル記録と照合する．`traces.*.origins` はa，bそれぞれについて①②⑤⑥の順．`timeline` はこの実行に限った状態番号．最後にシェルが3ファイルを保存済み結果とバイト比較する．
5. [controls.py](controls.py) は旧版で追跡するYAMLとの重複と，コンパイラの適用範囲表示を確認する．終了マーカー欠落，型エラー，遷移全域性の確認欠落，初期状態の欠落，読取りハッシュの改変をメモリ上で個別に与え，採用されないことを検査する．

元の手元の生ログは `outputs/transfer-ef48c48/` にあり，Gitには再生成用コードと結果JSONを収録した．コンパイラ自身の主命題の成否を採点した実験ではない．評価対象の6列は[計画](plan.md)で定義した．

## 追加比較と成功条件の検査

~~~bash
bash experiments/stage4/transfer/scan.sh "$(mktemp -d)/scan"
bash experiments/stage4/transfer/invariants.sh "$(mktemp -d)/prefix"
~~~

1. [静的解析](comparison-plan.md)は[既存ツール配置](../README.md)とローカルのDockerイメージが必要．CodeQLをネットワークなしで動かし，zizmorはオフライン実行する．手元の生ログを再利用する場合は `scan.sh` の第2引数に `outputs/transfer-ef48c48/scanning/codeql` を指定する．その場合も入力・規則・終了状態を照合し，zizmorを実行する．[規則と行範囲](results/scans.json)．
2. [成功条件での追加検査](invariant-plan.md)は `2ccda78` をオフラインでビルドし，初回と同じSMVであることを照合する．NuSMVは最大2本並行．[結果](results/invariants.json)の各時点のキーは前提の到達，`diff_` は前提を満たす反例の到達，`control` は誤った予測への反例の到達を表す．
