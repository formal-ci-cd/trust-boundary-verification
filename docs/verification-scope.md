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
7. 式を含む Cache key・Artifact name・path のうち**静的に解決できない残り**。matrix 参照は解決済みで、object 派生のない欠損 scalar は空へ展開する（GitHub の描画と一致）。name では matrix と静的束縛（runner/github）の scalar に対する `&&`・`||`・`!` を短絡評価し（`env` は step レベルの事前置換で解決済み）、真偽は YAML の出自型基準で runner の `IsFalsy` と一致する: 空文字・YAML Boolean `false`・数値 `0` のみ偽で、quoted `'false'`・`'0'` は文字列として真。束縛値に含まれる `${{` は再展開しない（GitHub も値をデータとして再評価せず、原文が残って `dynamic-selector` へ落ちる）。式の終端 `}}` は引用符の外だけで閉じる（runner の TemplateReader と同じく `' }} '` は閉じない）。単独の `true`/`false`/`null` リテラルは `true`/`false`/空へ描画し、matrix のない job の欠損 scalar 参照も空へ描画する。Upload の解決後 name が空のときは GitHub で実行時エラーとなり artifact が存在しないため、保存候補に登録せず診断 `artifact-name-empty` を出す。式内の steps output・github context 参照、比較演算、一般的な型変換は解決せず原文のまま残し、診断 `dynamic-selector` を出す。matrix の axis を欠く壊れ include 行は解決後の path が workspace/temp/home 外の絶対 path（実 unity-builder の `${{ matrix.projectPath }}` 欠落 → `/Library`）となり、診断 `workspace-path` で追跡語彙に接続しない。実 unity-builder-mac/windows では restore/save の key・path と全 instance の Artifact name が解決され、cache 脚は壊れ include 行以外接続された（2026-11-27、`tmp-probe` 相当の実測を回帰テストへ移行）

## 検証器実行の限界実測（CTL と k 拡張、2026-11-27/28）

- CTL（`NuSMV -ctt`）は unity-builder 系で決着しない。Windows 原本 907 KB（adee6dd より前の世代の生成、走行 19.8 h）は **0/7 決着**、peak RSS 36.2 GB（`remote win-ctl/result.json`: status `verification-failed`、seconds 71181、properties 空）。2119832 世代モデル（1.07 MB）は **9.2 h で 0/7**、RSS 26.4 GB の上昇継続中に実行コンテナの終了で途切れた（検証判定ではなく基盤理由。以後、長距離レーンはコンテナ CMD に依存させない）
- 変異モデル 14 MB（POS-reroute-unity）の CTL は 6 h タイムアウトで **0/7**、RSS 21.8 GB。14 MB 級の CTL は実用の範囲外と結論する
- BMC zigzag の実用的境界は **k≤40**（12 構成完走・判定不変、`outputs/rust/ours-bmc-2119832/`、再現は `benchmarks/bmc_lane/`）。k=120 は決着せず: oss-unity-mac は 4 h で判定 0、oss-analytics-agent-full は既知結果（transfer k=12 の再現を含む）を出したのち NuSMV 内部の Minisat OOM で abort（詳細 `outputs/rust/k120-2119832/README.md`）
- k≤40 で**未決の性質**: なし（2026-11-28 夕、下記 key 鎖補題で 6 ペアすべて解消）。旧未決 6 ペアはすべて**機械検証付き不達証明**に格上げ:
  1. oss-analytics-agent-full 3 性質・NEG-matrix-keymismatch 1 性質（補助 5/14 変数、zigzag k≤5、`is true`）
  2. POS-matrix-reroute 2 性質（download は `!object_1` + r1 branch 相等の 3 条束で閉じる。possible 側は file/object/member の untrusted 旗 36 条の束。download 単独は 1 条束で `is true`）。根拠: reroute job の cache save 守護 `scope != default_branch` が `workflow_run` + INIT 相等で定数 FALSE → cache 脚そのものが不発（構造遮断）。よって v4 設計意図（cache save が mac restore より先行）は**既定設定では GitHub 実機でも不発**（A2 裁定 (a)、2026-11-28 夜: 公式の low-trust triggers 規則で workflow_run は default branch scope に読み取りのみ。`benchmarks/results/cache-gate-a2/README.md` に公式引用・changelog 時点根拠・実装同張の対照表）。設計連鎖を成立させる公式手段は明示 `cache-mode: write`（ゲート句を TRUE に開いた実験で download 到達 depth 9・possible 到達 depth 10、NEG 側は候補フィルタ 0 本で download 不達証明 — 鍵不一致対照はゲートと独立に堅い）→ **同日深夜に公式 bypass 宣言入りコーパスで本実装へ反映・再実測**（新レーン `outputs/rust/ours-bmc-v4bypass/`、`benchmarks/bmc_lane/run_v4bypass.sh`。POS download 到達 k=9・possible 到達 k=10 で実験一致。NEG は aux プローブ `!(object_1 & object_1_untrusted)` が k=6 の反例で保存成立を実測し、download は単独不変条件が深さ 1 に閉じた。BASE-unity-mac は probe バイト一致で判定不変。2119832 世代の実測・証明は bypass 前コーパスの記録として保持）。境界違反パターンの網羅実測として `outputs/rust/corpus-pat/`（13 構成・`run_pat.sh`、2026-11-28 深夜）と `outputs/rust/corpus-gap/`（14 構成・`run_gap.sh`、2026-11-29 未明）を保持。網羅表は `docs/pattern-taxonomy.md`、条件相互作用の対照表は `docs/boundary-pattern-inventory.md`
