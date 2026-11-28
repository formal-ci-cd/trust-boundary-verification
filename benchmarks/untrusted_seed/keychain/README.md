# key 鎖補題（PR あり設定の untrusted latch 不達証明）

シード補題（`benchmarks/untrusted_seed/README.md`）は PR を含まない設定にしか
適用できなかった。ここでは PR を含む 2 構成（`ours-bmc-2119832` の probe モデル、
2026-11-28 の k≤40 レーンで未決だった latch）へ、**鍵・可視性で場合分けした
強化帰納不変条件**を当てて機械証明を試みた記録。

実行環境: Mac Studio ローカルのみ。
`/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV -source <id>.keychain.nusmv.txt`
（`go_bmc; bmc_pick_state -r; check_invar_bmc_inc -a zigzag -k 5`。判定行は
`is true` / `is false`）。ログ: `outputs/rust/keychain/<id>.keychain.log`。

## 手順

1. `python3 gen_keychain.py` — probe モデルから CTLSPEC/INVARSPEC 行を除去し、
   `DEFINE kc1..kcN / kc_aux` + INVARSPEC 3 本を末尾に追加した
   `<id>.keychain.smv` と実行スクリプト `<id>.keychain.nusmv.txt` を生成。
   - 1 本目 `INVARSPEC kc_aux;` … 補助鎖自身の閉包（診断）
   - 2 本目 `INVARSPEC kc_aux & !latch…;` … 強化不変条件（**本証明**）
   - 3 本目 `INVARSPEC kc_aux -> (!latch…);` … 仕様形の含意（2 本目が成立すれば
     従って立つ。単独では k-帰納の仮題が aux の FALSE→TRUE 切替を許すため参考）
2. 上記 NuSMV コマンドで実行。`is false` が出た場合はウィットネスが probe
   モデル（具体モデルの HEAD 実測版）上の本物の経路なら**到達反例**として報告し、
   不変条件の設計不足なら作り直す（上限 6 回/構成）。

## oss-analytics-agent-full（未決 3: untrusted_transfer / privileged_untrusted_download / possible_privileged_untrusted_use）

鍵鎖（読み方: 各 aux は FALSE を主張する不変条件。右矢印は「次段の TRUE 源が
前段で消える」連結点）:

- `event_r4` の値域が `{push}` のみ（モデル VAR 28 行目）→ j8/j9/j10 出現の
  `event_r4 = pull_request` はすべて定数 FALSE に折りたたまれる。
- **kc1 `!file_j8_untrusted`**: TRUE 源は (a) checkout 腕 `(checkout_file_j8 & event_r4=PR)` = 定数 FALSE、(b) create 腕 `event_r4=PR ∨ opaque(自分)` = 仮題で FALSE。単独で帰納的。
- **kc2 `!object_1_untrusted`**: save 腕（j8 s8）の右辺 `(event_r4=PR ∨ file_j8_untrusted)` が kc1 で FALSE。単独では帰納的でなく、kc1 と束にして閉じる。
- **kc3/kc4 `!file_j9/j10_untrusted`**: restore 腕の右辺が `object_1_untrusted`（kc2 で消える）、checkout 腕は `event_r4=PR` 定数 FALSE、create は opaque 自己参照。
- **kc5 `!file_j7_shared`**: shared の TRUE 源は create 腕の opaque 自己参照のみ（restore 腕なし）。j7 の taint（`file_j7_untrusted`）自体は `event_r3=PR` で立ちうるが、possible 腕は `untrusted & shared` の積を要求するため shared 側で止まる。
- latch: `untrusted_transfer`/`privileged_untrusted_download` の腕は `object_1 & choice=2 & … & object_1_untrusted`（kc2）、`possible_privileged_untrusted_use` の生存腕は j7（kc5）・j8/j9/j10（kc1/3/4 の untrusted 積）で消える。他腕は `… & FALSE` の死腕。

### 結果

（判定順: P1=`kc_aux`、P2=`kc_aux & !latch群`＝本証明、P3=含意形。
NuSMV 2.7.0 ローカル、所要 1 秒。ログ 37/39 行目が P1/P2 の `is true`。
NuSMV 自身も `WARNING: single-value variable 'event_r4' has been stored as a
constant` で定数化を確認。）

| latch | 判定 | 根拠 |
|---|---|---|
| untrusted_transfer | **不達証明**（k≤5 zigzag） | `outputs/rust/keychain/oss-analytics-agent-full.keychain.log` P2 `is true`（39 行） |
| privileged_untrusted_download | **不達証明**（同上） | 同上 |
| possible_privileged_untrusted_use | **不達証明**（同上） | 同上 |

