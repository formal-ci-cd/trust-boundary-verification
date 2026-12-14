//! 取得側が依存している前提を分離する感度試験．既定の権限や保存対象を上書きしない．
use super::{Compiler, MemberSnapshot, SharedObject};
use crate::{
    ir::{ArtifactAssumption, Operation},
    smv::atom,
};
use std::collections::BTreeSet;

impl Compiler {
    pub(super) fn artifact_access(&self, j: usize, s: usize) -> String {
        if self.restrictions.artifact_assumptions.iter().any(|a| {
            matches!(a,
            ArtifactAssumption::UpstreamRead {job,step,..} if (*job,*step)==(j,s))
        }) {
            "TRUE".into()
        } else {
            self.privilege(j, "actions")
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
                    self.ts.update(&tag, guard, value.to_string());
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
