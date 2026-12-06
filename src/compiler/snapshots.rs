//! 保存時のmember在庫をsnapshotし，同じobjectの再取得で存在・由来が変わらないようにする．
//! 元fileの既知在庫と未知regionを区別し，静的fileを別名のmemberとして復元しない．
use super::{Compiler, MemberSnapshot};
use crate::{
    artifact_path,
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
        // `hashFiles` が名指しする file も同じ内容状態へ結ぶ（レビュー HK-4）．
        regular.extend(self.key_hashed_files());
        for obj in self.objects.clone() {
            // 初期 remote Cache 在庫の member は入力在庫から直接登録する（inventory.rs）。
            // ここでは既知file在庫と未知regionから member を導くので、対象にしない。
            if obj.initial {
                continue;
            }
            let owner = obj.job.expect("宣言 object は job を持つ");
            let mut members = Vec::new();
            // 検索 root 自身が既知 file で，pattern も root を選ぶ場合だけ単一 member とする．
            // Cache は領域全体を 1 つの member（relative が空）とし，Artifact の単一 file 指定は
            // basename を入れる（search.ts が単一 file の root を親 directory にする規則）．
            // glob や複数 path では root が選ばれないので，下の member 列挙へ回る．
            let selects_root = artifact_path::selects(&obj.patterns, &obj.path).unwrap_or(true);
            if selects_root && regular.contains(&(owner, obj.path.clone())) {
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
                    Some(self.files[&(owner, obj.path.clone())].clone()),
                ));
            } else {
                for (path, symbol) in self.object_files(&obj) {
                    if path != obj.path && regular.contains(&(owner, path.clone())) {
                        // member 名は検索 root からの相対パス。複数 path では共通祖先が root になる。
                        members.push((artifact_path::relative_to(&path, &obj.path), Some(symbol)));
                    }
                }
            }
            let unknown_region = !regular.contains(&(owner, obj.path.clone()))
                && self.input.jobs[owner]
                    .steps
                    .iter()
                    .take(if obj.post {
                        usize::MAX
                    } else {
                        obj.step.expect("宣言 object は step を持つ")
                    })
                    .flat_map(|s| &s.operations)
                    .any(|op| matches!(op, Operation::Opaque { .. } | Operation::Checkout));
            if members.is_empty() || unknown_region {
                // 未知プログラムが作るregionについて，観測する各memberの存在を保存時に選ぶ．
                let mut names = BTreeSet::new();
                for (j, job) in self.input.jobs.iter().enumerate() {
                    for step in &job.steps {
                        for op in &step.operations {
                            // 候補集合の取得（既定 merge-multiple: false）は、2件以上のときだけ
                            // destination/<artifact名>/ へ展開する。member 名は両配置から導き、
                            // 効果側だけ変えて snapshot の配置を置き去りにしない。
                            let destinations: Vec<String> = match op {
                                Operation::Download {
                                    path,
                                    collection: Some(_),
                                    ..
                                } if !obj.cache => {
                                    vec![path.clone(), artifact_path::join(path, &obj.name)]
                                }
                                Operation::Download { path, .. } if !obj.cache => {
                                    vec![path.clone()]
                                }
                                Operation::Cache {
                                    path,
                                    restore: true,
                                    ..
                                } if obj.cache => vec![path.clone()],
                                _ => Vec::new(),
                            };
                            for destination in &destinations {
                                for (path, _) in self.files_under(j, destination) {
                                    if path == destination.as_str() {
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
                    // 未知領域の candidate 名も pattern で絞り，除外指定を無視しない．
                    let candidate = artifact_path::join(&obj.path, &name);
                    if !artifact_path::selects(&obj.patterns, &candidate).unwrap_or(true) {
                        continue;
                    }
                    members.push((name, None));
                }
                // 候補に揃った一致の有無は示せないので，有限候補だけで照合した事実を診断に残す．
                if !obj.cache && obj.patterns.iter().any(|p| artifact_path::has_wildcard(p)) {
                    let source = self.input.jobs[owner].steps
                        [obj.step.expect("宣言 object は step を持つ")]
                    .source
                    .clone();
                    self.input.diagnostic(
                        "artifact-path-region",
                        &source,
                        "upload の glob 選択は有限候補のみ照合する．未知処理が作る member について候補外の一致・不一致は断定しない",
                    );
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
                    initial: false,
                    contents: Vec::new(),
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
                        self.influence(
                            self.objects
                                .iter()
                                .find(|o| o.id == object)
                                .unwrap()
                                .job
                                .expect("save 対象の object は job を持つ"),
                        ),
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
