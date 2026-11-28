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


## A.6 反例 A.16 の修復: 飽和モデルの保存側変種と untrusted_saved の旗閉包

本節は A.5 残務 R-1 を扱う。lead 決定は変種 (i)（衝突ゲートの disjunction から飽和代表を除外し、具体保存と代表を併存させる may 増加型）の当面採用である。本節では (i) を現状符号化に対する差分として厳密に定義し（定義 A.19）、(i) 単独では保存側の拒否点がもう 1 箇所修復されていないことを反例で示す（反例 A.20: combined Action の armed が在庫由来の第 2 の拒否点）。当該箇所へ除外を拡張した形（定義 A.21。以下 (i)⁺）で保存成功のリプレイ補題（補題 A.22）と φ = untrusted_saved の旗閉包（補題 A.23）が閉じる。R-1 の別分岐が想定した変種 (ii) も定義する（定義 A.24）が、比較（要注意 A.25）により採用せず、(ii) 単独でも A.20 を閉じないことを示す。行番号は HEAD 0e16061 で読み直して再検証した（A.4・A.5 の引用値は本 HEAD と一致。snapshots.rs の save_members だけ関数本体の開始が行 123 であり、本節は 123–145 と引用する）。

前提（A.5 から引き継ぎ）。定義 A.11 の C1〜C3、代表 epoch の共通値（A.5 前提。同一 epoch なら better 節の epoch 比較は代表間で FALSE）、選択器の現状（eligible 判定 + choice IVAR、src/compiler.rs:2351–2411）、保存側の現状符号化 fn save（src/compiler.rs:1834–1891）をそのまま基盤とし、差分は本節の定義に列挙した箇所だけである。

### 定義 A.19（変種 (i): 衝突ゲートから代表を除外した飽和モデル M_sat^{pt,(i)}(W)）

現状エンコーディングに対する差分定義として、次の 5 点からなる。

1. object 領域の区分。`Objects^sat := Objects^dec ⊎ Reps`。`Objects^dec` は W の宣言保存操作から生成される具体 object（コンパイラが src/compiler.rs:949 で登録するもの。保存呼び出し箇所は 2068（Artifact）、2430（cache 直接保存）、2769（combined post-save）の 3 形）、`Reps` は定義 9.6 の飽和代表（(σ, pt) ごと）の集合とし、`Rep(o)` をその所属述語とする。代表の id は初期 TRUE（初期在庫。現状の宣言は boolean 初期 FALSE、src/compiler.rs:912–913）、具体 object は従来どおり初期 FALSE（同上）で保存成功 latch（src/compiler.rs:1880）のみが存在源。cache object の id に FALSE を書く遷移は存在しない（FALSE 書き src/compiler.rs:2065 は `!o.cache` 限定、src/compiler.rs:2059–2066）。よって一度保存が成功すれば併存はその経路内で持続する。
2. 衝突ゲートの置換（中核差分）。fn save の `if obj.cache` 部（src/compiler.rs:1841）の disjunction（src/compiler.rs:1844–1858）と、それを受ける `requirements.push(not(&collisions))`（src/compiler.rs:1859）を、宣言保存 obj（¬Rep(obj)）に対して次の形へ置き換える。

   > `collisions^{(i)}(obj) := ⋁ { other.id ∧ (scope(source(other)) = scope(source(obj))) ∧ (other_version = obj_version) | other ∈ Objects^dec, other.cache, ¬Rep(other), other.id ≠ obj.id, other.name = obj.name }`

   すなわち disjunction の範囲フィルタ（src/compiler.rs:1847 の述語）に `¬Rep(other)` を 1 節加えるだけである。disjunct の内形（id・scope 比較・version 比較の連言、src/compiler.rs:1849–1857）は不変である。保存要求の残りは不変: guard ∧ exists ∧ not obj.id（src/compiler.rs:1839。not obj.id は自分自身を参照するだけで、代表とは干渉しない）、cache_mode（src/compiler.rs:1842、2196–2233）、`cache_clock < bound`（src/compiler.rs:1860–1861）、epoch・clock の列挙付与（src/compiler.rs:1872–1878）、id latch（1880）、`{obj}_untrusted := origin`（1884–1888、origin は 1882–1883）、save_members（1889、src/compiler/snapshots.rs:123–145）、`latch("untrusted_saved", effect ∧ origin)`（1890）。
3. A2 非上書きの不変条件の有効範囲。A2 の非上書き不変性は宣言 object 間の対についてのみ保持されると宣言する。disjunction の範囲は `Objects^dec` のままなので、同一 scope・version・key の 2 つめの具体保存は現状モデルと同様に not-collisions で恒久的に遮られる（具体部分モデルは保存ゲートの点で M_k(W) と同一）。代表を含む対（代表↔具体、代表↔代表）については不変性を明示的に放棄する: rep(σ, pt) と σ の宣言保存成功が name・scope 式・version ラベルのすべてで一致したまま併存しうる。これは政策（同一 σ に entry 1 つ）では到達しない状態であり、証明装置としての許容である。言い換えると M_sat^{pt,(i)}(W) の在庫は σ について単射ではない。R-1 の分岐 (i) が「非破損不変条件 A2 を放棄する形」と呼ぶ内容の確定がこれである。
4. 併存する対の name / scope / version の扱い。(i) は代表を保存側ゲートの範囲から外すので、代表↔代表・代表↔具体の一致条件は保存側にどこにも出現しなくなる。残る出現は restore 側の候補フィルタ（src/compiler.rs:2247–2251）、available（src/compiler.rs:2283–2288）、better 節（src/compiler.rs:2355–2373）だけであり、代表の可用性を保証する側として C1・C2 を次の形で固定する。
   - C1′（version の字面同一）: rep(σ, pt) の version DEFINE（src/compiler.rs:926–929 と同形）は自らの (job, step) の記号ではなく、σ の宣言操作の version 記号 `version_j{j_σ}_s{s_σ}`（FROZENVAR 宣言と INIT は src/compiler.rs:813–859、保存側は 926–929）へ固定する。これでゲートの version 連言 `{other}_version = {obj}_version`（src/compiler.rs:1856）と available の version 連言（src/compiler.rs:2286）は、σ の宣言 step・当該点では字面同一の式になる。A.16 の衝突論証（「version 一致」）と反例 A.20 の可用性論証はどちらも含意でなく同型を必要とするので、A.5 の C1 をこの字面形に締める。
   - C2′（scope 式の同式）: rep(σ, pt) の (job, step, post) 割当ては、配置先 pt で候補フィルタ（src/compiler.rs:2247–2251: o.job ≠ j または (!o.post ∧ o.step < s)）を通過し、かつ σ の宣言 run と同一の scope() 式を持つ run に所属する（scope 式は src/compiler.rs:1851–1855 と 2256–2280 で同一の公式、同一 run で十分）。A.16 の「同一 scope 式（同一 run 由来で両辺同式）」の一般化である。
   併存後、保存済み具体 entry と代表が同一 restore 点で同時に候補になりうる。決着は better 節の epoch 項（src/compiler.rs:2366–2369）がつける: 具体の epoch は保存時刻の値（src/compiler.rs:1872–1878）、代表の epoch は共通値（A.5 前提）なので、保存が先行した後は通常、具体が eligible を取って代表が落ちる。どちらが選ばれても以下の閉包には支障がない（補題 A.23 の担ぎ手分岐）。
