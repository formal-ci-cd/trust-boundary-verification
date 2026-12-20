# 参照資料を含む標本の使い方

Gitに含めたのはコード，集計表，ハッシュ，説明である．原本を含むアーカイブは研究用の手元のコピーとXEONに置き，Gitへ追加していない．可変参照を再度ダウンロードする場合には別の標本として記録する．

## 集計と個別入力

リポジトリのルートから実行する．Python 3.12で確認した．公開集計の検査と個別入力の書出しには標準ライブラリだけを使う．書出し先はまだ存在しないパスを指定する．

~~~sh
V=experiments/provenance/v71
P=outputs/provenance-v71
python3 "$V/verify.py"
python3 "$V/verify.py" --dataset "$P/dataset"
python3 "$V/case_files.py" "$P/dataset" dev-388 "$P/example-388"
~~~

アーカイブだけを持っている場合は，新規パスを指定して `python3 "$V/verify.py" --extract "$P/dataset.tar.gz" --dataset "$P/dataset"` を使う．配布時のファイルの総数はマニフェスト自身を除く6,039ファイルである．

- `dataset/index.csv` は1入力1行．keyの dev と confirm が元の2群．direct，via_workflow，via_composite はそれぞれの場所で対象Actionを見つけたかを独立に記録する．列をそのまま足さない．
- `dataset/roots.json` と `baseline/base/<key>/input.yml` は選定した主入力の座標と元のバイト列．
- `dataset/resolved.json` は入力ごとの依存関係．nodesの0番が主入力，edgesが参照元・参照先の番号と定義中の場所を示す．失敗の場合はstatusを記録し，成功扱いにしない．各原本の本文は `blobs/<sha256>` に保存した．
- `resolved-support.json` に補助ファイル候補，`workflows.json` に再利用Workflowのみのグラフ，`refs/` と `requests/` に取得時刻つきの固定記録がある．
- `cases.json` は各条件の入力別の結果．同じ投入内容の再利用先はreuseに記載する．本実験ではスクリプト本文やComposite定義を変換器に直接渡さず，依存資料として収集した．

## ネットワーク取得をせずに再検査する

PyYAML（libyaml対応）とrequestsを使用する．下の1行目は疑似的な入力で循環，取得不能，同名タグとブランチ，パスやハッシュの不整合などを調べる．2行目は固定記録を参照し，ネットワーク取得を禁止した状態で依存関係と補助ファイル候補を再構成する．

~~~sh
python3 "$V/test_dataset.py"
python3 "$V/package.py" "$P/dataset"
~~~

変換・階層展開を再現するときは，ネットワークを無効にした専用環境で，入力を読取り専用でマウントする．当時の実行物のSHA-256は[comparison.json](comparison.json)に記録され，違う実行物の投入を拒否する．当時のコンパイラは第69回，NuSMVは2.7.0．末尾の再集計はホストのPython環境でも実行可能．

~~~sh
V=experiments/provenance/v71
D=/data
B=/bin/workflow-smv
for flag in '' --audit; do
    python3 "$V/convert.py" "$B" "$D" "$D/baseline" /build/paired $flag
done
cmp "$D/cases.json" /build/paired/cases.json
cmp "$D/summary.json" /build/paired/summary.json
python3 "$V/metrics.py" "$D" "$D/baseline" /build/paired /build/metrics.json
cmp "$D/metrics-final.json" /build/metrics.json
~~~

上記の `/data` は展開済みdatasetのルート．対応表は再利用Workflowの絶対パスを含むため，バイト単位の照合には生成先を `/build/paired` に揃える．コンパイラの経過時間では打ち切らず，階層展開の上限は120秒，プロセスごとの仮想アドレス空間は12 GiB．主入力の判定を変えるフラグは第16回と揃えた．取得した外部の原本は `--workflow-source` で渡し，原文の書換えは行わなかった．

## 新しい時点で収集し直す場合

次のコマンドは補助資料を新しく取得する．主入力の選定ファイル2本は，元の出力群のディレクトリ構成で必要になる．GitHubの公開情報だけを読み，実Workflow・Action・入力由来のシェルコマンドは起動しない．ルートの特定には元の公開履歴の `workflows.csv.gz` を使用する．

~~~sh
mkdir "$NEW"
python3 "$V/roots.py" "$HISTORY_GZ" "$OLD_OUTPUTS" "$OLD_BASE" "$NEW/roots.json"
python3 "$V/graph.py" "$NEW" "$OLD_BASE" "$NEW/workflows.json"
python3 "$V/graph.py" "$NEW" "$OLD_BASE" "$NEW/resolved.json" --full
python3 "$V/support.py" "$NEW"
~~~

`OLD_BASE` の中身は今回の `dataset/baseline` と同じ構成．`OLD_OUTPUTS` には dev.json を provenance-study-v1/selection.json，confirm.json を provenance-v6/holdout/selection.json として置く．前節の変換手順でstoreにNEW，baselineにOLD_BASE，出力にNEW/build/pairedを使う．集計後は以下で別アーカイブを作る．

~~~sh
python3 "$V/metrics.py" "$NEW" "$OLD_BASE" "$NEW/build/paired" "$NEW/metrics-final.json"
python3 "$V/package.py" "$NEW/dataset" --create "$NEW" "$OLD_BASE" "$OLD_OUTPUTS" --archive "$NEW/dataset.tar.gz"
~~~

収集の上限は入力ごとに深さ16，512ノード．今回その上限による欠落はない．原本の大きさの上限は4 MiB，補助資料のみ16 MiBまで再試行．相対パスの解決でトークンの展開や外部コマンドの解析を必要とする場合は候補の確定を保留する．タグとブランチが同名ならタグを優先する．取得失敗も保存するので，再取得する場合は必ず別の作業場所を使用する．

初回収集では単純な相対パスで探索した後に，定義元参照・指定したcheckout先・一部のサブモジュール・Dockerfileのみの構成を追加した．探索途中のリクエストも記録に残る．採用結果はresolved.jsonとresolved-support.jsonに対応するものだけである．
