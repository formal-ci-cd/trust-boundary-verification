# 変異コーパス自己検証表（期待 × CTL × BMC）

| 構成 | 性質 | 期待 | CTL | BMC | 一致 |
|---|---|---|---|---|---|
| POS-reroute-unity | transfer | reachable | — | — | ? |
| POS-reroute-unity | untrusted_saved | reachable | — | — | ? |
| POS-reroute-unity | untrusted_transfer | reachable | — | — | ? |
| NEG-scope-pr-direct | transfer | unreachable | — | unreachable | ○ |
| NEG-reroute-keymismatch | transfer | unreachable | — | unreachable | ○ |
| NEG-reroute-keymismatch | untrusted_transfer | unreachable | — | unreachable | ○ |
| NEG-trusted-source | transfer | reachable | — | — | ? |
| NEG-trusted-source | untrusted_saved | unreachable | — | — | ? |
| BASE-publish-alone | untrusted_transfer | unreachable | — | unreachable | ○ |

一致 4 / 不一致 0 / 未決 5
