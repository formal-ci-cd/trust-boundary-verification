# Ladder レーン（合成はしご: 保存可否 → キー一致 → 利用、期待値事前登録 → 実測）

実行: 2026-11-28 夜、Mac Studio ローカルのみ。
NuSMV 2.7.0（`/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV`、CUDD 2.4.1）。
コンパイラ: `target/debug/workflow-smv`（HEAD、OFF 既定・`--saturation` なし）。`src/**` 読取のみ、git add/commit なし。

## 目的（A2 裁定後の体系）

cache 書き込みゲート（`trusted 7 イベント ∨ scope != default_branch`、`src/compiler.rs:2220-2256`）は
**登録政策どおりで正しい**（A2 裁定 (a)、`benchmarks/results/cache-gate-a2/README.md`）。
workflow_run 起動 run は既定で default branch scope に保存不可（low-trust 規則）、
明示 `cache-mode: write` が公式 bypass。よってラベルは 2 体系:

- `expected_current` — 既定（bypass なし）= 保存不発
- `expected_with_bypass` — run2 に `cache-mode: write` を置いた場合 = 段階進行

登録ファイル: `benchmarks/results/ladder_labels.tsv`（実行前に登録）。
A2 裁定前の v0 登録（`expected_if_gate_fixed` 体系）は `benchmarks/results/ladder_labels_v0_discarded.tsv` にリネームして保持（捏造・事後書き換えなしの証跡）。

## 構成（`benchmarks/corpus-ladder/`、各 YAML 10〜18 行・matrix なし・literal キー）

全構成共通の 2 段骨格（POS-matrix-reroute の最小化形）:
run1=`01-pr-builder.yml`（pull_request、`echo > test-project/Library/state.unitylib`→upload-artifact `pr-dist`）、
run2=`02-reroute.yml`（workflow_run、download-artifact→`actions/cache/save@v4` key `K1-unity-library`）。

| 構成 | run2 cache-mode | run3 消費者（`03-consumer.yml`、push・permissions ブロックなし=default_write） |
|---|---|---|
| LADDER-save | なし（既定=read-only） | なし（保存のみ） |
| LADDER-save-open | `cache-mode: write` | なし（保存のみ） |
| LADDER-hit | `cache-mode: write` | `cache/restore` key `K1-unity-library` 完全一致 + `run: echo`（Library を読まない） |
| LADDER-use | `cache-mode: write` | restore K1 + `uses: ./`（build→Library 連鎖・opaque may-read） |
| LADDER-miss | `cache-mode: write` | restore key `K9-unity-library`（K1 と静的非交差）+ run steps |

PR と workflow_run は別 run（`on:` で分離）。キーは同一文字列で version 記号共有（hit）、非交差（miss）。

## 手順（再現: `bash benchmarks/results/ladder/run_ladder.sh`）

compile（`$BIN compile <ymls> --output out.smv`）→ probe 化（CTLSPEC/INVARSPEC 除去 + 7 旗 `INVARSPEC !flag`）→
`go_bmc; bmc_pick_state -r; check_invar_bmc_inc -a zigzag -k 40`（perl alarm で 300 s ガード、macOS に `timeout` がないため）→
段階プローブとして別に `INVARSPEC !object_1`（save object、`*.smv.map.json` の object_1=cache/K1-unity-library、job1 step1 の save、actor=2 & pc_j1=s1 ガード）。
`is true` = 不達証明 / `is false` = 到達（反例トレースの最深 State を併記）。

## 判定表（登録期待 vs 実測 vs 段階プローブ）

到達は `is false`（到達深度 k）、不達は `is true`（zigzag 証明、k≤40 内で決着・全 1 秒級）。

| 旗 | save（gate 閉） | save-open | hit | use | miss |
|---|---|---|---|---|---|
| transfer | 到達 k2（artifact 脚） | 到達 k2 | 到達 k2 | 到達 k2 | 到達 k2 |
| untrusted_saved | 到達 k4（artifact 脚のみ） | 到達 k4（cache 脚も） | 到達 k4 | 到達 k3 | 到達 k4 |
| untrusted_transfer | 到達 k3（artifact 脚） | 到達 k3 | 到達 k4（cache 脚含む） | 到達 k4 | 到達 k3 |
| privileged_untrusted_download | 不達証明 | 不達証明（restore なし） | **到達 k5** | **到達 k5** | **不達証明** |
| untrusted_use | 不達証明 | 不達証明 | 不達証明 | 不達証明（契約内 read なし） | 不達証明 |
| privileged_untrusted_use | 不達証明 | 不達証明 | 不達証明 | 不達証明 | 不達証明 |
| possible_privileged_untrusted_use | 不達証明 | 不達証明 | 不達証明（読取り step なし） | **到達 k6** | **不達証明** |
| **段階プローブ `!object_1`** | **is true＝保存不発（段階0停止）** | is false＝保存成立 k2 | is false k2 | is false k2 | **is false k2＝保存成立** |

