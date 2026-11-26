# Q6 裁定: Zizmor cache-poisoning×3（analytics-agent）× 本検証器の不達

対象: `benchmarks/corpus/oss-analytics-agent/`（datahub-project/analytics-agent publish.yml、SHA-256 c2dff8f7…固定）。
計測: Zizmor 1.33.1（`benchmarks/results/zizmor/oss-analytics-agent.json`）、本検証器 @HEAD `e7811c5`（`benchmarks/results/ours/oss-analytics-agent.json`、2026-11-27 予定）。

## Zizmor のルール意味（docs.zizmor.sh/audits/#cache-poisoning、2026-11-27 取得）

2 つの原語を別々に報告する**単一 workflow 内パターン**判定:
1. リリース系 workflow でのキャッシュ**読み取り**（汚染済みソースが存在しうる）
2. 危険トリガー下で `cache-mode: write`/`write-only` を明示したキャッシュ**書き込み**（汚染ソースたりうる）

ソース（書き込み側）とシンク（読み取り側）の**対応付けは行わない**。報告は workflow 単位の属性である。

## analytics-agent での実際の検出位置

3 件のうち確認できた位置は `on: push: tags: v*` のトリガー宣言（annotation: "generally used when publishing artifacts generated at runtime"）。つまりルールは「tag リリース workflow が実行時生成物をキャッシュ経由で読む形」という**クラス所属**を報告している。

## 本検証器の判定（同一 YAML、単独入力）

- `transfer` reachable（同じ run 内の保存→復元は到達）
- `untrusted_transfer` / `privileged_untrusted_use` 不達（入力内に未信頼由来の保存元が存在しない）
- 判定は `completed-with-unknown-coverage`（tag 制約・第三者 Action・実行時版解決が残るため実構成は unknown）

## 裁定

**矛盾ではない。命題が違う。**
- Zizmor: 「この workflow は汚染ソースが**入りうるクラス**に属す」— 入力外（リポジトリの他 workflow・他 run）の可能性の宣言
- 本検証器: 「入力内に対応する汚染ソースは**存在しない**。入力外は unknown と明記」

Zizmor の警告が入力外を向いているなら、検証可能な形は「リポジトリの全 workflow を入力に足して、汚染ソースが実在するか決める」こと。それを `benchmarks/corpus/oss-analytics-agent-full/`（ci.yml・docker.yml・helm.yml・integration-ollama.yml・publish.yml の 5 枚）で実行中。結果の分岐:
- 本検証器が未信頼転送の反例を出す → Zizmor の警告が**正当な経路を示していた**具体的証拠（本検証器の経路出力でどの workflow 対か特定できる）
- 不達（unknown なし）→ Zizmor の 3 件はこの入力範囲では**誤検出**の例として定量化できる
- 一部 unknown → 抽象の限界（実行時版解決など）の具体例として C 方向（入力の具体化）へ繰す

## 裁定結果（HEAD 意味論 k=60 まで、2026-11-27 04:20 — 確定形）

| 性質 | k=60 zigzag（HEAD バイナリ） | 解釈 |
|---|---|---|
| `transfer` | 到達（k=40 で CE） | 入内に保存→取得の実経路あり |
| `untrusted_saved` | **到達（CE@bound 9）** | PR 影響下の公式保存が実在（ci 系 upload） |
| `untrusted_transfer` | **k=60 未決** | Zizmor cache-poisoning×3 の主張に対応する経路は、到達も不達も示せず |
| `privileged_untrusted_download` | k=40 未決 | 同上（権限付き取得に限定） |
| `untrusted_use` / `privileged_untrusted_use` | 不達証明 | 追跡語彙内で利用履歴は立たない |
| `possible_privileged_untrusted_use` | k=60 未決 | 総合判定も未決のまま |

