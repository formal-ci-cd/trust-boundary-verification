# この研究が判定するもの — 保存・存在・取得・由来・利用の連鎖

信頼境界横断の経路を、5 層の判定に分解する。各層は「起こるか / 成立するか」の決定問題であり、モデルは反例を全層を通過した状態列として与え、不達を証明として与える。層の名称のうち「保存・存在・取得」は研究の骨格として、**由来・利用**はそれらから導かれる追加層として置く。

## 1. 保存: ファイルを保存するか

- 決定問題: 公式保存操作（upload-artifact のアップロード、cache/save・restore・combined の保存）が実行到達し、成功するか。job/step の順序、`if`、step の outcome/conclusion、continue-on-error、workflow_run の起動条件（上流完了・branch filter・default branch 上の存在）が関わる
- モデル機構: step の guard、操作成否の遷移入力（IVAR）、combined Action の post hook 順序と保存 epoch。Cache の保存は post hook 限定・exact hit でないこと・job 成功という条件も遷移で強制する
- 反証義務: 実行されない分岐内の保存や、先行失敗で到達しない保存は「保存あり」と数えない。パターン静的解析が YAML 出現だけで報告するのと分かれる点
- 関係する性質: `untrusted_saved` の前提

## 2. 存在: そのファイルは存在するか

- 決定問題: 保存の時点で対象 path にファイルが存在するか。また取得の時点で要求名の object（Cache ではキー一致の在庫）が存在するか
- モデル機構: ファイル状態変数（存在・内容候補・由来・共有物経由の旗）。書込み履歴（閉じた契約の echo・cp・rm・checkout・復元）が存在と由来を決める。upload は path 不一致時に object を作らない（warn/ignore は成功、error は失敗）
- 反証義務: 書かれないファイルを経由する「名前が合うだけの経路」を反例にしない。実測例: producer.yml の echo 1 行削除で 7 性質すべてが反例ありから不達へ反転（`outputs/rust/demo-explain2/`、判定は unknown なしの `completed-within-finite-model`）
- 有限抽象の限界: 契約外の書込み（ループ・一般 pipeline など）は keep/remove/create の may 効果へ過大近似し、診断を残す

## 3. 取得: 保存したものを取得するか

- 決定問題: download-artifact / cache restore が、名前・実行 selector・権限・token・検索順位を満たして成立するか
- モデル機構: 名前は静的値と登録済み step output 参照から解決（空値・未列挙値は診断）。検索順は Artifact が run selector と effective actions 権限、Cache が現在 scope→PR base scope→default branch、主キー完全一致→prefix→restore-keys 記述順、同順位は新しい epoch 優先。cache-mode の現行政策（`github-current-2026-11-14`）を guard へ接続し、cache-hit の `'true'/'false'/''` を後続 if が同じ状態として参照する
- 反証義務: 取得成立の全条件を同時に満たした状態列のみを反例にする。「name は合うが token が無い」「fork で cache-mode が read」などの経路不成立を検査結果として残す
- 関係する性質: `transfer`（復元成立）、`untrusted_transfer`、`privileged_untrusted_download`

## 4. 由来: 保存物・ファイルは未信頼の入力が影響したものか

- 決定問題: 各 object・ファイル状態に「PR 側の生成・制御の影響」の旗が立つか。旗は書込み・復元から引き継がれ、無条件の literal 上書きでのみ消える
- モデル機構: checkout 済みファイルは trusted、PR 側 step 生成物は untrusted、共有物からの復元は由来旗を再設定。step output→job output→needs/env のチャネルも由来を引き継ぐ
- 関係する性質: `untrusted_saved`・`untrusted_transfer`・`untrusted_use`

## 5. 利用: 取得したものが read されるか、write 権限下か

- 決定問題: 取得物の内容を読む操作が起きるか。読取りは閉じた契約の cat・tr・grep・長さ検査・digest 比較と、未知局所コードの may-read に分かれる。ゲート付き利用は内容候補が門を通るかも判定する。その job の実効 write 権限が同時に成立するか
- モデル機構: 読取り履歴への記録。digest 検査用読取りと診断表示だけで `untrusted_use` を成立させない（A2 の分離）。write 権限は permissions と repository 既定値から決まる実効値で状態として持つ
- 関係する性質: `untrusted_use`、`privileged_untrusted_use`、`possible_privileged_untrusted_use`（主判定。未知局所コードによる読取りの可能性を含む）

## 性質と層の対応

| 性質 | 通過する層 |
|---|---|
| `transfer` | 1・2・3 |
| `untrusted_saved` | 1・2・4 |
| `untrusted_transfer` | 1・2・3・4 |
| `privileged_untrusted_download` | 1・2・3・4 + write 権限 |
| `untrusted_use` | 1〜5 |
| `privileged_untrusted_use` | 1〜5 + write 権限 |
| `possible_privileged_untrusted_use`（主判定） | 1〜5（未知読取りの可能性込み） |

## 各層の既知のスコープ外（診断を残すもの）

1. concurrency の競合詳細・Shell 途中の取消・入力外 run との競合
2. 任意 Shell の書込み効果、一般の動的 path、実 filesystem
3. 既存 remote object・任意 repository・glob や複数 path・artifact-ids 取得・空名全件取得、動的 restore-keys
4. 未知式間の値相関、GitHub 式の一般的な型変換
5. 任意プログラムの全 data/control dependency、OIDC/secret、Composite Action
6. 同一 workflow の run 反復による時系列循環（run N の save → run N+1 の restore）。モデルは各 workflow の実行を 1 回ずつ生成し、`workflow_run` 依存と job 順序で整序する。job 内でも restore は save に先行するため、単一 run 断片で到达する transfer は「別 run の save → この run の restore」のみ。run 跨ぎの自己循環は実在の Cache 汚染経路だが本断片の不追跡（`mutation_labels.tsv` の NEG-reroute-keymismatch 注記）
7. 式を含む Cache key/path（matrix 参照など、断片定義 2.6 の静的値/単一 steps-output 参照を超えるもの）。診断 `dynamic-selector`（「key/path の動的式解決は未移植」）を伴い、当該 save/restore 操作自体が追跡語彙に接続されない。実 unity-builder-mac の restore（`key: Library-v2-${{ matrix… }}`）が該当し、単独入力の反例 0 は「キー照合に到達しない」ことに由来する（2026-11-27 実測、`outputs/rust/mut-bmc/POS-reroute-unity.smv.map.json` の診断）。不達の主張は定義 2.3 の注意のとおり追跡語彙内のみで、この層の越え方は key 式の値域解決という別タスク（G6 の系譜）

## 実測の足跡（各層が動き続ける証拠）

- 回帰: `cargo test` 106 + 固定 68 構成が HEAD（`e7811c5`）で全一致（`outputs/rust/overnight-20261126/report.md`）
- 不達証明の実演: unity-builder Windows 原本で 5/7 性質が BMC 帰納で閉じた（`outputs/rust/windows-bmc6-e7811c5/probe.log`）
- 反例パスの実演: 固定構成 01 の 6 遷移の反例と、条件凍結済み実行条件セット（`outputs/rust/evaluation-9hltdpre/01/result.json`）
- 層 2 の反転実験: echo 削除による全性質 True 化（`outputs/rust/demo-explain2/`）