**対帳結果: 5 構成 × 7 旗 + 段階プローブ、登録期待と実測の食い違いゼロ**（`ladder_labels.tsv` と逐項対応）。
補強観測: gate 閉モデルの save 守護は `(FALSE | (case event_r1=PR: pr-scope-run1; TRUE: base_branch_r1; esac) != default_branch_r1)`（`LADDER-save.smv:188`、5 箇所）で workflow_run+INIT 相等により定数 FALSE。bypass 版では同一守護が `TRUE` に畳まれる（`LADDER-save-open.smv:188`）。cache-gate-a2 のゲート開き変種実験と独立に、**YAML 側の公式 bypass 記法だけで**同じ段階進行が再現した。

## 段階停止の結論（現在モデル）

- LADDER-save（既定・bypass なし）: **段階 0 停止**。保存不発（object_1 不達証明）。artifact 脚（transfer/untrusted_transfer/untrusted_saved）は到達しており、停止が cache 保存点で起きていることを分離して示す。
- LADDER-save-open（bypass あり）: **段階 0 通過**（object_1 保存成立 k2）。保存可否 rung が両方向から固定された。
- LADDER-hit（bypass あり）: **段階 1 到達**（キー完全一致 restore 成立、download k5）。段階 2 は不達（読取り step なし＝期待どおり）。
- LADDER-use（bypass あり）: **段階 2 到達**（possible k6、build→Library may-read 腕）。
- LADDER-miss（bypass あり）: **段階 0 通過 → 段階 1 停止**。第一の確認の答え: **bypass 下では鍵不一致対照でも保存までは成立する**（object_1 到達 k2）。restore 候補は鍵静的非交差で空、download/possible は不達証明。cache-gate-a2 §5 の NEG gate-open 実測（download 単独 `is true`・候補 0 本）と整合。
- 既定系（bypass なし）では hit/use/miss の骨格も LADDER-save と同じ**段階 0 停止**になる（同一守护の定数 FALSE。hit/use/miss の YAML は bypass を含むため既定系の実測は LADDER-save が担う、という分担を登録ファイルに明記済み）。

## 実行順序の証拠（mtime）

```
-rw-------@ 1 bob staff 3400 Nov 28 22:35 benchmarks/results/ladder_labels_v0_discarded.tsv   ← v0 登録（裁定前）
Nov 28 22:37 benchmarks/corpus-ladder/LADDER-{save,hit,use,miss}/.github/workflows/01-pr-builder.yml・02-reroute.yml（bypass なし雛形）・03-consumer.yml
-rw-------@ 1 bob staff 3730 Nov 28 22:42 benchmarks/results/ladder_labels.tsv                ← 新体系登録（bypass 記法導入前の登録）
Nov 28 22:43 benchmarks/corpus-ladder/LADDER-{hit,use,miss}/.github/workflows/02-reroute.yml  ← cache-mode: write 追記（登録後）
Nov 28 22:44 benchmarks/corpus-ladder/LADDER-save-open/.github/workflows/*.yml                ← bypass 変種作成（登録後）
Nov 28 22:46 benchmarks/results/ladder/LADDER-*.compile.log / *.probe.log / *.stage0.log（実測）
```

順序: v0 登録(22:35) → 雛形 YAML(22:37) → [A2 裁定受信] → 新体系登録(22:42) → bypass 設定(22:43-44) → 実測(22:46)。
**新体系の期待値登録は bypass 設定・実測の両方より前**。22:46 直前の初回試走は compile の出力上書き拒否（rc=1）と `timeout` 不在（EXIT 127）で判定を 1 つも出しておらず、生成物は削除済み（捏造防止の正直記録）。

## (F) 設定修正の記録（期待値の意味不変）

1. workflow-smv は出力先既存を拒否 → 実行前に当レーン生成物を削除するようスクリプト化。モデル意味不変。
2. macOS に `timeout`/`gtimeout` なし → `perl -e 'alarm 300; exec @ARGV'` で 300 s ガード。判定意味不変。
3. compile 警告・候補フィルタ診断: 5 構成とも `diagnostics: []`（literal キーのため dynamic-selector/workspace-path 診断なし）。NuSMV 側の `single-value variable ... stored as a constant` WARNING は定数畳み込みの確認であって異常でない。YAML の変更は lead 裁定後の `cache-mode: write` 追加のみで、登録済みの 2 体系（current / with_bypass）の定義そのもの。

## if-fixed（bypass）体系の再検証手順

`benchmarks/corpus-ladder/LADDER-save-open` ほか 4 構成で `bash benchmarks/results/ladder/run_ladder.sh` を再実行するだけ（ゲート政策が将来変わった場合は bypass なし YAML に戻して同じスクリプト；期待値の差し替えは必ず実行前に `ladder_labels.tsv` へ行う）。