5. 代表の登録制約（C4）。代表登録は object 配列を消費する他の箇所へ漏れない: (a) 保存分岐の object フィルタ（src/compiler.rs:2418–2420: o.cache ∧ o.job = j ∧ o.step = s ∧ o.name = key）に入れない（入れると代表に armed 配線 src/compiler.rs:2425–2428 が生える）。(b) `cache_save_count`（src/compiler.rs:1807–1814）のフィルタから除外する。cache_clock の宣言幅と保存上限は object ベース（src/compiler.rs:803–811、1860–1861）、epoch の宣言域は操作ベース（src/compiler.rs:930–947）であり、代表を数えると両者が乖離して epoch 付与の v+1（src/compiler.rs:1872–1878）が宣言域外になりうる。除外により両モデルの上限は一致する。C4 は飽和構成側の要求であって、SMV の追加遷移を必要としない。

向き。変種 (i) は保存側の純粋な弱化である。置換される disjunction は範囲を絞るだけなので、effect（src/compiler.rs:1863 の連言）は真になる valuation が増え、同一 effect を guard に使う全更新（epoch・clock の列挙 arm、id latch 1880、untrusted・member の更新、latch 1890）が同時に増加する。保存成功遷移集合は増えるだけで減らない。lead 決定の「may 増加型」はこの単調包含の意味で成立する。なお Artifact 保存経路（呼び出し src/compiler.rs:2068–2073）は本変種を必要としない: fn save の cache 節（src/compiler.rs:1841）が適用されず衝突ゲート自体がなく、latch untrusted_saved（1890）は obj.cache と無関係に無条件である。A.16 の穴は cache 保存固有である。

### 反例 A.20（変種 (i) 単独では combined post-save 経路が閉じない。armed が第 2 の拒否点）

最小フラグメント（保持期限・PR 内容に依存しない。単一 workflow、Write 行 1 本と combined Action 1 本）:

```yaml
# w_comb: pull_request 起動、単一 job。step 0 が Write 行、step 1 が
#     combined（登録形 actions/cache@v4。restore + post-save 登録）。
#     pt = step 1 の restore 手順、保存 = 同一 step の post-save。
name: w_comb
on:
  pull_request:
jobs:
  build:
    steps:
      - run: echo x > ~/.npm/pkg        # Write 行（n_untrusted := influence = TRUE）
      - uses: actions/cache@v4          # combined（restore + post-save）
        with:
          path: ~/.npm
          key: build-c
```

具体側（M_1(W)）。pt の候補は空である。同 step の cache object は combined post-save の object 1 本で post = true より候補フィルタ（src/compiler.rs:2247–2251）で除外され、他に先行保存がない。よって hit = or([]) = FALSE（src/compiler.rs:2377）、exact = FALSE（src/compiler.rs:2379–2382）で、armed latch の guard `success ∧ ¬exact`（src/compiler.rs:2425–2428）が step 成功で発火する。post-save の save 呼び出し（src/compiler.rs:2766–2784。guard = post 処理の step 選択 ∧ `{id}_armed` ∧ `¬cancelled_j{j}`、src/compiler.rs:2769–2776）について effect（src/compiler.rs:1839–1863）の各節を確認する: exists = 先行 Write の file 旗 TRUE（src/compiler.rs:1934–1942、旗は 1937）、not obj.id = TRUE（初期 FALSE）、collisions = 宣言保存 object への空 disjunction = FALSE、`cache_clock < 1` = TRUE（この W の上限は 1、src/compiler.rs:1807–1814）、cache_mode の write 許可 = TRUE（pull_request が信頼列挙、src/compiler.rs:2196–2233）。origin = influence(j) ∨ ⋁ file_untrusted = TRUE（event = pull_request、src/compiler.rs:1520–1526、1882–1883）。よって untrusted_saved が latch（src/compiler.rs:1890）し、AG ¬untrusted_saved は具体側 k = 1 で偽。

飽和側（変種 (i)）。combined post-save の object は src/compiler.rs:2418–2420 のフィルタが示すとおり name = 主 key の宣言保存 object なので、σ_c = (宣言 run の scope ラベル, `build-c`, version_j{j}_s{pt}) は宣言 save の署名であり、pt で rank 0（主 key 完全一致）だから「SaveSig の Σ を宣言 key 全体」「save 側に限る」どちらの読みでも rep(σ_c, pt) が存在する。割当ては同一 job の pt より前 step・post = false にとれ、C2′ で scope 同式、C1′ で version 連言（src/compiler.rs:2286）が字面同一、id は初期 TRUE なので available = TRUE は全経路で成立する。他に候補がないので eligible = {rep}、exact（src/compiler.rs:2379–2382）の disjunct に rep の guard（obj.name = key）が入り、exact は全経路 TRUE。armed latch の guard ¬exact が恒久的に FALSE なので armed は決して TRUE にならない。post-save の effect の guard 連言（src/compiler.rs:2771–2775）が全経路 FALSE となり、cache 保存遷移が存在しない。よって M_sat^{pt,(i)}(W) ⊨ AG ¬untrusted_saved で、リフティングは破れる。

診断。保存側の「在庫存在に由来する拒否」は衝突ゲート（src/compiler.rs:1844–1859）だけではない。第 2 の箇所は combined の armed latch（src/compiler.rs:2425–2428）で、latch guard が exact（src/compiler.rs:2379–2382）を読み、exact が飽和代表を読む。A.5 要注意 A.18 の第二限定（miss 先行から post-save へ至る経路で保存側の旗との対応が保たれない件）がまさにこの穴であり、R-1 の閉包には両箇所での代表除外が要る。

### 定義 A.21（変種 (i)⁺: armed ゲートでも代表を除外する）

定義 A.19 に 1 点を加える。armed latch（src/compiler.rs:2425–2428）の guard が使う `exact` を、宣言 object へ制限した disjunction へ置き換える。

   > `exact^{dec}(j, s) := ⋁ { g | (obj, g) ∈ eligible(j, s), obj.name = key, ¬Rep(obj) }`

表示値 cache_hit（src/compiler.rs:2385–2392）と他の exact 消費は full の exact（src/compiler.rs:2379–2382）のまま不変である。向きは (i) と同じく純粋な弱化で、`¬exact^{dec}` は `¬exact` より弱く、armed の latch 集合は増えるだけである。以下、単に「変種 (i)⁺」といえば定義 A.19 + 本定義、「変種 (i) 狭義」といえば定義 A.19 単独を指す。

### 補題 A.22（具体保存のリプレイ。併存する代表は保存 effect を遮らない）

C1′〜C4 と変種 (i)⁺ を仮定する。π を M_k(W) の経路、e を π 上で effect ∧ origin が TRUE となった保存 step（呼出形は 2068 / 2430 / 2769 のいずれか）、e の発火世代を n とする。このとき M_sat^{pt,(i)⁺}(W) の経路 σ̂ で、e の effect 評価時点について次を満たすものが存在する。

