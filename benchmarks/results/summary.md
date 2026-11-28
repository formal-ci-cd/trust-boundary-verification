# Zizmor・CodeQL・本検証器 の検出比較

> 注: 本検証器列は保存済みの結果を集計した。CTL 600 秒レーン（`outputs/rust/ours-head/`）の未決分には BMC の結果（`outputs/rust/unity-bmc/` 等）を併記した。corpus 12 構成は 2119832 世代 BMC レーンで再計測し判定・反例 k 値とも完全一致（`outputs/rust/ours-bmc-2119832/compare-table.md`）。JSON 自体の来歴（バイナリ・モデル・入力のハッシュ）は 2026-11-28 以降の新規実行から記録（`benchmarks/run_ours.sh` の provenance）。旧19件のモデルハッシュはすべて不明。Gitリビジョンは2件を同定し、残り17件は不明（`provenance_legacy.tsv`）。CTL 深掘りレーンは 2026-11-28 にクローズ（k 拡張・エンジン差の 4 試行すべて判定ゼロ、`outputs/rust/k120-2119832/README.md`）。リモート実行は退役済みで、以後 Mac Studio ローカルのみ。

> **未信頼な由来の不達を確認した追加検査**　`BASE-publish-alone`、`BASE-unity-mac`、`NEG-trusted-source`、`oss-analytics-agent`、`oss-unity-mac`、`oss-unity-windows` の6構成で、保存・転送・取得・利用に関する未信頼由来の6つの履歴変数がいずれも立たないことをNuSMV 2.7.0で確認した。各構成の保存済みモデルに、これらの履歴変数と関連する由来変数が常に偽という不変条件を置き、深さ3以下の帰納検査で6件すべてが `is true` だった。元の比較表の判定・件数は各測定時点の値で、ここに追加検査を記録する。通常の保存・取得の到達性や、実環境での安全性はこの不変条件の対象外。手順は [シード補題の評価記録](../untrusted_seed/README.md)、保存済みモデルとログは `outputs/rust/seed-lemma/<id>.seedinv-v2.smv` と `<id>.prove-v2.log` を参照。
>
> **かつて未決だった結果は解消済み（2026-11-28 夕）**　`oss-analytics-agent-full` の3性質、`POS-matrix-reroute` の2性質、`NEG-matrix-keymismatch` の1性質は、構成別の帰納不変条件（key 鎖補題）による不達証明を得た（NuSMV 2.7.0、zigzag k≤5、判定 `is true`）。`POS-matrix-reroute` の cache 脚は生成モデルの cache 書き込みゲートで発火しない（設計が想定した cache 経路は実現せず、到達検出は artifact 経路の k=5 でなされている）。飽和モデル側で得た反例は、具体モデル側の到達を確定しない。証明の内訳は [検証範囲と限界](../../docs/verification-scope.md) と `benchmarks/untrusted_seed/keychain/` を参照。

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

## 変異コーパス v4（2026-11-27）

コーパス: `benchmarks/corpus-mut-v4/`（BASE-unity-mac / POS-matrix-reroute / NEG-matrix-keymismatch）。ラベル期待は `mutation_labels_v4.tsv`。本検証器列は BMC 判定のみ（CTL レーンは未実施）。内訳は `outputs/rust/ours-bmc-2119832/results.json` の実測値そのもので、方法記録は `mutation-bmc-v4.md` §5。

| 構成 | 本検証器 (BMC k≤40) | Zizmor | CodeQL |
|---|---|---|---|
| BASE-unity-mac | 到達 0・証明 5・未決 2（未決: untrusted_saved / possible_privileged_untrusted_use） | artipacked [Medium]×1; excessive-permissions [Medium]×1; self-repository [Low]×1; unpinned-uses [High]×4 | actions/missing-workflow-permissions×1 |
| NEG-matrix-keymismatch | 到達 3（transfer k=5・untrusted_saved k=3・untrusted_transfer k=5）・証明 3・未決 1（possible_privileged_untrusted_use） | artipacked [Medium]×1; dangerous-triggers [High]×1; excessive-permissions [Medium]×1; self-repository [Low]×1; unpinned-uses [High]×7 | actions/missing-workflow-permissions×1 |
| POS-matrix-reroute | 到達 3（transfer k=5・untrusted_saved k=3・untrusted_transfer k=5）・証明 2・未決 2（privileged_untrusted_download / possible_privileged_untrusted_use） | artipacked [Medium]×1; dangerous-triggers [High]×1; excessive-permissions [Medium]×1; self-repository [Low]×1; unpinned-uses [High]×7 | actions/missing-workflow-permissions×1 |

> 注: 本検証器列は BMC（NuSMV 2.6.0 zigzag k-induction、k ≤ 40、プロパティ 7 本/構成。`outputs/rust/ours-bmc-2119832/results.json`、HEAD 2119832 系バイナリ、ビルドは `cargo build --locked` 同起動内）。判定・k 値とラベル整合の手順は `mutation-bmc-v4.md` §5 参照。Zizmor は 1.33.1（`.tools/bin/zizmor --format json <コーパス dir>`、既定のオフラインモード。上表の既存 17 構成と同じ集計: ident + severity 別件数）。CodeQL は `run_baselines.sh` と同法（linux/arm64 コンテナ `tbv-codeql:local`、CodeQL CLI 2.27.6、`codeql database create --language=actions` → `codeql database analyze --download codeql/actions-queries`、クエリパック 0.6.41）。両ツール生成果（JSON/SARIF）は書き込みスコープ制約によりリポジトリ外 `/tmp/v4-baselines/`（ホスト）に退避済みで、`results/zizmor/`・`results/codeql/` への配置は lead 判断。`selfcheck_mut.py` は v4 ラベルを統合済み（v3+v4 統合で一致 15 / 不一致 0 / 未決 4、`mutation-selfcheck.md`）。
