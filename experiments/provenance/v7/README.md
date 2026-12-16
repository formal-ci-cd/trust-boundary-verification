# 公式Cacheのサブアクションを固定SHAで参照する場合

第6回で確認用を開いた後の改善．同じリポジトリの本体が登録されていても，save と restore の入出力と実装は別に照合する．[計画](plan.md)に挙げた4リビジョンについて，登録済みの同じサブアクションのv4と比較した．8件の完全長のSHA参照を追加した．配布ファイル，Nodeランタイム，依存関係まで含む実行時の同値は主張しない．

|条件|第6回基準版|追加後|
|---|---:|---:|
|48小例で対応するv4と同じSMVかつ期待一致|0（48未対応）|48|
|確認用500件の直接記述した保存位置|290/399|292/399|
|同じく取得位置|212/270|214/270|
|取得位置をstepのエイリアスも含めて集計|220/296|240/296|

[変化した入力](changes.json)は開発用0件，確認用2件．[エイリアスの展開](expanded.json)を含めた増加分20箇所のうち18箇所は1つのYAMLから生じた．[変化した模型を実行した結果](split-results.json)では，2件とも読込みに成功，保存候補が新たにできた1件を含む2件で保存元の成功を確認し，1件で保存例が得られた．受信候補のあった1件で順序と受信例を確認した．

## 再検査

B0はb699429，B1はa7f18a9のworkflow-smv，Vは第6回の出力，Uは第4回の公式ソースのオフライン照合用ディレクトリ．[版照合の実装](contracts.py)はダウンロードを行わない．

```sh
set -eu
P=experiments/provenance/v7
D=$(mktemp -d)
python3 "$P/contracts.py" "$D/inputs" "$U"
python3 "$P/split_check.py" "$B0" "$D/inputs/index.json" "$D/before"
python3 "$P/split_check.py" "$B1" "$D/inputs/index.json" "$D/after"
mkdir "$D/rollout"
python3 "$P/../v6/cohorts.py" "$B1" "$V" "$D/rollout/bench" full
cp -R "$V/holdout" "$D/rollout/holdout"
python3 "$P/delta.py" "$V" "$D/rollout" "$D/split-delta"
python3 "$P/../v6/aliases.py" "$B1" "$D/rollout" "$D/expanded"
for kind in load save object; do
  python3 "$P/../v6/run_batch.py" "$D/split-delta/confirm/$kind" --timeout 1800
done
python3 "$P/result.py" "$D"
```

### 変更後の保存候補を追った結果

新たに保存候補ができた1件では，初回の深さ16で結論が出なかった．[深さ128の追加照会](longer.json)は9,908.828秒後に終了コード137で終わった．12 GiBの制限に対し，観測したプロセスのVmHWMは12,560,372 KiB．強制終了の原因をこの記録だけから確定しない．この照会は未確定のまま残した．[第12回の再検査](../v12/README.md)で4本の619遷移の証跡を得て，元の模型でも全て再生できたので，その1件の保存は到達に分類した．619が最短であるとは判定していない．
