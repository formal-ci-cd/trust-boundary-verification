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

## 出典（保持期限の数値）

- [Configuring the retention period for GitHub Actions artifacts and logs（既定 90 日）](https://docs.github.com/en/organizations/managing-organization-settings/configuring-the-retention-period-for-github-actions-artifacts-and-logs-in-your-organization)
- [Dependency caching reference（7 日間未使用の cache entry を自動削除）](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)
