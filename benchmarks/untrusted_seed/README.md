# untrusted 系 latch のシード補題（seed lemma）

## 問い

unity 系（push / workflow_dispatch 起動のみ）で `untrusted_saved` と
`possible_privileged_untrusted_use` が k≤40 でも決着しなかった。反例は見つからず、
帰納も閉じない。これは「taint の種がないために空的に不達」であることを
構文検査 + k-induction で機械的に確定した。

## 手順

1. `check.py <model>.probe.smv ...`
   - コンパイル済みモデルから untrusted 系（`*_untrusted` 全変数 + latch 6 個
     `untrusted_saved / untrusted_transfer / untrusted_use /
     privileged_untrusted_use / possible_privileged_untrusted_use /
     privileged_untrusted_download`）を収集
   - 全変数の `init` が FALSE であること、TRUE を生む各腕の条件・右辺が
     「PR イベント比較（`event_rN = pull_request[...]`）」か「系内の変数参照」
     でゲートされていることを検査
   - PR が全イベント域から除外され、構文検査の指摘がなくても到達性は未判定とする。
     系の論理和の否定 `!(∨fam)` を候補の不変条件としてNuSMVで検査する
   - 各モデルの隣に `<model>.probe.smv.invariant.txt`（不変条件の変数列）を書く
2. `prove.sh`（dev コンテナ内）
   - 既存 INVARSPEC を除去し、単一の `INVARSPEC !(∨fam)` を追加した
     `<id>.seedinv.smv` を生成
   - `NuSMV -source` で `go_bmc; bmc_pick_state -r; check_invar_bmc_inc -a zigzag -k 3`
   - ログに `is true` が出れば **機械検証付きの到達不能証明**（k-induction）。
     判定は検証器側の決着であり、補題の「なぜ閉じるか」の説明が check.py の構文検査

## 結果（2026-11-28、HEAD の 2119832 世代モデル）

- 構文検査で指摘なし・PR 域外: `oss-unity-windows`（系 71 変数）、
  `oss-unity-mac`（36）、`BASE-unity-mac`（36）、`BASE-publish-alone`（8）、
  `oss-analytics-agent`（8）、`NEG-trusted-source`（49）
- PR シードあり（補題不适用、taint は実在しうる）: `oss-analytics-agent-full`、
  `POS-matrix-reroute`、`NEG-matrix-keymismatch`、`POS-reroute-unity`、
  `NEG-reroute-keymismatch`、`NEG-scope-pr-direct`
- k-induction 証明結果: **6 構成すべてで `!(∨fam)` が成立**（zigzag、k≤3、
  2–7 秒、2026-11-28）。ログ `outputs/rust/seed-lemma/<id>.prove.log`（NuSMV
  2.6.0・remote）と `<id>.prove-local27.log`（ローカル再走）。
  2026-11-28 以降の運用は **Mac Studio ローカルのみ**:
  `/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV -source <id>.nusmv-local.txt`
  （32 GB・Docker 不要。ローカル 2.7.0 でも 6/6 成立、最大 4 秒）
- **checker v2 の拡張リストでの再証明（2026-11-28 午後）**: check.py v2 は
  変数系を拡げ（75/40/40/10/10/51、case なし direct stutter の latch 追加）、
  その完全な不変リストでも再証明済み（`<id>.seedinv-v2.smv` →
  `<id>.prove-v2.log`、NuSMV 2.7.0 ローカル、6/6 `is true`、最長 3 秒）。
  ログと不変リストの対応は v2 で完全

## 意味

- push / workflow_dispatch のみの設定では untrusted 系 latch は空的に不達。
  未決だった unity-mac / unity-windows の 2 性質と BASE-unity-mac の
  `possible_privileged_untrusted_use` は「証明済み・不達」（k-induction の
  機械検証）に格上げされ、未決リストから外れる
- PR を含む設定（agent-full、reroute/matrix 変異）には適用できない。
  ここの未決は genuine のまま
- 構造的な理由: taint の発生源は (a) PR イベントによる influence、
  (b) cache/artifact 復元時の保存物由来、(c) opaque 実行による既存
  untrusted∧shared ファイルからの伝播、の 3 系統だけで、(b)(c) はいずれも
  先に untrusted を要求する。PR が無ければ種が無く、系は初期 FALSE から動かない

## 既知の注意

- `check.py` は保守的（DEFINE 参照を追わない）。違反が出る場合、右辺が
  `shell_expr_N` 等の DEFINE 参照か定数 FALSE ガードの死腕の可能性がある。
  到達性の判定は NuSMV の帰納検査の結果に基づく
- `NEG-scope-pr-direct` の違反 2 件はいずれも PR あり設定側（補題不适用）で、
  片方は条件が定数 FALSE の死腕、片方は `shell_expr_3` の DEFINE 参照
- `check.py` は補助の構文検査（出力の `checker_version` 参照）で、判定の根拠は
  NuSMV ログ（`prove.sh` の k-induction `is true` 決着）側にある
- checker v2（2026-11-28）から case なし直接更新 `next(var) := <式>;` も走査し、
  解析できない更新形は黙って無視せず `unknown_arms`（UNKNOWN）に記録する。
  `unknown_arms` が非空でより強い安全側結論（PR あり / 違反あり）も無い場合、
  結論は「不定」となり「不達」を主張しない（fail-safe）。また direct 更新しか
  持たなかった latch（`untrusted_use` 等）が family に入るため、v2 で再実行すると
  上記の系変数カウントは +2〜4 増える。
  回帰テスト: `bash check_selftest.sh`

- checker v3 では、指摘がない場合も `seeded: null` として、到達性を断定しない。