1. FROZENVAR（event・branch・fork・send_write_tokens・version 記号）は π の世代 n の値と一致する（補題 A.12 の初期化。代表の version は C1′ で字面固定）。
2. π で e より前に発火した宣言保存遷移は、σ̂ でも π の保存順ですべて発火し、各時点の cache_clock 値と、宣言 object に制限した collisions 部分式の真値が π と一致する。
3. e の effect と呼出 guard（2430 経由なら success と selector 条件、2166 経由なら `success ∧ published`、2769 経由なら armed ∧ ¬cancelled_j{j}）の全連言節が σ̂ で同時に TRUE である。

証明. e までの π の発火 step 列（保存関連状態に触れるもの限定）に関する逐次再現。actor 選択（src/compiler.rs:2442 以降の scheduler）、step の success、取消、opaque の `write_〈n〉`（src/compiler.rs:2024–2026）、restore の choice は自由入力なので π の選択を再現できる。flag・member 状態の一致: Write は event 決定的（src/compiler.rs:1937、1940–1941 の influence）、Remove・Checkout は決定的（src/compiler.rs:1943–1950、1984–1998）、Copy は旗写像（src/compiler.rs:1962–1966）、opaque create の旗は possible の式で決定的（src/compiler.rs:2035、2036–2041）。restore step は担ぎ手で分岐する: 担ぎ手が代表なら補題 A.13 の INIT 割当て（C3 の member 網羅）、担ぎ手が併存する具体 object なら、その member snapshot は σ̂ 上で再現済みの保存遷移が作った値であり、既知 member の読み（src/compiler/snapshots.rs:125–133: source file の時点旗 ∨ influence）と未知 member の IVAR（src/compiler/snapshots.rs:134–138）は归纳仮定により π と同じ値を選べる。以下、effect の各節: exists・not obj.id は flag 一致と初期値から π と同形に TRUE。collisions の disjunction は範囲が `Objects^dec` であり、保存順再現により e 評価時点の宣言在庫が π と一致するので（各保存のゲート通過は归纳）、真値が一致し not-collisions は π と同じ TRUE。cache_clock は再現保存 1 回につき 1 進む列挙 arm（src/compiler.rs:1872–1878）で π と同値になり、C4(b) で上限は具体側と同値なので `cache_clock < bound` は π で成立したまま TRUE。呼出 guard: primary-key 形の published マーカー（src/compiler.rs:780–788 で宣言）は検索前の `success ∨ cache_miss` で立つ（src/compiler.rs:2693–2699）ので success 再現で TRUE。post-save 形では、combined の restore step で宣言候補の集合と available 式は π と一致し、better 節（src/compiler.rs:2355–2373）は代表の追加 disjunct で単調に大きくなるだけなので `exact^{dec}(σ̂) ⊆ exact(π) = FALSE`（π で armed が立った以上 exact(π) = FALSE）。よって armed は `success ∧ ¬exact^{dec}` で latch し、cancelled は FALSE を選ぶ。□

### 補題 A.23（φ = untrusted_saved の旗閉包。変種 (i)⁺）

C1′〜C4 と変種 (i)⁺ を仮定する。定義 A.10 の φ 別形（untrusted_saved 版）が成立する。すなわち M_k(W) の任意の経路 π について untrusted_saved ∈ Φhist(π) なら、untrusted_saved ∈ Φhist(σ̂) である M_sat^{pt,(i)⁺}(W) の経路 σ̂ が存在する。

証明. π の latch 地点 e は fn save の exit で effect ∧ origin が TRUE となった保存 step（src/compiler.rs:1890。latch は obj.cache と無関係なので呼出形は A.22 の 3 形を網羅する）。補題 A.22 の σ̂ を採る。effect が e で TRUE であることは A.22 (3)。origin（src/compiler.rs:1882–1883）= influence ∨ ⋁ file_untrusted について: influence 由来なら、influence は event FROZENVAR の比較のみ（src/compiler.rs:1520–1526）で A.22 (1) から成立。file 旗由来なら、A.15 の書き手鎖論法を e の時点に適用する: 旗の最後の書き手鎖（restore 1911–1912、write 1940–1941、copy 1962–1966、opaque create 2035–2041、write/remove/checkout の FALSE 書き）は σ̂ の再現で各段が一致する — restore 段は補題 A.13 の割当てか具体担ぎ手の snapshot 一致（A.22 の归纳）、決定的書き手は A.22 (1) の event 一致。よって origin = TRUE、latch（src/compiler.rs:1890）が発火し、latch 単調性（src/smv.rs:99–102）で旗は終端まで保持される。□

A.12〜A.15 との接続。変種 (i)⁺ は保存側ゲートの弱化のみなので、遷移集合は増え、補題 A.14・A.15 が構成する σ̂ は消えない。唯一の相互作用は、保存成功後の restore 点で候補集合に併存具体 entry が加わる点である。補題 A.12 の結論（hit・eligible 非空）は保つ: 代表が better 節の epoch 項（src/compiler.rs:2366–2369）で落ちるとき、落とした具体 entry が同一静的階級で同時に eligible である。宣言 object 間では (i)⁺ の衝突ゲートが A2 を保つので同一 σ のより先行する entry はなく、代表の共通 epoch は反論の項にならない。補題 A.13 の担ぎ手割当ては場合分に耐える: 担ぎ手が代表なら INIT 割当てがそのまま、具体なら A.22 の归纳で snapshot が一致済み。転送系・利用系の旗閉包（A.14・A.15）はこの分岐付きで不変、反例 A.17 の C3（メンバ領域の restore 点側構築）要求も不変である。A.16 の witness（明示 cache/save）は (i)⁺ で衝突 disjunction が空となり保存遷移が発火、反例 A.20 の witness は exact^{dec} = FALSE で armed が立ち、両ケースが閉じる。

### 定義 A.24（変種 (ii): 保存を代表への内容割り当てとしてモデル化する）

保存 object を別途作らず、宣言 cache 保存（step (j, s)、署名 σ(j, s)）の効果を代表への 1 本の割り当て遷移として定義する。object 領域は Reps ∪ Artifact object。σ ごとに boolean `saved_σ`（初期 FALSE）を置き、保存遷移の effect を

   > `effect^{(ii)} := guard（呼出 guard、A.22 (3) と同じ）∧ exists（src/compiler.rs:1838）∧ ¬saved_σ ∧ cache_mode（1842）∧ cache_clock < bound（1861）`

（衝突 disjunction は `saved_σ` の単調 latch に置換。代表の id は初期 TRUE のまま）として、そのステップで: (a) 全 pt ∈ RepPts(σ) の rep(σ, pt) の member 組へ save_members と同じ値の fan-out 更新（既知 member = 経路上的 file 旗の時点値、未知 member = IVAR、src/compiler/snapshots.rs:125–143 と同形）、(b) 各 rep の `{rep}_untrusted := origin`（src/compiler.rs:1884–1888 と同形）、(c) `saved_σ` latch・cache_clock 進み（src/compiler.rs:1872–1878 と同形）と各 rep の epoch := v+1、(d) 同一遷移で `latch(untrusted_saved, effect^{(ii)} ∧ origin)`（src/compiler.rs:1882–1883、1890 と同形）。restore 側（候補・better・choice）は現状のまま。

