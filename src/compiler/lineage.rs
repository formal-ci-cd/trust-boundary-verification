//! 一つの具体メンバーからのデータ・制御依存を既存遷移に並行して記録する．
//! 経路探索は行わない．元の変数は新しい変数を参照しない．
use super::{Compiler, ReceiptKey, and, artifact_path};
use regex::Regex;
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Default)]
pub(super) struct Inputs {
    // 同じファイルへの複数復元は既存の case の優先順位を使う．
    restores: BTreeMap<(String, usize), String>,
    // 指定地点に対応する更新の展開先．同じ更新位置に保存したguardをそのまま使う．
    target_paths: BTreeMap<(String, usize), String>,
    reads: BTreeMap<usize, String>,
    limits: BTreeSet<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Lineage {
    pub source: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub via_receipt: Option<ReceiptKey>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub require_untrusted: bool,
    /// 操作契約の権限条件（job添字 → scope → DEFINE）．
    pub rights: BTreeMap<usize, BTreeMap<String, String>>,
    /// baseのshared変数 → 指定メンバーの現在の影響．
    pub states: BTreeMap<String, String>,
    /// 保存メンバーのpresence → 保存時点の影響．
    pub snapshots: BTreeMap<String, String>,
    /// 明示読取りの利用記号 → 指定メンバーに由来する読取り履歴（権限不問）．
    pub reads: BTreeMap<String, String>,
    pub limits: BTreeSet<String>,
}

impl Compiler {
    pub(super) fn lineage_region(&mut self, file: &str) {
        if self.restrictions.trace_lineage.is_some() {
            let name = format!("{file}_shared");
            let position = self.ts.updates.get(&name).map_or(0, Vec::len);
            self.lineage_inputs
                .limits
                .insert("region-not-tracked".into());
            self.lineage_inputs
                .restores
                .insert((name, position), "FALSE".into());
        }
    }

    pub(super) fn lineage_restore(
        &mut self,
        job: usize,
        file: &str,
        object: &str,
        root: &str,
        path: &str,
    ) {
        if self.restrictions.trace_lineage.is_none() {
            return;
        }
        let relative = artifact_path::relative_to(path, root);
        let name = format!("{file}_shared");
        let position = self.ts.updates.get(&name).map_or(0, Vec::len);
        let tag = self
            .members
            .iter()
            .find(|m| {
                m.object == object
                    && (!relative.is_empty() || self.cache_file_roots.contains(object))
                    && m.relative_path == relative
            })
            .map(|m| format!("lineage_{}", m.presence))
            .unwrap_or_else(|| {
                // directory 自体の非空性は具体メンバーのタグの根拠としない．
                self.lineage_inputs
                    .limits
                    .insert("region-not-tracked".into());
                "FALSE".into()
            });
        if let Some([j, s]) = self.restrictions.lineage_receipt
            && j == job
            && self.evaluating_step == Some(s)
        {
            self.lineage_inputs
                .target_paths
                .insert((name.clone(), position), path.to_owned());
        }
        self.lineage_inputs.restores.insert((name, position), tag);
    }

    pub(super) fn lineage_read(&mut self, index: Option<usize>, expr: String, untrusted: &str) {
        let Some(i) = index else { return };
        if self.restrictions.trace_received_reads {
            self.explicit_inputs
                .insert(i, (expr.clone(), untrusted.to_owned()));
        }
        if self.restrictions.trace_lineage.is_some() {
            self.lineage_inputs.reads.insert(i, expr);
        }
    }

