# 旧評価の自動比較表（2026-11-27〜28）

> 以下は2026-11-27〜28当時の記録です．当時の実行場所・実装版の記述も含みます．現行200件の評価は[評価](../evaluation.md)を参照してください．旧手順の原本は[archive](../archive/2026-12-03-documents.tar.gz)に保存しています．

> 注: 本検証器列は保存済みの結果を集計した。CTL 600 秒レーン（`outputs/rust/ours-head/`）の未決分には BMC の結果（`outputs/rust/unity-bmc/` 等）を併記した。corpus 12 構成は 2119832 世代 BMC レーンで再計測し判定・反例 k 値とも完全一致（`outputs/rust/ours-bmc-2119832/compare-table.md`）。JSON 自体の来歴（バイナリ・モデル・入力のハッシュ）は 2026-11-28 以降の新規実行から記録（`benchmarks/run_ours.sh` の provenance）。旧19件のモデルハッシュはすべて不明。Gitリビジョンは2件を同定し、残り17件は不明（`provenance_legacy.tsv`）。CTL 深掘りレーンは 2026-11-28 にクローズ（k 拡張・エンジン差の 4 試行すべて判定ゼロ、`outputs/rust/k120-2119832/README.md`）。リモート実行は退役済みで、以後 Mac Studio ローカルのみ。

> **未信頼な由来の不達を確認した追加検査**　`BASE-publish-alone`、`BASE-unity-mac`、`NEG-trusted-source`、`oss-analytics-agent`、`oss-unity-mac`、`oss-unity-windows` の6構成で、保存・転送・取得・利用に関する未信頼由来の6つの履歴変数がいずれも立たないことをNuSMV 2.7.0で確認した。各構成の保存済みモデルに、これらの履歴変数と関連する由来変数が常に偽という不変条件を置き、深さ3以下の帰納検査で6件すべてが `is true` だった。元の比較表の判定・件数は各測定時点の値で、ここに追加検査を記録する。通常の保存・取得の到達性や、実環境での安全性はこの不変条件の対象外。手順は [シード補題の評価記録](../archive/2026-12-03-documents.tar.gz)、保存済みモデルとログは `outputs/rust/seed-lemma/<id>.seedinv-v2.smv` と `<id>.prove-v2.log` を参照。
>
> **かつて未決だった結果と、cache-mode: write 再実測（2026-11-28 深夜）**　`oss-analytics-agent-full` の3性質、`POS-matrix-reroute` の2性質、`NEG-matrix-keymismatch` の1性質は、その時点のコーパスで構成別の帰納不変条件（key 鎖補題）による不達証明を得た（NuSMV 2.7.0、zigzag k≤5、判定 `is true`）。当時 `POS-matrix-reroute` の cache 脚は生成モデルの cache 書き込みゲートで発火せず、到達検出は artifact 経路の k=5 でなされていた。A2 裁定（2026-11-28）でこのゲートは GitHub の実挙動（`workflow_run` 起動では既定で cache が read-only）と一致すると確定し、reroute 構成は公式の回避宣言 `cache-mode: write` を加えたコーパスへ再生成した。再生成後の再実測（`outputs/rust/ours-bmc-v4bypass/`、同法）では `POS-matrix-reroute` の cache 脚が発火し、`privileged_untrusted_download` が k=9、`possible_privileged_untrusted_use` が k=10 で到達した。旧コーパス向けの不達証明は bypass 前のコーパスに対する記録として保持する。`NEG-matrix-keymismatch` 側は cache 保存が成立しても restore の候補が鍵不一致で静的に空になり、`privileged_untrusted_download` は単独の不変条件で深さ 1 に不達が証明された。`possible_privileged_untrusted_use` は補助束（entry `NEG-matrix-keymismatch-v4b`）で k≤5 に証明した。飽和モデル側で得た反例は、具体モデル側の到達を確定しない。証明の内訳は [検証範囲と限界](../archive/2026-12-03-documents.tar.gz) と `benchmarks/untrusted_seed/keychain/` を参照。

