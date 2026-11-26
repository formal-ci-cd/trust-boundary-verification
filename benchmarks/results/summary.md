# Zizmor・CodeQL・本検証器 の検出比較

> 注: 本検証器列の一部は 11/24 イメージ・バイナリ（legacy）での計測を含む。HEAD 再実行（2026-11-27 03:30 以降）が届き次第差し替え。来歴は `morning-report.md` 第2訂正参照。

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
| oss-analytics-agent-full | CTL不決/BMC: 到達1・不達証明2 | adhoc-packages [Low]×1; artipacked [Medium]×10; cache-poisoning [High]×3; excessive-permissions [Medium]×12; superfluous-actions [Informational]×1; unpinned-uses [High]×33; use-trusted-publishing [Informational]×1 | actions/missing-workflow-permissions×9 |
| oss-unity-mac | verify-failed-or-timeout | artipacked [Medium]×1; excessive-permissions [Medium]×1; self-repository [Low]×1; unpinned-uses [High]×4 | actions/missing-workflow-permissions×1 |
| oss-unity-windows | verify-failed-or-timeout | artipacked [Medium]×1; excessive-permissions [Medium]×1; self-repository [Low]×3; unpinned-uses [High]×4 | actions/missing-workflow-permissions×1 |
