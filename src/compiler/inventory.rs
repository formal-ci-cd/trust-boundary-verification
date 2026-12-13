//! scenario 入力 `cache_inventory` が表す、実行開始時点で既存の remote Cache 在庫の登録。
//! 規則は確定仕様 `outputs/expected-vs-rust-2026-12-04/initial-cache-design-review.json`
//! （判断 D1〜D4、不変条件 I1〜I7）に従う。
//!
//! 在庫 1 件は、宣言 cache 保存操作で作られない Cache object として登録する。
//! - 存在 (`{id}`)・member 存在・member 由来は INIT で入力どおりに固定し、更新遷移を配線しない。
//!   そのため反復 restore でも member 在庫と由来が変わらない。
//! - `{id}_scope` へ入力 scope を DEFINE し、候補選択と衝突ゲートは既存の scope 比較式のまま使う。
//!   `run` 参照は scope だけを指し、在庫の作成主体にはしない（判断 D1）。
//! - `{id}_epoch` へ `created_order` を正規化した序号を与える。宣言保存の epoch はこれより
//!   大きい値だけを使うので、同順位時に「最も新しく作られた候補が勝つ」規則が初期在庫でも成立する（D2）。
//! - 保存 clock・post hook・飽和代表の SaveSig には含めない（I1、D4）。
//!
//! `cache_inventory` を省略すると、この module が呼ばれる箇所はいずれも何もしない。
//! 省略時の生成 SMV と map.json は導入前とバイト同一である。
use super::programs::OTHER;
use super::{Compiler, MemberSnapshot, SharedObject};
use crate::{artifact_path, ir::CacheInventoryScope, smv::atom};
use std::collections::BTreeSet;

/// 公式 docs の cache key 上限（dependency-caching.md「Keys have a maximum length of 512
/// characters」）。入力この値を超えると action は失敗する。
const MAX_KEY_LEN: usize = 512;
/// branch 候補で「列挙外の branch」を表す内部代表値。実在 branch 名として使わせない。
const OTHER_BRANCH: &str = "__other_branch__";
/// 明示内容の byte 上限。`restrictions.files` と同じ規則を使う。
const MAX_CONTENT_LEN: usize = 65536;

/// 検査済みの初期在庫 1 件。入力順を保ち、登録段で `restrictions.cache_inventory` と対応付ける。
#[derive(Debug, Clone)]
pub(super) struct ResolvedInventory {
    /// `created_order` を正規化した 0 起点の序号。同じ値は検査で拒否済み。
    rank: usize,
    /// 正規化済み保存元 path。
    path: String,
    /// 検査済みの静的 cache key（前後の空白を除く）。
    key: String,
}

/// scope 指定が取り得る scope ラベルの有限集合。
/// `any_branch` は候補を絞り切れていない branch を表し、任意の branch 指定と重なり得る。
struct ScopeSet {
    labels: BTreeSet<String>,
    any_branch: bool,
}

impl ScopeSet {
    /// 2つの scope 指定が同一 scope を指し得るか。絞り切れない場合は安全側へ true を返す。
    fn overlaps(&self, other: &ScopeSet) -> bool {
        if self.any_branch || other.any_branch {
            return true;
        }
        !self.labels.is_disjoint(&other.labels)
    }
}

