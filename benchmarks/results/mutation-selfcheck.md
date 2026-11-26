# 変異コーパス自己検証表（期待 × CTL × BMC）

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

一致 8 / 不一致 0 / 未決 3
