# soundness の形式化 — 定理文草案（理論章スケッチ）

状態: 草案。証明未完了の箇所は gap 番号（G1〜G7）で明示する。対応実装は HEAD `adee6dd`（Cache key・Artifact name の matrix 参照と限定 `&&`/`||`/`!` 式解決は `adee6dd` で着地し、`e7811c5` 時点で未解決だった残りは §9.1 の済み/未済み境界に反映する）、意味論の一次資料は [semantics.md](semantics.md)、判定の層分解は [verification-scope.md](verification-scope.md)。

## 0. 記法

| 記号 | 意味 |
|---|---|
| `W` | 入力された workflow 群（YAML）と入力制約 `C`（scenario JSON・CLI 凍結値）の組 |
| `F` | 記述領域である閉じた契約フラグメント（§2） |
| `Δ(W)` | 診断集合。空なら未知領域なし |
| `M(W)` | 変換器が生成する有限遷移系（SMV） |
| `φ` | 履歴（`transfer`・`untrusted_saved`・…・`possible_privileged_untrusted_use` のいずれか）。性質は `AG ¬φ` として検査する |
| `ρ` | 具体実行。`Runs(W,C)` は仮定（§4）のもとで「実在しうる」実行の集合 |
| `π` | `M(W)` の経路。NuSMV の反例は `observed_conditions` と状態差分として与えられる |
| `match(ρ)` | `ρ` を step 境界で追跡語彙（PC・成否・file・object・在庫・epoch・履歴）へ射影したもの |
| `U(v)` | 値・ファイル・object の由来旗（§8 の帰納定義） |

## 1. 動機

実測 3 件が、形式化が支えるべき 3 つの主張の型を示している。

1. unity-builder Windows 原本では 5/7 性質が BMC 帰納（zigzag、bound 0）で閉じた（`outputs/rust/windows-bmc6-e7811c5/probe.log`）。不達の判定は CTL 完全計算だけでなく帰納規則でも得られることを実演しており、エンジン依存の前提 (A7/G3) を明示する必要性を示す
2. producer.yml から echo 1 行を消すと 7 性質すべてが反例ありから不達へ反転した（`outputs/rust/demo-explain2/`）。モデルが「名前が合う」ではなく「書込みの実在」を判定していることの感度実験で、存在層（層 2）の意味論が §5・§6 の証明に実際に使われることを示す
3. analytics-agent について Zizmor は `cache-poisoning [High]×3` を報告し、本検証器は未信頼転送を不達とする（`benchmarks/results/summary.md`）。両者は同じ YAML に相反する判定を出しており、「危険」の定義域と判定根拠を分離して述べねば議論が成立しない。T1/T2 はその分離の形を与える
4. 変異コーパス自己検証（`benchmarks/results/mutation-selfcheck.md`）は期待ラベル×判定の機械照合で、NEG-reroute-keymismatch の `transfer` でラベル（到達）と BMC 証明（不達）が割れた。原因は run 跨ぎ自己循環の想定差と特定でき、ラベル側を訂正済み。抽象境界の主張が実験側でも指摘される双方向の健全化ループとして、定義 3.1 の単一世代量子化と G7 に反映した

## 2. 記述領域 F と診断による分離

定義 2.1（フラグメント）. workflow 群 `W` が `F` に属するのは、次をすべて満たすとき、かつそのときのみとする。

1. 外部条件（event・activity・fork・branch・default branch・repository 既定 write 権限・write token・後続 workflow 存在）がすべて有限候補（FROZENVAR）内で解決する
2. matrix は静的 include/exclude で、軸は scalar または scalar の葉を持つオブジェクト（展開済み job 内で dot 参照）。fail-fast・max-parallel は登録形の範囲
3. env は workflow→job→step の静的展開のみ。動的 env 依存の path を含まない
4. `uses` は `assets/action-references.json` に登録された review 済み SHA の checkout v4・upload/download-artifact v4・cache（combined）・cache/restore・cache/save のみ
5. 各 `run` の本文全体が閉じた契約表（semantics.md §「Action契約と局所処理」表、7 類）に載る形のみで構成される。失敗し得る命令を含む複数命令列は `set -e` をもつ
6. 共有物の name・path・key は静的に解決できる値（matrix 参照と `&&`・`||`・`!` の限定式を含む、解決規則と残りは §9.1）または単一の `steps.<id>.outputs.<key>` 参照で、解決値が列挙候補内
7. workflow_run 接続は上流名・activity・branch filter・completed 時点・default branch 上の存在として登録形で決まる

定義 2.2（診断集合）. `Δ(W)` は `W` のうち上記を破る箇所および未解決値の診断（`shell-contract`、`workspace-path`、`dynamic-selector`、動的 restore-keys、`cache-version`、`workflow-run-activity` など）の集合。`W ∉ F ⇔ Δ(W) ≠ ∅` と同値に定義する。

