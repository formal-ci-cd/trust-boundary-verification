//! 取得側が依存している前提を分離する感度試験．既定の権限や保存対象を上書きしない．
use super::{Compiler, MemberSnapshot, SharedObject, UpstreamDownload};
use crate::{
    ir::{ArtifactAssumption, Operation},
    smv::atom,
};
use std::collections::BTreeSet;

impl Compiler {
    /// 認証の有無，権限，取得候補，後続の読取り候補を別々に公開する．
    /// 仮定を自動で付与しない．Stepの順序だけで因果や実行を推定しない．
    pub(super) fn upstream_downloads(&self) -> Vec<UpstreamDownload> {
        let mut rows = Vec::new();
        if !self.restrictions.trace_artifact_origins {
            return rows;
        }
        for (j, job) in self.input.jobs.iter().enumerate() {
            for (s, step) in job.steps.iter().enumerate() {
                let [
                    Operation::Download {
                        upstream: true,
                        authenticated,
                        collection: None,
                        name,
                        path,
                        ..
                    },
                ] = step.operations.as_slice()
                else {
                    continue;
                };
                if name.is_empty() || name.contains("${{") {
                    continue;
                }
                let candidates = if *authenticated {
                    let owners = self.download_source(job.run, true, None, true);
                    self.artifact_candidates(j, s, name, &owners)
                        .into_iter()
                        .map(|(_, o, guard)| (o.id, guard))
                        .collect()
                } else {
                    Default::default()
                };
                let later_reads = self
                    .use_sites
                    .iter()
                    .filter(|site| site.job == j && site.step > s && site.direct_artifact.is_some())
                    .map(|site| site.symbol.clone())
                    .collect();
                rows.push(UpstreamDownload {
                    job: j,
                    step: s,
                    name: name.clone(),
                    destination: path.clone(),
                    authenticated: *authenticated,
                    actions_read: self.permission(j, "actions", true),
                    modeled_read: self.artifact_access(j, s),
                    candidates,
                    later_reads,
                });
            }
        }
        rows
    }

    pub(super) fn artifact_access(&self, j: usize, s: usize) -> String {
        if self.restrictions.artifact_assumptions.iter().any(|a| {
            matches!(a,
            ArtifactAssumption::UpstreamRead {job,step,..} if (*job,*step)==(j,s))
        }) {
            "TRUE".into()
        } else {
            self.permission(j, "actions", true)
        }
    }

    pub(super) fn is_fork_member(&self, obj: &SharedObject, path: &str) -> bool {
        self.restrictions.artifact_assumptions.iter().any(|a| {
            matches!(a,
            ArtifactAssumption::ForkMember {job,step,name,relative}
            if obj.job==Some(*job) && obj.step==Some(*step) && obj.name==*name && relative==path)
        })
    }

