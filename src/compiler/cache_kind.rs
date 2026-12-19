//! Cacheの領域全体を指す空相対名を，単独ファイルと仮定した観測だけに結び付ける．
//! 共有物の保存・選択・展開や元の領域の存在条件には条件を加えない．
use super::{Compiler, Operation, SharedObject, and};
use crate::artifact_path as path;
use std::collections::BTreeMap;

pub(super) fn directory_spelling(raw: &str) -> bool {
    raw.ends_with(['/', '\\']) || raw.ends_with("/.") || raw.ends_with("\\.")
}

impl Compiler {
    fn cache_shape_candidate(&self, o: &SharedObject, job: usize) -> bool {
        let p = &o.path;
        let [raw] = o.cache_version_paths.as_slice() else {
            return false;
        };
        if !o.cache
            || o.initial
            || self.cache_file_roots.contains(&o.id)
            || o.patterns.as_slice() != std::slice::from_ref(p)
            || path::has_wildcard(p)
            || directory_spelling(raw)
            || matches!(
                p.as_str(),
                "/" | "/workspace" | "/tmp" | "/tmp/runner" | "/runner-home" | "/runner-tool-cache"
            )
        {
            return false;
        }
        let mut members = self.members.iter().filter(|m| m.object == o.id);
        if !members.next().is_some_and(|m| m.relative_path.is_empty()) || members.next().is_some() {
            return false;
        }
        // 上位のディレクトリに子を持つ形と，明示されたディレクトリを除く．
        let child = |q: &str| q != p && path::is_within(q, p);
        if self.files.keys().any(|(j, q)| *j == job && child(q)) {
            return false;
        }
        !self.input.jobs[job].steps.iter().any(|step| {
            step.directory_hints
                .iter()
                .chain(step.working_directory.iter())
                .any(|q| path::is_within(q, p))
                || step.operations.iter().any(|op| match op {
                    Operation::Download { path: q, .. } => path::is_within(q, p),
                    Operation::Cache {
                        path: q,
                        cache_paths,
                        cache_version_paths,
                        ..
                    } => {
                        child(q)
                            || cache_paths.iter().any(|x| child(path::body(x)))
                            || (q == p && cache_version_paths.iter().any(|x| directory_spelling(x)))
                    }
                    Operation::Upload { paths, .. } => paths.iter().any(|x| child(path::body(x))),
                    _ => false,
                })
        })
    }

    pub(super) fn prepare_cache_kinds(&mut self) {
        let mut choices = BTreeMap::new();
        for o in &self.objects {
            let (Some(j), Some(s)) = (o.job, o.step) else {
                continue;
            };
            if !self.cache_shape_candidate(o, j) {
                continue;
            }
            let source = self.input.jobs[j].steps[s].source.clone();
            let next = choices.len();
            let kind = choices
                .entry((j, o.path.clone()))
                .or_insert_with(|| {
                    let name = format!("cache_regular_j{j}_{next}");
                    self.ts.frozen(&name, "boolean", &source);
                    name
                })
                .clone();
            self.cache_file_roots.insert(o.id.clone());
            self.cache_kind_conditions
                .insert(o.id.clone(), kind.clone());
            self.input.diagnostic("cache-kind-conditional",&source,&format!(
                "{}: {kind} が真のときだけ，空相対名の受信を単一ファイルとして観測．偽なら領域内の名前は未確定",o.id));
        }
    }

    pub(super) fn cache_kind_observation(&self, object: &str, value: String) -> String {
        match self.cache_kind_conditions.get(object) {
            Some(kind) => and([kind.clone(), value]),
            None => value,
        }
    }
}
