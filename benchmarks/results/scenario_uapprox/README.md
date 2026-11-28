# POS-matrix-reroute: シナリオ固定 under-approximation レーン

生成物: `benchmarks/scenario_underapprox.py`（再現スクリプト）が
`outputs/rust/ours-bmc-2119832/POS-matrix-reroute.probe.smv` に
**FROZENVAR の INIT 追加のみ**（遷移構造は不変）で設計シナリオを凍結した
`*.uapprox.smv` を作り、NuSMV 2.7.0（ローカル Mac Studio）で
`go_bmc; check_invar_bmc_inc -a zigzag -k 40` を実行した結果。

- 反例は sound: 凍結は初期値の制限（INIT の論理積）だけなので、
  ここで出た反例は全モデルでも同じ入力選択で実現される本物の反例。
- 「判定なし」は全モデルについて何も言わない（下近似で届かなかった事実のみ）。
  ただし下記の構造解析（grep 検証済み）により、この **コンパイル済みモデルでは
  該当チェーンは遷移レベルで遮断**されており、k の不足ではないことが示せる。

## 1. シナリオ一覧（46 変数／シナリオを凍結）

共通凍結（設計シナリオ: PR Builder→Cache Reroute→unity-builder-mac）:

| 項目 | 値 |
|---|---|
| activity_r0 | opened（r0 は pull_request 単一値と整合） |
| workflow_present_r1 / r2 | TRUE / TRUE |
| repository_default_branch, default/head/base_branch_r0,r1,r2 | main |
| fork_r0,r1,r2 | FALSE, send_write_tokens=TRUE |
| version_j1_s1 = version_j2_s1 = version_j2_s5 | version0（reroute save キー = instance0 の restore primary key 完全一致、02-reroute.yml の literal キー） |
| version_j3..j7_s1/s5 | version1（他 matrix 脚は別キー） |
| checkout_file_* (Library/build) | FALSE（git に Library は無い） |
| unknown_*dependabot* | TRUE（actor は dependabot 以外） |
| unknown_*cache-hit* | **凍結しない**（動的チェーンと矛盾させない） |

| ID | event_r2 | 追加差分 | 意図 |
|---|---|---|---|
| S1 | push | — | 設計シナリオ本体 |
| S2 | workflow_dispatch | — | mac 起動イベントの枝 |
| S3 | push | version_j2_s1=version1 | 陰性対照（キー不一致） |
| S4 | push | repository_default_write=FALSE | privileged ゲート対照 |

`success_*` に相当する自由入力（`operation_success`, `may_read_*`,
`choice_j1_s0`, `choice_j2_s1`, `write_file_*`, `restore_failed_after_output_*`,
`actor`, `cancel_job`）は IVAR のまま（BMC が自由に見る）。

## 2. 判定テーブル（INVARSPEC !p、zigzag、bound 40）

| 性質 p | S1 | S2 | S3 | S4 | full model（既存 probe.log） |
|---|---|---|---|---|---|
| transfer | **到達 k=5** | **到達 k=5** | **到達 k=5** | **到達 k=5** | 到達 k=5 |
| untrusted_transfer | **到達 k=5** | **到達 k=5** | **到達 k=5** | **到達 k=5** | 到達 k=5 |
| untrusted_saved | **到達 k=3** | **到達 k=3** | **到達 k=3** | **到達 k=3** | 到達 k=3 |
| untrusted_use | true（到達せず・証明） | 同左 | 同左 | 同左 | 同左 |
| privileged_untrusted_use | true（到達せず・証明） | 同左 | 同左 | 同左 | 同左 |
| privileged_untrusted_download | **判定なし (k≤40)** | 判定なし | 判定なし | 判定なし | 判定なし |
| possible_privileged_untrusted_use | **判定なし (k≤40)** | 判定なし | 判定なし | 判定なし | 判定なし |