impl Compiler {
    /// 入力検査と、内容候補を有限 domain へ加算する。
    /// 復元先の file 内容と同じ domain を共有するため、trim・digest の像を閉じる前に呼ぶ。
    pub(super) fn prepare_inventory_scalars(&mut self) -> Result<(), String> {
        let inventory = self.restrictions.cache_inventory.clone();
        if inventory.is_empty() {
            // 空リストでも「初期 remote Cache 在庫は存在しない」を網羅性の明示前提として扱える。
            // 既定（complete=false）では何も診断せず、従来どおり実行内保存だけを対象にする。
            if self.restrictions.cache_inventory_complete {
                self.input.diagnostic(
                    "cache-inventory-closed",
                    "model",
                    "初期 remote Cache 在庫は存在しない（cache_inventory が空）と、モデル領域内の初期候補全体を網羅する明示前提として扱う（制御 fixture または独立の根拠による明示指定であり、実サービスの全 cache を主張しない）",
                );
            }
            return Ok(());
        }
        let mut ids = BTreeSet::new();
        let mut orders = BTreeSet::new();
        let mut scopes = Vec::new();
        for entry in &inventory {
            if entry.id.trim().is_empty() {
                return Err("cache_inventory.id が空です".into());
            }
            if !ids.insert(entry.id.clone()) {
                return Err(format!("cache_inventory.id が重複しています: {}", entry.id));
            }
            // 順序は fixture の観測前提であり、不明順を同じ値で代用させない（判断 D2）。
            if !orders.insert(entry.created_order) {
                return Err(format!(
                    "cache_inventory.created_order が重複しています: {}",
                    entry.created_order
                ));
            }
            self.validate_inventory_scope(&entry.scope, &entry.id)?;
            scopes.push(self.inventory_scope_set(&entry.scope));
            let key = entry.key.trim();
            if key.is_empty() {
                return Err(format!("cache_inventory.key が空です: {}", entry.id));
            }
            // 動的キーは未解決のまま残すので、静的文字列の在庫だけを供給できる（I4）。
            if key.contains("${{") {
                return Err(format!(
                    "cache_inventory.key に未解決の式を使えません: {}",
                    entry.id
                ));
            }
            if key.chars().count() > MAX_KEY_LEN {
                return Err(format!(
                    "cache_inventory.key が公式の上限{MAX_KEY_LEN}文字を超えています: {}",
                    entry.id
                ));
            }
            if crate::parser::workspace_path(&entry.path).is_none() {
                return Err(format!(
                    "cache_inventory.path が研究範囲外の root です: {}",
                    entry.id
                ));
            }
            if entry.members.is_empty() {
                return Err(format!(
                    "cache_inventory.members は1件以上必要です: {}",
                    entry.id
                ));
            }
            let mut relatives = BTreeSet::new();
            for member in &entry.members {
                Self::validate_member_path(&member.relative_path, &entry.id)?;
                if !relatives.insert(member.relative_path.clone()) {
                    return Err(format!(
                        "cache_inventory.members.relative_path が重複しています: {} {}",
                        entry.id, member.relative_path
                    ));
                }
                if member.contents.is_empty() {
                    return Err(format!(
                        "cache_inventory.members.contents は1件以上必要です: {} {}",
                        entry.id, member.relative_path
                    ));
                }
                if member
                    .contents
                    .iter()
                    .any(|c| c.len() > MAX_CONTENT_LEN || c == OTHER)
                {
                    return Err(format!(
                        "cache_inventory.members.contents は{MAX_CONTENT_LEN} byte以下とし，内部のother記号は使用できません: {} {}",
                        entry.id, member.relative_path
                    ));
                }
            }
        }
        // 同時に同一 identity になり得る在庫を併存させない（I6）。unknown version は
        // 同一を排除できないので、同じ scope/key の組合せでは入力エラーにする。
        for i in 0..inventory.len() {
            for j in i + 1..inventory.len() {
                if inventory[i].key.trim() != inventory[j].key.trim()
                    || !scopes[i].overlaps(&scopes[j])
                {
                    continue;
                }
                let distinct = match (&inventory[i].version, &inventory[j].version) {
                    (Some(a), Some(b)) => a != b,
                    _ => false,
                };
                if distinct {
                    continue;
                }
                // 両方明示されて同一なら確定した重複、片方が未明示なら「同一かもしれない」まま
                // 排除できない。どちらも入力エラーだが、原因文を分けて直せる箇所を示す。
                let reason = match (&inventory[i].version, &inventory[j].version) {
                    (Some(_), Some(_)) => "version も同一",
                    _ => "version が未確定のため同一 identity を排除できない",
                };
                return Err(format!(
                    "cache_inventory {} と {} は同一になり得る scope/key を持ちます（{reason}）。version を明示するか、scope を分けてください",
                    inventory[i].id, inventory[j].id
                ));
            }
        }
        // created_order の数値そのものは使わず、有界な序号へ正規化する（判断 D2）。
        let mut ranked: Vec<(i64, usize)> = inventory
            .iter()
            .enumerate()
            .map(|(index, entry)| (entry.created_order, index))
            .collect();
        ranked.sort();
        let mut resolved: Vec<Option<ResolvedInventory>> = vec![None; inventory.len()];
        for (rank, (_, index)) in ranked.iter().enumerate() {
            resolved[*index] = Some(ResolvedInventory {
                rank,
                path: crate::parser::workspace_path(&inventory[*index].path)
                    .expect("上で研究範囲内を検査済み"),
                key: inventory[*index].key.trim().to_owned(),
            });
        }
        self.inventory = resolved
            .into_iter()
            .map(|item| item.expect("上で全件を解決済み"))
            .collect();
        for entry in &inventory {
            for member in &entry.members {
                self.scalars.extend(member.contents.clone());
            }
        }
        Ok(())
    }
    /// scope 指定が branch と run のどちらか一方だけを指すことを検査する（判断 D1）。
    fn validate_inventory_scope(
        &self,
        scope: &CacheInventoryScope,
        id: &str,
    ) -> Result<(), String> {
        let branches = scope.branch.as_deref().unwrap_or_default();
        let runs = scope.run.as_deref().unwrap_or_default();
        // 両方指定、どちらも未指定のいずれも不正なので、「どちらかが空」が同値なら弾く。
        if branches.is_empty() == runs.is_empty() {
            return Err(format!(
                "cache_inventory.scope は branch と run のどちらか一方だけを指定してください: {id}"
            ));
        }
        if let Some(branch) = scope.branch.as_deref() {
            if branch.trim().is_empty() {
                return Err(format!("cache_inventory.scope.branch が空です: {id}"));
            }
            // 内部の PR scope 記号と branch 直値が同一記号へ潰れると可視性を誤る。
            for r in 0..self.input.workflows.len() {
                if branch == format!("pr-scope-run{r}") || branch == OTHER_BRANCH {
                    return Err(format!(
                        "cache_inventory.scope.branch は内部表現と衝突するため使えません: {id} ({branch})"
                    ));
                }
            }
            return Ok(());
        }
        let reference = scope
            .run
            .as_deref()
            .expect("上で branch/run のいずれかを確認済み");
        let found: Vec<_> = self
            .input
            .workflows
            .iter()
            .enumerate()
            .filter(|(_, w)| w.id == reference || w.name == reference)
            .map(|(index, _)| index)
            .collect();
        if found.len() != 1 {
            return Err(format!(
                "cache_inventory.scope.run が未定義または曖昧です: {id} ({reference})"
            ));
        }
        Ok(())
    }
    /// archive 内 member の相対 path。`..`・絶対 path・空成分を拒否する（I6）。
    fn validate_member_path(relative: &str, id: &str) -> Result<(), String> {
        let reason = |label: &str| {
            format!("cache_inventory.members.relative_path が不正です: {id} ({relative}) {label}")
        };
        if relative.is_empty() {
            return Err(reason("空 path"));
        }
        if relative.starts_with('/') {
            return Err(reason("絶対 path"));
        }
        for part in relative.split('/') {
            match part {
                "" => return Err(reason("空成分")),
                "." => return Err(reason("`.` 成分")),
                ".." => return Err(reason("`..` 成分")),
                _ => {}
            }
        }
        Ok(())
    }
    /// scope 指定が取り得る scope ラベルの有限集合を、安全側に求める（I6 の同一 identity 検査用）。
    fn inventory_scope_set(&self, scope: &CacheInventoryScope) -> ScopeSet {
        if let Some(branch) = scope.branch.as_deref() {
            let mut labels = BTreeSet::new();
            labels.insert(branch.to_owned());
            return ScopeSet {
                labels,
                any_branch: false,
            };
        }
        let r = self.inventory_run_index(scope);
        let fixed = self.restrict(r);
        // `Compiler::scope` は event が pull_request または pull_request_review の経路だけ merge ref を返し、それ以外の経路は
        // base branch を返す。event が pull_request に固定されているなら base branch ラベルは取り得ない
        // （レビューCINV-2: base ブランチ指定と同一PRの merge ref 指定は別 identity で併存できる）。
        let event = fixed.event.as_deref();
        let merge_possible =
            event.is_none_or(|value| matches!(value, "pull_request" | "pull_request_review"));
        let base_possible = !matches!(event, Some("pull_request" | "pull_request_review"));
        let mut labels = BTreeSet::new();
        if merge_possible {
            labels.insert(format!("pr-scope-run{r}"));
        }
        match fixed.base_branch {
            Some(branch) if base_possible => {
                labels.insert(branch);
            }
            Some(_) => {}
            None if base_possible => {
                return ScopeSet {
                    labels,
                    any_branch: true,
                };
            }
            None => {}
        };
        ScopeSet {
            labels,
            any_branch: false,
        }
    }
    /// `scope.run` 参照を 1 つの run 添字へ解決する。`validate_inventory_scope` が一意性を検査済み。
    fn inventory_run_index(&self, scope: &CacheInventoryScope) -> usize {
        let reference = scope
            .run
            .as_deref()
            .expect("上で branch/run のいずれかを確認済み");
        self.input
            .workflows
            .iter()
            .position(|w| w.id == reference || w.name == reference)
            .expect("上で run 参照の一意性を検査済み")
    }
    /// 検査済み在庫を object・member・初期状態として登録する。
    /// 宣言 object の生成後、`prepare_members` と飽和代表登録の前で呼ぶ。
    pub(super) fn register_initial_cache(&mut self) {
        if self.inventory.is_empty() {
            return;
        }
        let entries = self.restrictions.cache_inventory.clone();
        let resolved = self.inventory.clone();
        let epoch_domain = self.cache_epoch_domain();
        for (entry, item) in entries.iter().zip(resolved) {
            let id = format!("object_{}", self.objects.len());
            let source = format!("初期 remote Cache 在庫 {}", entry.id);
            // 存在と由来は INIT で固定し、更新遷移を配線しない。宣言 object は INIT FALSE であり、
            // ここで TRUE にするのは「実行開始時点で既に存在する」ことだけを表す。
            self.ts.boolean(&id, true, &source);
            self.ts
                .boolean(&format!("{id}_untrusted"), entry.untrusted, &source);
            // scope は既存の 3 段可視性式がそのまま比較できる式だけを入れる（判断 D1）。
            // `run` 参照は scope の値を表すだけで、在庫の作成主体にはしない。
            let scope_expr = match entry.scope.branch.as_deref() {
                Some(branch) => atom(branch),
                None => self.scope(self.inventory_run_index(&entry.scope)),
            };
            self.ts.defines.insert(format!("{id}_scope"), scope_expr);
            self.initial_scopes
                .insert(id.clone(), format!("{id}_scope"));
            // version は opaque な同値性ラベルのまま、初期状態で 1 度だけ決める（I4）。
            // 省略時は有限候補を未確定のまま残し、consumer の version と一致すると仮定しない。
            let version_symbol = format!("{id}_inventory_version");
            self.ts
                .frozen(&version_symbol, &self.version_domain.clone(), &source);
            if let Some(version) = &entry.version {
                self.ts
                    .initial
                    .push(format!("{version_symbol} = {}", atom(version)));
            } else {
                self.input.diagnostic(
                    "cache-version",
                    &source,
                    "初期在庫のversion同値性は未明示であり有限候補のいずれかとする．実サービスのhashではなく，consumerのversionと一致すると仮定しない",
                );
            }
            self.ts
                .defines
                .insert(format!("{id}_version"), version_symbol);
            // 作成順は正規化序号。宣言保存の epoch はこの値より大きい範囲だけを使う（判断 D2）。
            self.ts.declare(
                &format!("{id}_epoch"),
                "VAR",
                &format!("0..{epoch_domain}"),
                Some(&(item.rank + 1).to_string()),
                "Cache作成順（初期在庫）",
            );
            for member in &entry.members {
                let prefix = format!("{id}_member_{}", atom(&member.relative_path));
                let presence = format!("{prefix}_present");
                let origin = format!("{prefix}_untrusted");
                // 在庫どおりに member 存在と由来を INIT 固定する。restore() は member_value() で
                // この由来を読むため、object 側の旗だけ固定しても復元 file の由来は正しくない（I2）。
                self.ts.boolean(&presence, true, &id);
                self.ts.boolean(&origin, entry.untrusted, &id);
                self.members.push(MemberSnapshot {
                    object: id.clone(),
                    relative_path: member.relative_path.clone(),
                    presence,
                    origin,
                    source_file: None,
                    ws_file: None,
                    initial: true,
                    contents: member.contents.clone(),
                });
            }
            self.objects.push(SharedObject {
                id: id.clone(),
                // 作成 job は持たせない（I1）。候補選択・衝突ゲートは scope 式だけを使う。
                job: None,
                step: None,
                name: item.key.clone(),
                path: item.path.clone(),
                patterns: vec![item.path.clone()],
                // 初期 remote Cache 在庫は「既に存在する entry」で、保存時の path 列を知らない（unknown）。
                // よって CPS-2 の列比較には加えない（候補選択・衝突ゲートの従来の扱いは維持する）。
                cache_version_paths: Vec::new(),
                cache: true,
                version: entry.version.clone(),
                post: false,
                include_hidden_files: false,
                saturation_rep: false,
                initial: true,
                inventory_id: Some(entry.id.clone()),
                merge: None,
            });
        }
    }