定義 2.3（判定領域）. 検査状態を `completed-within-finite-model`（`Δ=∅` かつ検査完了）、`completed-with-unknown-coverage`（`Δ≠∅` かつ検査完了）、`completed-no-modeled-shared-object`、`empty-initial-domain`、`non-total-model`、timeout・verification-failed に分離する。真偽判定は後者の 3 つと分離して記録する（semantics.md §「検証結果と条件付き反例」）。

注意. `Δ≠∅` のとき、未知局所処理は追跡語彙への may 効果（keep/remove/create × may-read）として接続される。may 抽象は追跡語彙の外（ネットワーク送信、未追跡 path、外部 side effect）を含まないため、`Δ≠∅` の下での不達は「追跡語彙内の経路なし」以上の主張を持たない。これは「モデル内の CTL が true でも元 workflow 全体の安全性とは扱わない」という実装方針の定式化である。

## 3. 具体実行と抽象関係

定義 3.1（具体実行）. `ρ ∈ Runs(W,C)` を、入力制約 `C` を満たし、次の仕様 S に整合する実行とする。S は (a) GitHub 公式の Cache 共有規則・検索順・scope・cache-mode の現行政策 `github-current-2026-11-14`、(b) 登録済み Action の実ソースが実装する契約、(c) workflow_run 起動規則と permissions 実効値規則。run 数・実行順・成否は仕様内の非決定として量化する。
ただし本検証器の主張は**単一世代量子化**に限る: 各 workflow は高々 1 回起動し、順序は `workflow_run` 依存と needs が決める。job 内では restore が save に先行するから、単一世代で到達する transfer は「別 run の save → この run の restore」のみである。同一 workflow の run 反復（run N の save → run N+1 の restore）を含む実行は `Runs(W,C)` のこの節の意味には含めず、展開問題は **G7** とする（verification-scope.md スコープ外 6）。実測では変異 NEG-reroute-keymismatch の当初ラベルがこの自己循環を想定しており、モデル判定（不達）との突合でラベル側を訂正した（`benchmarks/results/mutation_labels.tsv` 注記、`benchmarks/results/mutation-selfcheck.md`）。

定義 3.2（追跡語彙）. step 境界での射影の成分を次の有限集合とする。job/step の PC と outcome/conclusion、job の cancelled/完了、file 状態（path に対する存在・内容候補・由来旗・共有物経由旗）、object 在庫（名前・member・由来・epoch・version・scope）、Cache 検索順位、履歴フラグ、実効権限。

定義 3.3（抽象関係）. `ρ ≼ π` は `match(ρ)` が `π` の追跡語彙投影と全 step 境界で一致することをいう。`M(W)` は IVAR として scheduler・操作成否・object 選択・未知効果選択を持つから、`M(W)` の経路集合は一般に具体実行の像より大きい（may 方向）。

## 4. 仮定

- A1（Action 契約実在性）: 登録 SHA の Action は §2.4 の契約を実装する。`action-references.json` は review 記録であり、本研究でコードを再実行した記録ではない（semantics.md §「Action契約と局所処理」）。契約の形式文書化と実ソースとの対応証明は **G1**
- A2（政策実在性）: Cache の検索順（現在 scope→PR base→default branch、完全一致→prefix→restore-keys 記述順、同順位は新 epoch 優先）と不変性（同一 scope/key/version は書き換えない）、cache-mode 導出、Artifact の検索・token 対応、workflow_run 起動条件が、政策版 `github-current-2026-11-14` の公式資料と参照 SHA 固定の登録実装と一致する
- A3（有限候補網羅性）: 意思決定に関わる外部条件・値・時計（event/activity/fork/branch/repository 設定/run 数/file 内容候補/保存 epoch/step output 値）の列挙候補集合が、`Runs(W,C)` に現れうる値を含む。branch filter の自由文字列は網羅とみなさない（semantics.md §「実行条件」）ため、含み方はスコープ宣言として **G6** に置く
- A4（内容抽象適合）: file 内容は finite literal 群 ∪ {other} で表し、具体内容が candidate の指す値域に含まれることをもって適合とする。other 由来の digest 一致は具体的な preimage の存在を意味しない（semantics.md §「内容を明示した対照」）。preimage なし一致の測定例は `benchmarks/corpus-gap/GAP-DIGESTPOST-*`（2026-11-29。restore 後 digest 検証の利用守護が flag 遮断に効かない実測）。値相等価類と真の値域の refinement 関係は **G5**
- A5（未知効果の過大近似方向）: `Δ≠∅` の run の局所効果は追跡語彙上の may 選択（keep/remove/create × may-read）であり、常に診断を伴う
- A6（scheduler 実現性）: job 順・post hook 順・step 境界取消は遷移入力として探索される。各モデル遷移の入力値に具体実行上の来歴があることの完全列挙は **G4**
- A7（エンジン正しさ）: NuSMV 2.6.0 が本システム生成 SMV 構文（FROZENVAR/IVAR/INIT/ASSIGN/TRANS/CTLSPEC）に対して正しく、`-ctt`（tableau 変換）による CTL 判定と `check_invar_bmc_inc`（zigzag 帰納）の soundness が成り立つ。engine 側依存は **G3**。付随論点: idle 許し・fairness なしが履歴到達型の性質に及ぼさない影響の定式化も G3 に含む
- A8（初期域と全域性）: 初期集合非空は CTLSPEC FALSE probe で確認ずみとして扱い、`empty-initial-domain`・`non-total-model`・検証失敗は到達性の真偽から分離する