| 構成 | 本検証器 | Zizmor | CodeQL |
|---|---|---|---|
| BASE-publish-alone | with-unknown-coverage / 反例 1 | 検出なし | actions/missing-workflow-permissions×2 |
| NEG-reroute-keymismatch | CTL不決/BMC: 到達3・不達証明2 | 検出なし | actions/missing-workflow-permissions×1 |
| NEG-scope-pr-direct | CTL不決/BMC: 到達2・不達証明2 | 検出なし | actions/missing-workflow-permissions×1 |
| NEG-trusted-source | CTL不決/BMC: 到達1・不達証明2 | 検出なし | actions/missing-workflow-permissions×1 |
| POS-reroute-unity | CTL不決/BMC: 到達3・不達証明2 | 検出なし | actions/missing-workflow-permissions×1 |
| artifact-positive | with-unknown-coverage / 反例 1 | dangerous-triggers [High]×1; unpinned-uses [High]×3 | 検出なし |
| artifact-safe | with-unknown-coverage / 反例 0 | dangerous-triggers [High]×1; unpinned-uses [High]×1 | 検出なし |
| boundary-download-only | with-unknown-coverage / 反例 0 | dangerous-triggers [High]×1; unpinned-uses [High]×1 | 検出なし |
| boundary-full | with-unknown-coverage / 反例 1 | dangerous-triggers [High]×1; unpinned-uses [High]×2 | 検出なし |
| cache-positive | with-unknown-coverage / 反例 4 | dangerous-triggers [High]×2; unpinned-uses [High]×3 | 検出なし |
| ghsa-f67f-post | compile-failed | artipacked [Low]×2; bot-conditions [High]×1; dangerous-triggers [High]×2; excessive-permissions [High]×2; template-injection [High]×3; template-injection [Informational]×17; unpinned-uses [High]×6 | actions/untrusted-checkout/critical×1 |
| ghsa-f67f-pre | compile-failed | artipacked [Low]×2; bot-conditions [High]×1; dangerous-triggers [High]×2; excessive-permissions [High]×2; template-injection [High]×22; template-injection [Informational]×19; unpinned-uses [High]×6 | actions/cache-poisoning/code-injection×1; actions/code-injection/critical×2; actions/untrusted-checkout/critical×1 |
| ghsa-phf6-pre | with-unknown-coverage / 反例 0 | artipacked [Medium]×1; dangerous-triggers [High]×2; excessive-permissions [Medium]×1; self-repository [Low]×1; template-injection [High]×2; template-injection [Informational]×1; template-injection [Low]×1; unpinned-uses [High]×1 | actions/code-injection/critical×2; actions/missing-workflow-permissions×1; actions/untrusted-checkout/critical×1 |
| hazmat-cache-poisoning | with-unknown-coverage / 反例 0 | cache-poisoning [High]×2; excessive-permissions [Medium]×3; use-trusted-publishing [Informational]×1 | actions/missing-workflow-permissions×2 |
| hazmat-workflow-run | with-unknown-coverage / 反例 0 | dangerous-triggers [High]×1; excessive-permissions [Medium]×1 | actions/missing-workflow-permissions×1 |
| oss-analytics-agent | with-unknown-coverage / 反例 1 | adhoc-packages [Low]×1; artipacked [Medium]×2; cache-poisoning [High]×3; excessive-permissions [Medium]×3; superfluous-actions [Informational]×1; unpinned-uses [High]×9; use-trusted-publishing [Informational]×1 | actions/missing-workflow-permissions×2 |
| oss-analytics-agent-full | CTL不決/BMC: 到達2・不達証明2 | adhoc-packages [Low]×1; artipacked [Medium]×10; cache-poisoning [High]×3; excessive-permissions [Medium]×12; superfluous-actions [Informational]×1; unpinned-uses [High]×33; use-trusted-publishing [Informational]×1 | actions/missing-workflow-permissions×9 |
| oss-unity-mac | CTL不決/BMC: 到達0・不達証明5 | artipacked [Medium]×1; excessive-permissions [Medium]×1; self-repository [Low]×1; unpinned-uses [High]×4 | actions/missing-workflow-permissions×1 |
| oss-unity-windows | CTL不決/BMC: 到達0・不達証明5 | artipacked [Medium]×1; excessive-permissions [Medium]×1; self-repository [Low]×3; unpinned-uses [High]×4 | actions/missing-workflow-permissions×1 |