参考: P1（補助鎖のみ）も `is true`。P3（含意形の単独 k-帰納）は bound 5 まで
判定なし（反例なし。P2 が成立するので含意としての命題自体は導出済み。
P3 が独立に閉じないのは k-帰納仮題が aux の FALSE→TRUE 切替を許す既定の弱点）。

## NEG-matrix-keymismatch（未決 1: possible_privileged_untrusted_use）

イベント域（モデル VAR 30–32 行目、NuSMV も `event_r0`/`event_r1` の定数化
WARNING を出す）: `event_r0={pull_request}`、`event_r1={workflow_run}`、
`event_r2={push, workflow_dispatch}` — **privileged 側の run r2（行列 job
j2..j9）は PR を取りえない**。

鍵鎖（probe モデルで確認した事実）:

1. taint の種は実在する: j0（run r0、常に PR）の Library ファイルは
   create 腕 `event_r0=PR` で untrusted 化し、artifact save で
   `object_0_untrusted` へ伝わる。j1（run r1）の download は
   `event_r1=workflow_run` ゲート（定数 TRUE）で成立しうる。
2. **key mismatch で喉が詰まる**: j1 の cache save（`object_1`）のゲートは
   `(case event_r1=PR: pr-scope-run1; TRUE: base_branch_r1; esac) !=
   default_branch_r1`（モデル 1588 行目）。モデル 404 行目の
   `INIT event_r1 = workflow_run -> base_branch_r1 = default_branch_r1` が
   `event_r1` の値域 `{workflow_run}` と合わせて常に発火するので、この比較は
   定数 FALSE、`object_1` は保存されない。PR 由来の保存物が r2 の restore
   候補フィルタへ入る経路はここで消える。
3. r2 自身の job（j2..j9）の taint ファイル TRUE 源は
   `event_r2=PR` ゲート（定数 FALSE）と opaque 自己参照のみで untrusted も立たず、
   latch が要求する積の `*_shared`（j2..j7 build+Library、j8/j9 build の 14 変数）は
   TRUE 源が同一 job の shared を要求する自己参照チェーンのみ（checkout→FALSE、
   remove→FALSE、初期 FALSE）。この 14 変数の束（kc1..kc14）で帰納が閉じる。
   （念のため: cache restore の書き込み先は `cache_hit` 旗のみで
   taint ファイルへの restore 腕は probe モデルに存在しない。run 跨ぎ自己循環は
   models 不追跡 = docs/verification-scope.md 限界 6。）
4. latch の j0 腕は権限ゲートが定数 FALSE の死腕、j1 の復元ファイルは
   latch 腕に現れない。よって生存腕はすべて kc_aux で消える。

### 結果

| latch | 判定 | 根拠 |
|---|---|---|
| possible_privileged_untrusted_use | **不達証明**（k≤5 zigzag、1 秒） | `outputs/rust/keychain/NEG-matrix-keymismatch.keychain.log` P2 `is true`（37 行目）。P1 も `is true`。P3 含意形は bound 5 まで判定なし（反例なし。agent-full と同じ弱点。P2 から従う） |

## 試行記録

- 反復 1（両構成）: 上記 aux で生成・実行。**両構成で反例なし・P1/P2 とも
  `is true`（zigzag、k≤5、各 1 秒、2026-11-28 Mac Studio ローカル）**。
  再試行なしで確定。
- 生成物の来歴: `gen_keychain.py` が probe モデルから CTLSPEC/INVARSPEC 行を
  除去して末尾へ DEFINE+INVARSPEC 3 本を追加（`diff` で末尾ブロック置換のみを
  確認）。probe モデル sha256 先頭 16 桁:
  `oss-analytics-agent-full.probe.smv = e0de83719fc3d110…`、
  `NEG-matrix-keymismatch.probe.smv = 97b982aff35a3ea2…`。
- check.py v2/v3 の `unseeded_true_sources` は両構成で空（PR ゲートなし
  TRUE 源なし、`unknown_arms` も空）で、場合分けの追加ヒントは出なかった。
- 含意: 2119832 世代の k≤40 未決 6 ペアのうち、本タスク対象の
  agent-full 3 項目と NEG-matrix-keymismatch 1 項目が
  **機械検証付き不達証明**に格上げ。docs/verification-scope.md の未決リストは
  読取専用のため本 README が記録（親判断で本文へ反映可）。

## POS-matrix-reroute（lead 実装、2026-11-28 夕）

- 動機: pos-scenario の構造解析（`benchmarks/results/scenario_uapprox/README.md`）が
  「reroute job の cache save 守護 `scope != default_branch` が `workflow_run` +
  INIT の branch 相等で定数 FALSE」を実証。これを帰納不変条件に翻訳。
- download 単独: `kc_aux := !object_1 & !object_1_untrusted & (base_branch_r1 = default_branch_r1)`
  （3 条）。TRUE 源 4 本すべて `object_1` または定数 FALSE ゲート経由。zigzag k≤5 `is true`。