## 5. 定理 T1（反例の実現性）

主張. `W ∈ F`（`Δ(W)=∅`）とし、`π` を `M(W)` における `AG ¬φ` の反例とする。`Θ(π) = observed_conditions ∪ observed_model_assumptions ∪ (経路で使われた IVAR 入力)` が実現可能である、すなわち G4 の実現性表に従い各入力に `Runs(W,C)` 内の来歴が存在するなら、A1〜A4・A6・A7 のもと、`match(ρ) ≼ π` かつ `ρ` が `φ` に到達する `ρ ∈ Runs(W,C)` が存在する。

証明スケッチ. `π` の長さに関する帰納。base は初期制約と probe（A8）から `INIT` の具体化。inductive step では遷移ごとに、(i) FROZENVAR 値は `C` と整合する外部条件の実現（A2）、(ii) 操作成否の IVAR は契約が許す失敗・取消・I/O 成否の実現（A1・A6・G4 の該当行）、(iii) object 選択・Cache 時計は先行保存の在庫と epoch 全順序との整合（A2 の不変性）、(iv) 未知 member 選択は A4 の候補実現、を組み合わせる。契約表の各形の state 変換が concrete semantics の該当形への制限と一致することは G2 のlemma群。`Δ=∅` より may 効果は現れない。□

反例の責任. 定理が「反例は反証義務を負う」ことの形を与える: 反例とともに `Θ(π)` が報告され、実現可能性の判定はこの集合の membership に帰着する。`Δ≠∅` では may 効果（例: 未知 create の遷移）に来歴がない可能性があり主張が落ちる。これは「未知局所効果の過大近似による架空の反例」（semantics.md §「残る実装項目」）の定式化である。

gap: G1・G2・G4（+エンジン A7/G3）。

## 6. 定理 T2（不達の相対性）

主張. (i) `M(W)` の検査が完了し `AG ¬φ = true`（CTL 計算、または `check_invar_bmc_inc` の帰納成立）ならば、A7 のもと `M(W)` のいかなる経路も `φ` を含めない。すなわち抽象意味論での不達が成立する。(ii) さらに `Δ(W)=∅` かつ A1〜A6 が成り立ち、A3 の網羅性が `W` の意思決定に現れる全値を含むなら、`Runs(W,C)` のいかなる実行も `φ` に到達しない。

証明スケッチ. (i) は engine の判定の意味論。(ii) は simulation を構成して示す。関係 `R ⊆ Runs × Paths(M)` を「step 境界で追跡語彙が一致」とし、各具体遷移に対し `M(W)` 側の追走遷移列を構成する。閉じた契約形は G2 の一致 lemma、サービス操作（保存・検索・復元）は A2 が仕様どおりの挙動を保障、実行順は A6 の探索が全 step 境界順を過大に含む。よって `ρ` が `φ` に到達するなら `match(ρ)` は `φ` を含むモデル経路となり、contrapositive が (ii)。抽象方向（may・scheduler 総探索・検索順の候補化）は「具体辺 ⊆ モデル辺」の形に揃っており、この一方向性が不達側の主張を支える。□

相対性の内容. 結論は「`Runs(W,C)` のうち `S` に整合する実行すべてに経路なし」であって、`S` の誤り（政策変更）と `Δ` の増大（新機能の利用）に対しては相対的である。`Δ≠∅` のときは結論を追跡語彙内の不達に縮退させる（定義 2.3 の注意）。Windows 原本の 5/7 は (i) が帰納エンジンで成立した事例であり、(ii) の前提成立（`Δ=∅` か）は診断表と照合して報告する。

gap: G1・G2・G5・G6・G7（+エンジン A7/G3）。

## 7. 定理 T3（必要条件表示規則の正しさ）

主張. `c` を FROZENVAR の Boolean 条件（例 `run0.fork`）とし、`M_c`・`M_¬c` は同一モデルに `c` の初期条件を両側へ加えたものとする。次が成り立つなら、モデル内で `φ` に到達する初期状態はすべて `c` を満たす。すなわち `c` は有限モデル内の `φ` の必要条件である。

1. `Init(M_c) ≠ ∅` かつ `Init(M_¬c) ≠ ∅`（A8 の probe で確認）
2. 両検査が完了し `Δ(W)=∅`
3. `M_c ⊨ ¬AG¬φ`（片側到達）かつ `M_¬c ⊨ AG¬φ`（他側不達）