- 「到達 k=x」= NuSMV の `is false` 応答 + 反例トレース。4 シナリオ + 全モデルで
  同一形状（5 判定 + 2 未決、bound 進行も一致）。NuSMV 2.7.0（ローカル）と
  2.6.0（既存 probe.log）で判定は同じ。
- 41 行の no-proof ブロック（bound 0..40）2 個は INVARSPEC 列挙順から
  `privileged_untrusted_download` と `possible_privileged_untrusted_use`。
- `untrusted_use` / `privileged_untrusted_use` の `is true` は両変数が
  `init := FALSE; next(x) := x`（構造定数 FALSE）なので即決。

## 3. 到達した反例のチェーン（S1 のトレース、depth 5）

初期状態 (State 1.1) に凍結値がそのまま出る: `base_branch_r1 = base_branch_r2 = main`,
`event_r2 = push`, `version_j1_s1 = version_j2_s1 = version0`,
`workflow_present_r1 = workflow_present_r2 = TRUE`, `repository_default_write = TRUE`。

1. actor=1（j0 = PR Builder / build, r0=pull_request）: waiting→s0
2. Input: `operation_success=TRUE`, `write_file_j0_…test-project/Library = create_file`
   → j0 s0 実行（`mkdir + echo untrusted-from-pr`）。`file_j0_Library` と
   `file_j0_Library_untrusted = TRUE`、s0→s1
3. j0 s1 = `actions/upload-artifact`: `object_0 = object_0_untrusted = TRUE`, j0 done
4. actor=2（j1 = Cache Reroute / reroute, r1=workflow_run）: waiting→s0
5. Input: `choice_j1_s0 = 1`（artifact 候補から object_0 を選択）, `operation_success=TRUE`
   → `transfer = TRUE`, `untrusted_transfer = TRUE`（download-artifact が
   untrusted artifact を受信）

`untrusted_saved`（depth 3）はステップ 3 の upload-artifact 自体が発火:
untrusted な file を object_0 として store に保存 → `untrusted_saved = TRUE`。
→ **artifact 脚（01-pr-builder → 02-reroute）は設計どおり全 4 シナリオで到達**。

## 4. 判定なし 2 性質: 構造解析（grep 検証済み・推測と実測の区別に注意）

実測: 凍結による縮小でも bound 40 まで反例なし（k=80 の deep レーンは 5 レーン
すべて 1500s 以内に完遂できず — k=41 以降は SAT 増大で打ち切り、
k>40 の区間については何も主張しない）。

grep で確認したモデル事実（`POS-matrix-reroute.probe.smv`）:

1. `event_r1 : {v776f726b666c6f775f72756e}`（:31、単一値 = workflow_run、
   NuSMV も "stored as a constant" と警告）
2. `INIT default_branch_r1 = repository_default_branch`（:403）、
   `INIT event_r1 = workflow_run -> base_branch_r1 = default_branch_r1`（:405）
3. `next(base_branch_r1)` / `next(default_branch_r1)` /
   `next(repository_default_branch)` はファイル中に 0 個 ⇒ 全状態凍結。
   よって全到達状態で `base_branch_r1 = default_branch_r1`
4. `next(object_1)`（reroute の `cache/save` が生成する cache オブジェクト、:1469〜）の
   TRUE 分岐はすべてガード
   `(case event_r1 … esac) != default_branch_r1` を内包。event_r1=workflow_run
   なのでこれは `base_branch_r1 != default_branch_r1` ≡ **定数 FALSE**
   ⇒ `object_1` は全到達状態で FALSE（init FALSE、生成規則不発）
5. `next(privileged_untrusted_download)` の分岐:
   - j1 s0（reroute の download）分岐のゲートは `FALSE & …`（workflow_run ジョブは
     read-only トークン ⇒ 非 privileged。この向きは正しい）
   - j2 s1（mac restore ヒット）の 3 分岐はすべて `object_1 & choice_j2_s1 = 2` を要求
   ⇒ どの INIT 凍結でも反例不能