    pub(super) fn prepare_artifact_assumptions(&mut self) -> Result<(), String> {
        let mut reads = BTreeSet::new();
        for item in &self.restrictions.artifact_assumptions {
            let (j, s, name) = match item {
                ArtifactAssumption::UpstreamRead { job, step, name }
                | ArtifactAssumption::ForkMember {
                    job, step, name, ..
                } => (*job, *step, name),
            };
            let err = || format!("artifact_assumptions: 適用不能または重複 {item:?}");
            let job = self.input.jobs.get(j).ok_or_else(err)?;
            let step = job.steps.get(s).ok_or_else(err)?;
            if name.is_empty() || name.contains("${{") {
                return Err(err());
            }
            let location = step.source.clone();
            match item {
                ArtifactAssumption::UpstreamRead { .. } => {
                    if !matches!(step.operations.as_slice(), [Operation::Download{
                        name:n,upstream:true,authenticated:true,collection:None,..}] if n==name)
                        || self.download_source(job.run, true, None, true).is_empty()
                        || !reads.insert((j, s))
                    {
                        return Err(err());
                    }
                    self.input.diagnostic("assumed-upstream-read",&location,
                        "感度試験で指定stepの別run取得に必要な読取り権限を仮定．取得成功・write権限は仮定しない");
                }
                ArtifactAssumption::ForkMember { relative, .. } => {
                    if !matches!(step.operations.as_slice(),[Operation::Upload{name:n,..}] if n==name)
                        || !self.input.workflows[job.run].triggers.iter().any(|t| {
                            matches!(t.event.as_str(), "pull_request" | "pull_request_review")
                        })
                        || relative.split('/').any(|p| {
                            matches!(p, "" | "." | "..")
                                || !p.bytes().all(|b| {
                                    b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'_')
                                })
                        })
                    {
                        return Err(err());
                    }
                    let obj = self
                        .objects
                        .iter()
                        .find(|o| {
                            !o.cache && o.job == Some(j) && o.step == Some(s) && o.name == *name
                        })
                        .ok_or_else(err)?;
                    if self.members.iter().any(|m| {
                        m.object == obj.id
                            && (m.relative_path == *relative
                                || m.relative_path.starts_with(&format!("{relative}/"))
                                || relative.starts_with(&format!("{}/", m.relative_path)))
                    }) {
                        return Err(err());
                    }
                    let prefix = format!("{}_member_{}", obj.id, atom(relative));
                    let presence = format!("{prefix}_present");
                    let origin = format!("{prefix}_untrusted");
                    self.ts.boolean(&presence, false, &obj.id);
                    self.ts.boolean(&origin, false, &obj.id);
                    self.members.push(MemberSnapshot {
                        object: obj.id.clone(),
                        relative_path: relative.clone(),
                        presence,
                        origin,
                        source_file: None,
                        ws_file: None,
                        initial: false,
                        contents: vec![],
                    });
                    self.input.diagnostic("assumed-fork-member",&location,
                        "感度試験でfork PR・レビューの保存成功時に指定の追加内容を許す．固定YAMLの保存仕様を超える外部仮定");
                }
            }
        }
        Ok(())
    }
}

impl Compiler {
    /// 更新の case 順を変更せず複写する．転送履歴と後の任意の利用を結合しない．
    pub(super) fn observe_artifact_origins(&mut self) {
        let mut observed = BTreeSet::new();
        for site in &mut self.use_sites {
            if !site.kind.starts_with("candidate-") {
                continue;
            }
            let path = site.file.as_ref().expect("候補にはpathがある");
            let file = &self.files[&(site.job, path.clone())];
            let tag = format!("direct_{file}");
            let writes = self.artifact_writes.get(file);
            let members: std::collections::BTreeMap<usize, String> = writes
                .into_iter()
                .flat_map(|w| w.values())
                .collect::<BTreeSet<_>>()
                .into_iter()
                .enumerate()
                .map(|(i, name)| (i + 1, name.clone()))
                .collect();
            if observed.insert(tag.clone()) {
                self.ts.declare(
                    &tag,
                    "VAR",
                    &format!("0..{}", members.len().max(1)),
                    Some("0"),
                    &site.source,
                );
                for (i, (guard, _)) in self
                    .ts
                    .updates
                    .get(file)
                    .cloned()
                    .unwrap_or_default()
                    .into_iter()
                    .enumerate()
                {
                    let value = writes
                        .and_then(|w| w.get(&i))
                        .and_then(|member| members.iter().find(|(_, n)| *n == member))
                        .map_or(0, |(index, _)| *index);
                    let mut next = value.to_string();
                    if let Some(changes) = self.shell_writes.get(file).and_then(|w| w.get(&i)) {
                        // 外側の case の優先順位を保ち，書込み命令を通らなかった
                        // 分岐ではファイルと同様に tag も遷移前の値を保持する．
                        debug_assert_eq!(value, 0);
                        if !changes.contains(&guard) {
                            let changed = crate::smv::or(changes.iter().cloned());
                            next = format!("case {changed} : 0; TRUE : {tag}; esac");
                        }
                    }
                    self.ts.update(&tag, guard, next);
                }
            }
            // step 直前の tag と当該遷移の実行・読取り・権限を同時に評価する．
            let symbol = format!("{}_direct_artifact", site.privileged_symbol);
            let guard = self.ts.updates[&site.privileged_symbol][0].0.clone();
            self.ts.boolean(&symbol, false, &site.source);
            self.ts
                .latch(&symbol, crate::smv::and([guard, format!("{tag} != 0")]));
            self.ts
                .properties
                .insert(format!("no_{symbol}"), format!("AG !{symbol}"));
            site.direct_artifact = Some(super::ArtifactObservation {
                privileged_symbol: symbol,
                tag,
                members,
            });
        }
    }
}

