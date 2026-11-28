# cache 書き込み可用性ゲート × A2（政策実在性）裁定

実行: 2026-11-28 夜、Mac Studio ローカル（NuSMV 2.7.0 `/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV`）。
`src/**` は読取のみ。git add/commit なし。

## 裁定

**(a) 登録政策どおり。モデル正しい。`mutation_gen_v4.py` の POS 設計想定（「reroute の cache save が mac の restore より先行」）が現実 GitHub 政策とズレている側の記録。**

逸脱 (b) でも、実政策より厳しい防御的意図 (c) でもない。ゲートは公式の許可集合と**同張**で、公式の escape ハッチ（明示 `cache-mode`）も実装済み。

## 1. 登録政策（リポジトリ内の登録実文）

- `docs/semantics.md:113` — 「現行政策 `github-current-2026-11-14` では cache-mode の job 指定を workflow 指定より優先し…省略時は **event と default branch への解決条件から**、対応済みの既定 mode を導出する…根拠は[公式資料の cache-mode 節](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#controlling-cache-access-with-cache-mode)（2026-11-14 参照）」
- `docs/theory-soundness-draft.md:58`（A2）— cache-mode 導出・scope・検索順が「政策版 `github-current-2026-11-14` の公式資料と参照 SHA 固定の登録実装と一致する」ことを仮定として宣言
- `docs/verification-scope.md:22` — 「cache-mode の現行政策（`github-current-2026-11-14`）を guard へ接続」

## 2. 実 GitHub 政策（2026-11-28 実測 fetch で確認）

出典（本日 fetch した公式資料）:

- [Dependency caching reference — 「Cache access for low-trust workflow triggers」](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#cache-access-for-low-trust-workflow-triggers):
  > "only these workflow triggers can create or overwrite caches in the default branch's scope: `push`, `workflow_dispatch`, `repository_dispatch`, `delete`, `registry_package`, `page_build`, `schedule`. Runs triggered by any other event that resolves to the default branch are given read-only access to caches in the default branch's scope… This includes triggers whose payload or initiating actor can be influenced by someone outside the repository, such as `pull_request_target`, `issue_comment`, and **`workflow_run`**."
  > "The `pull_request` event is not affected. Caches created by a `pull_request` run are already scoped to the merge ref (`refs/pull/.../merge`) and cannot be written to the default branch's scope."
  > "When a run with read-only cache access tries to save a cache, the save fails but the step and the job do not."（＝保存は起きない、job は継続）
- 同 [「Controlling cache access with cache-mode」Defaults 表](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#controlling-cache-access-with-cache-mode): 「`cache-mode` omitted + Low-trust → **read**」。「Bypassing the default untrusted-trigger cache restriction」節が `cache-mode: write` / `write-only` による明示的回避を公式に認める。
- [Events that trigger workflows — `workflow_run` 行](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run): `GITHUB_REF` = **Default branch**（workflow_run 起動実行は既定 branch 上で動く）。
- 政策版ピン留めの時点整合: changelog [「Read-only Actions cache for untrusted triggers」2026-06-26](https://github.blog/changelog/2026-06-26-read-only-actions-cache-for-untrusted-triggers/) と [「Control GitHub Actions cache access with cache-mode」2026-09-10](https://github.blog/changelog/2026-09-10-control-github-actions-cache-access-with-cache-mode/) — 両機能とも登録参照日 2026-11-14 より前に提供済み。したがって `github-current-2026-11-14` の登録時点でも上記 low-trust 規則は現行だった（2026-11-14 の資料スナップショット自体の再取得はできないので、changelog の機能提供日を時点根拠として正直に区別しておく）。

## 3. ゲート実装との一致（値別同値）

実装: `src/compiler.rs:2220-2256`（`fn cache_mode`、保存可用性は `src/compiler.rs:1856` で save 要求に接続）。

- trusted 列挙（:2235-2244）= `{push, workflow_dispatch, repository_dispatch, delete, registry_package, page_build, schedule}` ＝ **公式 7 イベントと一字一句同じ**。加えて `pull_request` を含むが、PR の scope は `fn scope()`（:1947-1953）で常に `pr-scope-run{r}`（＝公式の merge ref scope）なので `scope != default_branch` 節（:2255）が既に TRUE。`pull_request` の列挙は挙動上冗長で、公式の「pull_request は not affected（default scope に書けない）」と同値。
- 非 trusted × scope=default で FALSE ＝ 公式の「read-only access to caches in the default branch's scope」。**低信頼イベントでも非 default scope への保存は許す**点も公式（制約は default branch scope のみ）と同値。
- `event = workflow_run -> base_branch_r = default_branch_r`（INIT、:497-500）＝ events 表の `GITHUB_REF = Default branch` の実装。
- 明示 cache-mode（:2222-2227）＝公式 bypass 節の実装。restore 側既定 TRUE（read は許可）＝公式の「Restore is skipped only when the mode does not allow reads」と一致。
- 由来自体: `git log -S "低信頼イベント"` は 57b6f2f（Rust 移行）のみ。コードコメント（:2233-2234）「**現行政策で既定の write を許すイベントだけを列挙し**」＝政策忠実の意図が明記されており、防御のため実政策より厳しくした形跡はない（同張 + bypass 実装済み）。

よって POS-matrix-reroute の reroute cache save 定数 FALSE（`benchmarks/untrusted_seed/keychain/README.md` POS 節、`outputs/rust/keychain/POS-matrix-reroute.keychain.log` 37 行目 `is true`）は**実 GitHub 上の既定構成でも同じく起きない**（save は warning 付きで不発）。モデルが保存を「発生させない」のは公式の「save fails… job does not」の正しい抽象。

## 4. 設計-vs-モデルの不一致はコーパス側

v3（`benchmarks/corpus-mut/`、凍結）の reroute 系も同じく `cache-mode` 宣言なしなので同じ遮断（既定 read-only）が妥当で、v3 の実測値（artifact 脚の到達・不達判定）はそのままで有効。

`benchmarks/mutation_gen_v4.py:182-190` の POS 説明文「run 順序は 01<02<10 で **reroute の save が mac の restore より先行**」は、既定設定では GitHub で発生し得ない前提。`benchmarks/mutation_gen.py:33-55` の REROUTE テンプレート（corpus 実ファイル `benchmarks/corpus-mut-v4/POS-matrix-reroute/.github/workflows/02-reroute.yml`）に `cache-mode` 宣言は**なし**（grep でゼロ）。

ラベル影響: POS の期待ラベル（`transfer`/`untrusted_saved`/`untrusted_transfer`）は artifact 脚のみで成立済み（`benchmarks/results/scenario_uapprox/README.md` §2-3、到達 k=5/k=3）。cache 脚は `privileged_untrusted_download` と `possible_privileged_untrusted_use` にのみ効く（両方とも POS の期待リスト外）。したがって**現行ラベルは反転しない**。不一致は「設計意図の記述不足」であってラベル破綻ではない。

## 5. 反転実験（ゲート句だけ置換した変種、ローカル NuSMV 2.7.0）

置換内容（両変種共通）: 保存 guard のゲート節

```
(FALSE | (case event_r1 = v70756c6c5f72657175657374 : v70722d73636f70652d72756e31;
          TRUE : base_branch_r1; esac) != default_branch_r1)   →   (TRUE)
```

（＝「trusted 集合に workflow_run を足した」変種。各 19 箇所、差分は該当 19 行のみ。`cache-mode: write` を YAML へ入れた場合のコンパイラ挙動（:2222-2227 が write を許可）と同じ効果。）

### POS-matrix-reroute（S1 凍結モデルから派生）

`POS-matrix-reroute.S1.gateopen.smv`（sha256 先頭 16 桁 `364a494f2ef32bf0`）、`go_bmc; check_invar_bmc_inc -a zigzag -k 40`、ログ `POS-matrix-reroute.S1.gateopen.log`（EXIT 0、約 8 分）:

| 旗 | ゲート閉（baseline S1） | ゲート開（本実験） | 到達深度 |
|---|---|---|---|
| transfer | 到達 k=5 | 到達 `is false` | 5 |
| untrusted_transfer | 到達 k=5 | 到達 `is false` | 5 |
| untrusted_saved | 到達 k=3 | 到達 `is false` | 3 |
| **privileged_untrusted_download** | 判定なし k≤40 | **到達 `is false`** | **9**（trace 末尾 State 3.10） |
| **possible_privileged_untrusted_use** | 判定なし k≤40 | **到達 `is false`** | **10**（trace 末尾 State 4.11） |
| untrusted_use | true（不達） | true（不達） | — |
| privileged_untrusted_use | true（不達） | true（不達） | — |

深度 9/10 は `scenario_uapprox/README.md` §4 のチェーン長見積り 9–13 と一致。**「ゲートを workflow_run trusted に修正すれば POS cache 脚は届く」が実測で成立** — ただし現実 GitHub でこの設定にするには reroute 側の明示 `cache-mode: write`（公式 bypass）が必須で、既定では save は起きない。`untrusted_use`/`privileged_untrusted_use` が不達のままなのは consumer（mac matrix job）に Library の契約内内容読取り step が無いことによる（possible は may-read 腕で発火）。

### NEG-matrix-keymismatch（probe モデルから派生）

`NEG-matrix-keymismatch.gateopen.smv`（sha256 先頭 16 桁 `bbe3886ffd2d7297`）、ログ `NEG-matrix-keymismatch.gateopen.log`（EXIT 0）:

| 旗 | ゲート閉（baseline） | ゲート開（本実験） |
|---|---|---|
| transfer / untrusted_transfer | 到達 | 到達（artifact 脚は変わらず） |
| untrusted_saved | 到達 | 到達 |
| **privileged_untrusted_download** | 不達 | **不達証明 `is true`**（zigzag、k≤40 内で証明） |
| possible_privileged_untrusted_use | 不達（key 鎖補題 k≤5 で証明済み・gate FALSE を kc に使用） | 単独 INVARSPEC で zigzag k≤40 **判定なし**（`NEG-matrix-keymismatch.gateopen.poss.log`、bound 40 まで no proof・反例なし。捏造せずそのまま記録） |
| untrusted_use / privileged_untrusted_use | true | true |

NEG ラベルの堅牢性は**鍵の静的非交差**にある: ゲート開き NEG モデルでは mac 復元 arm のうち `object_1 & choice…` を持つものが **0 本**（POS gateopen では 18 本。コンパイル時の候補フィルタ `key_rank = ⊥` が save より先に効く）。よって `docs/theory-soundness-draft.md` 対例（188 行付近）の主張 — 「key の不一致は静的に決まり、restore 手順の候補類は常に空。定理 9.7 (ii) の非交差条件が成立し、privileged 利用経路の不達は多世代展開でも救われない」— はゲート開閉に依存しない。download 側の `is true` 証明が実証対応。possible 旗の raw zigzag 未決は baseline でも同じ（未決 6 ペアのひとつで、決着は key 鎖補題側。key 鎖のゲート節 kc は bypass 導入時に不要へ置き換わるが、候補フィルタ 0 本で別鎖が立てられる — lead 側の実装判断）。

## 6. 修正案（コーパス側。compiler.rs は触らない）

擬似 diff:

```diff
--- a/benchmarks/mutation_gen.py
+++ b/benchmarks/mutation_gen.py
@@ REROUTE テンプレート（33-55 行）
 name: Cache Reroute
 on:
   workflow_run:
     workflows: [PR Builder]
     types: [completed]
 permissions:
   actions: read
   contents: read
+cache-mode: write   # github-current-2026-11-14 の low-trust 既定（read-only）を
+                    # 公式 bypass（cache-mode 節「Bypassing the default
+                    # untrusted-trigger cache restriction」）で明示解除する前提の陽性
 jobs:
   reroute:
```

```diff
--- a/benchmarks/mutation_gen_v4.py
+++ b/benchmarks/mutation_gen_v4.py
@@ -185,1 +185,2 @@
-            "run 順序は 01<02<10 で reroute の save が mac の restore より先行 (単一世代量子化を通過)。"
+            "run 順序は 01<02<10 で reroute の save が mac の restore より先行 (単一世代量子化を通過)。"
+            "reroute は workflow_run 起動のため既定は read-only (low-trust 規則)。cache 脚は cache-mode: write 明示に依存する。"
```

- parser は job/workflow レベルの `cache-mode` を読み込み済み（`src/parser.rs:774, 832-841`。job 指定優先）。fragment 内なので `Δ(W)` は増えない。
- NEG 側にも同じ宣言を入れる（cache-mode は POS/NEG 共通テンプレート）。NEG の不達遮断は鍵不一致へ移るが、それは理論側（定理 9.7 (ii)・静的非交差）と本実験の download 証明で担保済み。
- bypass 導入後に POS の cache 脚ラベルを観測値で拡張するなら `privileged_untrusted_download=reachable`・`possible_privileged_untrusted_use=reachable`（本実験のゲート開き変種で到達 9/10）。ただしこれは再コンパイルコーパスでの実測確認が前提。
- `benchmarks/untrusted_seed/keychain/README.md` の NEG 鍵鎖の「ゲート節 kc」（モデル 1588 行目の比較を FALSE に畳む手順）は、bypass 後は候補フィルタ 0 本（`object_1 & choice` arm 不在）に置き換えて再構成が必要。

## 7. docs へ入れるべき正直な 1 文（裁定 (a) 版）

> POS-matrix-reroute の cache 脚（workflow_run 中継の `cache/save`）は `github-current-2026-11-14` の既定設定では GitHub 実機でも不発（low-trust 起動の既定 branch scope 保存は read-only で、公式資料が `workflow_run` を low-trust に明記）。コンパイラの保存ゲート（`src/compiler.rs:2235-2256`）は公式の trusted 7 イベント列挙と同張で逸脱ではなく、cache 脚を生かすには mutation 側の明示 `cache-mode: write`（公式 bypass）が必須である。

## 8. 生成物一覧

- `POS-matrix-reroute.S1.gateopen.smv` / `.nusmv.txt` / `.log` — POS 反転実験（到達 9/10）
- `NEG-matrix-keymismatch.gateopen.smv` / `.nusmv.txt` / `.log` — NEG 堅牢性実験（download 不達証明）
- `NEG-matrix-keymismatch.gateopen.poss.smv` / `.poss.nusmv.txt` / `.poss.log` — NEG possible 単独（k≤40 判定なし）

再現: `<NuSMV> -source <id>.gateopen.nusmv.txt`（`go_bmc; check_invar_bmc_inc -a zigzag -k 40`）。
