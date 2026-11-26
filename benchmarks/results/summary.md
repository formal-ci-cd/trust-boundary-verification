# Zizmor と CodeQL の検出比較

| 構成 | Zizmor | CodeQL |
|---|---|---|
| artifact-positive | dangerous-triggers [High]×1; unpinned-uses [High]×3 | 検出なし |
| artifact-safe | dangerous-triggers [High]×1; unpinned-uses [High]×1 | 検出なし |
| boundary-download-only | dangerous-triggers [High]×1; unpinned-uses [High]×1 | 検出なし |
| boundary-full | dangerous-triggers [High]×1; unpinned-uses [High]×2 | 検出なし |
| cache-positive | dangerous-triggers [High]×2; unpinned-uses [High]×3 | 検出なし |
| oss-analytics-agent | adhoc-packages [Low]×1; artipacked [Medium]×2; cache-poisoning [High]×3; excessive-permissions [Medium]×3; superfluous-actions [Informational]×1; unpinned-uses [High]×9; use-trusted-publishing [Informational]×1 | actions/missing-workflow-permissions×2 |
| oss-unity-mac | artipacked [Medium]×1; excessive-permissions [Medium]×1; self-repository [Low]×1; unpinned-uses [High]×4 | actions/missing-workflow-permissions×1 |
| oss-unity-windows | artipacked [Medium]×1; excessive-permissions [Medium]×1; self-repository [Low]×3; unpinned-uses [High]×4 | actions/missing-workflow-permissions×1 |