- possible 側: 同相等 + file_j2..j9 の untrusted 旗 14 本 + object_N_untrusted 15 本 +
  **object_N_member_*_untrusted 7 本** の 36 条束。zigzag k≤5 で両 INVARSPEC `is true`。
- 教訓 1: **k 誘導の仮題は INIT を継承しない**。凍結変数同士の本等（`base_branch_r1 =
  default_branch_r1`）は定数畳み込みで消えないため、束に明示しないと仮題状態が壊す
  （k≤5 で判定不明のまま打ち返しになる。反例は出ない）。
- 教訓 2: **member 旗を束に載せると restore 経路が閉じる**。restore hit の
  書き込み先は object 単位の旗でなく `object_N_member_<path>_untrusted`。
- 含意: POS の cache 脚はコンパイラ生成モデルで構造的に不発。v4 設計意図
  （`mutation_gen_v4.py` の reroute save 先行）との不整合は設計-vs-モデル論点として
  scope doc に記録（バグ断定はしない）。リモート k=120 部分判定（7 旗形式、
  `outputs/rust/k120-6p/`）とも矛盾なし。
- **適用範囲注記（2026-11-28 深夜）**: 本節の 2 証明（`POS-matrix-reroute` /
  `POS-matrix-reroute-dl`）は **bypass 前コーパス**（ゲート不発のままの probe、
  ハッシュは manifest に固定）に対する証明として有効。A2 裁定対応でコーパスへ
  `cache-mode: write` を宣言した再生成版では、同じ 2 latch（download・possible）が
  到達側に転じた（`outputs/rust/ours-bmc-v4bypass/` で k=9・k=10 の反例実測）。
  旧 probe は上書きせず、POS 系 2 本は「bypass 前記録」として superseded の扱い。

## NEG-matrix-keymismatch-v4b（bypass 後コーパスの NEG 側、2026-11-28 深夜）

- 対象モデル: `outputs/rust/ours-bmc-v4bypass/NEG-matrix-keymismatch.probe.smv`
  （cache-mode: write 宣言入り再生成。save は成立、restore 候補は鍵不一致で静的に 0 本）。
- latch: `privileged_untrusted_download` + `possible_privileged_untrusted_use` の 2 本。
- download は素朴 `INVARSPEC !privileged_untrusted_download` 単独で深さ 1 に閉じる
  （候補 0 本の帰結。`outputs/rust/ours-bmc-v4bypass/NEG-matrix-keymismatch.dlnaive.log`）。
  possible は単独では k≤40 未決のままなので束で閉じる。
- 束: POS 型の regex 展開 34 条（`file_j[2-9]…_untrusted` + `object_*_untrusted` +
  `member` 旗）。**TRUE 化しうる `object_0*`（PR artifact 脚）と `object_1*`
  （reroute の cache save 対象）は束から除外**（`aux_exclude`）。eq 節は不要だった
  （旧 NEG の `_shared` 束や branch 相等なしで k≤5 に閉じる: restore 腕自体が
  静的消去されているため右辺が現れない）。
- 判定: `INVARSPEC kc_aux` と `INVARSPEC kc_aux & ¬latch 群` がともに zigzag k≤5
  `is true`（ログ `outputs/rust/keychain/NEG-matrix-keymismatch-v4b.keychain.log`、
  manifest 5/5 の 1 項目）。
- 注意点: 誘導仮題の分岐変数自由切替は本構成でも健在で、aux に載らない TRUE 化可能旗を
  1 本でも入れると k≤5 で打ち返される（除外指定が本項の実質内容）。

## 共通入口 `run_all.sh`（Codex レビュー 2026-11-28 夜に対応）

`bash run_all.sh` 一発で 5 本全再生成・再実行: 元 probe の SHA-256 記録 →
CONFIG から不変条件決定論再生成 → **INIT 充足プローブ**（`INVARSPEC FALSE`
が 1 状態で `is false` ⇔ 初期状態実在）→ NuSMV zigzag k≤5 →
`outputs/rust/keychain/keychain_manifest.json`（モデル hash・検査式本数・
判定・NuSMV 版・UTC）。現マニフェスト: 5/5 `proven-unreachable`
（P1=1 P2=1 is-false=0 init=1。旧 4 本は bypass 前レーン `ours-bmc-2119832` の
probe を指したまま判定不変、5 本目 v4b は新レーン `ours-bmc-v4bypass` の probe）。

**証明範囲の明示**: 証明対象は保存済み有限モデル（probe.smv、ハッシュは
manifest に固定）であり、HEAD 再コンパイル後のモデルへの自動適用は主張しない。
HEAD 側で生成物が動いた場合は probe を差し替げて再実行し、差分を記録する。
