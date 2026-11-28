# 朝レポート（2026-11-27 04:10 時点）

前夜の夜間評価（固定 68 構成 68/68 完走）に続く実験を走らせていました。**結論から言うと、私が出した夜の診断は 2 回とも誤りでした。** 正しい原因は特定済みで、HEAD での再実行が進行中です。朝の最初に読むべきは §1 です。

---

## 1. 最初に読むこと: 来歴の事故

**dev イメージに焼かれていたバイナリが 11/24 14:02 製だった。** `0a5cb50`（11/25 10:29「perf: reuse opaque step inputs across job transitions」）より前のビルドです。`docker compose build dev` を実行しても cargo レイヤーのキャッシュが再生されるだけで、イメージは更新されていませんでした。

私が「ローカル遅化（19 倍）」「step 粒度リファインで CTL 爆発」と書いた观察は、**両方ともこの古いバイナリが見せた挙動です**。

| 入力は同一（analytics 単独 YAML） | バイナリ | CTL 結果 |
|---|---|---|
| 11/24 製（イメージ内） | 旧 | 600 秒 × 3 回タイムアウト（原生 x86_64） |
| HEAD 製（03:27 ビルド） | 新 | **1.1 秒で 7 性質完走** |

同一環境での直接比較です。Docker Desktop の設定確認は不要でした。

**影響範囲（legacy として扱う）**: 固定 68 構成スイート、`benchmarks/results/ours/` の corpus 計測、昨夜の BMC 全レーン、Q6 一次判定、変異コーパス v3。意味論差分は 3 コミット（`0a5cb50` 不透明入力の再利用、`1e6bdfa` 同一 job 復元の枝刈り、`e0efcd8` named download の step outputs 解決）。

**再発防止（朝の作業候補）**: 結果 JSON に `bin_sha256 + git_rev` を記録する。`compose.yaml` の dev はビルド済みバイナリをイメージに焼くのではなく、バインドマウントした `target/` を使う。イメージ内デフォルトを信用しない。

---

## 2. 03:27 以降、HEAD バイナリで動いたもの（05:45 現在）

iisec-ml（原生 x86_64・28 core）へリポジトリを rsync し、`cargo build --locked --offline`（8.5 秒）→ `/mnt/1ssd/ito/tbv/target/debug/workflow-smv`（**sha256 `d3865a4fa5ab49ec40e7593f5f01bb257e7c471e9dc5b7e34d266bc91e87795b`**、HEAD `c0f5aff`）。