**裁定の現在形（第 3 分岐の具体例）**: 核心の `untrusted_transfer` は決定的（decidable）でなく、本検証器の裁定地平は k≈60 / 145 KB モデルに観測される。Zizmor の警告は「対応経路の実在」でも「誤検出」でもなく、**この入力では未決定** — 本検証器が「未決」と明記できることが、クラス所属だけを返す静的解析との型違いとして報告する（危険の主張を（到達・不達・未決+理由診断）の三値で返す設計）。単独 publish.yml 入力では全 7 性質が k=19 で閉じており（`untrusted_transfer` 不達証明）、入力の絞り方によっては決定的になることも併記。CTL レーン（60 分上限）は 04:33 までに結果があれば追記。

## 裁定結果（BMC 一次計測 2026-11-27 02:0x — CTL と深堀 BMC で確定へ）

- 実行: `iisec-ml:/mnt/1ssd/ito/tbv/oss-bmc/oss-analytics-agent-full.probe.log`（zigzag k=40、7 性質）。CTL レーン（5100 秒上限）と深堀き BMC（`full-deep.probe.log`、untrusted_transfer/untrusted_saved のみ k=120）を実行中
- 一次判定（5 workflow 単一入力）: `transfer` **到達**（CE あり）、`untrusted_use`・`privileged_untrusted_use` **不達証明**、`untrusted_saved`・`untrusted_transfer`・`privileged_untrusted_download`・`possible_privileged_untrusted_use` **k=40 未決**
- 深堀 BMC 第 1 次（2 性質同梱 k=120、5100 秒）は go_bmc の初期化段階で bound 0 に到達できず打ち切り（`full-deep.probe.log` はバナーまで、encoding 段の壁）。同一モデルの k=40 は数分で完走していたので、1 性質ずつ k=80 に分けて再試行中（`q6-untrusted_transfer.probe.log` / `q6-untrusted_saved.probe.log`、上限 2400 秒×2）
- 追記（03:30）: analytics 単独の CTL は原生 x86_64 でも 600 秒不達（旧粒度モデルなら 1.3 秒の対照あり、`morning-report.md` の訂正節）。本節の CTL 経路は期待薄、BMC 主判定の方針どおり
- 単独入力の BMC（k=19 で全性質閉局）は即座。同一入力の CTL は旧粒度モデルで 1.3 秒→新粒度で 600 秒不達（前項）— 方法論二重化の実益その 1

## 分岐の事先確定（いずれの結果でも記述は確定済み）

- 実行: `iisec-ml:/mnt/1ssd/ito/tbv/oss-results/oss-analytics-agent-full.json`（単一入力で 5 workflow、CTL 5100 秒上限、 collector が `benchmarks/results/ours/` へ自動回収）
- 分岐のどれに入っても記述は確定済み:
  1. `AG ¬untrusted_transfer` が false（反例）→ Zizmor の警告に対応する実経路が特定された例。反例の workflow 対（保存 run → 取得 job）を本検証器の `observed_conditions` から引用して貼る
  2. 不達（`Δ=∅` なら完全、`Δ≠∅` なら追跡語彙内）→ Zizmor `cache-poisoning×3` は入力範囲では警告根拠が特定できない例。Zizmor の 3 件の location（tag リリーストリガー宣言）と、本検証器が各 workflow の save/restore をどこまで結んだかの対照表を添付
  3. timeout / `verification-failed` → 大規模入力での計算限界の実例。BMC zigzag（追加レーン可）に切り替え、判定が付いた bound までを部分結果として報告

## 付録（同時期の付随観察）

- GHSA アクション級 18 件のうち `GHSA-cxww-7g56-2vh6`（@actions/download-artifact の Zip Slip 級）は「公式契約が内容保存を仮定する範囲の外」の例で、本研究中の範囲外宣言の裏付けとして Limitations に置ける
- `GHSA-h3qr-39j9-4r5v`（Cache 書込み経由の秘密露出）は本追跡語彙の秘密の部で未対応（OIDC/secret 除外）の根拠として同様に置ける
- `corpus-ghsa/ghsa-phf6-*` は修正後コミット参照がデフォルト分支から解決不能（上流でファイル移動）。pre のみの構成として運用