### 要注意 A.25（変種 (ii) と (i)⁺ の比較。採用推奨は (i)⁺ のまま）

1. may の向き。(i)⁺ は遷移 guard の点ごとの弱化で、`Trans(M_sat^{pt,(i)⁺}(W)) ⊇ Trans(M_sat^pt(W))` が定義から明瞭（A.19 の向き、A.21）。(ii) は状態同一化であり、保存 step 以降の代表 member・untrusted を concrete 値へ強制的に固定する。純粋な単調包含の方向は失われ、代表の INIT 自由（補題 A.13 の割当て域）は保存 step 前はそのまま、保存 step 後は保存値に拘束される。
2. 定理 9.8 の移転推論への安全性。移転が要するのは一方向（具体 φ 到達 ⟹ 飽和到達）であり、(i)⁺ の may 増加はその安全側にあり、閉包は補題 A.23 でそのまま成立する（A.8 の受容の延長）。(ii) の喪失遷移は方向を直ちに壊さない — 補題 A.23 と同型のリプレイ補題（fan-out 更新の時点整合）を付け替えれば untrusted_saved 閉包自体は (ii) でも成立する — が、A.13（INIT 自由）と A.15（鎖構成）の証明を「restore 点が保存 step の前後どちらか」の結合義務つきに書き替える必要がある。M_sat^pt の点分離が避けた義務（定理 9.8 スケッチ (3): 同一代表が 2 つの restore 点の要求を同時には満たせない）が、保存 step 以降の σ について再導入される。
3. 状態コスト。(i)⁺ の追加変数は 0（ゲートフィルタと登録変更のみ）。(ii) は concrete cache object とその member 組を減らす代わりに `saved_σ` を |SaveSig| 本持ち、保存 step ごとに fan-out 幅 |RepPts(σ)| の member 更新式（O(|SaveSig| × restore 点数)）を生成する。飽和 object 数（未証明点 (e)）がコスト支配なので (ii) の正味利得は小さい。
4. 共通の穴。(ii) は combined post-save の A.20 を単独では閉じない: armed latch（src/compiler.rs:2425–2428）と exact 読み（2379–2382）は restore 側であり、(ii) でも pt に代表は存在して exact は TRUE。定義 A.21 の除外（C5）は保存モデルが (i) でも (ii) でも独立に必要である。保存側の議論は restore 側の拒否点に到達しない。
5. A.4 残務 2 の 4 項目（epoch 付与・cache_clock・履歴旗・save_members/latch）は (ii) でも割り当て遷移 (a)〜(d) で閉じるが、閉じる場所が object の保存効果から代表への fan-out へ移るだけである。よって lead 決定（当面 (i)）は定義 A.21 の除外と C4 の登録制約を付す限り正しい。本節は (ii) を記録にとどめ採用しない。

### A.6 の残務（証明済みとの切り分け）

1. R-1 は変種 (i)⁺ で閉じた: cache 直接保存（A.16 witness）と combined post-save（A.20 witness）は補題 A.23、Artifact 保存は変種を要さない（衝突ゲートなし、latch 1890 は無条件）。lead 決定文の (i) 狭義は A.20 を閉じないので、決定文言は (i)⁺（保存側衝突ゲート 1 箇所 + restore 側 armed の exact 読み 1 箇所の代表除外）へ改めるべきである。
2. A.4 残務 2 の対応は (i)⁺ で閉じる: epoch 付与（src/compiler.rs:1872–1878 の列挙 arm は A.22 (2) で π と整合。代表 epoch と具体 epoch の乖離は better 節 2366–2369 が決着し、閉包の障害にならない）、cache_clock（単調時計 src/compiler.rs:803–811、1861、1877 を消費するのは宣言保存のみ。C4(b) で代表を cache_save_count から除外し上限が一致）、履歴旗（latch 1890 の発火は補題 A.23。transfer 系 1914・1917・1918–1921 は無変更）、save_members / latch（1880–1889 は具体 entry で発火、代表の member は INIT 自由のままなので補題 A.13 の割当て域は変わらない）。(ii) を採る場合も同じ 4 項目は定義 A.24 (a)〜(d) で閉じるが、A.13・A.15 の証明書き替え（A.25 (2)）が新たな義務として立つ。
3. 飽和構成の定義不足（R-2 の拡張）: C4（代表登録の 2418–2420・1807–1814 非参加）と C5（定義 A.21 の除外。衝突ゲート 1844–1859 と armed の exact 読み 2425–2428 の 2 箇所）を主文定義 9.6 に固定する必要がある。固定先は C1〜C3 に C4・C5 を加えた C1′〜C5。
4. 実装距離（src は本節で変更しない。現状コードに必要な差分の記述）: 1847 のフィルタ述語へ `¬Rep(other)`（1 行）、1808 の cache_save_count フィルタ除外（1 行）、exact^{dec} の導入と 2427 の読み替え（2379–2382 付近 + 約 3 行）、2418–2420 のフィルタ除外（1 行）、代表登録そのもの（初期 TRUE の id、C1′ 固定の version DEFINE、prepare_members src/compiler/snapshots.rs:106–119 による member 組）で、ゲート差分は合計約 6 行 + 登録構築。変種 (i)⁺ は遷移集合を変えるので、実装後にミューテーションコーパスの期待ラベルと判定の再突合が必要である。
5. まだ閉じないもの: 全 φ 同時版と一致版（補題 A.23 は φ 別形。R-3 から前進しない）。内容・digest レベル（R-4 のまま、G5 refinement の後継）。SaveSig の Σ の範囲解釈は開いたままだが、A.16・A.20 の witness はいずれも「宣言 save ∧ 当該点で match 可能」なので読みによらない（A.5 R-2 の限定は維持）。世代跨ぎ epoch 辞書順（主文未証明点 (b)）を形式化する際、同一 σ の 2 entry（代表・具体）の epoch をどちらが代表値として読ませるかの方針が (b) の議論に追加される（(i)⁺ が新的義務を増やしたのではないが、場合分が増える）。

A.5 残務 R-1〜R-4 との対応（既存行は編集しない）:

| A.5 残務 | A.6 での状態 |
|---|---|
| R-1（保存側・untrusted_saved） | 変種 (i)⁺ で閉了（定義 A.19・A.21、補題 A.22・A.23）。(i) 狭義は反例 A.20 で未閉。lead 決定文言を (i)⁺ へ改めることを推奨 |
| R-2（C1〜C3 の主文固定） | 拡張: 固定先は C1′〜C5。C1′ は version 字面同一（A.19 の 4）、C2′ は scope 式同式、C4 は登録制約、C5 は 2 箇所の代表除外 |
| R-3（全 φ 同時・一致版） | 変更なし（A.23 は φ 別形） |
| R-4（内容レベル） | 変更なし（G5 refinement が後継） |

新規番号: 定義 A.19、反例 A.20、定義 A.21、補題 A.22、補題 A.23、定義 A.24、要注意 A.25（既存 A.1〜A.18 の番号は変更していない）。

## A.7 移転系（φ 別形）の統合と残る義務の精密リスト

