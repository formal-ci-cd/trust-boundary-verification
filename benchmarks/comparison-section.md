# 比較実験節スケッチ — パターン静的解析との対照

状態: 中間稿。`benchmarks/results/summary.md` の 3 ツール表を材料に、.remote 結果が揃った時点で確定する。

## 実験設定（再現手順込みで書く予定）

| ツール | 版 | 入力 |
|---|---|---|
| 本検証器（Rust→SMV→NuSMV 2.6.0 CUDD） | HEAD 記録 | `benchmarks/corpus/`（14）+ `corpus-mut/`（5）+ 固定 68 構成 |
| Zizmor | 1.33.1（GitHub Releases バイナリ、オフライン実行） | 同上 |
| CodeQL CLI + codeql/actions-queries（18 クエリ） | 2.27.6（x86_64/arm64 原生コンテナ） | 同上 |

ラベルの出典を 3 系統で分けて明記する:
1. 自作 fixture（examples 由来）— 期待値は設計時。内部妥当性のみ主張
2. GHSA 広告（pre/post ペア）— 公開広告の記述が外部ラベル。経路級は希少（64 件中 workflow YAML 級 2）
3. 変異コーパス — GitHub 公式 Cache 共有規則・既知攻撃級（Cacheract）から構成時に期待真偽を確定。**この系統が陽性の主供給源**

## 主張の立て方（命題の型が 3 つ違う、を主軸にする）

- Zizmor: 単一 workflow のクラス所属。「この workflow は汚染ソース/シンクたりうる形を含む」— workflow 間対応付けなし
- CodeQL: 登録クエリが表現する特定パターン（CachePoisoningViaDirectCache 等 3 種 + 周辺）へのマッチ
- 本検証器: 入力集合に対する経路の到達可能性の決定。到達は反例パス（実行条件 + 状態列）、不達は有限モデル内証明、範囲外は unknown 宣言

## 現時点の実測で言えていること

1. 自作陽性 fixture 5 構成で CodeQL の cache/artifact poisoning 系クエリはゼロ発火。**パターン集合の網羅性の差**がそのまま出る（Zizmor は別クラスの警告のみ）
2. analytics-agent で Zizmor の `cache-poisoning [High]×3` と本検証器の判定が相反。**最終形（k=60・HEAD）**: 単独 publish.yml 入力では `untrusted_transfer` 不達証明（HEAD CTL 1.1 秒・7/7 完走。legacy BMC でも k=19 全閉）、全 5 workflow 入力では同一性質が k=60 未決（`untrusted_saved` は CE@9 で到達、`untrusted_use` 系は不達証明）。裁定は「静的解析の警告に対し、本検証器は（到達/不達/未決+理由）を返す。決定的入力の絞り方次第で裁定が変わることを数値で示せる」— 詳細 `q6-adjudication.md`
3. 陰性系（同名別 run・キー不一致・scope 規則・信頼源）に対する Zizmor の挙動は、**誤検出率の分母**として使える
4. 本検証器側の代価も正直に書く: 実 workflow の多くが `unknown-coverage`（第三者 Action・動的 path・実行時版解決）。不達の証明は「フラグメント内」の限定付き
5. **判定方法の二重化（計測事実に基づく方法論。03:30 改訂）**: unknown-local 効果のステップ粒度化リファイン（job あたり 1 選択→job×step 選択）以後、53 KB の実モデル CTL が原生 x86_64 でも 600 秒級タイムアウトする一方、リファイン前モデルは 1.3 秒完走、同一モデルの BMC zigzag は k=19 で秒速閉局（`outputs/rust/oss-evaluation-82f228b/` 旧モデル vs `outputs/rust/analytics-today-e7811c5.smv`、remote 実測）。つまり**精密化した抽象は CTL のみで裁定不能になりうる** — 本実験の裁定は BMC zigzag を主、CTL を完走時の確認経路とする。到達側は BMC 反例（BASE の `transfer` bound 11、POS の `untrusted_transfer` k=40 内）が最短証拠。改善余地（ステップ選択の初期凍結化）は Limitations/future work

## 変異コーパス結果（2026-11-27 03:00 確定、`results/mutation-selfcheck.md`）

期待ラベル×本検証器判定: **一致 8 / 不一致 0 / 未決 3**（未決は深堀 BMC 帰結待ち）。Zizmor は変異 5 構成すべて 0 件、CodeQL は衛生級（missing-workflow-permissions）のみで cache/artifact poisoning 系クエリの発火なし — 単一 workflow のパターン集合では workflow_run 中継+Cache 再保存の跨スコープ連鎖を表現できない。

自己検証ループ自体が成果物になった点も報告に書く:
1. 初版 POS はキー不一致で経路不実在（BMC が不達と出し、設計想定と衝突）→ 原因は実 mac の restore が `Library-v2-…` の完全一致のみで restore-keys を持たず、中継側 key と一致しなかったこと。**11-28 訂正**: 「restore key が matrix 参照式で `dynamic-selector` 未移植、restore 自体が非モデル化」の説は撤回（実測: matrix 参照は job 展開時に解決され restore/save は接続済み。mac 6・windows 13 cache object）。consumer の key/path 静的化は完全一致を満たす変異として有効なのでコーパスは有効なまま
2. NEG 2 構成の当初ラベルはプロパティ族の意味を過小指定していた: artifact 脚は Cacheract 骨格固有で untrusted_transfer 到達、mac job 間 trusted ペアリングで transfer 到達。どちらも CE の状態列溯源で原因を特定し、否定の主眼を `possible_privileged_untrusted_use` / `untrusted_transfer` へ絞り込み訂正（モデル側は scope 照合 guard の実在を確認、変更なし）
3. CTL 単独では BASE（53 KB）が原生 x86_64 で 3300 秒タイムアウト。BMC zigzag（k=40 以内）が 5 構成全判定を出した — 二経路方法論の実益

## リモート回収後の手順（TODO）

1. ~~`mut-results` と照合~~ **完了**（上段。BMC 主経路・CTL は BASE 3300 秒不決、NEG-keymismatch の CTL は 03:0x 時点で Lane 継続中）
2. `oss-results` の analytics 全 5 workflow 判定を q6-adjudication.md に追記し、上の 2 を確定 — **BMC 一次判定まで完了**（核心の `untrusted_transfer` は k=40 未決 → k=120 深堀実行中 03:30 期限）
3. Windows 原本 CTL 完走なら、7 性質の完全な判定表（BMC 帰納 5 + CTL 残り 2）を「大規模実例での決定性」の実績として § に置く — 実行継続（~12 時間経過）