| レーン | 内容 | 状態（04:35） |
|---|---|---|
| `mut-bmc-head/` | 変異 5 構成 × zigzag k=40 | **完走**（§3 の表） |
| `k60/` | analytics 全 5 workflow、3 性質 zigzag k=60 | **完走**（Q6 三値裁定、`benchmarks/q6-adjudication.md`） |
| `ctl-head/` | analytics 全 5 workflow CTL + 変異 CTL 5 件（各 900 秒上限） | **完走**（05:35）。BASE 1.8 秒完走、他 4 件は CTL 上限到達 → BMC が裁定を担う（下表）。full analytics CTL は 3600 秒 timeout |
| `ours-head/` | corpus 14 + corpus-mut 5 の run_ours 相当（CTL 600 秒上限） | corpus/* 完走・corpus-mut 分は CTL 上限組（冗長なので朝に止めて可） |
| `unity-bmc/` | 実 unity mac/windows + full の BMC k=40（HEAD） | **完走**。unity 単独: 到達 0・不達証明 5（※「cache 脚は元々非モデル」は 11-28 追記で撤回。cache 脚は接続済みのモデルでの結果） |
| `win-ctl/` | Windows 原本 CTL 907 KB、96 GiB/14 core、上限 168 時間 | 実行中（04:09 〜、不動点計算継続中。朝に `win-ctl/done-head.txt` が無ければ未完走） |

古いレガシーレーン（`run_mut.sh` / `run_oss4.sh` / `run_q6_split.sh`）は pkill + docker stop で停止済み。並行しすぎないためです。

---

## 3. HEAD で確定した結果

### 変異 CTL（HEAD、`outputs/rust/ctl-head/`）— 旧バイナリとの対照が劇的

- BASE-publish-alone: **CTL 1.8 秒で 7 性質完走**（旧バイナリでは 3300 秒タイムアウト）。判定は BMC・ラベルと 7/7 一致
- keymismatch / scope: CTL 900 秒上限で不達側は BMC 証明が担う（不達証明済み 2+2 件）。trusted-source は実行中
- corpus 側（`ours-head/`）: analytics 単独 0.7 秒完走、unity mac/windows は CTL 600 秒不達 → BMC レーン追加（`unity-bmc/`、k=40、05:0x〜）

### 変異コーパス（`benchmarks/results/mutation-selfcheck.md`）

期待ラベル × 判定: **一致 8 / 不一致 0 / 未決 3**。HEAD バイナリの BMC（`mut-bmc-head`）で再確認しました。

| 構成 | 期待 | 実測 |
|---|---|---|
| POS-reroute-unity | transfer / untrusted_saved / untrusted_transfer 到達 | 3 件とも到達 |
| BASE-publish-alone | untrusted_transfer 不達 | 不達証明 |
| NEG-reroute-keymismatch | transfer・untrusted_transfer 到達、possible_… 不達 | 到達 2 件確認、possible は k=40 未決 |
| NEG-scope-pr-direct | transfer 到達、untrusted_transfer 不達 | transfer 到達、untrusted は未決 |
| NEG-trusted-source | transfer 到達、untrusted_saved 不達 | transfer 到達、untrusted_saved は未決 |

### 自己検証ループが実際に効いた（論文に書ける材料）

1. 初版 POS は経路が実在しなかった。中継 workflow が `unity-cache-shared-v1` で保存していたのに対し、実 unity-builder-mac の restore は `Library-v2-${{ matrix… }}` の完全一致のみ（restore-keys なし）。BMC が不達と出し、設計想定と衝突して発覚
2. ~~さらに、実 mac の key/path は matrix 参照式なのでコンパイル時診断 `dynamic-selector: keyの動的式解決は未移植` が出て **restore 操作自体が追跡語彙に接続されない**ことも判明（単独 oss-unity-mac で反例 0 だった真因）。consumer の key/path だけ静的化する最小変異にした。~~ → **11-28 追記で撤回**。実測（HEAD バイナリでの全 corpus map 照合）では restore/save は matrix 解決済みで接続されており（mac 6・windows 13 cache object）、単独 oss-unity-mac で反例 0 の真因は「到達経路の実在性」だけだった。consumer の静的化は key 完全一致要件を満たす変異として有効なのでコーパスはそのまま
3. NEG 2 構成はラベル側が過小指定だった。CE の状態列を追うと、artifact 脚（PR→download）は Cacheract 骨格固有で untrusted_transfer に到達し、mac job 間は信頼済みペアリングで transfer に到達する。否定の主眼を `possible_privileged_untrusted_use` / `untrusted_transfer` に絞り込み、ラベルを v2 に訂正。**モデル側は変更なし**（scope 照合 guard が `object_0 ∧ scope(r0)=scope(r1)` の形で出力されていることを SMV 直接確認）
4. 理论稿に **G7（run 反復の時間軸展开）** を追加。単一世代量子化を定義 3.1 で明文化し、実証データ（NEG-reroute-keymismatch のラベル訂正）を動機として引用した

### 基準ツールの補完（`benchmarks/results/summary.md`）

- hazmat 2 構成の Zizmor / CodeQL を補充
- `oss-analytics-agent-full` の Zizmor を再取得（前回は 0 バイト事故）。cache-poisoning High×3 を含む 51 件
- 変異 5 構成の CodeQL 完走。**Cacheract 級陽性の POS にも cache/artifact poisoning 系クエリは不発**、`missing-workflow-permissions`（衛生級）のみ。Zizmor は変異 5 構成すべて 0 件
- 表に legacy 注記を入れた（HEAD 再実行で差し替え予定）

---

## 4. 未解決の問題（朝のあなたに渡す 3 点）

**4a. k=120 の BMC が死に、k=60 は完走した。** analytics 全 5 workflow（145 KB）で、`deep-head/`（k=120・16 GiB・4500 秒）は 3 本ともバナー-only で異常終了。同じマシン・同じメモリで `k60/`（1 性質ずつ・3000 秒）は 3 本とも `EXIT 0` で bound 60 まで完走した。k=120 の encoding か 4500 秒どちらかの壁（おそらくメモリ）。**k 上限を実運用で 60 近辺に置く判断の根拠**になる。深堀するなら 32 GiB 以上 + `EXIT` ログ必須

**4b. 「cannot assign value 2 to variable cache_clock」警告 — 実害なしと確認。** 詳細追跡結果: HEAD の full モデルではキャッシュ保存 step が 1 件だけ登録（※11-28 追記で括弧書きを訂正: 「他 workflow の cache は dynamic key でスコープ外」は誤りで、analytics-full 内には cache step が 1 件しか存在しない。除外自体は起きていない）→ 宣言域 `0..1` は登録済み増分サイトと整合。警告は (a) `cache_clock+1` の静的型幅（ガード `cache_clock < 1` で dead な枝にも発光）と (b) `object_0_epoch := cache_clock + 1` の同型警告で、実際の過不足なし。保存 step の多い Windows モデルは `0..13` で問題なし。**動作は正しいが警告ログが誤解を招く** — 型幅をガード実効上限+1 で宣言する改善は cosmetics として後日

**4c. Windows 原本 CTL — 原因判明・04:09 再走**。夜間の失敗は 2 件重なっていた: (1) 01:38 開始の初回（旧バイナリ）は 03:2x のレーン整理で私が docker stop した（137）。(2) 03:32 の HEAD 再走は、ラッパが `check.log` を上書きしない安全設計（`File exists (os error 17)`）で、旧ログが残っていたため起動直後に exit 1 していた。04:09 にログを掃除して再走（96 GiB/14 core、上限 168 時間、stderr は `win-ctl/run.log`）。BMC 帰納で 5/7 性質は不達証明済み（`outputs/rust/windows-bmc6-e7811c5/probe.log`、bound 0）で、残る 2 性質（`untrusted_saved`・`possible_privileged_untrusted_use`）の主経路が CTL。完走しなければ BMC 深堀（k=200 超）が代替だが、907 KB での到達性は未知

---

## 5. 実行中コマンドの確認方法

```
ssh iisec@iisec-ml 'cd /mnt/1ssd/ito/tbv && \
  ls -la mut-bmc-head ctl-head k60 win-ctl && tail -1 k60.log ctl-head.log'
```
ローカル側の回収先: `outputs/rust/{mut-bmc-head,ctl-head,deep-head}/`、`benchmarks/results/ours/`。

---

## 6. 朝のあなた向け 次一手（2 分ずつ）

1. `tail -5 outputs/rust/k60/*.probe.log` を見る（`EXIT` 行で 4a の当たりが付く）
2. `ctl-head/oss-analytics-agent-full.json` が届いたら `benchmarks/q6-adjudication.md` の裁定確定欄へ反映（分岐の文言は事先確定済み）
3. イメージ来歴の再発防止を 10 行だけ実装（結果 JSON に `bin_sha256 + git_rev`）
4. 4c の smokes テスト結果を見て Windows CTL を張り直す
5. 固定 68 スイートの HEAD 再検証を張るか決める（legacy 数値との差分確認。1 レーン 30 分程度）

---

## 追記 2026-11-28 00:30 — 2 件の撤回（対照実験による）

**1. 「実 unity の cache 脚は dynamic-selector で非モデル」は誤り。** HEAD バイナリで全 corpus を再コンパイルし map を直接確認: oss-unity-mac の cache object **6 件**・oss-unity-windows **13 件**、key/path は解決済み（`/workspace/test-project/Library` 等）で**修正前から接続済み**。機構: `expansion::value` が job 展開時に `with.path` 内の `${{ matrix.* }}` まで書換えるため、`operation()` に届く時点でリテラル。`docs/verification-scope.md` 7 項（11-27 に正しく記載済み）と朝の報告が矛盾していた（E6 違反）。

**2. 朝の評価 #1「top fix = path に selector_text を適用」も撤回。** クリーンな HEAD~1 worktree からビルドして対照した結果、修正前後で (a) 実 corpus の step 操作列・cache object 数（6/13）・診断カウントが完全一致、(b) 追加した回帰テスト 2 本も修正前ソースで通過（0.5 秒/本）。当該 1 行は**無効果と実証されたため revert 済み**（`git log` で追跡可能）。残るのは挙動を固定する回帰テスト 2 本（regression 102 green）。

**3. 実unity の唯一の残余は仕様側のスコープ線:** `workspace-path` ×2 = axis 欠け include 行の壊れ combination（mac j6/j7）。欠損 scalar → 空展開 → path が `/Library`（workspace 外 root）で追跡語彙に接続しない。GitHub も同款の壊れた絶対 path になるため欠陥ではなくスコープ明記のまま。

**4. 結果への含意:** unity-bmc の「到達 0・不達証明 5」は cache 脚が接続されたモデルでの判定であり、朝の説明より**強い（安全側の）結果**。未決 2 性質（`untrusted_saved` / `possible_privileged_untrusted_use`、windows k=40）の深追い BMC が次の本命。

**5. 深追い BMC の試行記録（11-28 未明、remote 40 GiB 上限）** — 正 recipe は `go; check_bmc -bound K;` のみ（生成 SMV に 7 CTLSPEC 埋め込み済み）。`goalmgr push !X` は COMPASS 側で毎時 ~6 GiB 増の爆発を起こし、120/50/legacy/refined の全組み合わせで bound 0 完了前に 20 GiB 級（1 時間放置も k=50 で 0 行、17.7 GiB）。**夜間の k=40 完走（87 行・EXIT 0）は同一マシン・同一エンジン（NuSMV 2.6.0 compass/CUDD 2.4.1/minisat）で再現できておらず、夜間バッチの起始時刻が不明なため bound あたり所要（約 30 秒か約 7 分か）も確定できない**。→ 未決 2 性質は「計算資源的に未決」として Limitation 記載。再試行条件: 夜間ログの起始時刻確定、または bound 1 刻みの `check_liveness`/nuXmv IC3 への移行。

## 追記 2026-11-28 10:00 — nuXmv/IC3 追試と朝の確定事項

1. **68 構成 HEAD 再検証: 合格 68/68**（`outputs/rust/overnight-20261126/report.md` 05:54、全件 completed-with-unknown-coverage）。legacy 評価との差なし＝直近の revert/文書コミットで回帰ゼロ。
2. **nuXmv 2.2.0 (IC3) による未決 2 性質の追試: 3 h で未決**（remote ホストへ tarball 展開、同梱 glibc 競合は bundle の libc/libm 除去で解消。正手順は `nuXmv model.smv < "go; check_invar_ic3;"` の無名 INVARSPEC 形。INVARSPEC は名前付き構文不可、CTLSPEC は `check_*_ic3` の対象外）。3 h 時点で証明も反例も出ず。**未決 2 性質は「BMC（k≥50 でエンコーディング障壁）・CTL・IC3 の 3 ルート全てで現状資源内未決」として Limitation 確定**。
3. **夜間 k=40 完走との非再現は未解決のまま記録**（同一マシン・同一エンジンなのに今日は bound 0 が 43 分で未達。夜間バッチの起始時刻不明のため 1 bound あたり実時間を確定できない。再試行するなら夜間ログのタイムスタンプ確定が先）。