本節の判定（先に結論）: A.5・A.6 の旗閉包補題から「単一モデル検査で全 k の不達を演じる推論」を導く**リフティング鎖は、定義 A.26・補題 A.27 の形に直せば任意の k で閉じる**。ただし (1) 補題 A.22 の項目 2（clock 値・collisions 真値の一致要求）は複数世代 π で**反証される**（反例 A.29。項目 2 に依存していた補題 A.23 の証明は置換が必要で、置換版が A.27 (c)）。(2) 未証明点 (b)「epoch 辞書順と PR base 移動」は**系 A.28 の証明には一切入力しない**（効くのは定理 9.7/9.8 側と M_k 定義の定式化。要注意 A.30）。(3) 未証明点 (c) の cancellation は本鎖では一様 ¬cancelled 選択で決着する（要注意 A.31）。(4) 新規の残務として、定義 9.5 の `Sig` の **scope 成分の範囲に per-run の PR スコープ定数（src/compiler.rs:1923–1929 の `pr-scope-run{r}`）を含めないと系 A.28 が破れる**（要注意 A.32）。M_k も M_sat もモデル側には存在しない証明装置であり（実装は単一世代の M(W) のみ）、本節の「モデル検査」は C1′〜C5・(i)⁺ をエンコーダ側へ実装した対象を仮定する命題である（A.6 要注意末尾に継承）。

### A.7.1 移転系（φ 別形）

まず A.12・A.13・A.22 の証明に暗黙的に使われている「π の世代 n の値」を、複数世代 π に対して意味のある形に定式化する。変数は A.1 の救済案・A.3 の訂正に従い 3 種に区別する: **run 凍結値**（`event_r`・`branch_r`・`fork_r`・`send_write_tokens`。src/compiler.rs:2262–2280・1478–1518・1520–1526 が参照するのはこの族）、**repo レベル共有凍結値**（default branch・`repository_default_write`。全 run 共有で 1 個）、**step あたり version 記号**（`version_j{j}_s{s}`。src/compiler.rs:929・1856・2286–2287）。

定義 A.26（π-整合値付け・参照世代）. π を M_k(W) の経路とする。M_sat^{pt,(i)⁺}(W) の INIT の初期値の選択 v が **π-整合的**であるとは、各 workflow（run）g に対して参照世代 n_g ∈ {1,…,k} が存在して次を満たすことをいう。
1. （単一世代性）σ̂ 構成（定義 A.10 の φ 別形閉包補題の各場合）が π の遷移として参照するのは、同一 run について高々 1 世代 n_g の step のみである。この性質自体が構成義務であり、本節では補題 A.27 の構成で閉じる（書き手鎖の step と e は π の同一 job インスタンスに属する。ファイル旗・選択入力は M_k の展開でインスタンス毎のコピーなので、鎖はインスタンス内に閉じる）。
2. （run 凍結値）g の run 凍結値は、π における世代 n_g の時点の値にとる。
3. （共有凍結値）default branch・`repository_default_write` は π の単一の値にとる（これらは世代跨ぎで共有される単一追跡変数であり、A.3 の訂正により FROZENVAR 候補から π が 1 値を固定している）。
4. （version 記号）π で固定しない。σ̂ に現れる version 比較（オブジェクトの version DEFINE と当該 restore 手順の記号）が一致するように選ぶ（A3-V の自由選択。宣言 step と restore step が同一 step の combined 形では比較が同型で自動的に成立する）。

補題 A.27（世代吸収・carrier 代表化則）. π を任意の k の M_k(W) の経路、φ を任意の履歴旗とし、π が遷移 e で φ を発火させたとする。このとき π-整合的値付け v と、M_sat^{pt,(i)⁺}(W) の経路 σ̂ で、次の規則 (R1)〜(R3) に従い、e に対応する遷移で φ を発火させるものが存在する。
  (R1) リフティングの carrier は全て代表（end-of-generation 在庫を π の次世代の restore が読む場合、その entry の σ の代表に切り替える。具体 save の replay は行わない）。
  (R2) 参照世代への run 凍結値の固定は定義 A.26 に従う。
  (R3) cancelled 入力は一律 FALSE を選ぶ（要注意 A.31）。

証明. 旗族ごとに定義 A.10 の場合を順に追う。σ̂ に置くのは e と、(b) の書き手鎖の遷移のみであり、π の先行する具体 save は (R1) により replay しない（A.22 の項目 1・2 の replay 義務は使わない。項目 2 が複数世代で成立しないことは反例 A.29）。
(a) `transfer`・`untrusted_transfer`・`privileged_untrusted_download`（A.14 の場合 1 の機構）。e は run w の世代 n の restore 手順 r で、n_w := n。carrier は π の r が選んだ entry の署名 σ の代表 rep(σ, pt)。visibility: 同一 run 宣言（σ の宣言 run = w。run 内 self-loop）なら、`same` 節 `({source_scope}) = ({scope(r)})`（src/compiler.rs:2259）は source 側・復元側が**同一スコープ式そのもの**であり、値付けによらず TRUE — 世代で宣言時点の scope ラベルが如何に移流していても（`scope()` = PR なら `pr-scope-run{r}` 定数、それ以外 `base_branch_r`。src/compiler.rs:1923–1929）可視性は壊れない。別 run v の宣言なら v のステップは σ̂ に現れないので n_v は自由にとれ、π の宣言世代にとって v の visibility 公式（same/base/default の 3 節。src/compiler.rs:2259–2280）の評価値は π の r の可視性判定と同一公式・同一値付けで同じ値 = TRUE となる。version は A.26 4。`cache_mode` read（src/compiler.rs:2196–2233）は w := π 世代 n の値で π と同じ。候補類の eligible は A.12 の「静的階級最小は eligible」論法がそのまま従うが、σ̂ に具体 entry が併存しないため場合分は A.12 より小さい（代表の epoch 共通値で better の epoch 節は全代表に FALSE）。A.13 の INIT 割当（member presence・origin・version DEFINE = π の O の r 時点の値）は世代語彙に依らない自由割当。`privileged` 形の privilege は宣言 permissions の静的値（`any-write` は宣言値、src/compiler.rs:1478–1518）と event・fork・send_write_tokens・`repository_default_write` で決まり、w を世代 n、共有値を π に固定すれば π の e の発火条件と一致する。A.14 の場合 2（同一 job の先行 concrete entry を carrier とする場合）は不要化する — 同 signature の代表が carrier になり、π の先行 entry の member snapshot 値は代表の INIT 自由度で同じ値を置けるから、A.14 末尾の帰納節は (R1) により単一の代表ケースへ畳まれる。
(b) `untrusted_use`・`privileged_untrusted_use`・`possible_privileged_untrusted_use`（A.15）。e は run w の job j インスタンス（世代 n）の read/opaque-create step で、n_w := n。n_shared・n_untrusted の書き手鎖は同じ job インスタンス内に閉じる（A.15 の「最後の書き手」論法。ファイル旗は M_k の展開でインスタンス毎なので、鎖が他世代のインスタンスへ延びることはない）。鎖末端の restore r′ は同一インスタンス内の step なので同じ値付けで再現され、r′ の carrier が π では end-of-generation entry でも (R1) で代表に切り替わる（r′ の候補類に σ の代表が置けることは定義 A.21 C2′ の配置可能性そのもの。要注意 A.25 の配置曖昧性は本補題の前提としてそのまま残る）。r′ から e までの job 列の replay は単一インスタンス内の replay であり、literal・copy の更新値は event 固定により π と逐語一致、write/read 入力の opaque create・opaque read は自由入力（A.6）で π の値を採る。opaque create の source 条件（ファイル旗の OR）と opaque read の `n_untrusted := TRUE`（src/compiler.rs:2012–2014・2031–2041）は帰納仮定で成立。
(c) `untrusted_saved`（A.23 の改訂）。e は run w の世代 n の宣言 save（combined の post-save を含む）で、n_w := n。具体 save を replay しないので、e の effect（src/compiler.rs:1839–1861）は — `exists`: e の job のファイル旗は (b) と同じ機構（決定的 write は event 固定で再現、restore 起点は代表 carrier）で成立。`not obj.id`: e は当該 object の唯一の保存遷移なので未 latch。`cache_mode` write: w := 世代 n で π と一致。collisions（src/compiler.rs:1844–1859）: disjunct の対象は具体 entry のみで、replay しないので空 = FALSE（代表は C5 の 2 箇所除外で disjunct 生起側から常に外れる。A.20 の教訓）。`cache_clock < bound`: 保存実績 0 なので bound ≥ 1（src/compiler.rs:1807–1814）で成立。よって effect TRUE。origin = influence ∨ ⋁ file flag — π の e で origin TRUE だった由来が influence なら run 凍結値の一致で再現、ファイル旗なら (b) の carrier 鎖で再現。`untrusted_saved` latch（src/compiler.rs:1890）発火。e が post-save の場合は同 job の主 step の restore を代表 hit ∧ ¬exact（choice IVAR 自由。src/compiler.rs:2413–2428）で armed latch を作り post-save 条件（src/compiler.rs:2766–2776）を通す。epoch 更新（src/compiler.rs:1872–1878）は本節では使わない。いずれの場合も cancelled は (R3) でよく、その正しさは要注意 A.31。□

