# 付録 G7: A3-R の保持期限条件と restore 点飽和の選択順序

状態: 作業用付録。[本文 §9.2](theory-soundness-draft.md#92-g7-k世代展開と飽和移転) の定理 9.8 未証明点 (d)（保持期限・削除）と未証明点 (a)（restore 点飽和の同時充足）の一部に対応する。本文は編集しない。本文の読み分けが必要な箇所は要注意リンクを張る。本書の変更はこのファイルのみで、`src/**`・`benchmarks/**` は無変更（コードは読取のみ）。
記法は本文 §0 に継承する。付録局所の記法は次の 5 つ: `L(σ)` は保存先署名 σ ∈ `SaveSig(W)` の保持期限（政策値。A2 の版 `github-current-2026-11-14` に相対的）。`t` は実時間のモデル時計（A.1 の救済案で導入）。`H` はモデル地平（世代数 k と経路長の上界から決まる最大時刻）。`δ` は時計の粒度。`⪯` は定義 A.4 の候補順序。
コード参照の行番号は作業ツリー HEAD の読取り値で、本文が固定した `adee6dd` からのずれを含む（本文の src/compiler.rs:2326–2368 は本ツリーでは 2344–2370 付近）。関数名を併記する。

## A.1 保持期限による A3-R の破れと条件付き補題

事実（政策）。Artifacts は既定 90 日保持で設定により変更可、Cache entry は 7 日間未使用で自動削除され、さらに容量上限による退避（eviction）がある。数値は政策版 `github-current-2026-11-14` に相対的で、A2 の資料側でピン留めする。出典は文末。

観察（実装エンコーディング）。次の 3 点が「削除なし」を A3-R として固定している。

1. object の存在は latch で、保存成功後に取り消されない（`self.ts.latch(&obj.id, effect)`、src/compiler.rs:1880）
2. 同一 σ の再保存は既存 object の存続中ゲートで禁止される（`requirements.push(not(&collisions))`、src/compiler.rs:1843–1859）
3. 時計は `cache_clock` の単調時計で、保存成功のたびに 1 増える（src/compiler.rs:1861–1877）。経過時間を表さないため、期限の到来に割り込む遷移をモデルに置く手段がない

したがって [§9.1 仮定 A3-R](theory-soundness-draft.md#91-g6-値別忠実性の補題と領域仮定)（Cache entry はモデル化した地平内で失効・削除しない）はこのエンコーディングを正確にする宣言であり、単調時計モデルはその否定を表現できない。要注意: A3-R の現状文は地平についての無条件の宣言である。補題 A.1 は同じ内容を σ と restore 点ごとの条件へ分解するので、地平が保持期限を超えうる設定では現状文のままでは使えない。

シナリオ（YAML。断片 `F` 内: key は静的解決、登録 Action、動的先選択なし）。3 本の workflow を時系列順に並べた例で、`a` が保存、`c` が別 workflow の同一キー復元である。

```yaml
# (a) 0 日め。default branch の trusted run。内容 U=false。scope = main
name: warm
on:
  push:
    branches: [main]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache@v4          # 登録形 combined（save）
        with:
          path: ~/.npm
          key: build-deps-pinned

# --- 7 日め以降: σ = (main, build-deps-pinned, v) の entry が未使用期限で
#     削除される。実時間側の事象であり、モデルの追跡語彙にも遷移関係にも
#     対応する変数がない ---

# (b) 92 日め。branch feature の PR 由来 run（定義 8.1 P1 より内容 U=true、
#     scope = feature）。同一キー build-deps-pinned を保存する。
#     実在: 削除済みなので衝突せず保存成功。
#     モデル: (a) の latch が残るので not-collisions が恒久的に効き、
#     保存成功の遷移が存在しない。
name: poison-window
on:
  push:
    branches: [feature]
jobs:
  warm2:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache@v4
        with:
          path: ~/.npm
          key: build-deps-pinned

# (c) 93 日め。(b) に workflow_run で接続される privileged 側。
#     同一キーを復元する。
#     実在: (b) の object を選ぶ。モデル: 候補は (a) の object のみ。
name: consume
on:
  workflow_run:
    workflows: [poison-window]
    types: [completed]
jobs:
  privileged:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4  # 登録形 cache/restore
        with:
          path: ~/.npm
          key: build-deps-pinned
```

SMV 側のラベル変化（追跡語彙への射影。`o0` は (a) の object、`o1` は (b) の object、`untrusted_transfer` は履歴 latch、φ は transfer 型履歴）。

| 時点 | o0 | o1 | epoch(o1) | untrusted_transfer |
|---|---|---|---|---|
| モデル・(a) 保存後 | true | false | — | false |
| モデル・(b) 通過後 | true（latch 不取消） | false | 付与されない（保存遷移なし） | false |
| モデル・(c) 復元後 | true | false | — | false（`AG ¬φ` が立つ） |
| 実在・(a) から 7 日後 | 削除済み | false | — | false |
| 実在・(b) 通過後 | （消滅） | true | 新値 | false |
| 実在・(c) 復元後 | （消滅） | 選択 | 新値 | true（φ 到達） |

`o0: true → false` の遷移はモデル側に存在しない。latch は取り消せず、A3-R は宣言にとどまるから、追跡語彙・遷移関係のどちらの意味でもモデルの外である。

破れの方向の切り分け。

- 保存側: 期限切れ後の同一 σ 再保存は実在にあるがモデルにない遷移である。`Runs_k(W,C)` の実行がモデルから落ちるため、不達主張（transfer 経路なし）はこのシナリオで健全性を失う。NEG 系の主眼である特権経路の遮断主張が同じ穴に落ちる
- 復元側: モデルは実在で削除済みの在庫を latch で候補に保ち続ける。選択・member・`U` が存在前提で動くため、T1 側では来歴の discharged しない架空反例になる。(b) を省いた (a)→(c) の 2 段でも、実在が miss の restore に対してモデルは (a) の exact hit を追跡する
- scope の語りの変化: 復元側の可視性は source run の scope から導かれる（`source_scope = scope(run(source))`、`fn cache_candidates`、src/compiler.rs:2236–2291）。保存先 object の消滅はその scope の候補の消滅と同義である。Artifact では source run 参照も run の消滅で無効化する（[§9.1 Artifact 名](theory-soundness-draft.md#91-g6-値別忠実性の補題と領域仮定) の一致規則）

補題 A.1（条件付き A3-R。保持期限を無制限と仮定する限り保つ）. 保持政策 `L: SaveSig(W) → ℕ ∪ {∞}` と地平 `H` をとり、`Runs_k(W,C)` の経路 π について次を仮定する。π 上の任意の restore `r` と、r が候補うとする σ について、r の直前の最終保存 `save_last(σ,r)` から r までの実時間区間に、期限切れ削除も容量退避も起きていない。すなわち `t(r) − t(save_last(σ,r)) ≤ L(σ)` であり、区間中に容量上限への到達がない。この条件を満たす π に対して次が成り立つ。在庫は π の追跡範囲で単調（σ は一度存在すれば地平内で消えない）。非上書き規則（A2）は latch（src/compiler.rs:1880）と not-collisions ゲート（src/compiler.rs:1843–1859）のもとで政策と一致する。よってこの条件の下で A3-R は π について成り、T2・T1 の移転はこの点で損なわれない。特に `L ≡ ∞` のとき、全区間条件は自明で、全経路・全 k で成り立つ。

証明. step 境界に関する帰納 1 段。区間条件より、保存から読取りまで σ の存在が連続し、削除・退避の割込み遷移が経路に現れない。モデル側の在庫変数への効果は保存成功の latch（1880）のみで、選択効果は在庫を保存する。保存側は、存在の連続性により、地平内で非衝突と A2 の非上書き不変性が同値になり、ゲートと政策の一致が step を渡る。以上で抽象関係（定義 3.3）の状態一致が π の全 step で保たれ、A3-R の内容（地平内で失効・削除しない）が π に復元される。`L ≡ ∞` は区間条件を自明に満たす。□

系 A.2（単一世代ではほぼ空に成立）. 単一世代量子化（定義 3.1）では初期在庫が空で、在庫の生成から読取りまでが同一 run 内に閉じる。run は job 6 時間・workflow 72 時間の実行時間上限（政策事実。A2 でピン留め）をもつから、未使用期限（最短 7 日）による削除は地平内に入らない。よって k=1 の T2 主張に対しては、未使用期限の側で A3-R は自動的に満たされる。容量退避はこの系が覆わない。A3-R が実質的に効くのは G7（定義 9.5 の世代跨ぎ在庫引き継ぎ）と飽和モデル（定義 9.6）である。

救済（1 案: 期限加算を世代ラベルに組み込む）. モデルに単調な実時間時計 `t ∈ 0..H` を足す（IVAR。進み方は scheduler 選択で、制約 `next(t) ≥ t`）。object ごとに期限ラベルを epoch と同一の目盛りで与え、可視性と衝突判定を生存条件付きに置き換える。

- `e(o) := c_save(o) + ⌈L(σ(o)) / δ⌉`（`c_save(o)` は保存成功時の `cache_clock` 値。src/compiler.rs:1866–1877 の epoch 付与と同じ分岐で確定する）
- 可視 guard（`let available = and([...])`、src/compiler.rs:2283–2288）を `available'(o) := exists(o) ∧ t ≤ e(o)` に置換する
- 衝突ゲートを `not (∃ o'. exists(o') ∧ sameσ(o', o) ∧ t ≤ e(o'))` に置換する。有効期限を越えた後の同一 σ 再保存が許され、新旧の順序は `t` の単調性で決まる
- 退化条件: `H ≤ min_σ e(σ)` のとき `available' ≡ available` かつ衝突ゲートも現状と同式で、現在のエンコーディング（補題 A.1 の `L ≡ ∞` の場合）に戻る。これが未証明点 (d) の地平を保持期限内に縛る定式化に対応する

限界の正直な書き分け。この案は定式化の書き換えであって証明ではない。`t` の追加は A3 の時計候補の網羅（`t` の進み方の列挙）と G4 の IVAR 実現可能性表への転記を要求し、定義 9.5 の epoch 辞書順は `(t, cache_clock)` の組へ組み直す必要がある。これらの証明義務は本付録では減らない。

## A.2 restore 点飽和の同時選択の非一意性と全順序案

事実（選択式の現状）。restore の選択は 2 段である。(1) eligible 判定は `(scope_rank, key_rank, epoch)` の比較で、`let better = or(...)`（src/compiler.rs:2347–2370）が scope か順位が厳密に優越、または同 scope 同順位で epoch が新しい候補が 1 つでもあれば自分を選択肢から外す。(2) 実選択は IVAR `choice_j{j}_s{s}` が eligible の論理和 `(g_i ∧ choice = i)` から 1 つを選ぶ（src/compiler.rs:2394–2408）で、制約は `(success ∧ hit) → selected` と `(success ∧ ¬hit) → choice = 0` の 2 本である。choice の番号付けは insertion-index（objects 配列の `position(...) + 1`、src/compiler.rs:2396–2399）だが、ID として使われるだけで順序の役割は持たない。第 4 のタイブレークはない。

事実（具体モデルは同順位を決着できない対を作れない）。`cache_clock` は保存成功のたびに厳密増加し、epoch を厳密に異ならせる（src/compiler.rs:1861–1877）。同一 σ の共存は not-collisions（src/compiler.rs:1843–1859）が遮り、同一キー別 version は version 共有記号の一致（src/compiler.rs:2283–2288）で候補から落ちる。よって具体モデルの経路上では、同 scope・同順位・同 epoch の候補対が作れず、eligible は空か恰好 1 元である。[補題 9.3](theory-soundness-draft.md#91-g6-値別忠実性の補題と領域仮定) の括弧書き（保存成功ごとに cache_clock が単調増加するため、同一遷移に 2 つの保存は現れない）はまさにこの同順位排除の議論であり、主張の範囲は具体モデルのコンパイル済み選択である。破れるのは、飽和モデル（定義 9.6）でこの結論が暗黙に転用される箇所である。要注意: [§9.2 定理 9.8 証明スケッチ (2)](theory-soundness-draft.md#92-g7-k世代展開と飽和移転) の epoch 最大代表の論法。

反例 A.3（同時飽和は一意化されない）. restore 手順 r は主 key `build-1`、restore-keys `[build-]`。`M_sat^pt(W)` は定義 9.6 より、restore 点ごとに (σ × restore 点) の代表を INIT に置く。σ_a = (main, `build-alpha`, v)、σ_b = (main, `build-beta`, v) をとる。両者は `build-` の prefix 一致で順位 3（`3 + 2i` の `i = 0`。src/cache.rs:5–26）、scope_rank 0 で同列である。定義 9.6 の epoch 最大は σ 単位の文なので、`epoch_a = epoch_b = 1` の INIT 配置は許容される。member 存在と由来旗 U は INIT 自由なので、a に `U=false`、b に `U=true` を許す。抽象遷移系（状態ラベル: 復元元 / 出力 U / 履歴）は次の 5 状態。

```
                      q0: a,b ∈ INIT、ep_a = ep_b = 1
                          better(a) = false、better(b) = false
                          ⇒ eligible = {a, b}（2 元）
                    ／                              ＼
      choice = idx(a)                                choice = idx(b)
                v                                          v
        q1: 復元 = via_a                          q2: 復元 = via_b
            U_out = false                            U_out = true
                v                                          v
        q3: step 境界（履歴フラグ立たず）          q4: transfer latch（φ 到達）
```

評価。q0 で `better(a)` は b との比較のみから決まり、`epoch_b > epoch_a` は `1 > 1` で false。`better(b)` も対称に false。よって両者 eligible であり、制約 `(success ∧ hit) → selected` は `choice = idx(a)` にも `choice = idx(b)` も満たす。q0 から 1 遷移の後続が 2 本出るから、同一 restore 手順の同時選択が一意化されない。

位置づけ。これは健全性の反例ではない。`M_k(W) ≼ M_sat^pt(W)` の向きは「任意の具体遷移に対応するモデル遷移が存在」であり、余分な分岐はシミュレーション関係そのものを壊さない。壊れるのは次の 2 つである。第一に完全側で、飽和モデルの `AG ¬φ` は `U=true` 代表を経由する架空分岐で不利になる。第二に構成側で、定理 9.8 スケッチ (2) の同一 σ を覆う restore は代表を先に選ぶという論法は、代表 2 つが同順位・同 epoch で並んだとき、どちらが対応先かを epoch 最大が定めないため、restore 点ごとの内容対応（スケッチ (1)）が関数として定義できない。後者は [§9.2 未証明点 (a)](theory-soundness-draft.md#92-g7-k世代展開と飽和移転) の復元点飽和の同時充足が全経路で成立する件の構想部分に相当する。

定義 A.4（候補順序の全順序化。提案）. `cand(r)` 上のモデル選択順序 `⪯` を `(scope_rank, key_rank, epoch（新しい保存を優先）, insertion-index)` の辞書式順序と定める。insertion-index はコンパイラが object を生成した順（objects 配列の position。choice の番号付け src/compiler.rs:2396–2399 がそのまま流用できる）。選択式は eligible を `⪯` 最小恰好 1 元へ制限する。SMV では、自分より `⪯` で小さい eligible があれば choice から禁じる節を選択制約に足す形で表現できる（既存の better 節と同型）。

命題 A.5（一意性と、残る義務）. `⪯` は全順序だから、eligible 集合は空か `⪯` 最小元恰好 1 元である（直ちに従う）。反例 A.3 の決着のつかない対は insertion-index で切れて、`a ⪯ b` の分岐のみが残る。ただし、この縮約がシミュレーション関係と両立することは順序の定義だけでは決まらない。配置条件 (P) が必要である: `M_k(W)` の任意の経路・任意の restore 点で、具体 restore が選んだ object の σ の代表が、当該 restore 点の飽和候補のうち `⪯` 最小であること。配置が (P) を破るとき、具体遷移の対応先が縮約で消え、`M_k(W) ≼ M_sat^pt(W)` が壊れる。(P) の検証は、順序を固定した後の未証明点 (a) の残務として残る。

既実装の cache 選択との対応（読取結果に基づく対応表。rank と epoch の選択に対する照合）。

| 提案の成分 | 実装位置 | 対応 |
|---|---|---|
| scope | `scope_rank`（same → base → default の順。`fn cache_candidates`、src/compiler.rs:2236–2291） | 対応する |
| rank | `key_rank`（src/cache.rs:5–26。restore 手順ごとの候補列挙で同じ規則を適用） | 対応する |
| epoch | 同 scope・同順位の決着が新 epoch 優先（`other_epoch > obj_epoch`、src/compiler.rs:2347–2370）。A2 政策の同順位は新 epoch 優先と一致 | 対応する |
| insertion-index | 未実装。第 4 の決着規則がない。具体モデルでは epoch が決着済みなので到達不能であり、現状の実装には不要に等しい。本提案はモデル側の追加 | 対応しない（新規） |
| epoch 完全一致時の政策の選び方 | 政策版の資料に同順位・同一時刻の同値への方針規定が見当たらない。具体モデルでは到達不能だが、飽和代表の INIT 配置では到達しうる（反例 A.3） | 不明 |

## A.3 前進と残りの切り分け

前進した部分。補題 A.1・系 A.2（A3-R の条件付き化と単一世代での免除）、救済案 1 件（epoch への期限加算と退化条件）、反例 A.3（同時飽和の非一意性）、定義 A.4（静的全順序の提案）、命題 A.5（一意性と残務の分離）、選択順序の実装対応表。

残る未決点（本文 (a)(d) の細分化を含む。優先順）。

1. 命題 A.5 の配置条件 (P): 本ファイル次節 A.4 で反証済み（反例 A.6。補題 A.7 より非退化の W では配置では成らない）。残務は A.4 末尾の 3 件に置換: `≼_φ` の定義と旗閉包証明、保存側の対応遷移（未証明点 (a) の拡張）、内容一致の G5 移管
2. 救済案の時間基盤: 実時間時計 `t` の A3 候補網羅と G4 実現可能性表への転記、`L(σ)` の政策値化、epoch 辞書順の `(t, cache_clock)` への組み直し。未証明点 (d) の残務
3. 反例 A.3 の分岐と取消の相互作用（未証明点 (c) の concurrency 取消）は未着手
4. 飽和 object 数の状態コスト（未証明点 (e)）は未着手

## A.4 配置条件 (P) の反例。同一 restore 点での順位先取り

要注意（A.2・A.3 との矛盾の記録）。本節は命題 A.5 の配置条件 (P) を非退化の W で反証する。破れは配置の不出来ではなく配置の存在そのものに関わる。よって前の記述は次の 3 点で含みが変わる。第一に [A.2 命題 A.5](#a2-restore-点飽和の同時選択の非一意性と全順序案) の「反例 A.3 の決着のつかない対は insertion-index で切れて、`a ⪯ b` の分岐のみが残る」はモデル内部の主張としては成るが、シミュレーション上の主張としては成らない（`⪯` 最小は具体選択に追随しない。反例 A.6）。第二に A.3 の残る未決点 #1「(P) の検証」の内容は、本節の救済 A.8 による関係の置換に置き換わる。第三に定義 A.4（`⪯` が全順序であること）と反例 A.3 の位置づけ（健全性の反例ではない）は不変。付随してもう一つ: 反例 A.3 の q0 の解析（`eligible = {a, b}`）は、主 key `build-1` の飽和代表が a・b を先取りしないことを暗黙に仮定している。これが成るのは `SaveSig` の `Σ` が保存側に宣言された key に限られる場合だけで、restore 側の宣言 key も積に含まれば q0 の eligible は空になる。`SaveSig` の範囲限定は本文定義 9.6 の未確認点として残す。本節の反例 A.6 はその限定に依存しない（σ_b が保存手順の実署名として陽に W へ現れる）。

本節局所の記法: `Cand_sat(r)` は restore 点 r の飽和候補集合（定義 9.6 の (σ × r) 代表の σ の集合）。`Best(π, r)` は経路 π の具体 restore が r で hit して選んだ署名。`≼_φ` は救済 A.8 の φ 射影一致。

反例 A.6（順位先取り。2 workflow・2 save・1 restore。k=1 で足りる）。断片 `F` 内（key は静的解決、登録 Action、動的先選択なし）で version は両側明示値 v に固定（A3-V の明示ケース。ゲートは syntactic equality で近似残りが消える）。2 つめの save `s_b` は restore `r` と同一 job の後続 step に置く（job 内で restore は save に先行する。定義 3.1）。

```yaml
# (s_a) workflow 1: seed。main への push。build-alpha を保存
name: seed
on:
  push:
    branches: [main]
jobs:
  warm:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/save@v4          # 登録形 cache/save
        with:
          path: ~/.npm
          key: build-alpha

# (r, s_b) workflow 2: consume。seed の completed で起動。
#     r で主 key build-1（restore-keys build-）を復元し、その後 s_b で
#     build-1 を保存する。r の時点で σ_b は世代内・step 順とも未保存。
name: consume
on:
  workflow_run:
    workflows: [seed]
    types: [completed]
jobs:
  use:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4        # 登録形 cache/restore
        with:
          path: ~/.npm
          key: build-1
          restore-keys: |
            build-
      - uses: actions/cache/save@v4
        with:
          path: ~/.npm
          key: build-1
```

σ_a = (main, `build-alpha`, v)、σ_b = (main, `build-1`, v) とおく。σ_b は s_b の保存署名として W に現れるので、`SaveSig(W)` の範囲解釈に依らず membership が決まる。

具体側。経路 π*: `s_a` 成功で o_a（σ_a、epoch (1,1)）が在庫（k=1）。restore r の候補は {o_a} のみ。r での順位は σ_b が 0（主 key 完全一致）、σ_a が 3（`build-` prefix 一致。`3 + 2i` の `i = 0`。src/cache.rs:5–26）。scope は両者 main（scope_rank 一致）。具体 restore は o_a を hit で選ぶ。この遷移はすべての k ≥ 1 で `M_k(W)` の遷移である。

飽和側。`Cand_sat(r) ∋ rep_{σ_a,r}, rep_{σ_b,r}`（定義 9.6。restore 点より後続に保存される署名の代表も置く。これこそ定理 9.8 スケッチ (3) の σ' の状況である）。`⪯` の比較は第一成分 scope_rank が一致、第二成分 key_rank が 0 < 3 で決着し、epoch（第 3 キー）と insertion-index（第 4 キー）の値は比較に届かない。定義 A.4 の eligible 制限を使えば飽和 restore は `rep_{σ_b,r}` を強制選択する。制限を外しても既存の better 節（scope か順位が厳密に優越すれば排除。`let better = or(...)`、src/compiler.rs:2347–2370）が `rep_{σ_a,r}` を eligible から外す。いずれの場合も `M_sat^pt(W)` 側に π* の restore と一致する遷移がなく、シミュレーション辺が欠ける。よって (P) は (π*, r) で破れる。

配置の case 分解。`rep_{σ_a,r}` を救いうる INIT の次元は 4 つあるがすべて通らない。

| 次元 | 通らない理由 |
|---|---|
| epoch（第 3 キー） | `⪯` は第二成分 key_rank で決着済み。比較に届かない |
| insertion-index（第 4 キー） | 同上 |
| version ラベル | 両側明示値 v。不一致化は別署名になる |
| 代表の存在 | 飽和は定義により全 σ ∈ `SaveSig(W)` へ代表を置く |

よって「代表 epoch と具体 run 順序のつじつま」を確認する前に、静的な順位で破れる。定義 9.6 の σ 単位 epoch 最大を含む epoch の順序制約の類では、この反例は防げない。

破れの分類。P-1（静的厳密先取り）: r の時点で未保存（後続でのみ保存、または W 全体で未保存）の σ′ の代表が (scope_rank, key_rank) の厳密小で先行する。反例 A.6 は P-1 であり、`build-1` の保存手順を消しても（σ_b が Σ に残る範囲解釈では）同じ先取りが起きる。P-2（選択の経路依存）: σ_a と σ_c が同静的順位で、seed の 2 保存の成否 IVAR により一方だけ保存される 2 経路がそれぞれ σ_a・σ_c を選ぶと、`⪯` 最小は配置で決まり π に依存しないので、両経路に同時に追随できない。P-2 は反例 A.3 の同順位対を選択側から見たもの。

補題 A.7（障害判定と退化ケースの特徴づけ）. 次の (a)(b) のいずれかが成れば、INIT の epoch と insertion-index の任意の配置に対して (P) は r で偽である。(a) `Best(·, r)` が経路に依存する。(b) ある経路 π と、`⪯` の第 1・2 成分が `Best(π, r)` より厳密に小さい `Cand_sat(r)` の元 σ′ が存在する。理由は (a) が `⪯` 最小の一意性、(b) が第 1・2 成分が (σ, r) の静的値であり後続キーで覆せないこと。逆に `Best(·, r)` が恒値 σ* で厳密先行の可視 σ′ がなければ、r で (P) を満たす配置は存在する（同静的順位の競合は insertion-index を σ* の代表側で厳密に小さくして決着する。σ 単位 epoch 最大のもとでは全代表が epoch 域の上限で第 3 キーが退化するので第 4 キーに委ねる。代表は restore 点ごとに複製されるので、異なる restore 点の要求は対象を共有せず同時にとれる）。以上より (P) が W の全経路で成るのは、各 restore 点の選択が退化しているとき（常に同一 σ が選ばれ、厳密先行の飽和候補がない）、かつそのときのみである。退化ケースは定理 9.7 の非交差条件 (ii) と同じ近傍にあり、飽和はそこで選択を変えない。非退化の W で必要なのは配置でなく関係の置換である。

救済 A.8（1 案: 関係を φ 射影リフティングへ置き換える。`⪯` は遷移関係を制限しない）. 配置を追うのをやめる。追跡語彙のうち φ の履歴旗が依存する成分（由来旗 U_out、via_shared、transfer / untrusted_saved ラッチ）に制限した一致 `≼_φ` を定義する。遷移関係は現状の eligible 判定と choice IVAR のまま据え置く: (scope_rank, key_rank, epoch) 判定 + eligible 中自由選択（src/compiler.rs:2394–2408。A.4 の insertion-index 節と eligible 縮約はモデルから導入しない）。定理が要求する関係を、同時一意化されたステップ一致ではなく、経路別の旗リフティングに置き換える: `M_k(W)` の任意の φ 到達経路 π に対し、`M_sat^pt(W)` に同じ φ 射影をもつ経路が存在する。r での選択は飽和の順位で強制されても（P-1）、代表の U と member 存在は INIT 自由（定義 9.6）なので、実際に選ばれた代表の旗で、具体が選んだ σ の旗を再現できる。反例 A.3 の `U=true` 分岐は余分な分岐として残り `AG ¬φ` を不利にするが、これは may 過大近似の本性であり、修復せず受け入れる（完備側の定理の前提を重くする方向なので移転は壊れない）。`⪯` は完備側証明での決定化（余分な分岐へ入らないための枝選び）の定義補助としてのみ残す。

実装との距離は 0 行: src/compiler.rs:2394–2408 は A.8 の前提とする IVAR 自由選択であり、撤回するのは未実装のモデル側追加（A.2 対応表の insertion-index の行）だけである。配置の注意 1 点: 飽和代表の epoch は具体の保存時刻を反映せず共通値にとる。同静的順位・同一 epoch なら better 節は両者を生かし witness が追随できるが、反映した瞬間 `other_epoch > obj_epoch` で一方が ineligible になり、P-2 が配置由来の実障害に変わる。

隣接する破れ（記録。`≼_φ` が必要になる別の動機）。r の主 key は静的解決値なので、飽和モデルは rank 0 の (scope, 主 key, v) 代表を常に持ち、hit が恒真になる。よって具体の miss 遷移（先行保存が失敗した経路）は full ステップ一致でも対応を欠く。これは (P) の文面（オブジェクト選んだ restore についてのみ述べる）には含まれないが、full の関係がステップ単位一致を諦めざるを得ないことを示す。`≼_φ` の側では miss を U=false 代表の hit で受ける（非信頼転送なしの同値）。

本方針での残務（A.3 の残る未決点の更新。#2〜#4 は不変。旧 #1 は A.6・A.7 により反証なので、次の 3 件に置換）。

1. `≼_φ` のリフティング関係の定義と、φ 型別（transfer、untrusted_saved、possible_privileged_untrusted_use）の旗閉包の証明。miss 側を U=false 代表で受ける件の旗閉包を含む
2. 保存側の対応遷移: 具体の σ の保存成功は、飽和モデルでは代表が σ を占有するため衝突ゲート（not-collisions、src/compiler.rs:1843–1859）で遮られる。省略される保存の latch（src/compiler.rs:1880）・epoch 付与（src/compiler.rs:1861–1877）・履歴旗との対応は新規の証明義務で、未証明点 (a) の拡張。参考: [§9.2 未証明点 (a)](theory-soundness-draft.md#92-g7-k世代展開と飽和移転)
3. 内容レベルの一致は `≼_φ` で保持されない。digest・内容条件依存の経路はスコープ外に落ち、G5 の refinement 義務へ委ねる（スケッチ (1) の内容対応の後継）

## A.5 救済 A.8 義務①: ≼_φ の定義と旗閉包

A.4 残務 1（「`≼_φ` のリフティング関係の定義と、φ 型別（transfer、untrusted_saved、possible_privileged_untrusted_use）の旗閉包の証明。miss 側を U=false 代表で受ける件の旗閉包を含む」）を本節で扱う。追跡語彙 V_φ の定義（定義 A.9）、対応関係 ≼_φ の確定（定義 A.10）、飽和表現の符号化条件 C1〜C3（定義 A.11）を置き、restore 可用性（補題 A.12）、担ぎ手（キャリア）補題（補題 A.13）、転送系・利用系の旗閉包（補題 A.14・補題 A.15）まで閉じる。他方、untrusted_saved については救済 A.8 の現状パッケージで旗閉包が成立しない（反例 A.16）。これは閉包の欠落（不完全性）ではなく、飽和側 AG ¬φ から具体側非到達を演じる推論の健全性破綻である。また代表のメンバ領域を保存側にとる読みでは利用系も破れる（反例 A.17）。C3 は実装上の選択肢ではなく反例レベルで必要である。既存行は編集しないので、A.4 残務リストとの対応関係は本節末尾の対応表で述べる。行番号は HEAD e190bce で再検証した値である（前文の作業ツリー表記規約に従う）。

前提（A.4 から引き継ぎ）。飽和表現 M_sat^pt(W) は restore 点 pt ごとに各 σ ∈ Sig_k^pt(W) の代表 o_σ^pt を初期在庫に置き、選択は ⪯^pt（定義 A.4 の ⪯ を restore 点に局所化したもの）で固定される。代表の epoch は具体の保存時刻を反映しない共通値にとる（A.4 配置の注意。同一 epoch なら better 節の epoch 比較が全代表に対して FALSE になる）。選択器は現状の eligible 判定と choice IVAR のまま（src/compiler.rs:2351–2411）、保存側は現状の符号化（src/compiler.rs:1834–1891）に従う。本節の定義・補題はすべてこの前提の下で述べる。

### 定義 A.9（追跡語彙 V_φ = Φ_hist ∪ Φ_sup と実装変数への対応）

Φ_hist は判定対象の履歴旗そのものからなる。7 旗すべて src/compiler.rs:314–327 のループで boolean・初期 FALSE・CTLSPEC `no_X = AG !X`（src/compiler.rs:324–326）として宣言される。latch は update(name, guard, "TRUE")（src/smv.rs:99–102）なので単調であり、各旗は経路上で一度 TRUE なら以降 TRUE である。

| Φ_hist の旗 | latch 地点 | 発火条件（guard） |
|---|---|---|
| transfer | src/compiler.rs:1914 | restore 遷移 effect（src/compiler.rs:1901）= 成功 ∧ available ∧ ¬better ∧ 対象 object の存在 ∧ choice = index |
| untrusted_saved | src/compiler.rs:1890 | save effect（src/compiler.rs:1839–1863）∧ origin（src/compiler.rs:1882–1883） |
| untrusted_transfer | src/compiler.rs:1917 | transfer の effect ∧ {id}_untrusted（src/compiler.rs:1916） |
| privileged_untrusted_download | src/compiler.rs:1918–1921 | untrusted_transfer ∧ privilege(j, "any-write")（src/compiler.rs:1478–1518） |
| untrusted_use | src/compiler.rs:1977 | Read 成功 ∧ n ∧ n_untrusted ∧ n_shared（src/compiler.rs:1970–1976） |
| privileged_untrusted_use | src/compiler.rs:1979–1980 | untrusted_use ∧ privilege(j, "any-write") |
| possible_privileged_untrusted_use | src/compiler.rs:1981–1982（Read 形）、src/compiler.rs:2016–2019（Opaque 形） | Read 形: privileged_untrusted_use と同一条件。Opaque 形: 実行 ∧ may_read（src/compiler.rs:2010–2011）∧ ⋁_p (n_p ∧ n_p,untrusted ∧ n_p,shared)（src/compiler.rs:2012–2014）∧ privilege(j, "any-write") |

Φ_sup は Φ_hist の発火条件が読む支持フラグであり、旗閉包の帰納構成（補題 A.13）で一致を要求する対象である。

| 役割 | 実装変数 | 宣言 | 主更新点 |
|---|---|---|---|
| ファイル存在 | `file_j{j}_〈path atom〉` | src/compiler.rs:891 | restore src/compiler.rs:1908（値 = 復元 member の存在）、Write src/compiler.rs:1937、checkout・opaque create |
| U_out（ファイル来歴旗） | `…_untrusted` | src/compiler.rs:893 | restore src/compiler.rs:1911–1912（値 = 復元 member の origin）、Write src/compiler.rs:1941（値 = influence(j)）、Copy src/compiler.rs:1963–1966 |
| via_shared（共有物経由旗） | `…_shared` | src/compiler.rs:892 | restore src/compiler.rs:1909–1910（値 = 復元 member の存在）、Write・checkout・remove = FALSE（例 src/compiler.rs:1939）、opaque create src/compiler.rs:2037–2040（値 = possible） |
| object 存在 latch | `object_N` | src/compiler.rs:912–913 | save で latch（src/compiler.rs:1880）。代表は初期 TRUE |
| object 来歴 snapshot | `object_N_untrusted` | src/compiler.rs:914–917 | src/compiler.rs:1884–1888（値 = influence ∨ ⋁ 保存時 member の U_out）。参照は src/compiler.rs:1916 |
| member 存在 | `object_N_member_〈rel atom〉_present` | src/compiler/snapshots.rs:107–111 | save_members src/compiler/snapshots.rs:140–141（既知 member は保存時ファイル値、未知 member は IVAR src/compiler/snapshots.rs:135–137） |
| member 来歴 | `object_N_member_〈rel atom〉_untrusted` | src/compiler/snapshots.rs:109–111 | save_members src/compiler/snapshots.rs:142–143 |

V_φ に含めない変数と理由: `object_N_epoch`（src/compiler.rs:941–948、1872–1876）と `cache_clock`（src/compiler.rs:806–811、1877）は選択補助で Φ_hist に直接読まれない。`choice_j{j}_s{s}`（src/compiler.rs:2393–2395）は自由入力。version 共有記号 `version_j{j}_s{s}`（DEFINE src/compiler.rs:927–929）は Φ_sup の値ではなく経路間で「選ばれる」対象である。scope・event の FROZENVAR は比較せず σ̂ 構成で π と一致させる（補題 A.12）。`cache_hit_j{j}_s{s}`（src/compiler.rs:2385–2392）は Φ_hist に読まれないが後続 save の発火を変えるので、その不一致は要注意 A.18 に記録する。内容・digest（src/compiler/programs.rs:474）は追跡しない（残務 R-4）。

### 定義 A.10（φ 射影とリフティング関係 ≼_φ。「同一 φ 射影」の確定）

経路 π に対して Φhist(π) := { c ∈ Φ_hist | π 上に c が TRUE の状態がある } とおく（latch 単調性より終端 valuation と等しい）。「π の φ 射影」の π と σ 間の一致の取り決めとして、次の部分版（リフティング版）を ≼_φ として採用する:

> π ≼_φ σ ⟺ Φhist(π) ⊆ Φhist(σ)。

対応する旗閉包条件（φ 別形）は次の通り。

> 各 φ ∈ Φ_hist と、φ ∈ Φhist(π) である M_k(W) の経路 π に対し、φ ∈ Φhist(σ) である M_sat^pt(W) の経路 σ が存在する。

決定とその理由: 「V_φ の各時点一致」は採用しない。第一にステップ構造が異なる（M_k は job 写像を世代数 k 持つが M_sat^pt は単一世代で在庫が INIT に事前注入されている）ため、ステップ添字の正準対応が存在しない。これは A.4 隣接する破れが full ステップ一致について記録した障害そのものである。第二に A.8 が受容する over-approximation（miss 側を hit で受ける余分な発火、P-1 由来の選択強制）により、値の一致はそもそも達成不可能である。他方 Φ_hist は単調 latch のみからなり、AG ¬φ の移転（定理 9.8 の系）が必要とするのは到達真値の保存、すなわち到達集合の包含だけである。したがって部分版が「同一 φ 射影」の weakest な定式化として正しい。双方向包含である一致版 π ≡_φ σ は採用しない（miss 経路が反証。要注意 A.18）。なお AG ¬φ は旗ごとに別 CTLSPEC として検査される（src/compiler.rs:324–326）ので、φ 別形が移転に十分である。全 φ 同時の包含（同一 σ̂ が Φhist(π) ⊆ Φhist(σ̂) を満す形）は本節では主張しない（残務 R-3）。

### 定義 A.11（飽和表現の符号化条件 C1〜C3）

主文定義 9.6 は代表の初期在庫化までしか述べず、以下の 3 点を固定していない。本節の補題はこれらを仮定し、A.16・A.17 と R-2 でその必要性を確定する。

1. C1（version 固定）: 代表 rep(σ, pt) の `{rep}_version` は σ の version ラベルに固定される（DEFINE は src/compiler.rs:927–929 と同形。候補判定 src/compiler.rs:2286 の version 一致が σ のラベルと一致する）。
2. C2（候補フィルタ通過）: rep(σ, pt) の (job, step) 割当ては、代表を置くすべての restore 点 pt = (j, s) で候補フィルタ（src/compiler.rs:2247–2251: o.job ≠ j または (!o.post ∧ o.step < s)）を通過する。初期在庫はどの restore 点からも読めるべきである。
3. C3（メンバ領域の restore 点側構築）: rep(σ, pt) のメンバ領域は pt 側の経路で構築する。すなわち pt が読み出す追跡ファイル p ∈ files_under(j, P_pt) ごとに member 変数組 `{rep}_member_〈rel(p)〉_present` / `_untrusted`（src/compiler/snapshots.rs:107–111 対応）を持ち、その INIT 値は自由である。

C3 は定義 9.6 の「代表の member 存在・来歴旗 U は INIT 自由」の領域指定である。必要性は反例 A.17 が示す。

### 補題 A.12（restore の可用性: 飽和側 hit と選択可能性）

C1〜C3 を仮定する。π を M_k(W) の経路、r = (j, s) を restore 点とし、π 上の r の restore 遷移 e が発火している（hit TRUE、選ばれた object の signature を σ*、発火世代を n とする）とき、次の σ̂ の初期化を採る: event・branch FROZENVAR・version 記号・fork・send_write_tokens の各値を π の世代 n の値と一致させる。このとき M_sat^pt(W) の r において hit が TRUE であり、eligible 集合は空でない。

証明. σ* は実際に π で選ばれた signature（保存側の σ）なので、A.8 により代表 rep(σ*, r) が初期在庫に存在する。C2 で候補フィルタを通過し、key_rank（src/cache.rs:5–26）は静的値なので階級 ≠ ⊥ は具体側と同じ。available（src/compiler.rs:2283–2288）を確認する: rep.id = TRUE（初期在庫）、visible は σ* と scope 式が同一なので選んだ event 値の下で一致する（π の e 発火がこの候補の可用性の証拠である）、version 一致は C1、cache_mode（src/compiler.rs:2196–2233）は FROZENVAR のみで決まり一致する。よって available(rep(σ*, r)) = TRUE で候補集合は空でない。better 節（src/compiler.rs:2355–2373）は、(a) 静的階級 (scope_rank, key_rank) が厳密に優れる候補の available ガードの論理和、(b) 同一静的階級の他候補に対して `other_epoch > obj_epoch` とその available ガードの論理和からなる（同一スコープの順序保証は src/compiler.rs:2356–2361）。available の中で静的階級が最小の候補 top を取ると、(a) の項は FALSE、(b) の項は全代表の epoch が共通値なので FALSE（A.4 配置の注意）である。よって top ∈ eligible（src/compiler.rs:2374）で eligible ≠ ∅、hit = ⋁ eligible（src/compiler.rs:2377–2378）は TRUE。制約 (success ∧ hit) → selected（src/compiler.rs:2406–2408）は choice := top の index（choice IVAR src/compiler.rs:2393–2395、selected 節 src/compiler.rs:2397–2404）で満たされる。restore 遷移（src/compiler.rs:2412–2414 → fn restore）が発火可能な形になる。□

### 補題 A.13（担ぎ手: 代表による具体 restore の Φ_sup 効果の承継）

C1〜C3 を仮定する。補題 A.12 の状況で、飽和側が選んだ eligible の元 top（選択强制により具体の σ* と object 同一性が変わりうる。P-1）に対し、代表の INIT 値の割り当てとして、restore(top) 遷移の r における Φ_sup 効果が π の e の Φ_sup 効果と全ファイルで一致するものが存在する。

証明. restore 本体（src/compiler.rs:1904–1913）のファイルループは対象 object に依存せず files_under(j, P_r) を走り、ファイルごとの更新値は member_value（src/compiler/snapshots.rs:147–180）が返す 3 つの member 量のみである: n := present（src/compiler.rs:1908）、n_shared := present（src/compiler.rs:1909–1910）、n_untrusted := origin（src/compiler.rs:1911–1912）。member_value は復元先相対パスで選ばれた object のメンバと完全一致を解決する。π 上の e の効果は、O の時点での member snapshot（presence, origin）を用いて各ファイルへ (n := presence, shared := presence, untrusted := origin) を書き込むもの（保存時の値・未知 member の IVAR 値は src/compiler/snapshots.rs:123–145）である。そこで rep(top, r) の INIT に対し、C3 のメンバ網羅性により各 p ∈ files_under(j, P_r) で `{rep}_member_〈rel(p)〉_present` := π の時点での presence、`_untrusted` := 時点での origin を割り当てる。さらに rep の `{rep}_untrusted` := π での O_untrusted の時点値（使用箇所 src/compiler.rs:1916）を割り当てる。member_effect = effect ∧ present（src/compiler.rs:1905–1906）で guard も一致するため、restore(top) の Φ_sup の更新値・ガード・非更新（present = FALSE のファイル）まで e と一致する。内容・digest（restore_contents、src/compiler/programs.rs:474）は V_φ 外なので一致を要求しない（残務 R-4）。□

### 補題 A.14（転送系旗の閉包）

C1〜C3 を仮定する。φ ∈ {transfer, untrusted_transfer, privileged_untrusted_download} に対し旗閉包（定義 A.10 の φ 別形）が成立する。

証明. π が φ に到達し、その発火遷移を e、restore 点を r、世代を n とする（3 旗とも restore 遷移が唯一の latch 地点。src/compiler.rs:1914、1917、1918–1921）。補題 A.12 の構成で σ̂ の r に restore(top) が発火する。Φ_sup の初期化として補題 A.13 の割り当てを採る。

- transfer: effect（src/compiler.rs:1901）が成立し latch（src/compiler.rs:1914）が TRUE。rep の `{id}` latch は初期 TRUE なので effect の object 存在項は自動的に TRUE。
- untrusted_transfer: 担ぎ手の `{rep}_untrusted` INIT を e の時点の O_untrusted の値（φ 発火には TRUE が必要）に設定すれば src/compiler.rs:1916–1917 が成立。
- privileged_untrusted_download: 上記 ∧ privilege(j, "any-write")（src/compiler.rs:1918–1921）。privilege は job/step の権限宣言（静的）と event・fork・send_write_tokens の FROZENVAR（src/compiler.rs:1478–1518）のみで決まり、σ̂ の INIT は π の世代 n の値と一致したので、π の e 発火時に成立した条件は σ̂ でも成立する。

latch は単調なので到達旗は σ̂ の終端まで保持され、φ ∈ Φhist(σ̂)。経路の r 以降は scheduler と各 step の success IVAR が自由なので障害はない。□

### 補題 A.15（利用系旗の閉包）

C1〜C3 を仮定する。φ ∈ {untrusted_use, privileged_untrusted_use, possible_privileged_untrusted_use} に対し旗閉包が成立する。

証明. π の φ 発火点を x とする。x は Read（src/compiler.rs:1969–1983）または Opaque（src/compiler.rs:2001–2019）で、発火条件はいずれも job j の追跡ファイル p の 3 組 (n_p, n_p,untrusted, n_p,shared) が TRUE ∧ … を含む（Read: src/compiler.rs:1970–1976。Opaque: witness p の有限論理和 src/compiler.rs:2012–2014 + privilege）。3 組の時点値の最後の書き手は restore（src/compiler.rs:1908–1912）、opaque create（src/compiler.rs:2031–2040: n := TRUE、shared := derived_shared = possible、untrusted := influence ∨ possible に準ずる更新 src/compiler.rs:2021）、copy（src/compiler.rs:1962–1966 の旗写像）のいずれかであり、write（shared := FALSE、src/compiler.rs:1939）、remove、checkout は n_shared に FALSE しか書かない。x 時点の n_shared = TRUE の書手鎖は有限で初期 FALSE から始まるので、鎖の末端は同一 job の restore r' が n_shared に TRUE を書いた事象である。

σ̂ を補題 A.12 と同じ初期化（世代 n の FROZENVAR）で、r' から x までの job 列を replay する（success・may_read・opaque の create IVAR は自由入力なので π と同じ選択を採れる。r' が π で hit していることは鎖の構成から従い、補題 A.12 が r' の restore の再現を与える。r' の担ぎ手には補題 A.13 の割り当てを採る）。このとき chain の各書手の Φ_sup 効果が段階的に一致する: restore は補題 A.13、opaque create は may_read・source（π と一致する Φ_sup の関数）から possible が一致し、copy は旗の写像で決定的。故に x 時点で 3 組 (n_p, n_p,untrusted, n_p,shared) は一致し、privilege は補題 A.14 と同じ理由で一致する。Read 形なら src/compiler.rs:1977、privileged 形なら src/compiler.rs:1979–1980、possible 形なら src/compiler.rs:2016–2019（Opaque）または src/compiler.rs:1981–1982（Read）の latch が発火し、φ ∈ Φhist(σ̂)。□

### 反例 A.16（φ = untrusted_saved の閉包失敗。代表が保存を遮断し k = 1 で健全性破綻）

最小フラグメント（保持期限の数値や PR の内容に依存しない。closed contract の Write 行・restore/save 宣言のみ）:

```yaml
# w_pr: PR 起動。~/.npm 以下を書いて key build-x で保存。
#       origin = influence(job) = (event = pull_request)（src/compiler.rs:1882–1883、1520–1525）
name: w_pr
on:
  pull_request:
jobs:
  build:
    steps:
      - run: echo x > ~/.npm/pkg        # Write 行（n_untrusted := influence = TRUE）
      - uses: actions/cache/save@v4     # job 内に restore 行なし（job 内順序制約は自明に満たす）
        with:
          path: ~/.npm
          key: build-x
# w_consume: push run。restore 点 r2 の役割は σ_s の代表の配置のみ（build-x は r2 で静的に match 可能）
name: w_consume
on:
  push:
    branches: [main]
jobs:
  read:
    steps:
      - uses: actions/cache/restore@v4
        with:
          path: ~/.npm
          key: build-x
```

具体側: M_1(W) の経路で w_pr の save は成功しうる（success IVAR・exists（先行的 Write）・not obj.id・cache_clock 上限は満たせ、not-collisions（src/compiler.rs:1844–1859）は初期在庫空なので TRUE）。effect 成立で origin = TRUE（PR）より untrusted_saved が latch（src/compiler.rs:1890）。よって AG ¬untrusted_saved は具体側で偽。

飽和側: 宣言 save の key build-x は r2 で match 可能なので σ_s = (w_pr の scope ラベル, build-x, v) ∈ Sig_k^{r2}(W) は「SaveSig の Σ を宣言 key 全体とする」「save 側に限る」どちらの読みでも代表 rep(σ_s, r2) を持つ（反証は SaveSig の読み方に依存しない）。rep の初期存在・version 固定（C1）より、w_pr の save ステップの衝突ゲートは同一 name・同一 scope 式（同一 run 由来で両辺同式）・version 一致で発火し、requirements に not(&collisions) を push する箇所（src/compiler.rs:1859）で save 遷移が消える。INIT の event 値が pull_request でない場合、origin = influence ∨ ⋁ U_out はこの経路では成立しない（w_pr 以外に save も PR ファイルもない）ため、いずれにせよ M_sat^pt(W) の全経路で untrusted_saved の latch 地点（src/compiler.rs:1890）は発火しない。よって M_sat^pt(W) ⊨ AG ¬untrusted_saved。

結語: φ = untrusted_saved でリフティング条件が破れ、しかも k = 1 が破れの実例になっている。「M_sat^pt ⊨ AG ¬φ ⟹ 任意の k で非到達」（定理 9.8）は本 φ に対して健全でない。A.4 残務 2（保存側の対応遷移）は不完全性ではなく健全性の義務である。修正案は残務 R-1。

### 反例 A.17（メンバ領域を保存側にとる読みでは利用系も破れる。k = 2 で健全性破綻）

```yaml
# 単一 workflow、pull_request 起動。k = 2 で untrusted_use に到達（k = 1 は restore が save より前に走り空振り）
name: w
on:
  pull_request:
jobs:
  u:
    steps:
      - uses: actions/cache/restore@v4   # r: 主 key build-1（静的 rank 0）、restore-keys: build-
        with:
          path: ~/.npm
          key: build-1
          restore-keys: build-
      - run: cat ~/.npm/pkg              # Read 行（r の後続 step）
      - run: echo x > ~/.npm/pkg         # Write 行（n_untrusted := influence = TRUE、src/compiler.rs:1941）
      - uses: actions/cache/save@v4      # s_x: 保存 key build-x（r の restore-keys で match 可能、rank 3）
        with:
          path: ~/.npm
          key: build-x
      - uses: actions/cache/save@v4      # s_1: 空経路 ~/.empty の宣言保存。exists = or([]) = FALSE（src/compiler.rs:1839）で具体側で決して成立しない
        with:
          path: ~/.empty
          key: build-1
```

具体側（M_2 の経路 π）: 世代 1 は restore 空振り、cat 偽、Write、s_x 成功（member origin = pkg の U_out ∨ influence = TRUE）、s_1 失敗。世代 2: r の候補は同一 run（同一 scope 式で可視）の s_x object（rank 3）のみで hit、pkg に (n, n_shared, n_untrusted) = TRUE（src/compiler.rs:1908–1912）、cat が untrusted_use を発火（src/compiler.rs:1969–1977）。AG ¬untrusted_use は偽。

飽和側（代表のメンバ領域を保存側 σ の save step の経路から構築する読み。C3 の失敗形）: σ' = (scope, build-1, v) は宣言 save（s_1）かつ r の主 key なので、どちらの SaveSig 読みでも代表 rep(σ', r) が存在する。rep(σ', r) は rank 0・available（空メンバは available の条件に入らない: src/compiler.rs:2283–2288）なので、better 節の静的階級比較（src/compiler.rs:2356–2372）で σ* = (scope, build-x, v) の代表は ineligible に落とされる。eligible = {rep(σ', r)} で restore はこれを選び、member_value（src/compiler/snapshots.rs:147–180）は保存側空メンバ領域に対して全相対パス FALSE を返すから、present = FALSE で更新自体が guard を通らず（src/compiler.rs:1905–1906）、pkg の 3 組は FALSE のまま。cat は発火せず、shared ∧ untrusted の開始点がないので opaque create の source 条件（src/compiler.rs:2012–2014）も閉じる。よって M_sat^pt(W) ⊨ AG ¬untrusted_use（privileged 形・possible 形も同条件なので同様に真）。リフティング失敗。

結語: C3（定義 A.11 の 3）は実現方針ではなく必要条件である。C3 を課せば rep(σ', r) のメンバは r 側ファイル集合から構築され presence・origin が INIT 自由なので、上記の carrier 経路で補題 A.15 が閉じる（実際には rank 0 キャリアが担ぐことになり、object 同一性の相違は Φ_sup の値で相殺される）。

### 要注意 A.18（miss 側と over-approximation の扱い。A.4 の miss 項目との接続）

A.4 の「miss を U=false 代表の hit で受ける」は定義 A.10 の部分版では次の意味で成立する。miss 経路はそれ自体では φ に到達しないので捕捉不要であり、飽和側が hit を先行させることによる over-fire は A.8 が受容した may 過大評価の側面である。ただし 2 点の限定がある。第一に、U=false 代表が抑止するのは U 系旗（untrusted_transfer、privileged_untrusted_download、利用系）のみで、transfer 自体は代表の restore 発火で成立する（src/compiler.rs:1914 は空 hit にも発火）。したがって「miss 一致」を Φ_hist の到達集合の一致（一致版 ≡_φ）として要求することは不可能であり、部分版を採った根拠の一つである。第二に、miss 先行から post-save（combined の armed、src/compiler.rs:2423–2428）へ至る経路は、飽和側で exact 代表が hit を成立させるため post-save がスキップされ、保存側の旗との対応が保たれない。これは反例 A.16 と同じ保存側の穴であり、残務 R-1 に束ねる。

### A.5 の残務（証明済みとの切り分け）

1. R-1（保存側。A.4 残務 2 の格上げ）: φ = untrusted_saved の旗閉包は現状パッケージで失敗する（反例 A.16。k = 1 で健全性破綻）。修正は次のいずれかを飽和変種に明記すること: (i) 衝突ゲート（src/compiler.rs:1844–1858）のフィルタで代表を除外し、保存を代表との併存分岐として発火させる（飽和モデルでは不破損不変条件 A2 を放棄する形になるが、may の増加は移転推論に対して安全な方向である）、または (ii) 保存を「代表への内容割り当て」としてモデル化し、そのステップで effect ∧ origin（src/compiler.rs:1882–1883、1890）を latch する。いずれでも epoch 付与（src/compiler.rs:1872–1877）と cache_clock（src/compiler.rs:1877）の対応は A.4 残務 2 の文言どおり残る。
2. R-2（主文固定）: 定義 A.11 の C1〜C3 を主文定義 9.6 に追加する必要がある。特に C3 の失敗が反証レベルの反例になることを反例 A.17 が示す。SaveSig の Σ の範囲（A.4 要注意の未決点）は C2・C3 の領域指定と一体で決めるべきだが、本節の反例 A.16・反例 A.17 が witness に使う σ はいずれも「宣言 save ∧ 当該 restore 点で match 可能」なので、どちらの読みでも成立する。
3. R-3（全 φ 同時版・一致版）: 本節の閉包は φ 別形である。単一 σ̂ に対する Φhist(π) ⊆ Φhist(σ̂) の全 φ 同時成立、および一致版 π ≡_φ σ は未主張。前者には σ̂ の INIT に π の複数世代の FROZENVAR（event・branch・version 記号）値を併合する整合性の議論が必要で、後者は要注意 A.18 の transfer over-fire で成立しない。
4. R-4（内容レベル）: 内容・digest は V_φ が保持しない（定義 A.9 末尾）。補題 A.13 も Φ_sup の旗のみ一致させる。A.4 残務 3 の後継として G5 の refinement 義務に委ねる。

A.4 残務リストとの対応（既存行は編集しない）: A.4 #1 は定義 A.9〜A.11・補題 A.12〜A.15 により、untrusted_saved を除いて完了。untrusted_saved は閉包失敗（反例 A.16）として R-1 に移した。miss 側を U=false 代表で受ける件は要注意 A.18 に記録。A.4 #2 は不完全性ではなく健全性の義務として格上げ（R-1）。A.4 #3 は変更なし（R-4 が後継）。新規反例番号は反例 A.16・反例 A.17（A.6 とは別番号）。


## 出典（保持期限の数値）

- [Configuring the retention period for GitHub Actions artifacts and logs（既定 90 日）](https://docs.github.com/en/organizations/managing-organization-settings/configuring-the-retention-period-for-github-actions-artifacts-and-logs-in-your-organization)
- [Dependency caching reference（7 日間未使用の cache entry を自動削除）](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)