    pub(super) fn attach_lineage(&mut self) -> Result<Option<Lineage>, String> {
        let Some(source) = self.restrictions.trace_lineage.as_ref() else {
            return Ok(None);
        };
        let (object, member) = source
            .split_once(':')
            .ok_or("trace-lineage: object_N:relative/path が必要です")?;
        // 空文字は指定漏れ．単一Cacheファイルは明示的に「.」で指定する．
        let member = match member {
            "." if self.cache_file_roots.contains(object) => "",
            "." | "" => {
                return Err("trace-lineage: 単一Cacheファイルの書込みを確認できません".into());
            }
            other => other,
        };
        let mut candidates = self
            .members
            .iter()
            .filter(|m| m.object == object && m.relative_path == member);
        let (Some(seed), None) = (candidates.next(), candidates.next()) else {
            return Err("trace-lineage: 指定した具体メンバーを一意に特定できません".into());
        };
        let mut input = std::mem::take(&mut self.lineage_inputs);
        if self.restrictions.saturation || !self.merge_plans.is_empty() {
            return Err("trace-lineage: 飽和代表・merge再保存の世代識別は未対応です".into());
        }

        let via_receipt = if let Some([job, step]) = self.restrictions.lineage_receipt {
            let mut sites = self.member_receipts.keys().filter(|k| {
                k.job == job
                    && k.step == step
                    && k.object == object
                    && k.relative_path == member
                    && self
                        .restrictions
                        .lineage_destination
                        .as_ref()
                        .is_none_or(|path| path == &k.destination)
            });
            let (Some(key), None) = (sites.next(), sites.next()) else {
                return Err("lineage-receipt: 起点のメンバーの受信先を一意に特定できません".into());
            };
            // 起点から直接復元するときだけ印を選別する．再保存した別のメンバーは
            // 保存時の印を引き継ぐ．指定外の復元も同じ場所の以前の印を消し得る．
            let seed_tag = format!("lineage_{}", seed.presence);
            let mut matched = false;
            for (position, tag) in &mut input.restores {
                if *tag == seed_tag {
                    if input.target_paths.get(position) == Some(&key.destination) {
                        matched = true;
                    } else {
                        *tag = "FALSE".into();
                    }
                }
            }
            if !matched {
                return Err("lineage-receipt: 復元先のファイルが追跡されていません".into());
            }
            Some(key.clone())
        } else {
            None
        };

        // shared は既存のShell値・分岐・出力の伝搬チャネル．その式だけに
        // 同型のチャネルを重ねる．変数名は英数字と下線のみ，リテラルはatom．
        let states: BTreeMap<_, _> = self
            .ts
            .variables
            .keys()
            .filter(|n| n.ends_with("_shared"))
            .map(|n| (n.clone(), format!("lineage_{n}")))
            .collect();
        let mut aliases = states.clone();
        let token = Regex::new(r"[A-Za-z_][A-Za-z_0-9]*").unwrap();
        // 中間式が複数段のDEFINEを参照する場合にも，名前の辞書順に依存させない．
        let mut users: BTreeMap<&str, Vec<&str>> = BTreeMap::new();
        for (name, expr) in &self.ts.defines {
            for m in token.find_iter(expr) {
                users.entry(m.as_str()).or_default().push(name);
            }
        }
        let mut pending: Vec<_> = states.keys().cloned().collect();
        while let Some(key) = pending.pop() {
            if let Some(names) = users.get(key.as_str()) {
                for &n in names {
                    if !aliases.contains_key(n) {
                        aliases.insert(n.into(), format!("lineage_{n}"));
                        pending.push(n.into());
                    }
                }
            }
        }
        drop(users);
        let shadow = |expr: &str| {
            token
                .replace_all(expr, |caps: &regex::Captures<'_>| {
                    aliases
                        .get(&caps[0])
                        .cloned()
                        .unwrap_or_else(|| caps[0].to_owned())
                })
                .into_owned()
        };
        for (name, alias) in &aliases {
            if let Some(expr) = self.ts.defines.get(name) {
                self.ts.defines.insert(alias.clone(), shadow(expr));
            }
        }
        let mut snapshots = BTreeMap::new();
        for m in &self.members {
            let tag = format!("lineage_{}", m.presence);
            if m.object == object && m.relative_path == member {
                let seed = if self.restrictions.lineage_require_untrusted {
                    // 後の合流で別の入力から得た未信頼性を起点へ遡及させない．
                    and([m.presence.clone(), m.origin.clone()])
                } else {
                    m.presence.clone()
                };
                let seed = self.cache_kind_observation(&m.object, seed);
                self.ts.defines.insert(tag.clone(), seed);
            } else if let Some(file) = m.source_file.as_ref().or(m.ws_file.as_ref()).or_else(|| {
                // 空相対名の集約は通常の保存状態を変更しない．単一ファイルの
                // 仮定の下でだけ，保存時の同じパスに残る由来を次のタグへ渡す．
                self.cache_kind_conditions.get(&m.object)?;
                let owner = self.objects.iter().find(|o| o.id == m.object)?;
                self.files.get(&(owner.job?, owner.path.clone()))
            }) {
                let Some(channel) = states.get(&format!("{file}_shared")) else {
                    return Err("trace-lineage: 保存元の状態がありません".into());
                };
                self.ts.boolean(&tag, false, &m.object);
                for (guard, present) in self
                    .ts
                    .updates
                    .get(&m.presence)
                    .cloned()
                    .unwrap_or_default()
                {
                    let next =
                        self.cache_kind_observation(&m.object, and([present, channel.clone()]));
                    self.ts.update(&tag, guard, next);
                }
            } else {
                if !m.initial {
                    input.limits.insert("unmapped-save".into());
                }
                self.ts.defines.insert(tag.clone(), "FALSE".into());
            }
            snapshots.insert(m.presence.clone(), tag);
        }
        for (name, tag) in &states {
            self.ts.boolean(tag, false, source);
            for (i, (guard, value)) in self
                .ts
                .updates
                .get(name)
                .cloned()
                .unwrap_or_default()
                .into_iter()
                .enumerate()
            {
                let next = input
                    .restores
                    .remove(&(name.clone(), i))
                    .unwrap_or_else(|| shadow(&value));
                self.ts.update(tag, guard, next);
            }
        }
        if !input.restores.is_empty() {
            return Err("trace-lineage: 復元とファイル更新が対応しません".into());
        }
        let mut rights = BTreeMap::new();
        for job in 0..self.input.jobs.len() {
            let mut row = BTreeMap::new();
            for scope in &self.restrictions.trace_write_scopes {
                let name = format!("lineage_right_j{job}_{}", scope.replace('-', "_"));
                self.ts
                    .defines
                    .insert(name.clone(), self.privilege(job, scope));
                row.insert(scope.clone(), name);
            }
            rights.insert(job, row);
        }
        let mut reads = BTreeMap::new();
        for (index, expr) in input.reads {
            let site = &self.use_sites[index];
            let tag = format!("lineage_{}", site.symbol);
            self.ts.boolean(&tag, false, source);
            self.ts.latch(&tag, shadow(&expr));
            for scope in &self.restrictions.trace_write_scopes {
                let name = format!("{tag}_write_{}", scope.replace('-', "_"));
                self.ts
                    .defines
                    .insert(name, and([tag.clone(), self.privilege(site.job, scope)]));
            }
            reads.insert(site.symbol.clone(), tag);
        }
        Ok(Some(Lineage {
            source: source.clone(),
            via_receipt,
            require_untrusted: self.restrictions.lineage_require_untrusted,
            rights,
            states,
            snapshots,
            reads,
            limits: input.limits,
        }))
    }
}