系 A.28（移転系・φ 別形）. W を固定し、定義 9.6（C1′〜C5・変種 (i)⁺）の代表構築が成された M_sat^{pt,(i)⁺}(W) を考える。単一モデル検査 — プロパティは旗ごとに `AG !φ` が別々に登録される（src/compiler.rs:314–327。`no_transfer` … `no_possible_privileged_untrusted_use` の 7 個）— で「ある旗 φ について `M_sat ⊨ AG ¬φ`」が決着したとする。このとき:
(i) （リフティング版。本節で閉じた）任意の k と、定義 9.5 と整合する任意の M_k(W) の定式化（FROZENVAR の世代別/共有の読みを含む）について、M_k(W) のいかなる経路も φ に到達しない。
(ii) （Runs 版。(i) に既存の義務を継いだもの）さらに定理 9.8 の具体鎖 — 各 ρ ∈ Runs_k(W,C) が flag-reach を保って M_k(W) の経路へ射影される（前提 A1〜A6 の世代版。未証明点 (a)〜(c) を含む） — が成立するとき、すべての k で Runs_k(W,C) は φ に到達しない。

証明. (i) 対偶: 経路 π が e で φ に到達 ⟹ 補題 A.27 ⟹ σ̂ が e 対応の遷移で φ を発火 ⟹ `AG ¬φ` に反例。π は e の発火まで入力として与えられ、σ̂ 側は M_sat 固有の単一世代 epoch 語彙でのみ eligibility を計算するので、M_k 側の形式化の選択は (i) の導出に入力されない。(ii) は (i) と具体鎖の連結。□

注記 1. 系 A.28 は定理 9.7 (i)（静的非交差）を仮定として**消費しない**。仮定は定義 9.6 のみである。定理 9.7 の枠組みの中で述べるときは (i) を併記してよいが余剰仮定である。
注記 2. 仮定「単一モデル検査で決着」は C1′〜C5・(i)⁺ のエンコーダ側実装を要する。実装前の生成物 M(W) には代表がなく、モデル検査は単一世代（定義 3.1）の主張しか与えない。
注記 3. 仮定は旗別に成ればよく、旗の間の同時充足は不要（リフティングが旗別＝定義 A.10 で、実装の CTLSPEC も旗別なので形も一致する）。残務 R-3（全 φ 同時・一致版）はこの系を通過するために必要でない。

### A.7.2 世代跨ぎの健全性の棚卸し（補題 A.12〜A.15・A.22〜A.23 の読み直し）

(a) 補題ごとの判定。表の「箇所」は壊れうる個所の文言の位置。

| 補題 | 判定 | 箇所と理由 |
|---|---|---|
| A.12 | 修復で成立（A.27 (a)） | 証明の FROZENVAR 対応「各…値を π の世代 n の値と一致させる」は単一世代文。複数世代 π では run ごとに参照世代が必要（定義 A.26）。可視性「σ* と scope 式は同一なので選ばれた event の値で match」は、self-loop では式同型（src/compiler.rs:2259）で無条件成立、別 run 宣言では宣言世代への pin で成立。単一の値付けで複数世代を同時に満たそうとすると衝突しうるが、A.27 の構成では 1 run あたり 1 世代しか参照しないので衝突が起きない |
| A.13 | 修復で成立 | INIT 割当（U・member・version DEFINE）は世代語彙非依存で無傷。無傷でないのは「π 内 r より前の…restore 遷移…の member snapshot を同じ値にとる」の**具体 object carrier 節** — end-of-generation entry を読む帰納段は (R1) で代表 carrier へ畳むまで成立しない |
| A.14 | 修復で成立（A.27 (a)） | 場合 2「同一 job の先行 concrete entry」は複数世代 π では end-of-generation entry を含み、その snapshot 一致は宣言世代のファイル旗（宣言世代の event に依存する influence。src/compiler.rs:1882–1883・snapshots.rs:125–133）に依存して壊れる。(R1) で不要化 |
| A.15 | 修復で成立（A.27 (b)） | 「r′ から job 列を replay」は単一 job インスタンス内のみを指すので無傷。壊れうるのは r′ の carrier が end-of-generation entry の場合の A.12/A.13 呼び出し（上 2 行と同じ理由） |
| A.16・A.17 | 影響なし | k = 1・k = 2 の旗閉包破れの実例。どちらの読みでも同じ結論（世代跨ぎの論点とは独立） |
| A.22 | **項目 2 が壊れる**（反例 A.29）。項目 1・3 の趣旨は A.27 (a)・(c) に吸収 | 項目 2「cache_clock 値と collisions 部分式の真値が π と一致」は、宣言 step 反復（同一宣言 step が世代 1・2 で発火）と scope 移流の下で同時充足不能。cancelled 一律 FALSE の行は正当（要注意 A.31） |
| A.23 | 文は成立。証明が A.22 項目 2 を継承していたので置換（A.27 (c)） | 「補題 A.22 の σ̂ を採る」が複数世代 π では構成不能。skip-replay 版で閉じる（この置換なしだと、宣言が 1 step しかない W で「先行 save を clock 一致で replay」が e 自身の遷移を要求して空振りに破れる） |

(b) 反例 A.29（A.22 項目 2 の破れ。k = 2・単一 workflow）。宣言 save step を 1 つしか持たない workflow で、同一宣言 step が 2 世代で発火する経路をつくる。