## 変異コーパス v4（2026-11-27、cache-mode: write bypass で 2026-11-28 深夜に再実測）

コーパス: `benchmarks/corpus-mut-v4/`（BASE-unity-mac / POS-matrix-reroute / NEG-matrix-keymismatch）。reroute は `workflow_run` 起動のため既定では cache 書き込みが read-only ゲートに不発し（A2 裁定 2026-11-28）、POS/NEG の `02-reroute.yml` は公式 bypass `cache-mode: write` を workflow レベルに宣言した再生成版。ラベル期待は `mutation_labels_v4.tsv`。本検証器列は BMC 判定のみ（CTL レーンは未実施）。内訳は `outputs/rust/ours-bmc-v4bypass/results.json` の実測値そのもので、方法は `mutation-bmc-v4.md` §5 と同法（`benchmarks/bmc_lane/run_v4bypass.sh`）。

| 構成 | 本検証器 (BMC k≤40) | Zizmor | CodeQL |
|---|---|---|---|
| BASE-unity-mac | 到達 0・証明 5・未決 2（未決: untrusted_saved / possible_privileged_untrusted_use） | artipacked [Medium]×1; excessive-permissions [Medium]×1; self-repository [Low]×1; unpinned-uses [High]×4 | actions/missing-workflow-permissions×1 |
| NEG-matrix-keymismatch | 到達 3（transfer k=5・untrusted_saved k=3・untrusted_transfer k=5）・証明 3・未決 1（possible_privileged_untrusted_use） | artipacked [Medium]×1; cache-poisoning [High]×1; dangerous-triggers [High]×1; excessive-permissions [Medium]×1; self-repository [Low]×1; unpinned-uses [High]×7 | actions/missing-workflow-permissions×1 |
| POS-matrix-reroute | 到達 5（transfer k=5・untrusted_saved k=3・untrusted_transfer k=5・privileged_untrusted_download k=9・possible_privileged_untrusted_use k=10）・証明 2・未決 0 | artipacked [Medium]×1; cache-poisoning [High]×1; dangerous-triggers [High]×1; excessive-permissions [Medium]×1; self-repository [Low]×1; unpinned-uses [High]×7 | actions/missing-workflow-permissions×1 |

> 注: 本検証器列は BMC（NuSMV 2.7.0 ローカル、zigzag k-induction、k ≤ 40、プロパティ 7 本/構成。`outputs/rust/ours-bmc-v4bypass/results.json`、`benchmarks/bmc_lane/run_v4bypass.sh`、HEAD 現行の `cargo build --locked` 同起動内バイナリ）。bypass 前の旧 corpus で走らせた `outputs/rust/ours-bmc-2119832/` は記録として保持（旧 corpus の probe はハッシュ固定済みで、BASE-unity-mac はコーパス・モデルともに同一: probe.smv バイト一致、判定 7 本すべて不変）。Zizmor は 1.33.1 を bypass corpus で再実行（`.tools/bin/zizmor --format json <コーパス dir>`、既定のオフラインモード。集計は上表の既存 17 構成と同じ ident + severity 別件数。`cache-mode: write` 宣言により POS/NEG で cache-poisoning [High] が新たに検出）。CodeQL はコンテナ実行制約で bypass corpus 未再走、`run_baselines.sh` 世代の値（bypass 前 corpus の記録。linux/arm64 コンテナ `tbv-codeql:local`、CodeQL CLI 2.27.6、`codeql database create --language=actions` → `codeql database analyze --download codeql/actions-queries`、クエリパック 0.6.41）。`selfcheck_mut.py` は v4 ラベルを統合済み（v3+v4 統合で一致 15 / 不一致 0 / 未決 4、`mutation-selfcheck.md`。v4 実測は本節の新レーンへ更新済みだが selfcheck の読み先は旧レーンログのまま。更新は lead 判断）。
