# Zizmor と CodeQL の検出比較

| 構成 | Zizmor | CodeQL |
|---|---|---|
| BASE-publish-alone | 検出なし | 実行失敗・空 |
| NEG-reroute-keymismatch | 検出なし | 実行失敗・空 |
| NEG-scope-pr-direct | 検出なし | 実行失敗・空 |
| NEG-trusted-source | 検出なし | 実行失敗・空 |
| POS-reroute-unity | 検出なし | 実行失敗・空 |
| artifact-positive | dangerous-triggers [High]×1; unpinned-uses [High]×3 | 検出なし |
| artifact-safe | dangerous-triggers [High]×1; unpinned-uses [High]×1 | 検出なし |
| boundary-download-only | dangerous-triggers [High]×1; unpinned-uses [High]×1 | 検出なし |
| boundary-full | dangerous-triggers [High]×1; unpinned-uses [High]×2 | 検出なし |
| cache-positive | dangerous-triggers [High]×2; unpinned-uses [High]×3 | 検出なし |
| ghsa-f67f-post | artipacked [Low]×2; bot-conditions [High]×1; dangerous-triggers [High]×2; excessive-permissions [High]×2; template-injection [High]×3; template-injection [Informational]×17; unpinned-uses [High]×6 | actions/untrusted-checkout/critical×1 |
| ghsa-f67f-pre | artipacked [Low]×2; bot-conditions [High]×1; dangerous-triggers [High]×2; excessive-permissions [High]×2; template-injection [High]×22; template-injection [Informational]×19; unpinned-uses [High]×6 | actions/cache-poisoning/code-injection×1; actions/code-injection/critical×2; actions/untrusted-checkout/critical×1 |
| ghsa-phf6-pre | artipacked [Medium]×1; dangerous-triggers [High]×2; excessive-permissions [Medium]×1; self-repository [Low]×1; template-injection [High]×2; template-injection [Informational]×1; template-injection [Low]×1; unpinned-uses [High]×1 | actions/code-injection/critical×2; actions/missing-workflow-permissions×1; actions/untrusted-checkout/critical×1 |
| oss-analytics-agent | adhoc-packages [Low]×1; artipacked [Medium]×2; cache-poisoning [High]×3; excessive-permissions [Medium]×3; superfluous-actions [Informational]×1; unpinned-uses [High]×9; use-trusted-publishing [Informational]×1 | actions/missing-workflow-permissions×2 |
| oss-unity-mac | artipacked [Medium]×1; excessive-permissions [Medium]×1; self-repository [Low]×1; unpinned-uses [High]×4 | actions/missing-workflow-permissions×1 |
| oss-unity-windows | artipacked [Medium]×1; excessive-permissions [Medium]×1; self-repository [Low]×3; unpinned-uses [High]×4 | actions/missing-workflow-permissions×1 |