```yaml
# 単一 workflow。世代 1 = push dev、世代 2 = pull_request（同じ宣言 step が 2 度発火する）
name: u
on:
  push:
    branches: [dev]
  pull_request:
    branches: [dev]
jobs:
  c:
    runs-on: ubuntu-latest
    steps:
      - run: mkdir -p ~/.npm
      - run: echo x > ~/.npm/pkg
      - uses: actions/cache/save@v4
        with:
          path: ~/.npm
          key: build-k
```

π（M_k、k = 2、世代別値付け・世代内 clock の読み — 定義 9.5 の「（世代番号, 世代内 cache_clock）」に整合。clock が世代跨ぎ単調だと bound = 宣言 step 数（src/compiler.rs:1807–1814・1861）が単一世代分なので第 2 保存が成立せず、π 自体が作れない。これも M_k 定義が確定すべき点である）: 世代 1 = push・branch dev。save の effect — exists ✓、`cache_mode` write ✓（trusted に push。src/compiler.rs:2211–2233）、collisions 空 ✓、clock 0 < 1 ✓ で発火。entry σ₁ = (dev, build-k, v)（scope(dev) = `base_branch_r` の値 dev。FROZENVAR 候補には trigger の branch リテラルが入る。src/compiler.rs:327–340）。世代 2 = pull_request: 同一宣言 step のコピーの save — `not obj.id` ✓（インスタンス別 object）、collisions の conjunction は version 節が同一宣言 step の記号で TRUE（src/compiler.rs:1856・929）だが scope 節が dev ≠ `pr-scope-run{r}`（src/compiler.rs:1923–1929）で FALSE、`cache_mode` write ✓（trusted に pull_request を宣言済み＋scope ≠ default）、世代内 clock 0 < 1 ✓ で発火。entry σ₂ = (pr-scope-run{u}, build-k, v)。e = 世代 2 の save。
A.22 がこの π に対して項目 1〜3 を同時充足する σ̂ を要求すると: 項目 2 の「e より前に π で発火した宣言 save 遷移」= 世代 1 の save だが、その宣言 step は **e の遷移そのもの**（単一宣言 step）。M_sat の当該 step の遷移は 1 つしかなく e より前に発火できないから、順序付き replay は像を持たず、項目 2 は充足不能。clock 値一致（π は e 時点で世代内 0 → 1）と collisions 真値一致（π で e 時点で FALSE）も両立しない — 他の宣言 save で replay を代用すると、同一 run の object 同士は collisions の scope 節 `(scope(run)) = (scope(run))` が式同型で TRUE になり（反例 A.20 と同じ構式）、collide して e が塞がる。□（補題文レベルの穴。どの文が駄目か: A.22 項目 2 のみ。項目 3・(R3)・結論 A.23 は A.27 (c) で別途閉じる）
この反例は φ レベルの健全性破綻を生まない: φ = untrusted_saved に対して A.27 (c) の σ̂ は replay ゼロで collisions 空・clock 0 < bound・origin = influence（event = pull_request 固定）で e を発火させる。壊れたのはリプレイ**請求**であって到達リフトではない。

(c) 要注意 A.30（未証明点 (b) の実際の所在地）。系 A.28 の証明（A.27）は M_k 側の better/eligibility を一度も評価しない — π の step の発火は入力として与えられ、σ̂ の eligibility は M_sat 固有の単一世代 epoch 語彙（代表の epoch 共通値。src/compiler.rs:1872–1878・2355–2373）で自己整合的に決まる。よって「epoch 辞書順と PR base 移動の定式化」(b) は (i) の導出を**通過しない**。効くのは次の 2 経路で、どちらも定理 9.7/9.8 側である: (1) Runs_k(W,C) → M_k(W) の may 過大近似（具体鎖）— 同一 workflow の第 2 run の PR base が変わる concrete 実行を M_k が射影できるか（FROZENVAR の世代別/共有の読み、object のインスタンス複製、clock のリセット、`pr-scope-run{r}` 定数の世代共有性。実 GitHub では PR の cache scope は当該 PR の merge ref で複数 run に共有されるので、定数は run 共通・値は run ごとに別、のどちらが正しいかも含めて確定すべき）。定理 9.8 の前提「同一 scope/key/version の非上書きが経路上で成立」の「経路上」の読みもここに付随する。(2) 定理 9.7 (ii)・定理 9.8 前提の静的検査可能性 — scope 移流を許すと `Sig_k^r(W)` の scope 成分が世代依存になり、「scope 比較不成立」の検査は drift しうる値の範囲（= FROZENVAR 候補の有限積）で量化する必要がある。候補が有限なので判定可能だが、(b) の定式化なしに検査文を書けない。まとめ: (b) は A.7.1 の系には無関係、定理 9.7・9.8 と M_k 定義の義務。

(d) 要注意 A.31（cancellation と replay。未証明点 (c) の本鎖での決着）。A.22 末尾の「cancelled は FALSE を選ぶ」は正当で、次の意味で π に取消がある場合のリプレイを覆す: σ̂ は π で発火した遷移のみを再現対象とし（A.27 は (R1) で replay 自体をほぼ消去）、π 側で取消によりブロックされた遷移は発火していないので再現義務に現れない。σ̂ 側で cancelled_j を一律 FALSE にするのは may の増加であり、到達リフト（σ̂ に e 相当を置く）に対して安全な方向。cancelled は post-save（`armed ∧ ¬cancelled_j`。src/compiler.rs:2766–2776）、operation の execute guard（src/compiler.rs:1347・1353）、needs 伝搬（src/compiler.rs:2511）、job 状態の表示（src/compiler.rs:2526）から参照されるだけで、**いかなる旗の発火条件も cancelled = TRUE を要求しない**。よって一様 FALSE は常に許容され、未証明点 (c) は系 A.28 の証明に現れない。残るのは別経路: (i) M_k 過大近似での取消の世代跨ぎ伝搬（どの世代の job が取消されたかが workflow_run・needs・結論の伝搬を変える — M_k 定義と具体鎖の義務）、(ii) T1 側（σ̂ の ¬cancelled 一様選択の反例 π̂ は実在で非実現の可能性があり、`Θ(π̂)` の実現条件・A7/G3 の義務）。

### A.7.3 残務リスト最終版

