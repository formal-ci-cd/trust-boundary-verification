# 旧変異コーパスの期待値照合

保存済み旧モデルの結果です．現行200件の評価は[評価](../evaluation.md)を参照してください．

| 構成 | 性質 | 期待 | CTL | BMC | 一致 |
|---|---|---|---|---|---|
| POS-reroute-unity | transfer | reachable | — | reachable | ○ |
| POS-reroute-unity | untrusted_saved | reachable | — | reachable | ○ |
| POS-reroute-unity | untrusted_transfer | reachable | — | reachable | ○ |
| NEG-scope-pr-direct | transfer | reachable | — | reachable | ○ |
| NEG-scope-pr-direct | untrusted_transfer | unreachable | — | — | ? |
| NEG-reroute-keymismatch | transfer | reachable | — | reachable | ○ |
| NEG-reroute-keymismatch | untrusted_transfer | reachable | — | reachable | ○ |
| NEG-reroute-keymismatch | possible_privileged_untrusted_use | unreachable | — | — | ? |
| NEG-trusted-source | transfer | reachable | — | reachable | ○ |
| NEG-trusted-source | untrusted_saved | unreachable | — | — | ? |
| BASE-publish-alone | untrusted_transfer | unreachable | unreachable | unreachable | ○ |
| BASE-unity-mac | transfer | unreachable | — | unreachable | ○ |
| BASE-unity-mac | untrusted_transfer | unreachable | — | unreachable | ○ |
| POS-matrix-reroute | transfer | reachable | — | reachable | ○ |
| POS-matrix-reroute | untrusted_saved | reachable | — | reachable | ○ |
| POS-matrix-reroute | untrusted_transfer | reachable | — | reachable | ○ |
| NEG-matrix-keymismatch | transfer | reachable | — | reachable | ○ |
| NEG-matrix-keymismatch | untrusted_transfer | reachable | — | reachable | ○ |
| NEG-matrix-keymismatch | possible_privileged_untrusted_use | unreachable | — | — | ? |

一致 15 / 不一致 0 / 未決 4
