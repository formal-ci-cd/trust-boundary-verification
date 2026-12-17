//! 保存対象の非空性を実行直前に観測する．仮定は遷移だけを絞り，
//! ファイル，保存成功，実行順を生成しない．
use super::{Compiler, SharedObject, and, atom, not, or};
use serde::Serialize;

#[derive(Serialize)]
pub struct UploadPresence {
    pub job: usize,
    pub step: usize,
    pub source: String,
    /// 名前が具体化できた候補だけを列挙する．空なら制約は課さない．
    pub objects: Vec<String>,
    pub assumed: bool,
    /// 実行位置・ifが成立した時の対象あり，対象なし，名前未解決．
    pub available: String,
    pub empty: String,
    pub unresolved: String,
    /// 生の outcome が success 又は failure になった履歴（skip を除く）．
    pub attempted: String,
}

impl Compiler {
    pub(super) fn upload_presence(
        &mut self,
        j: usize,
        s: usize,
        enabled: &str,
        candidates: &[(SharedObject, Option<String>)],
    ) {
        let assumed = self.restrictions.assume_upload_present;
        if !assumed && !self.restrictions.trace_upload_presence {
            return;
        }
        let source = self.input.jobs[j].steps[s].source.clone();
        let stem = format!("upload_j{j}_s{s}");
        let at = format!("(pc_j{j} = s{s} & {enabled})");
        let mut selected = vec![];
        let mut found = vec![];
        // 未解決のテンプレートを複数のjobが共有しても，名前の一致は導けない．
        // 既定の候補は変更せず，この観測と仮定の対象から外す．
        let mut objects = Vec::new();
        for (object, selector) in candidates {
            if object.name.contains("${{") {
                continue;
            }
            objects.push(object.id.clone());
            let guard = selector.as_deref().unwrap_or("TRUE").to_owned();
            selected.push(guard.clone());
            found.push(and([guard, self.save_present(j, object)]));
        }
        // 候補は同じ upload の step 出力の排他的なリテラル値．
        // 動的名の未解決は空集合と区別し，元の失敗経路を保存する．
        let resolved = format!("{stem}_resolved");
        self.upload_defines.insert(resolved.clone(), or(selected));
        let available = format!("{stem}_available");
        let empty = format!("{stem}_empty");
        let unresolved = format!("{stem}_unresolved");
        let attempted = format!("{stem}_attempted");
        let outcome = format!("outcome_j{j}_s{s}");
        self.upload_defines
            .insert(available.clone(), and([at.clone(), or(found)]));
        self.upload_defines.insert(
            empty.clone(),
            and([at.clone(), resolved.clone(), not(&available)]),
        );
        self.upload_defines
            .insert(unresolved.clone(), and([at, not(&resolved)]));
        self.upload_defines.insert(
            attempted.clone(),
            format!(
                "({outcome} = {} | {outcome} = {})",
                atom("success"),
                atom("failure")
            ),
        );
        // actor を含めるのは TRANS だけ．空のとき他のjob，idle，cancelを妨げない．
        let assumed = assumed && !objects.is_empty();
        if objects.is_empty() {
            self.input.diagnostic("upload-presence-unresolved", &source,
                "対象のArtifact名が未解決のため存在を仮定しない．同じ式から同じ実行時の名前になるとは限らない");
        }
        if assumed {
            self.ts
                .constraints
                .push(format!("actor = {} -> !{empty}", j + 1));
            self.input.diagnostic("assumed-upload-present", &source,
                "対象を解決できたuploadの実行直前に，除外後の対象が1つ以上存在すると仮定．実行・保存成功・特定の子は保証しない．前提の成立と実行到達を別途確認する");
        }
        for symbol in [&available, &empty, &unresolved, &attempted] {
            self.ts
                .properties
                .insert(format!("no_{symbol}"), format!("AG !{symbol}"));
        }
        self.upload_presence.push(UploadPresence {
            job: j,
            step: s,
            source,
            assumed,
            available,
            empty,
            unresolved,
            attempted,
            objects,
        });
    }
}

impl Compiler {
    pub(super) fn declare_file_roots(
        &mut self,
        regular: &mut std::collections::BTreeSet<(usize, String)>,
    ) -> Result<(), String> {
        use super::artifact_path;
        let mut seen = std::collections::BTreeSet::new();
        for item in &self.restrictions.upload_file_roots {
            let path = &item.path;
            let literal = self.objects.iter().any(|o| {
                !o.cache
                    && o.merge.is_none()
                    && o.job == Some(item.job)
                    && o.step == Some(item.step)
                    && o.patterns.as_slice() == std::slice::from_ref(path)
                    && o.path == *path
                    && Self::selects_file(o, path)
            });
            if !literal
                || artifact_path::has_wildcard(path)
                || matches!(path.as_str(), "/" | "/workspace" | "/runner-home" | "/tmp")
                || !seen.insert((item.job, path))
            {
                return Err(format!(
                    "upload_file_roots: 単独の有効な固定パスでないか，重複指定 {item:?}"
                ));
            }
            let src = self.input.jobs[item.job].steps[item.step].source.clone();
            self.input.diagnostic(
                "assumed-upload-file-root",
                &src,
                "このjobで当該パスの型を通常ファイルと外部指定．存在，内容，由来は仮定しない",
            );
            regular.insert((item.job, path.clone()));
        }
        Ok(())
    }

    pub(super) fn check_file_roots(&self) -> Result<(), String> {
        use crate::{artifact_path, ir::Operation};
        for item in &self.restrictions.upload_file_roots {
            let p = item.path.as_str();
            let child = self
                .files
                .keys()
                .any(|(j, q)| *j == item.job && q != p && artifact_path::is_within(q, p));
            let directory = self.input.jobs[item.job]
                .steps
                .iter()
                .flat_map(|s| &s.operations)
                .any(|op| match op {
                    Operation::Download { path, .. } => path == p,
                    Operation::Upload { paths, .. } => paths.iter().any(|other| {
                        !artifact_path::is_excluded(other)
                            && (other.strip_suffix('/') == Some(p)
                                || (other != p && artifact_path::is_within(other, p)))
                    }),
                    _ => false,
                });
            if child || directory {
                return Err(format!(
                    "upload_file_roots: ディレクトリ又は追跡中の子と矛盾 {item:?}"
                ));
            }
        }
        Ok(())
    }
}