証明. `c` は FROZENVAR により全経路で不変。よって `Init(M) = Init(M_c) ⊎ Init(M_¬c)` の非交和であり、経路は初期状態を決めれば一意に探索されるから `Reach(φ) ⊆ Reach(M_c) ∪ Reach(M_¬c)`。3 より `Reach(M_¬c) = ∅` であるから `Reach(φ) ⊆ ⟦c⟧`。両側非空の要件は、分割が退化した場合（`c` が唯一の候補値）に「必要条件」が内容を持たなくなることを排除する。□

スコープ. 結論は有限候補集合内の主張である。具体実行への移転は A3 の網羅性（G6）を前提とする追加補題が必要で、非 Boolean 値の「値レベルの必要条件」との区別を表示面でも保つ（semantics.md §「A1〜A5の読取り方」の「どの内容条件でどの property に到達するか」の比較はこれに対応）。両側到達時は十分性のみが示され必要条件は表示しない、片側空・unknown・timeout でも表示しない、という現行規則は定理の前提と 1 対 1 に対応する。

gap: G6（+A8 の probe 正確性は G3 に含む）。

## 8. 由来旗 U の帰納定義と不変条件

定義 8.1（最小不動点）. `U` を以下の規則で閉じる最小集合とする。

- P1（生成）: fork・PR 由来 event の実行で checkout されるファイルは PR 側リポジトリの内容を載せるため `U=true`。default branch 上の信頼済み実行の checkout は `U=false`
- P2（閉じた契約書込み）: 派生値 `v := f(D)`（D は読んだ値・ファイルの集合）に対し `U(v) = ⋁_{d∈D} U(d)`。**無条件の literal 上書きのみ** `D=∅` として旗を消す。復元 file の値や条件に依存する派生書込みは `D ≠ ∅` として継承する（semantics.md §「Artifact」）
- P3（共有物中継）: object の旗は保存瞬間の member 旗の snapshot。復元は file 旗を object の旗に設定し、加えて `via_shared` 旗を立てる。同じ object の再取得で存在・内容・由来を選び直さない
- P4（チャネル）: `echo 'key=value' >> $GITHUB_OUTPUT` の値の旗が `steps.<id>.outputs.<key>` へ乗り、job outputs、needs/env 経由で保持される。その値を download name・cache key・保存 path の選択に使う場合、選択成立条件も旗を継承する
- P5（利用記録と分離公理）: `U=true` の file を内容として読んだ操作は利用履歴に記録する。**ゲート目的の検査専用読取り（digest 比較・`test -f`・診断表示）は内容利用を成立させない**（A2 の分離、semantics.md §「A1〜A5の読取り方」）。ただし由来旗そのものは P2〜P4 の規則で残る

不変条件 I（旗の健全性）. 任意の到達可能状態・任意の追跡値 `v` について、「`v` が PR 影響の入力に data dependency をもつ」なら `U(v)=true`。

証明方針. 遷移数に関する帰納。step ごと、出力値の依存集合 `D` が契約表の形ごとに列挙済みで、かつ P2 の join 閉包と P3/P4 の中継規則が `D` 全体を覆うことを形ごとに確認する（G2 の lemma 群と共用）。無条件 literal 上書きの行のみが reset を許し、その成立条件（`D` が空であること = 復元 file への依存がないこと）が各行の証明義務となる。反転: `flag off ∧ PR 由来利用` の状態は `AG ¬(…)` の反例として機械検査可能であり、この不変条件は回帰性質として実装できる。

gap: G2（契約形ごとの依存集合列挙）、G5（値と内容候補の等価類対応が `D` の定義に必要）。

## 9. gap 集

| id | 内容 | 依存する主張 |
|---|---|---|
| G1 | Action v4 契約の形式文書化（操作ごとの precondition・effect）と実ソースとの対応証明。現状は review 記録 | T1・T2 |
| G2 | 閉じた契約表（7 類、単位の形で約 20 行）と shell 具体 semantics の一致 lemma。grep の既知候補評価と POSIX ERE の差異を含む | T1・T2・不変条件 I |
| G3 | NuSMV エンジン意味論依存: `-ctt` tableau 判定、zigzag 帰納規則の soundness、idle 許し・fairness なしの CTL 不変性 | T1・T2・T3（前提 A7） |
| G4 | IVAR 遷移入力の具體実現可能性表（操作成否・scheduler・object 選択・cache 時計・未知 member）の完全列挙 | T1 の核心 |
| G5 | finite 内容候補 `other` と真の値域の refinement 関係。digest 条件付き経路の正当化に必要 | T2・不変条件 I |
| G6 | 網羅性・時点のスコープ宣言の定理化: branch filter 自由文字列、workflow_run の completed 限定、cache version 同値類、A3 の候補網羅。証明草案 §9.1 | T2・T3 |
| G7 | run 反復の時間軸展开: 同一 workflow の複数世代（run N save → run N+1 restore の自己循環）と世代間の epoch 進行を扱う展開モデルの構成と、単一世代不達からの移転条件。単一世代量子化の範囲は定義 3.1 で固定済み。証明草案 §9.2 | T2 |

### 9.1 G6: 値別忠実性の補題と領域仮定