    /// 中継用に追加される追跡 file も含め，登録後の配置を診断する．
    pub(super) fn diagnose_inventory_layout(&mut self) {
        if self.inventory.is_empty() {
            return;
        }
        let entries = &self.restrictions.cache_inventory;
        // path の配置検査は、現行 run が実際に読む restore 点との対応だけを見る（I5）。
        let mut restores: Vec<(usize, usize, String, String, Vec<String>)> = Vec::new();
        for (j, job) in self.input.jobs.iter().enumerate() {
            for (s, step) in job.steps.iter().enumerate() {
                for op in &step.operations {
                    if let crate::ir::Operation::Cache {
                        key,
                        path,
                        restore_keys,
                        restore: true,
                        ..
                    } = op
                    {
                        // 照合に使う key と restore-keys は評価点で解決後の文字列にする。未解決の
                        // 指定だけ `${{` を残すので、未決定の判定は解決後値で行う。
                        restores.push((
                            j,
                            s,
                            path.clone(),
                            self.cache_key_text(j, s, 0, key),
                            restore_keys
                                .iter()
                                .enumerate()
                                .map(|(slot, prefix)| self.cache_key_text(j, s, slot + 1, prefix))
                                .collect(),
                        ));
                    }
                }
            }
        }
        for (entry, item) in entries.iter().zip(&self.inventory) {
            let source = format!("初期 remote Cache 在庫 {}", entry.id);
            // path は配置・互換性の metadata であり、Cache 同一性の選別ではない（I5）。
            // 展開先は在庫の archive 配置側なので、観測可否は「その在庫を取得しうる restore 点を持つ
            // job が、archive 配置上の file を追跡しているか」で決める（Compiler::restore の layout
            // 基準と揃える）。
            let supplying: Vec<(usize, usize, String)> = restores
                .iter()
                .filter(|(_, _, _, key, restore_keys)| {
                    crate::cache::key_rank(&item.key, key, restore_keys).is_some()
                })
                .map(|(j, s, path, _, _)| (*j, *s, path.clone()))
                .collect();
            // restore 側の key が未解決 selector の点は、一致そのものを確定できない。ここでは
            // 「合わない」と断定せず、dynamic-selector 診断と同じ立て方で未決定として残す。
            let undecided: Vec<String> = restores
                .iter()
                .filter(|(_, _, _, key, restore_keys)| {
                    key.contains("${{") || restore_keys.iter().any(|k| k.contains("${{"))
                })
                .map(|(j, s, path, _, _)| {
                    format!("job{}/step{}:{}", self.input.jobs[*j].id, s, path)
                })
                .collect();
            if supplying.is_empty() && undecided.is_empty() {
                self.input.diagnostic(
                    "cache-inventory-layout",
                    &source,
                    "現行 run のどの Cache restore 点とも key が合わないため、この在庫は取得されず member 配置は観測されない（在庫を候補から削除したわけではない）",
                );
            } else if supplying.is_empty() {
                self.input.diagnostic(
                    "cache-inventory-layout",
                    &source,
                    &format!(
                        "restore 点 {} の key は現行 run で未解決の selector のため、この在庫との一致は模型で確定できない（取得可否は未決定。key 不一致ではない）",
                        undecided.join(", ")
                    ),
                );
            }
            // 取得しうる restore 点の path が在庫の archive 配置と違うときは、展開先が archive 配置側に
            // なり、restore 側 root には内容・shared・untrusted を現さないことを診断に残す。
            let foreign: Vec<String> = supplying
                .iter()
                .filter(|(_, _, path)| path != &item.path)
                .map(|(j, s, path)| format!("job{}/step{}:{}", self.input.jobs[*j].id, s, path))
                .collect();
            if !foreign.is_empty() {
                self.input.diagnostic(
                    "cache-inventory-layout",
                    &source,
                    &format!(
                        "key が合う restore 点 {} の path は在庫の archive 配置 {} と違うため、member は archive 配置側へ展開し、restore 側 root には内容・shared・untrusted を現さない",
                        foreign.join(", "),
                        item.path
                    ),
                );
            }
            // member の観測可否は job 側の追跡状況で決める。key 一致が未決定のときは「取得しうる
            // restore 点」を確定できないので、模型に観測点が在るかだけを述べる（取得の断定はしない）。
            let jobs: Vec<usize> = if supplying.is_empty() {
                restores
                    .iter()
                    .filter(|(_, _, _, key, restore_keys)| {
                        key.contains("${{") || restore_keys.iter().any(|k| k.contains("${{"))
                    })
                    .map(|(j, _, _, _, _)| *j)
                    .collect()
            } else {
                supplying.iter().map(|(j, _, _)| *j).collect()
            };
            for member in &entry.members {
                let joined = artifact_path::join(&item.path, &member.relative_path);
                let tracked = jobs.iter().any(|j| {
                    self.files_under(*j, &joined)
                        .iter()
                        .any(|(path, _)| path == &joined)
                });
                if tracked {
                    continue;
                }
                // member 実体を追跡していない job では、restore 領域そのものの flag だけが観測点になる。
                let region = jobs
                    .iter()
                    .any(|j| !self.files_under(*j, &item.path).is_empty());
                let observed = if region {
                    format!(
                        "restore 領域 {} の存在・由来flag経由でのみ観測し、この member の内容とdigestは模型に載らない",
                        item.path
                    )
                } else {
                    format!(
                        "job側が archive 配置 {} 自体を追跡していないため、この member の内容・由来・存在は観測しない",
                        item.path
                    )
                };
                self.input.diagnostic(
                    "cache-inventory-layout",
                    &source,
                    &format!(
                        "member {} に対応する追跡file {} が入力に無い。{}",
                        member.relative_path, joined, observed
                    ),
                );
            }
        }
        // version を省略した在庫は、consumer の version と一致する経路と不一致の経路を同時に残す（I4）。
        // hit・miss のどちらも可能性であり、実サービスの成否は断定できないことを診断へ残す。
        let unknown: Vec<&str> = entries
            .iter()
            .filter(|entry| entry.version.is_none())
            .map(|entry| entry.id.as_str())
            .collect();
        if !unknown.is_empty() {
            self.input.diagnostic(
                "cache-inventory-version",
                "model",
                &format!(
                    "初期 remote Cache 在庫 {} の version を省略したため、consumer の version と一致する候補と不一致の候補を初期状態で確定しない。hit・miss のどちらも可能性であり、version を明示するまで実サービスの成否は断定しない",
                    unknown.join(", ")
                ),
            );
        }
        // 網羅性は明示前提であり、枚挙や変換の成否からは導かない（判断 D3）。
        if self.restrictions.cache_inventory_complete {
            self.input.diagnostic(
                "cache-inventory-closed",
                "model",
                &format!(
                    "初期 remote Cache 在庫 {} 件を、モデル領域内の初期候補全体を網羅する明示前提として扱う（制御 fixture または独立の根拠による明示指定であり、実サービスの全 cache を主張しない）",
                    entries.len()
                ),
            );
        } else {
            self.input.diagnostic(
                "cache-inventory-open",
                "model",
                &format!(
                    "初期 remote Cache 在庫 {} 件を供給したが網羅性は未明示（cache_inventory_complete=false）。供給外の初期候補の有無は主張できず、候補が無いことを実環境の miss と解釈しない",
                    entries.len()
                ),
            );
        }
    }
    /// 内容を追跡する入力のときだけ、初期在庫 member の内容と digest を初期状態で 1 度選ぶ。
    /// 同じ実行内で反復 restore しても同じ値・同じ digest を返す（I2、T6）。
    pub(super) fn prepare_initial_member_states(&mut self) {
        if !self.track_contents {
            return;
        }
        for member in self
            .members
            .clone()
            .iter()
            .filter(|member| member.initial && !member.contents.is_empty())
        {
            let content = format!("{}_content", member.presence);
            let values = member
                .contents
                .iter()
                .map(|value| atom(value))
                .collect::<Vec<_>>()
                .join(", ");
            self.ts.initial.push(format!("{content} in {{{values}}}"));
            if !self.track_digests {
                continue;
            }
            let digest = format!("{}_digest", member.presence);
            let expr = self.digest_expr(&content, &atom(OTHER));
            self.ts.initial.push(format!("{digest} = {expr}"));
        }
    }
}