| # | 項目 | 系 A.28 の証明への関係 | 区別 | 状態 |
|---|---|---|---|---|
| 1 | 補題 A.22 項目 2（clock 値・collisions 真値一致） | 消費しない（A.27 が置換）。本文に A.22 (2) をそのまま写すと穴を持つ | 必須（本鎖） | 本節で修復済（A.27 (c)）。破れは反例 A.29 |
| 2 | 定義 A.26 の値付けのwell-definedness（衝突なし） | 消費する | 必須（本鎖） | 閉了（A.27 構成。1 run あたり 1 参照世代 + scope 式同型 + 宣言側自由 pin） |
| 3 | C2′「代表配置の全配置成立」の実現可能性（要注意 A.25 の曖昧さ） | 消費する（carrier 代表化則が全 restore 点の代表を要請） | 必須（本鎖） | 未決（エンコーダ側の配置規則で確定） |
| 4 | `Sig` の scope 成分の範囲に per-run PR スコープ定数を含むか（要注意 A.32） | 消費する（A.32 が系 A.28 の φ 別形そのものの破れ） | 必須（本文定義 9.5/9.6 の文言 + 実装修正） | 未決 |
| 5 | 未証明点 (b) epoch 辞書順・PR base 移動（M_k 定義・具体鎖・静的検査） | 本鎖は通過しない（要注意 A.30）。定理 9.8 具体鎖と 9.7 (ii) 検査に必須 | 強化・別経路 | 未決 |
| 6 | 未証明点 (c) cancellation（世代跨ぎ） | 本鎖では一様 ¬cancelled で決着（要注意 A.31）。T1 実現可能性と M_k 過大近似に残る | 強化・別経路 | 未決 |
| 7 | 未証明点 (e) NuSMV コスト | 無関係（健全性側は閉じる） | 実装関連（性能） | 未決。drift を許すと代表数 = |scope 候補| × |Σ| × |version 候補| × |restore 点| で増える |
| 8 | R-3 全 φ 同時版・一致版 | 不要（系 A.28 注記 3） | 一般化 | 未主張 |
| 9 | R-4 内容レベル → G5 refinement | 消費しない（φ は旗レベル） | 強化 | G5 へ継承 |
| 10 | SaveSig の Σ 範囲（宣言制約か全 save 署名か） | 閉包は (i)⁺ の宣言制約（C4）で確定済み。残るは定理 9.7/9.8 の SaveSig 条件の文面（π 側の entry は全て宣言 save なので数学的には同一） | 強化（本文文面） | #4 と同時確定 |
| 11 | C1′〜C5・(i)⁺ のエンコーダ側実装 | 系 A.28 の仮定「単一モデル検査」の実行前提 | 実装関連 | 未実装 |
| 12 | T1（定理 9.2・9.3 の反例実現可能性・A7/G3） | 消費しない | 別定理 | 未決 |

### A.7.4 いま安全に使える命題

(b)(c) が未決のままでも使える部分:

1. **単一世代（現状の実装・定義 3.1 の量子化）**: A.5・A.6 の旗閉包は k = 1 で無条件に成立している（A.16 系・(i)⁺ 補題群）。生成済み M(W) の `AG ¬φ` 判定 ⇒ 単一世代で非到達。世代問題は現れない。
2. **定理 9.7 (i) 静的非交差 route**（NEG-reroute 型。key・version の世代不変性と restore 言語の静的非交差で候補類の空性が全世代に不変な構成）: A.7 に依存しない独立の閉経路。`benchmarks` の reroute key 系はこの形で、PR base 移動があっても候補類の空性は rank ⊥・静的比較不成立で決まるので世代跨ぎの影響を受けない。
3. **M_k-内部版（系 A.28 (i)）— 条件付き**: 表 #3 #4 が決まり、C1′〜C5・(i)⁺ が実装されれば、単一モデル検査 1 回で「任意 k・任意の整合的 M_k 定式化の全経路に非到達」が言える。この段階では (b)(c) を待たない。

待たねばならない部分:

1. **Runs_k レベルへの昇格**（具体実行族の不達主張）: 定理 9.8 具体鎖の世代版 — 未証明点 (a)(b)(c) のうち、リフティングに効かない (b)(c) も含めて Runs → M_k 側で閉じる必要がある（要注意 A.30）。PR あり設定（PR base 移動・fork・multi-event workflow）の多世代攻めはこの鎖が閉じるまで主張できない。
2. **PR スコープ定数に跨る世代チェーン**（要注意 A.32）: 現状の定義 9.5 の `Sig` の scope 範囲の読みでは系 A.28 自体が破れるので、#4 の確定（scope 範囲に `pr-scope-run{r}` を含む宣言、または M_k で当該可視性を明示的に定義）が系 A.28 を Runs 含めて使う前提。
3. 全 φ 同時版・一致版（R-3）、内容レベル（R-4 → G5）、反例実現可能性（T1。#12）。

要注意 A.32（scope 範囲の穴 — 系 A.28 の φ 別形破り。定義 9.5 の `Sig` の文言義務）。定義 9.5 は `Sig_k^r(W)` を「branch scope 範囲 × Σ × version 候補の積（または scope 比較不成立による制限）」とするが、**branch scope 範囲**に per-run の PR スコープ定数 `pr-scope-run{r}`（src/compiler.rs:1923–1929。PR run の scope は branch FROZENVAR ではなく run 別定数）を含めない読みを採ると、PR 宣言 entry の signature が `Sig` から落ち、その signature の代表が全 restore 点から消える。M_k 側の読みとして「`pr-scope-run{r}` は run 定数で世代共有」（実 GitHub の PR 間 cache 共有 — merge ref スコープ — に整合する読み）を採ると:

```yaml
# 反例 A.32 の W（PR 宣言 entry の世代チェーン。k = 2）
name: u
on:
  pull_request:
    branches: [dev]
jobs:
  c:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4    # r: 主 key build-k
        with:
          path: ~/.npm
          key: build-k
      - run: cat ~/.npm/pkg               # read（r の後続）
      - run: mkdir -p ~/.npm
      - run: echo x > ~/.npm/pkg
      - uses: actions/cache/save@v4       # s: 宣言 save。key build-k
        with:
          path: ~/.npm
          key: build-k
```

π（M_k）: 世代 1 は r 空振り → echo → save 発火（effect ✓。origin = influence = TRUE で世代 1 中に untrusted_saved。entry σ₂ = (pr-scope-run{u}, build-k, v)、U = TRUE）。世代 2: r が当該 entry を hit — `same` 節が `pr-scope-run{u}` = `pr-scope-run{u}` で TRUE（self・rank 0）→ transfer・untrusted_transfer（U = TRUE）→ cat で untrusted_use（世代 2 の file flag は hit の snapshot 更新で TRUE）。すなわち π は transfer・untrusted_transfer・untrusted_use に到達。
σ̂（M_sat、scope 範囲が branch 候補のみ = 代表不存在の読み）: key build-k の宣言 save はあるが代表が 1 も置かれないので r の候補類は空（具体側も空。C5 無関係）→ hit FALSE → transfer 系不发火。untrusted_use もファイル旗の発生源を失う。M_sat ⊨ AG ¬transfer ∧ AG ¬untrusted_transfer ∧ AG ¬untrusted_use が立つ（untrusted_saved は発火するが旗別仮定に影響しない）。リフティング失敗 = 系 A.28 の健全性破綻。修正は定義 9.5/9.6 の scope 範囲に `pr-scope-run{r}` を含める（代表構築・C2′ の配置はそのまま流用可）ことと、M_k 側でこの定数の世代共有性を確定すること（要注意 A.30 (1) と同一の地点）。この修正が入れば A.27 (a) の self 可視性論法で閉じる。

## 出典（保持期限の数値）

- [Configuring the retention period for GitHub Actions artifacts and logs（既定 90 日）](https://docs.github.com/en/organizations/managing-organization-settings/configuring-the-retention-period-for-github-actions-artifacts-and-logs-in-your-organization)
- [Dependency caching reference（7 日間未使用の cache entry を自動削除）](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)
