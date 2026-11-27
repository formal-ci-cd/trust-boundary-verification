# Zizmor・CodeQL・本検証器 の検出比較

> 注: 本検証器列は 2026-11-27 の HEAD（8321fa5 世代）実測。CTL 600 秒レーン（`outputs/rust/ours-head/`）の不決分を BMC fallback（`outputs/rust/unity-bmc/`）で補完した値で、legacy（11/24 イメージ）は含まない。来歴は `morning-report.md` 第2訂正参照。以降の HEAD（名前解決・偽定性・時刻分岐の各修正、2119832）での再実行は BMC レーンが完了し、12 構成の判定・反例 k 値とも上表と完全一致（`outputs/rust/ours-bmc-2119832/compare-table.md`、割り当て警告は消滅）。CTL レーンはリモートで旧・新世代の 2 本が走行中で、決着時に本注を更新する。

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
