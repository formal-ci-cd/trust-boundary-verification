# BMC レーン再現スクリプト（2119832 世代）

- run_all.sh: 12 構成を compile → probe（CTLSPEC 除去 + INVARSPEC 7 性質）→ NuSMV -source zigzag k≤40（1 構成 timeout 600 s）。出力は outputs/rust/ours-bmc-2119832/ へ。実行: `docker compose run --rm -T --no-deps dev bash /repo/benchmarks/bmc_lane/run_all.sh`
- collect.py: probe ログから判定・k 値・割り当て警告を抽出（JSON）。compare.py: baseline-old.jsonl（8321fa5 世代）との比較表。
- 結果の要点（2026-11-27 実測）: 12 構成すべて判定・k 値とも旧世代から不変。割り当て警告 0 件。k=120 リトライは別環境（outputs/rust/k120-2119832/README.md）で決着せず。