6. `file_j*_…Library_shared`（j2..j9）の TRUE 分岐は restore ヒット
   （`object_1 & choice… = 2`）のみ。TRANS の選択肢制約（`choice_j2_s1`）も
   候補を `object_1` のみ列挙。restore の自由選択 IVAR すら `choice_j1_s0` と
   `choice_j2_s1` しか存在しない。`…build_shared` は checkout で FALSE、
   create 分岐は `(_untrusted & _shared)` 式の写像のみ ⇒ 由来が閉じていて ≡ FALSE
7. `next(possible_privileged_untrusted_use)` の全分岐は
   `(file & _untrusted & _shared)` を要求 ⇒ 6 より届かない

結論（このコンパイル済みモデルに関する限り）: cache 脚
（reroute save → mac restore）は**初期値凍結では開かない**。ガードと INIT の
矛盾が遷移側に常駐しているため。深さの議論ではなく、仮に cache 脚が開いて
いれば設計チェーン長は j0(3)+j1(2)+j2 waiting→s1(3)+s2(1) ≈ **9〜13 ステップ**
で、transfer が depth 5 で出ている以上 k=40 は 3 倍以上の余裕をもってカバー
していた（=「必要 k > 40」ではなく「このモデルでは k をいくら上げても届かない」）。

観察として、ガード生成箇所は `src/compiler.rs:2255` の
`or([trusted_events…, (scope) != default_branch_r{r}])`（cache-write ゲート）。
workflow_run（非 trusted イベント）+ INIT が強制する scope=default_branch の
組合せで save が不発になっており、`benchmarks/mutation_gen_v4.py:182-190` の
設計意図コメント（「reroute の save が mac の restore より先行」）とは
**コンパイル成果物上で矛盾**。バグかどうかの断定は避ける（src/** は読取のみ、
本レーンは修正しない）。切り分け用の追加実験（workflow_dispatch で reroute する
コーパス、scope 凍結を変えた変種など）は lead 側で判断のこと。

## 5. 妥当性チェック（固定 INIT が解像度を壊していないこと）

- モデルロード: 4 シナリオとも WARNING のみでエラーなし（初回 S2 の
  `v776f776b…` はアトムのスペル誤り（正: `v776f726b666c6f775f6469737061746368`）、
  修正後に全ロード OK）
- init 矛盾で全経路消滅していない: 各シナリオで 3 性質に反例があり、
  反例の初期状態に凍結値が全変数出現（S2 は event_r2=workflow_dispatch、
  S3 は version_j2_s1=version1、S4 は repository_default_write=FALSE を確認）
- init 多重定義なし: 凍結対象は FROZENVAR 宣言済み・`init()` 不在を
  スクリプトが検証し、追加はすべて top-level `INIT …;` を既存 INIT ブロック末尾
  （ASSIGN/TRANS/INVARSPEC より前、SMV 文法順を保持）に挿入
- 遷移構造不変: `diff probe.smv S1.uapprox.smv` = **追加 47 行・削除/変更 0 行**
  （47 行はすべて `INIT …` とコメント 1 行）

## 6. 再現とファイル

```
python3 benchmarks/scenario_underapprox.py                    # k=40 + deep k=80 (deep は TIMEOUT 想定)
python3 benchmarks/scenario_underapprox.py --deep-k 0         # k=40 のみ (各 ~2 分)
```

- `POS-matrix-reroute.{S1..S4}.uapprox.smv` / `.nusmv.txt` / `.log` — k=40 完遂
- `POS-matrix-reroute.{S1..S4}.deep.{nusmv.txt,log}` — k=80 試行、1500s TIMEOUT
  （`TIMEOUT` 行で記録。k>40 の判定なし）
- `full.deep.{nusmv.txt,log}` — 無凍結 probe.smv の k=80 試行、同 TIMEOUT

（deep レーンは NuSMV の stdout バッファリングのため kill 時点で未 flush 部分
が失われる。完遂した k=40 レーンのみ判定として使う。）
