# パターン網羅表 — チャネル × 防御・選択機構

列 = 保存物の受け渡りを成立・遮断する GitHub Actions 側の機構（または消費者の自衛）。行 = 未信頼データを producer から consumer へ運ぶチャネル。

セルの語彙: **コーパス id**（実測済み。本表の新パターンは `benchmarks/corpus-pat/`、判定は `outputs/rust/corpus-pat/README.md`）/ **宣言範囲外（n）** = `docs/verification-scope.md` の「各層の既知のスコープ外」第 n 項 / **適用なし** = 設計上その機構がチャネルに作用しない / **未網羅** = 範囲内だがまだ実体がない。

## 本体マトリクス

| チャネル \ 機構 | イベント信頼区別 (cache-mode/low-trust) | scope 遮断 | 鍵 exact | 鍵 prefix | restore-keys 順位 | version ラベル | epoch (同順位の新しさ) | 非上書きゲート | member/path 在庫 | token↔upstream run | 消費者自衛 (digest / permissions / download-only / attest) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **Artifact 跨 run** (upload→download via workflow_run) | artifact-a1 組（PR→reroute 成立）; corpus/hazmat-workflow-run | 適用なし（run 束縛がスコープ相当→token 列） | 適用なし（名前は exact 一致のみ） | 適用なし | 適用なし | 適用なし | 適用なし（artifact は名前在庫。跨 run 反復は範囲外 6） | 適用なし | 宣言範囲外 (3)（artifact-ids・空名全件・glob 取得） | **PAT-TOKEN**（同名でもトリガー run 以外から届かない: 7 旗すべて不達） | artifact-a2 / artifact-a4 / artifact-a3・boundary-download-only / artifact-a5 |
| **Cache 選択** (save→restore 鍵検索) | LADDER-save / LADDER-save-open（`cache-mode: write` 開閉対）。ours-bmc-v4bypass の公式 bypass 実測 | **PAT-SCOPE-PRI**（PR scope 保存は既成するが push consumer に不可視: untrusted_transfer 不達）+ NEG-scope-pr-direct | POS-reroute-unity / LADDER-hit | **PAT-RANK-PREFIX**（exact 不在→prefix rank1 で汚染保存に届く） | **PAT-RKEYS-LATE / PAT-RKEYS-EARLY / PAT-RKEYS-EARLY-RACE**（同 rank 候補で epoch 反転対 + 順序制約なしの競合変異）。動的 restore-keys は宣言範囲外 (3) | **PAT-VER-MISMATCH**（label 不一致で restore 候補 0: download 不達。label は hash ではない範囲注記）。鍵不一致对照 NEG-reroute-keymismatch / NEG-matrix-keymismatch | **PAT-EPOCH-A / PAT-EPOCH-B**（同一 σ の競合は非上書きで不発が決定的。epoch 勝敗が意味を持つのは別 name 候補 = RKEYS 列）。run 反復時系列は範囲外 6 | **PAT-NOOVERWRITE**（同一 name+scope+version の 2 本目は常に不発: aux `!(object_0 & object_1)` が is true。全旗不達） | **PAT-MEMBER-FILTER**（保存時 path 在庫 {data} のみ。在庫外 `cdir/extra` は restore で生成されず read 不達） | 適用なし（cache restore に token selector なし。権限は別列） | digest=artifact-a2 が cache 脚でも機能（A2 分離）。permissions=boundary-full。未網羅: cache で復元した**内容**に対する restore 後の digest 検証の単独対照（GAP-SELFDEF は restore 前ゲート側のみ実体化） |
| **条件チャネル** (steps/needs outputs → `if:` 発火) | **PAT-COND-FIRE / PAT-COND-NEG**（low-trust run の未信頼 step output が privileged restore の発火を支配。1 行反転で download ✗/✓） | 未網羅: `if:` の branch-scope 項（`github.base_ref` 等）による発火制御 | 適用なし | 適用なし | 適用なし | 適用なし | 適用なし | **GAP-COND-SAVE-FIRE / GAP-COND-SAVE-NEG**（未信頼 output の `if:` が保存発火を支配。FIRE で untrusted_saved 到達、NEG で object 不発を aux 実証） | 適用なし | 適用なし | **GAP-SELFDEF-ON / GAP-SELFDEF-OFF**（`needs.*.outputs` の digest フラグによる restore 自己条件化。結論: **cache 経路の旗を 1 つも止めない** — `if:` は発火守護のみで候補フィルタは guard slot を見ない。aux で守護自体の非自明さも実証: ON の guard-blocks-restore `is true` / OFF の guardless-restore-on-mismatch 反転 d12） |
| **同一 run job 連鎖** (needs outputs / needs 順序) | 適用なし | 適用なし | 適用なし | 適用なし | **PAT-RKEYS-LATE/EARLY**（needs 順序が epoch 比較の前提であることの発見は RACE 変異に記録） | 適用なし | 適用なし | 適用なし | 適用なし | 適用なし | **GAP-NEEDSFAIL-fail / GAP-NEEDSFAIL-ok**（`exit 1` → had_failure_j → 下流 needs 不成立 → skip 連鎖を実測証明。成功側は exit 0 で強制されないことも NEEDSFAIL-ok の aux で判明） |
| **branch-scope** (PR scope / base / default branch) | 適用なし | NEG-scope-pr-direct + **PAT-SCOPE-PRI**（PR 保存 vs 同一 key の default 保存の競合で default が選択される） | **PAT-SCOPE-PRI**（同 key 跨 scope の選択順位） | **GAP-BASESCOPE-develop / GAP-BASESCOPE-main**（scope 継承の選択対。順位は存在集合相対の規則で、交织により aux 直接証明は不可と判定。README §4 の不一致 2 件に記録） | 適用なし | 適用なし | 適用なし | 適用なし | 適用なし | 適用なし | 適用なし |

## 補足

- 列の境界: 「イベント信頼区別」は保存書き込み側（cache-mode ゲート）と consumer 起動側（workflow_run trigger 信頼）の両方を含む。artifact の run 束縛は「token↔upstream run」列に置いた（`github.token` 認証 + `workflow_run.id` selector の合成で決まるため）。
- 範囲外セルの参照先はすべて `docs/verification-scope.md`（(1) concurrency/競合詳細、(3) 既存 remote object・動的 selector、(6) run 反復時系列、(7) 動的 key/path）。PAT-RKEYS-EARLY-RACE の中間 epoch 競合は (1) の「入力外 run との競合」ではなく**入力 run 間の scheduler 交错**で、これは範囲内として RACE 変異に実体化した。
- 未網羅セルは意図的に残した（実体を作らないことで「検証した」と言わない）。2026-11-29 の corpus-gap 追加分で `if:` 付き cache save、base scope 継承、needs 失敗連鎖は実体化済み。残る主要セル: cache 復元内容の restore 後 digest 検証の単独対照（2026-11-29 の GAP-SELFDEF 対で needs-outputs 自己条件化セルは実体化済み、防御は cache 旗を止めないと実測）。実測は `outputs/rust/corpus-gap/README.md`（登録→生成→計測の mtime と不一致 4 件つき）。
- 実測の旗（7 本）と層の対応は `docs/verification-scope.md`「性質と層の対応」に同一。パターンの期待値登録は `benchmarks/results/corpus_pat_labels.tsv`（登録→生成→計測の mtime 証拠は `outputs/rust/corpus-pat/README.md`）。
