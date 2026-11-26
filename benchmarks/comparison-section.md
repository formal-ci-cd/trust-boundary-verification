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
2. analytics-agent で Zizmor の `cache-poisoning [High]×3` と本検証器の「未信頼転送不達」が相反。**裁定は Q6 メモのとおり入力範囲の問題**。リモートで全 5 workflow 単一入力の実験を実行中。裁定結果の 3 分岐（本検証器が反例=Zizmor 正当の具体的証拠 / 不達=誤検出量化の例 / unknown=抽象限界の例）
3. 陰性系（同名別 run・キー不一致・scope 規則・信頼源）に対する Zizmor の挙動は、**誤検出率の分母**として使える
4. 本検証器側の代価も正直に書く: 実 workflow の多くが `unknown-coverage`（第三者 Action・動的 path・実行時版解決）。不達の証明は「フラグメント内」の限定付き
5. **判定方法の二重化（計測事実に基づく方法論）**: 変異コーパスの BASE 構成（53 KB モデル）で CTL 不動点が原生 x86_64・96 GiB 環境でも 25 分超で閉じない事例が出た。unknown-local の非決定性がCTL状態空間を膨張させる経路がある。よって本実験の裁定は **CTL（完走時）と BMC zigzag（k 帰納）の二経路**で取り、不一致がなければ BMC 帰納証明を不達の実質根拠とする。到達側は BMC 反例（BASE の `transfer` は bound 11 で CE）が最短証拠になる

## リモート回収後の手順（TODO）

1. `mut-results` と照合: 期待ラベル × 本検証器判定の一貫表を作る（変異コーパスは本検証器の自己検証に使う設計なので一致が期待値。不一致はバグか抽象の穴として issue 化）
2. `oss-results` の analytics 全 5 workflow 判定を q6-adjudication.md に追記し、上の 2 を確定
3. Windows 原本 CTL 完走なら、7 性質の完全な判定表（BMC 帰納 5 + CTL 残り 2）を「大規模実例での決定性」の実績として § に置く