impl Compiler {
    /// 受信側のShellが参照しないメンバーも観測する．self.fileを呼ぶと
    /// 未知処理が扱うファイル集合まで変わるため，作業領域とは独立した履歴にする．
    /// これは復元時の観測である．後で上書きされたファイルの現在の由来とは区別する．
    pub(super) fn observe_member_receipts(
        &mut self,
        job: usize,
        layout: &str,
        object: &SharedObject,
        effect: &str,
    ) {
        use crate::{artifact_path, smv::and};
        let step = self.evaluating_step.expect("復元処理はstep内で実行する");
        let source = &self.input.jobs[job].steps[step].source;
        for member in self.members.iter().filter(|m| m.object == object.id) {
            // 領域全体の非空性は個別のファイル名の証拠にならない．
            let root_file = member.relative_path.is_empty();
            if root_file && !self.cache_file_roots.contains(&object.id) {
                continue;
            }
            let destination = artifact_path::join(layout, &member.relative_path);
            if object.cache
                && object.patterns.len() > 1
                && !artifact_path::cache_selects(&object.patterns, &destination).unwrap_or(true)
            {
                continue;
            }
            let key = super::ReceiptKey {
                job,
                step,
                object: object.id.clone(),
                relative_path: member.relative_path.clone(),
                root_file,
                cache_kind_condition: self.cache_kind_conditions.get(&object.id).cloned(),
                destination,
            };
            let event = self.cache_kind_observation(
                &object.id,
                and([effect.to_owned(), member.presence.clone()]),
            );
            let affected = and([event.clone(), member.origin.clone()]);
            if let Some(receipt) = self.member_receipts.get(&key) {
                self.ts.latch(&receipt.received, event);
                self.ts.latch(&receipt.untrusted, affected);
                continue;
            }
            let received = format!("member_receipt_{}", self.member_receipts.len());
            let untrusted = format!("{received}_untrusted");
            self.ts.boolean(&received, false, source);
            self.ts.boolean(&untrusted, false, source);
            self.ts.latch(&received, event);
            self.ts.latch(&untrusted, affected);
            let mut scoped_write = std::collections::BTreeMap::new();
            for scope in &self.restrictions.trace_write_scopes {
                let symbol = format!("{received}_write_{}", scope.replace('-', "_"));
                // 権限式が参照するイベント・fork・トークン方針は実行中に固定．
                let predicate = and([untrusted.clone(), self.privilege(job, scope)]);
                self.ts.defines.insert(symbol.clone(), predicate);
                scoped_write.insert(scope.clone(), symbol);
            }
            self.member_receipts.insert(
                key.clone(),
                super::MemberReceipt {
                    key,
                    received,
                    untrusted,
                    scoped_write,
                },
            );
        }
    }
}

impl Compiler {
    /// 全遷移の生成後に履歴を追加し，既存の補助入力の採番とファイル集合を保つ．
    pub(super) fn observe_object_receipts(&mut self) -> Vec<super::ObjectReceipt> {
        let mut result = Vec::new();
        for (key, indices) in std::mem::take(&mut self.object_events) {
            let source = &self.input.jobs[key.job].steps[key.step].source;
            let received = format!("object_receipt_{}", result.len());
            let untrusted = format!("{received}_untrusted");
            self.ts.boolean(&received, false, source);
            self.ts.boolean(&untrusted, false, source);
            for i in indices {
                let event = self.ts.updates["transfer"][i].0.clone();
                let affected =
                    crate::smv::and([event.clone(), format!("{}_untrusted", key.object)]);
                self.ts.latch(&received, event);
                self.ts.latch(&untrusted, affected);
            }
            result.push(super::ObjectReceipt {
                key,
                received,
                untrusted,
            });
        }
        result
    }
}