- **key 鎖補題（2026-11-28 夕、機械検証付き不達証明）**: PR を含む構成でも、**その run のイベント域**と保存鍵鎖から「PR 由来保存が該当 restore 点に届かない」ことを構成別の帰納不変条件（DEFINE 束）で書く。agent-full は `event_r4={push}` のため PR ゲートが定数 FALSE で、`¬file_j8_untrusted → ¬object_1_untrusted → ¬file_j9/j10_untrusted` の単鎖と j7 の opaque 旗閉包（補助 5 変数）。NEG-matrix-keymismatch は `event_r1={workflow_run}`・`event_r2={push,workflow_dispatch}` で j1 の cache save が定数 FALSE（鍵不一致の直接実証）+ privileged job 群の `*_shared` 旗閉包（補助 14 変数）。`INVARSPEC kc_aux` と `INVARSPEC kc_aux ∧ ¬latch 群` の 2 本を zigzag k≤5 にかける（本証明は後者。前者は前提の帰納性）。判定は agent-full 3 性質・NEG 1 性質の 4 ペアとも **`is true`**（NuSMV 2.7.0 ローカル、各 1 秒、ログ `outputs/rust/keychain/`）。含意形の単独 INVARSPEC は k 帰納の仮題が補助旗の切替を許すため bound 5 で判定なし（弱点として既知。2 本形式で回避）。手順と鎖図は `benchmarks/untrusted_seed/keychain/README.md`。POS-matrix-reroute の 2 性質も同日夕に同法で証明（`POS-matrix-reroute.keychain.smv` 36 条束・`POS-matrix-reroute-dl.keychain.smv` 3 条束、zigzag k≤5 `is true`、ログ `outputs/rust/keychain/POS-matrix-reroute*.keychain.log`）。束の閉じ方の教訓: member 旗（`object_N_member_*_untrusted`）を束に載せないと restore 経路の右辺が誘導仮題で自由に TRUE になる。リモート k=120 再走（RTX 5000 Ada、20:13 で役割終了し停止）の中間判定も同一形式の 7 旗で矛盾なし（`!untrusted_use`・`!privileged_untrusted_use` が全構成 `is true`、`!transfer`・`!untrusted_transfer` の既存反例 `is false`、ログ `outputs/rust/k120-6p/` に退避済み）。4 本の証明は共通入口 `benchmarks/untrusted_seed/keychain/run_all.sh` で全再生成・再実行可能（probe ハッシュ固定、INIT 充足プローブ込み、マニフェスト `keychain_manifest.json`、旧 4 本は proven-unreachable のまま不変）。**bypass 再実測版として 5 本目 `NEG-matrix-keymismatch-v4b` を追加**（新レーン probe 上で download・possible の 2 latch を、TRUE 化しうる `object_0*`/`object_1*`/`file_j1_*` を除いた untrusted 旗 34 条の束で zigzag k≤5 に `is true`。download は単独でも深さ 1 に閉じることはaux ログで実測済み。束が必要なのは possible 側のみ）。POS 系 2 証明は bypass 前コーパスに対する記録で、bypass 後は同構成の latch が到達側に転じた（上記 A2 反映 bullet）。証明範囲は**保存済み有限モデル**（ハッシュ固定の probe.smv）であり、HEAD 再コンパイルモデルへの自動適用は主張しない
- **シード補題（2026-11-28、機械検証付き不達証明）**: untrusted 系（`*_untrusted` 全変数 + latch 6 個）は初期 FALSE で、TRUE 源は (a) PR イベントの influence、(b) 保存物由来の復元、(c) 既存 untrusted∧shared からの opaque 伝播の 3 系統のみ。(b)(c) は先に untrusted を要求するので、PR が全イベント域から除外された設定では種が存在しない。不変条件 ∧(系全変数 FALSE) を単一 INVARSPEC として `check_invar_bmc_inc -a zigzag -k 3` にかけ、unity-windows（系 71 変数）・unity-mac・BASE-unity-mac・BASE-publish-alone・oss-analytics-agent・NEG-trusted-source の 6 構成で全構成 **2–7 秒で証明成立**。これにより unity-mac/windows の `untrusted_saved`・`possible_privileged_untrusted_use` と BASE-unity-mac の `possible_privileged_untrusted_use`（旧未決 5 ペア）は**不達証明済み**。PR を含む構成（agent-full、reroute/matrix 変異）には不适用で、そちらの未決は genuine のまま。手順と構文検査は `benchmarks/untrusted_seed/`、証明ログ `outputs/rust/seed-lemma/`
- 攻め口はクローズ（2026-11-28 朝）: 2119832 世代 Windows モデル（1.07 MB）の未決 2 性質へ k 拡張・エンジン差で挑んだ 4 試行すべてが判定ゼロ。単独目的 `check_bmc -bound 120` は 3 h タイムアウト（初回、出力喪失）→ 再試行で **40 g 上限で約 40 分 kernel OOM（EXIT=137）**。`check_bmc -bound 50` は **43 分・RSS 23.4 GiB で kill・判定 0 行**。nuXmv 2.2.0 の `check_invar_ic3` は 3 h・30 GB で **EXIT 124・判定 0**。1 MB 級では BMC k≥50 も CTL も状態爆発が支配的で、残る決着の道は証明側（付録 G7 救済 A.8）かモデル削減（ログ `outputs/rust/k120-2119832/README.md`）
- 飽和移転ルートもクローズ（2026-11-28 午後、`--saturation` 実装込み実測）: 定義 9.6（C1′〜C5・変種 (i)⁺）の restore 点飽和モデルをコンパイラにオプトイン実装（`src/compiler/saturation.rs`、既定 OFF で生成物バイト同一、テスト 121 緑）。移転系は付録 A.7 系 A.28 で任意 k に閉じているが、その前提「`M_sat ⊨ AG¬φ`」が上記 6 ペアで**すべて飽和側で反証**（3 構成 × 旗別 INVARSPEC・zigzag k=15、判定 `is false` が 0–2 秒で出る。代表の由来旗 U が INIT 自由であることが種になる — C3・定義 9.6 の要件なので除去不可）。移転の向きは証明側のみなのでこの反証は具体側に情報を与えない。よって PR あり 6 ペアの決着は、k≤40 未決の受理か、具体レベルの経路解析（シード補題の key 鎖版：PR 由来保存が該当 restore 鍵鎖に到達しないことの逐鍵証明）を要する。→ 同日夕方に key 鎖補題を実装し 6 ペア中 4 ペアを不達証明に格上げ（上記 bullet）。残りは POS-matrix-reroute の 2 ペアのみ。ログ `outputs/rust/sat-check/`

## 実測の足跡（各層が動き続ける証拠）

- 回帰: `cargo test` 115（単体 15 + 回帰 100）が HEAD で全一致。固定 68 構成の HEAD 実績は `outputs/rust/overnight-20261126/report.md`
- 不達証明の実演: unity-builder Windows 原本で 5/7 性質が BMC 帰納で閉じた（`outputs/rust/windows-bmc6-e7811c5/probe.log`）
- 反例パスの実演: 固定構成 01 の 6 遷移の反例と、条件凍結済み実行条件セット（`outputs/rust/evaluation-9hltdpre/01/result.json`）
- 層 2 の反転実験: echo 削除による全性質 True 化（`outputs/rust/demo-explain2/`）