A3 は「列挙候補集合が `Runs(W,C)` に現れ得る値を含む」ことを要求する。自由文字列は尽くせないため、判定対象ごとに組を分ける。閉じる側は補題で示す。コンパイル済みゲートが候補の上では政策の定義値と値別に同値である、という形である。候補集合の網羅性は仮定として独立に宣言する。以下の補題の結論はすべて A2 の政策バージョン `github-current-2026-11-14` に相対的であり、これが時点のスコープ宣言の内容である。政策が変われば補題と仮定をそのバージョンで確認し直す。T2 の相対性条項と同じ形である。

**branch filter.** 対応するパターン言語 `P_glob` は、リテラルと、`/` を越えない `*` と、`/` を越える `**` からなる文字列（長さ 256 以下）とする。`[ ] + ? { } \` を含むパターンと長さ超過は未対応として `None` に返す（src/filters.rs:6–49）。候補集合 `B(W)` は {main, release, `__other_branch__`}、宣言パターンからの代表像（filters::representative）、job/step の `if` に現れる branch リテラル、入力 run 固定値の和集合である（src/compiler.rs:329–376）。順序付き否定を含む定義値 `branch_filter` は、宣言順に `!` で除外・肯定で再包含を繰り返す（src/filters.rs:52–67）。

補題 9.1（branch filter の値別忠実性）. 非空 branches をもつ発動ゲートについて、全パターンが `P_glob` に属するなら、コンパイル済みゲートは任意の `b ∈ B(W)` に対して `branch_filter(patterns, b) = true` と同値である。

証明スケッチ. ゲートは `branch_filter` が `Some(true)` となる候補だけの論理和である（src/compiler.rs:1559–1562）。branch 変数は FROZENVAR なので経路上の値は単一の選言枝で決まり、枝ごとの成立条件は構築により定義値そのものである。候補のうち 1 つでも `None` があれば節全体が未知の FROZENVAR 1 本に置換され、may が双方向に開くため主張は立たない（src/compiler.rs:1551–1557、診断 branch-pattern）。`__other_branch__` も普通のリテラルとして同じ glob 規則で評価され、特別扱いはない。□

仮定 A3-B（branch 領域の代表性）. 任意の `ρ ∈ Runs(W,C)` について、発動 run の base/head/default の branch 値は `B(W)` に属するか、その filter 判定が `B(W)` の某値と一致する。列挙では discharge できず、スコープ宣言として置く。

**workflow_run activity.** 後続の起動時点は `completed` に限定する。parser は `types` 省略とそれ以外の activity を未対応として診断 workflow-run-activity を出し、「types 省略時も全 activity を網羅したとは扱わない」（src/parser.rs:494–499）。コンパイル済みゲートは上流名一致、上流全 job の完了ラッチ、`activity = completed` の連言である（src/compiler.rs:1565–1582）。activity 候補は宣言 event に対応する集合から決まり、event と activity の合法な組は INIT の論理式で相関として残るため、activity が event と独立な自由文字列になることはない（src/compiler.rs:503–588）。

補題 9.2（completed ゲートの忠実性）. `types: [completed]` を宣言した workflow_run について、後続の起動ゲートは政策 `github-current-2026-11-14` の後続起動規則（上流 run の完了時に発動、conclusion によらない）と候補上の値別で同値である。

証明スケッチ. ゲートの連言枝は、上流名の宣言チェック（不一致は定数 FALSE）、上流全 job の完了ラッチ、INIT で固定された activity 値の 3 本である。job は成否によらず完了として扱われるため、conclusion 非依存の GitHub 規則と一致する。□

仮定 A3-T（起動 activity の領域）. 実行族は `completed` で起動する後続に限る。ほかの activity で起動する run 群は `Runs(W,C)` の外であり、主張領域の制限であって近似ではない。対応する断片条件は定義 2.1.7 である。

**Cache key の同値類.** `Σ` を静的に解決された key 文字列の集合（定義 2.1.6）とする。順位関数 `rank(saved, requested, rk)` は 0（主 key 完全一致）、1（主 key prefix）、2+2i（i 番目の restore-key 完全一致）、3+2i（同 prefix）、⊥（候補外）を取る（src/cache.rs:5–26）。保存署名は `σ = (scope, key 文字列 ∈ Σ, version ラベル)` の組とし、同一 σ の既存 object に対する内容上書きはゲートで禁止する（src/compiler.rs:1843–1859。A2 の不変性規則の実装）。restore 手順（主 key k、restore-keys rk）の候補類は、存在する object のうち `rank(·, k, rk) ≠ ⊥` ∧ version ラベル同一 ∧ scope 比較が成立するものである。候補間では scope 優先、順位、新しい保存 epoch の順で選ぶ（src/compiler.rs:2235–2290, 2326–2368）。version は保存操作と取得操作で共有記号を比較し、別々の抽選にしない（src/compiler.rs:929, 2276–2280）。

補題 9.3（順位の弱順序と選択の忠実性）. `rank` は候補集合上の弱順序（同値類間に順序が入る）を定め、(scope, 順位, epoch) の組は候補上の全順序を定める。コンパイル済み検索式は、候補在庫に対して政策の検索順（現在 scope → PR base → default branch、完全一致 → prefix → restore-keys の記述順、同順位で新しい epoch 優先）と同値に、eligible 集合をこの全順序の最小元以下に制限する。

証明スケッチ. 順位数値の大小関係と、別 object の保存 epoch が経路上異なることは有限 case 解析で確認できる（保存成功ごとに cache_clock が単調増加するため、同一遷移に 2 つの保存は現れない）。選択式では、(scope, 順位) で厳密に優越するか、同順位で epoch が新しい存在候補が 1 つでもある候補のみ選択肢から外される（src/compiler.rs:2347–2368）。よって eligible 集合は空か、(scope, 順位, epoch) の最小元恰好 1 つである。version 比較は共有記号の一致であり、同値類の細分にはならない（src/compiler.rs:929, 2276–2280）。□

仮定 A3-K（key 文字列領域）. `Σ` はコンパイラの静的解決が生成するリテラルの集合と、単一 `steps.<id>.outputs.<key>` 参照の列挙値に限る。matrix 参照、object 派生のない欠損 scalar の空展開、`&&`・`||`・`!` の短絡解決は `adee6dd` で着地済みであり、GitHub の描画と一致する（回帰テストで機械検証）。式内の steps output・github context 参照と比較演算は解決せず原文のまま残り、診断 dynamic-selector により `Δ(W) ≠ ∅` となる。このとき T2 の結論は定義 2.3 の downgrade に従い「追跡語彙内の経路なし」までしか主張しない。解決後の path が workspace・temp・home 外の絶対 path になった壊れ include 行も、workspace-path 診断が出て同様に追跡語彙から外れる。

仮定 A3-V（version 同値ラベル）. version は有限候補の同値ラベルであり、サービスの hash そのものではない（src/compiler.rs:813–859、診断 cache-version）。両側が明示値で固定されればゲートは syntactic equality となり近似は消える。未指定は有限候補上の自由選択であり、一致・不一致の双方へ開く may として扱う。

仮定 A3-R（保持期間）. Cache entry はモデル化した地平内で失効・削除しない。削除は追跡語彙の外である。

**Artifact 名.** 取得側の一致規則は完全一致（trim 後）と source run 制限の連言である。source は同一 run、`workflow_run.id` 参照による上流 run、明示 run ID の位置一致のいずれかで、認証なしは同一 run のみに絞られる（src/compiler.rs:1651–1680）。name が steps output 参照のとき、候補は当該 slot の列挙値のうち trim 後保存名と完全一致するものだけである。空名は named 取得に含めない（src/compiler.rs:1683–1699）。

補題 9.4（名一致の忠実性）. コンパイル済み候補集合は、download-artifact v4 の完全一致規則とモデル在庫の交叉に等しい。`github.event.workflow_run.id` 形の参照は単なる名一致でなく上流 run への参照として保持され、両者は区別される（src/parser.rs:349–350）。patterns 入力と空名全件取得は断片外である（verification-scope.md 3）。□

仮定 A3-N（名候補領域）. 保存側 name は静的解決値（matrix 解決を含む）と slot の program 解析列挙値からのみ生成される。未解決 name は dynamic-selector 診断により `Δ(W) ≠ ∅` となる。

A3-B・A3-T・A3-K・A3-V・A3-R・A3-N の和集合が A3 の展開である。T2・T3 の前提は「各領域仮定が与えられた W について成立すること」と `Δ(W) = ∅` の連言に決まり、T3 の具体への移転補題は A3-B のもと補題 9.1 の値別忠実性へ分解される。

### 9.2 G7: k 世代展開と飽和移転

定義 3.1 は各 workflow の実行を高々 1 回に量化し、初期在庫は空、object は保存ラッチでのみ存在する（src/compiler.rs:905–948）。よって単一世代モデルは「run N の保存が同一断片の後続世代の restore に見える」可視性を表現しない。NEG-reroute-keymismatch の当初ラベルはこの可視性を想定し、モデル判定との突合でラベル側が訂正された（§1 の 4 項目め、`benchmarks/results/mutation_labels.tsv`）。

定義 9.5（k 世代展開）. `Runs_k(W,C)` は各 workflow を世代 1..k に展開し、世代内の順序を needs と `workflow_run` 依存で従来どおり与え、同一 workflow では世代 n を世代 n+1 に先行させる実行族とする。Cache 在庫は世代末の状態を次世代へ引き継いで進化し、epoch は（世代番号, 世代内 cache_clock）の辞書順へ拡張する。`M_k(W)` はこれに対応する遷移系とする。

定義 9.6（飽和単一世代モデル）. `M_sat(W)` は単一世代モデルの初期在庫に、保存可能署名 `SaveSig(W)`（scope × `Σ` × version ラベル領域の積で、A3-K・A3-V により有限。scope 領域は branch 候補に加え per-run の PR スコープ定数 `pr-scope-run{r}` を含むこと。含まないと PR 宣言 entry の代表が消え移転系が破れる。付録 A.7 要注意 A.32）の各 σ に対し epoch 最大代表 object を 1 つ以上もつ変形である。代表の member 存在と由来旗 U は INIT で自由（may）にとる。`M_sat^pt(W)` は代表を restore 手順ごとに 1 組（σ × restore 点）へ増やし、内容を各代表で独立に INIT 自由にとった restore 点飽和版とする。符号化条件 C1′〜C5（2026-11-28 確定。付録 G7 定義 A.11・A.19・A.21。C3・C5 の省略は反例 A.17・A.20 で反証レベル）: C1′ 代表の version DEFINE は σ の宣言操作の version 記号へ字面固定、C2′ 代表の配置 run は σ の宣言 run と同一（scope 式同式）で全配置先の候補フィルタを通過、C3 代表の member 領域は配置先（restore 点）側の追跡ファイル集合から構築、C4 代表は保存分岐の object フィルタ（src/compiler.rs:2418–2420）と `cache_save_count`（src/compiler.rs:1807–1814）に含めない、C5 保存側の在庫由来拒否 2 箇所（衝突ゲートの disjunction src/compiler.rs:1844–1859 と combined armed の exact 読み src/compiler.rs:2425–2428 を `exact^dec` へ置換）から代表を除外する。C5 のもと A2 非上書きは宣言 object 間の対についてのみ保持され、代表と宣言保存の併存を許す（may 増加方向。変種 (i)⁺、定義 A.21）。

定理 9.7（交差なし移転）. 次が成立とする。(i) save/restore の key・version の解決は世代不変（静的解決か同一 job 内に閉じる）。(ii) 任意の restore 手順 r と任意の σ ∈ SaveSig(W) について、r の候補類が空である。すなわち `rank = ⊥`、または scope 比較不成立、または両側の明示 version ラベルが異なり一致し得ない。このとき単一世代の不達（`M(W) ⊨ AG¬φ`、transfer 型履歴 φ）はすべての世代に昇り、`Runs_k(W,C)` は φ に到達しない。

証明スケッチ. k 帰納。k=1 は単一世代判定そのものである。条件 (ii) と補題 9.3 により、世代 1 の在庫由来の全 object に対してあらゆる restore 手順の候補集合が空であり、世代 1 が作る在庫の署名は `SaveSig(W)` に含まれるから、この性質は世代帰還で不変である。よって世代 n+1 の restore 側は新しい遷移を作らず、到達状態集合は世代 1 の状態と在庫符号の積に分解して φ を満たさない。□

この条件は解決済み key と明示 version からの静的検査で決まり、機械的に検証できる。署名と restore 言語が交差する設定では定理 9.7 の条件 (ii) が成立せず、昇りに必要なのが飽和の構成である。陽性例 POS-reroute-unity は交差する設定の実例で、単一世代モデルでも transfer は到達する（期待ラベルと一致）。

定理 9.8（飽和移転、未完了）. 定理 9.7 の (i) に加え、同一 scope/key/version の非上書きが経路ごとに成立するとする。このとき restore 点飽和モデル（定義 9.6、C1′〜C5、変種 (i)⁺）による旗射影リフティング `M_k(W) ≼_φ M_sat^{pt,(i)⁺}(W)` が各履歴旗 φ について成立し（定義 A.10 の φ 別形。時点一致版・一致版は不成立、要注意 A.18）、`M_sat^{pt,(i)⁺}(W) ⊨ AG¬φ ⟹` すべての k で `Runs_k(W,C)` は φ に到達しない。旗閉包は transfer 系 3・利用系 3 が補題 A.14・A.15、untrusted_saved が補題 A.23（いずれも (i)⁺ のもと。原パッケージの健全性は反例 A.16 で、(i) 狭義は反例 A.20 で破れる）。残るは世代跨ぎの形式化（未証明点 (b)）、全 φ 同時版（R-3）、内容レベル（R-4、G5 の後継）。

証明スケッチ. 3 段。(1) 内容の経路別対応: 非上書き補題により経路内で σ の object 内容は高々 1 つ（保存成功が 1 回）に定まるので、対応する代表は INIT でその内容にとれる。そもそも保存されない σ なら代表の内容は may のまま自由である。(2) epoch 支配: 代表は epoch 最大なので、同一 σ を覆う restore は単一世代モデルでも実 object より代表を先に選び、restore の追跡効果（member・U・via_shared 更新）は代表経由に帰着して (1) と整合する。(3) 順位跨ぎの妨げ: restore 点より後続に保存される高順位署名 σ' があると、飽和在庫は σ' の保存を前倒ししてしまい、restore の選択が実 object から σ' 代表へ変わる。σ' の内容は本来の保存時点で決まるので、同一代表が 2 つの restore 点で要求される内容を同時には満たせない場合がある。σ × restore 点ごとの代表（`M_sat^pt`）はこの対応を各 restore 点で独立にとれるようにする構成である。(1)-(3) により k 世代モデルの各遷移に M_sat^pt の対応する遷移が構成できる。□（スケッチ）（注記 2026-11-28: このスケッチはステップ単位シミュレーションの旧構造。同形は反例 A.3・A.6・A.16 で壊れ、現在の定式化は φ 別旗リフティング（定義 A.10）と変種 (i)⁺（定義 A.21）による置換。現状の証明状況は未証明点 (a) と付録 A.5・A.6）

未証明点. (a) restore 点飽和の同時充足は [付録 G7](theory-g7-appendix.md) A.4 で配置条件 (P) が反証され（反例 A.6・補題 A.7）、救済 A.8 の φ 射影リフティング（定義 A.10・A.11 の C1〜C3）へ置き換わった。A.5 で旗閉包は 7 旗中 6 旗（transfer 系 3・利用系 3。補題 A.14・A.15）で証明済み。ただし **untrusted_saved では現状パッケージが健全でない**（反例 A.16: 代表が衝突ゲートで保存を永久に遮り、飽和側 AG ¬untrusted_saved が真で具体側 k=1 到達。定理 9.8 の移転推論自体の破綻）。代表のメンバ領域を restore 点側にとる C3 は必要条件（反例 A.17）。残務は R-1〜R-4（付録 A.5 末尾）で、R-1 の保存側修正は lead 決定 **変種 (i)⁺**（衝突ゲートと combined armed の exact 読みの 2 箇所から代表を除外。定義 A.19・A.21。(i) 狭義は反例 A.20 で不足が判明）とし、旗閉包は補題 A.23 で閉了。**A.7 で移転系（系 A.28）が任意 k で閉じた**（世代吸収・carrier 代表化則 A.27。補題 A.22 項目 2 は反例 A.29 で破れ、A.27 (c) の skip-replay 版に置換。scope 範囲への PR 定数 inclusion は定義 9.6 に反映済み）。本鎖の必須残務は付録 A.7.3 表の #3（C2′「代表配置の全配置成立」の実現可能性。エンコーダ側 `--saturation` 実装と同時確定）のみ。(b) 世代跨ぎの辞書順 epoch と PR base 移動の形式化 — A.7 要注意 A.30 により移転鎖は通らず、効くのは定理 9.7 (ii)・9.8 静的検査と Runs→M_k 具体鎖（M_k 定義の FROZENVAR 世代別/共有読み、`pr-scope-run{r}` の世代共有性）。(c) concurrency 取消 — 移転鎖では一律 ¬cancelled で決着（要注意 A.31）。残るのは M_k 過大近似側と T1 実現可能性。(d) A3-R を外して保持期限・削除を認めた場合、飽和在庫が早期に消える側の実行を許し不変性が壊れるため、地平を保持期限内に縛る定式化が必要になる（[付録 G7](theory-g7-appendix.md) A.1 で条件付き補題と期限加算案を提示。単一世代 k=1 では未使用期限により自動成立）。(e) 飽和 object 数 `|SaveSig| × restore 点数` の状態コストと検査可能性への影響。

対例. NEG-reroute-keymismatch は、中継 workflow が保存する Cache キーを復元側と別値にした陰性である。当初ラベルは run 跨ぎ自己循環の可視性を想定し、モデル判定との突合でラベル側が訂正された（§1 の 4 項目めの記録）。現在の期待ラベルは artifact 脚（PR→download）経由で transfer=reachable・untrusted_transfer=reachable であり、不達を主張するのは possible_privileged_untrusted_use のみである（陰性の主眼は cache→mac の利用経路の遮断。`benchmarks/results/mutation_labels.tsv`）。key の不一致は静的に決まり、restore 手順の候補類は中継が保存する署名に対して常に空だから、定理 9.7 の非交差条件 (ii) が成立する。よって privileged 利用経路の不達は多世代展開でも救われない。当初ラベルが想定した自己循環は、判定ではなく証明義務の形を変える。単一世代では restore 点ごとの候補類の空性で足り、多世代では静的非交差の検査が必要になる。A3 は run 数を決定入力に数え、現在の実装はこれを 1 に固定した制限である。G7 はその固定値での判定を任意 k へ昇す条件の宣言であり、key 部分の条件（署名集合と restore 言語の静的非交差）は解決済み key の検査で決まる。

## 10. 差別化の位置づけ

パターン静的解析（Zizmor・CodeQL の actions クエリ）は「YAML の形が危ない集合に属するか」の帰属判定であり、経路の実在性も不達の証明も出力しない。本検証器の主張の構造は、一方向健全性の組になる: 過大近似方向（may 抽象・scheduler 総探索）が T2 により不達に証拠力を与え、同じ過大近似が T1 により反例に実現条件（`Θ(π)` の提示義務）を課す。analytics-agent での Zizmor `cache-poisoning ×3` と不達の不一致は、裁定不能な対立ではなく、「定義域の差を §2 で固定し、不達主張は T2、反例主張は T1 の責任ルールで評価する」という比較の枠組みそのものを要求している。差別化はこの枠組みの説明として書く。
