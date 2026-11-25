//! 保存時のmember在庫をsnapshotし，同じobjectの再取得で存在・由来が変わらないようにする．
//! 元fileの既知在庫と未知regionを区別し，静的fileを別名のmemberとして復元しない．
use super::{Compiler, MemberSnapshot};
use crate::{
    ir::Operation,
    smv::{and, atom, or},
};
use std::{collections::BTreeSet, path::Path};

impl Compiler {
    pub(super) fn prepare_members(&mut self) {
        let mut regular = BTreeSet::new();
        // 静的なfile操作で参照するpathはregular fileとして追跡する．
        for (j, job) in self.input.jobs.iter().enumerate() {
            for step in &job.steps {
                for op in &step.operations {
                    match op {
                        Operation::Write { path, .. }
                        | Operation::Read { path }
                        | Operation::Remove { path } => {
                            regular.insert((j, path.clone()));
                        }
                        Operation::Copy { from, to } => {
                            regular.insert((j, from.clone()));
                            regular.insert((j, to.clone()));
                        }
                        _ => {}
                    }
                }
            }
        }
        regular.extend(self.program_regular_files());
        for obj in self.objects.clone() {
            let mut members = Vec::new();
            if regular.contains(&(obj.job, obj.path.clone())) {
                // Artifactの単一fileでは親directoryを外し，basenameだけを格納する．
                let relative = if obj.cache {
                    String::new()
                } else {
                    Path::new(&obj.path)
                        .file_name()
                        .unwrap()
                        .to_string_lossy()
                        .into_owned()
                };
                members.push((
                    relative,
                    Some(self.files[&(obj.job, obj.path.clone())].clone()),
                ));
            } else {
                for (path, symbol) in self.object_files(&obj) {
                    if path != obj.path && regular.contains(&(obj.job, path.clone())) {
                        members.push((path[obj.path.len() + 1..].to_string(), Some(symbol)));
                    }
                }
            }
            let unknown_region = !regular.contains(&(obj.job, obj.path.clone()))
                && self.input.jobs[obj.job]
                    .steps
                    .iter()
                    .take(if obj.post { usize::MAX } else { obj.step })
                    .flat_map(|s| &s.operations)
                    .any(|op| matches!(op, Operation::Opaque { .. } | Operation::Checkout));
            if members.is_empty() || unknown_region {
                // 未知プログラムが作るregionについて，観測する各memberの存在を保存時に選ぶ．
                let mut names = BTreeSet::new();
                for (j, job) in self.input.jobs.iter().enumerate() {
                    for step in &job.steps {
                        for op in &step.operations {
                            let destination = match op {
                                Operation::Download { path, .. } if !obj.cache => Some(path),
                                Operation::Cache {
                                    path,
                                    restore: true,
                                    ..
                                } if obj.cache => Some(path),
                                _ => None,
                            };
                            if let Some(destination) = destination {
                                for (path, _) in self.files_under(j, destination) {
                                    if path == *destination {
                                        if obj.cache {
                                            names.insert(String::new());
                                        }
                                    } else {
                                        names.insert(path[destination.len() + 1..].to_string());
                                    }
                                }
                            }
                        }
                    }
                }
                for name in names {
                    if !obj.cache
                        && !obj.include_hidden_files
                        && name.split('/').any(|p| p.starts_with('.'))
                    {
                        continue;
                    }
                    if members.iter().any(|(existing, _)| existing == &name) {
                        continue;
                    }
                    members.push((name, None));
                }
            }
            for (relative, source_file) in members {
                let prefix = format!("{}_member_{}", obj.id, atom(&relative));
                let presence = format!("{prefix}_present");
                let origin = format!("{prefix}_untrusted");
                self.ts.boolean(&presence, false, &obj.id);
                self.ts.boolean(&origin, false, &obj.id);
                self.members.push(MemberSnapshot {
                    object: obj.id.clone(),
                    relative_path: relative,
                    presence,
                    origin,
                    source_file,
                });
            }
        }
    }

    pub(super) fn save_members(&mut self, object: &str, guard: &str, region_origin: &str) {
        for member in self.members.clone().iter().filter(|m| m.object == object) {
            let (present, origin) = if let Some(file) = &member.source_file {
                // 既知memberは実際のsource file存在と現在の由来を同時に保存する．
                (
                    file.clone(),
                    or([
                        format!("{file}_untrusted"),
                        self.influence(self.objects.iter().find(|o| o.id == object).unwrap().job),
                    ]),
                )
            } else {
                let choice = format!("{}_save_choice", member.presence);
                self.ts.input(&choice, "boolean");
                (choice, region_origin.into())
            };
            self.snapshot_contents(member, guard);
            self.ts
                .update(&member.presence, guard.into(), present.clone());
            self.ts
                .update(&member.origin, guard.into(), and([present, origin]));
        }
    }

    pub(super) fn member_value(
        &self,
        object: &str,
        destination: &str,
        path: &str,
        cache: bool,
    ) -> (String, String) {
        if path == destination && !cache {
            // 復元directory自体は，未知コードがその配下を読む可能性のためのregionを表す．
            return (object.into(), format!("{object}_untrusted"));
        }
        let relative = if path == destination {
            String::new()
        } else {
            path[destination.len() + 1..].to_string()
        };
        let exact: Vec<_> = self
            .members
            .iter()
            .filter(|m| m.object == object && m.relative_path == relative)
            .collect();
        if exact.is_empty() && path == destination {
            let all: Vec<_> = self.members.iter().filter(|m| m.object == object).collect();
            return (
                or(all.iter().map(|m| m.presence.clone())),
                or(all.iter().map(|m| m.origin.clone())),
            );
        }
        // 既知在庫にないmemberは存在しない．復元のたびに自由な存在候補を作り直さない．
        (
            or(exact.iter().map(|m| m.presence.clone())),
            or(exact.iter().map(|m| m.origin.clone())),
        )
    }
}
