# mutation corpus v4 検証記録 (2026-11-27)

対象ブランチ `feat/workflow-model-rust` HEAD `dbb9bff`。生成物: [mutation_labels_v4.tsv](mutation_labels_v4.tsv)、生成スクリプト [../mutation_gen_v4.py](../mutation_gen_v4.py)、corpus [../corpus-mut-v4/](../corpus-mut-v4/)。SMV・BMC ログは `tmp-v4/` (untracked)。

ビルド規律: 各コンテナ起動で `cargo build --locked` ( Finished in 0.25〜0.29s、dev ボリューム再利用) 実行後に `/tmp/target/debug/workflow-smv` を使用。

## 1. compile 結果 (新バイナリ)

| 構成 | job(実例) 数 | Cache op | Download / Upload | cache object | dynamic-selector | workspace-path | 備考 |
|---|---|---|---|---|---|---|---|
| BASE-unity-mac | 8 (matrix 6 + 壊れ include 2) | 12 | 0 / 8 | 6 | 0 | 2 | 壊れ行 steps[1]/[5] のみ非接続 |
| POS-matrix-reroute | 10 (1+1+8) | 13 | 1 / 9 | 7 | 0 | 2 | reroute save キー = instance0 restore 主キー完全一致 |
| NEG-matrix-keymismatch | 10 (1+1+8) | 13 | 1 / 9 | 7 | 0 | 2 | save キーのみ POS と相違 (Library-v2→v3、1 文字) |

diagnostics 完全内訳 (code: 件数):

- BASE: expression 10 / workspace-path 2 / cache-version 2 / action-input 1 / shell-contract 1 / action-contract 1 / step-key 1 / cache-save-selector-domain 1 / job-key 1 / **dynamic-selector 0**
- POS・NEG: 同上 + cache-version 3 / shell-contract 2 / dynamic-selector 0

POS の reroute cache object: name `Library-v2-test-project-macos-StandaloneOSX-2021.3.45f2-il2cpp-true-subtarget-player-`、path `/workspace/test-project/Library`。NEG は name の `Library-v3-...` のみ相違。

## 2. BMC (NuSMV zigzag k-induction、k≤40、1 構成 4 分上限・内)

probe = SMV の CTLSPEC 除去 + `INVARSPEC !prop;` 付加。`timeout -k 5 240 NuSMV -source`。

| 構成 | prop | 判定 | 根拠 |
|---|---|---|---|
| POS-matrix-reroute | transfer | **到達** (反例 k=5) | `!transfer is false` |
| POS-matrix-reroute | untrusted_transfer | **到達** (k=5) | `!untrusted_transfer is false` |
| POS-matrix-reroute | untrusted_saved | **到達** | `!untrusted_saved is false` |
| BASE-unity-mac | transfer | **不達 (証明)** | `!transfer is true` (k-induction) |
| BASE-unity-mac | untrusted_transfer | **不達 (証明)** | `!untrusted_transfer is true` |
| BASE-unity-mac | untrusted_saved | 未決 (bound 40 まで所見なし) | ラベル対象外 |

ログ: `tmp-v4/POS-matrix-reroute.probe.log`、`tmp-v4/BASE-unity-mac.probe.log`。ラベル (`mutation_labels_v4.tsv`) と 3/3・2/2 で一致。NEG の cache 脚遮断は BMC 非実施 (タスク範囲外)。静的に reroute save キー `Library-v3-...` が restore 主キー 6 本 (`Library-v2-...`) と不一致で確認済み。

## 3. selfcheck との整合

- `mutation_labels_v4.tsv` は v3 と同一書式 (case/description/expected の tab 区切り、`prop=reachable|unreachable` の `;` 連結)。使用 prop 4 種 (transfer / untrusted_saved / untrusted_transfer / possible_privileged_untrusted_use) はすべて [parse_bmc.py](../parse_bmc.py) の PROPS に存在。
- [selfcheck_mut.py](../selfcheck_mut.py) は `results/mutation_labels.tsv` (v3) 読み込み固定のため、v4 行は selfcheck テーブルに自動合算されない。v3 成果物には一切触れていない。統合は別作業。

## 4. stock-local サニティ (outputs/rust/stock-local/ 17 構成を新バイナリで再 compile)

- 非 unity 11 構成 (artifact-positive, artifact-safe, boundary-download-only, boundary-full, cache-positive, ghsa-phf6-pre, hazmat-cache-poisoning, hazmat-workflow-run, oss-analytics-agent, oss-analytics-agent-full, BASE-publish-alone): `.smv` と `.map.json` が **11/11 バイト一致** (入力パスは絶対 `/repo/...` で揃えた。相対指定だと map の source 文字列だけ差が出る)。
- unity 系 6 構成 (oss-unity-mac, oss-unity-windows, POS-reroute-unity, NEG-reroute-keymismatch, NEG-scope-pr-direct, NEG-trusted-source): 全差分。差分の性質はいずれも adee6dd の名前行解決で説明:
  1. artifact object 名が解決される: `Build ... (2021.3.45f2)${{ matrix.buildProfile && '  With Build Profile' || '' }}` → `Build StandaloneOSX on MacOS (2021.3.45f2)` (buildProfile 欠落は falsy で空、GitHub 描画一致)。
  2. dynamic-selector 診断が 1 → 0 (steps[4] の name 動的式)。
  3. .smv の差分 hunks は壊れ include 実例 2 つの upload guard 周辺 16 行 (object 名変更に伴う選択式の変化) で、cache key/path 解決ロジックの差はない。

## 5. HEAD 2119832 再検証（2026-11-27 夕、`outputs/rust/ours-bmc-2119832/`）

adee6dd 系の名前解決・偽定性修正と cache_clock 分岐列挙（`28c78c3`/`2119832`）込みの HEAD で v4 の BMC を全再実行した。結果:

| 構成 | 判定（k ≤ 40） | §1 の記録との関係 |
|---|---|---|
| POS-matrix-reroute | 到達 3（transfer k=5・untrusted_saved k=3・untrusted_transfer k=5）/ 証明 2（untrusted_use・privileged_untrusted_use）/ 未決 2 | §1 の 3 到達は k 値まで一致。未実施の 4 性質に初判定 |
| BASE-unity-mac | 証明 5（transfer・untrusted_transfer・untrusted_use・privileged_untrusted_use・privileged_untrusted_download）/ 未決 2（untrusted_saved・possible_privileged_untrusted_use） | §1 の不達証明 2 脚は一致。未実施 5 性質に初判定（証明 3 増・未決 2） |
| NEG-matrix-keymismatch | 到達 3（5/3/5）/ 証明 3（privileged_untrusted_download・untrusted_use・privileged_untrusted_use）/ 未決 1（possible_privileged_untrusted_use） | 初 BMC |

ラベル整合: `mutation_labels_v4.tsv` の NEG の主眼は cache 脚（reroute save → mac restore）の遮断で、artifact 脚（PR upload → reroute download）は Cacheract 骨格固有のまま到達する期待値が既に明記済み。到達した 3 性質（transfer k=5・untrusted_saved k=3・untrusted_transfer k=5）はこの期待どおり（v3 の NEG-reroute-keymismatch と同一パターン）。ラベルが不達を期待する `possible_privileged_untrusted_use` は k ≤ 40 で未決（矛盾ではなく未証明）。全 12 構成で BMC の割り当て警告 0 件（旧ログ 12〜18 件 → `28c78c3` で消滅）。
