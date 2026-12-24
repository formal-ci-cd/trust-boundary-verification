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
    /// 入力段階の仮定を用いるときだけ，選択された集合とは別に入力の空性を公開．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub input_empty: Option<String>,
    /// 解決済みオブジェクトの検索起点の親に通常ファイルが存在する．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub selector_error: Option<String>,
    /// 実行位置・ifが成立した時の対象あり，対象なし，名前未解決．
    pub available: String,
    pub empty: String,
    pub unresolved: String,
    /// 生の outcome が success 又は failure になった履歴（skip を除く）．
    pub attempted: String,
}

impl Compiler {
    pub(super) fn assumes_input(&self, j: usize, s: usize) -> bool {
        self.restrictions.assume_upload_input
            || self
                .restrictions
                .assume_upload_input_at
                .contains(&self.input.jobs[j].steps[s].source)
    }

    pub(super) fn check_upload_input_sites(&self) -> Result<(), String> {
        let sites = &self.restrictions.assume_upload_input_at;
        if sites.is_empty() {
            return Ok(());
        }
        if self.restrictions.assume_upload_input || self.restrictions.assume_upload_present {
            return Err("assume_upload_input_at と全uploadへの仮定は併用できません".into());
        }
        let mut seen = std::collections::BTreeSet::new();
        for source in sites {
            let mut matches = self.upload_presence.iter().filter(|r| &r.source == source);
            if !seen.insert(source)
                || !matches
                    .next()
                    .is_some_and(|r| r.assumed && r.input_empty.is_some())
                || matches.next().is_some()
            {
                return Err(format!(
                    "assume_upload_input_at: 実効対象を持つuploadに一意に対応しないか，指定が重複しています {source:?}"
                ));
            }
        }
        Ok(())
    }

    pub(super) fn upload_presence(
        &mut self,
        j: usize,
        s: usize,
        enabled: &str,
        candidates: &[(SharedObject, Option<String>)],
    ) {
        let before = self.assumes_input(j, s);
        let assumed = before || self.restrictions.assume_upload_present;
        if !assumed && !self.restrictions.trace_upload_presence {
            return;
        }
        let source = self.input.jobs[j].steps[s].source.clone();
        let stem = format!("upload_j{j}_s{s}");
        // 観測は未処理なら可能．存在を仮定するTRANSは実際に選んだ子だけに課す．
        let (at, scheduled) = match self.input.jobs[j].steps[s].parallel {
            Some(g) => (
                and([g.active(j, s), enabled.to_owned()]),
                and([format!("actor = {}", j + 1), g.picked(j, s)]),
            ),
            None => (
                format!("(pc_j{j} = s{s} & {enabled})"),
                format!("actor = {}", j + 1),
            ),
        };
        let mut selected = vec![];
        let mut errors = vec![];
        let mut found = vec![];
        let mut filtered = vec![];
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
            if let Some(error) = self.selector_errors.get(&object.id) {
                errors.push(and([guard.clone(), error.clone()]));
            }
            if before {
                filtered.push(and([guard.clone(), self.filtered_present(j, object)]));
            }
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
        let selector_error = (!errors.is_empty()).then(|| {
            let symbol = format!("{stem}_selector_error");
            self.upload_defines
                .insert(symbol.clone(), and([at.clone(), or(errors)]));
            self.ts
                .properties
                .insert(format!("no_{symbol}"), format!("AG !{symbol}"));
            symbol
        });
        let mut no_match = vec![at.clone(), resolved.clone(), not(&available)];
        if let Some(error) = &selector_error {
            no_match.push(not(error));
        }
        self.upload_defines.insert(empty.clone(), and(no_match));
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
        let input_empty = before.then(|| {
            let symbol = format!("{stem}_input_empty");
            self.upload_defines
                .insert(symbol.clone(), and([empty.clone(), not(&or(filtered))]));
            self.ts
                .properties
                .insert(format!("no_{symbol}"), format!("AG !{symbol}"));
            symbol
        });
        let assumed = assumed && !objects.is_empty();
        if objects.is_empty() {
            self.input.diagnostic("upload-presence-unresolved", &source,
                "対象のArtifact名が未解決のため存在を仮定しない．同じ式から同じ実行時の名前になるとは限らない");
        }
        if assumed && let Some(symbol) = &input_empty {
            self.ts
                .constraints
                .push(format!("{scheduled} -> !{symbol}"));
            self.input.diagnostic("assumed-upload-input",&source,
                "正の指定に一致する入力が実行時に存在すると仮定．隠しファイル等の除外後に空となり得る．内容，保存，取得は保証しない");
        } else if assumed {
            self.ts.constraints.push(format!("{scheduled} -> !{empty}"));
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
            input_empty,
            selector_error,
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
        // ライブラリからparse時と異なる制約を渡しても型の根拠を失わない．
        for (j, job) in self.input.jobs.iter().enumerate() {
            for (s, step) in job.steps.iter().enumerate() {
                for op in &step.operations {
                    if let crate::ir::Operation::Upload {
                        raw_file: true,
                        paths,
                        ..
                    } = op
                        && !self.restrictions.upload_file_roots.iter().any(|r| {
                            r.job == j
                                && r.step == s
                                && paths.as_slice() == std::slice::from_ref(&r.path)
                        })
                    {
                        return Err(
                            "raw-artifact-single-file: upload_file_roots の型指定が一致しません"
                                .into(),
                        );
                    }
                }
            }
        }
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
                || matches!(
                    path.as_str(),
                    "/" | "/workspace" | "/runner-home" | "/runner-tool-cache" | "/tmp"
                )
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
            let explicit_directory = self.input.jobs[item.job].steps.iter().any(|s| {
                s.directory_hints
                    .iter()
                    .chain(s.working_directory.iter())
                    .any(|q| artifact_path::is_within(q, p))
            });
            if child || directory || explicit_directory {
                return Err(format!(
                    "upload_file_roots: ディレクトリ又は追跡中の子と矛盾 {item:?}"
                ));
            }
        }
        Ok(())
    }
}

impl Compiler {
    // 未列挙の入力をすべて存在扱いにしない．正の指定に一致して選択からは外れる
    // 具体例を作れた場合だけ，生成操作と同期する存在ビットを宣言する．
    pub(super) fn prepare_filtered_inputs(&mut self, j: usize, obj: &SharedObject) {
        use crate::artifact_path as path;
        if obj.name.contains("${{") {
            return;
        }
        for pattern in obj.patterns.iter().filter(|p| !path::is_excluded(p)) {
            if !pattern.ends_with('/') && !path::has_wildcard(pattern) {
                continue;
            }
            let stem = (0..)
                .map(|i| format!("__filtered_{i}"))
                .find(|token| {
                    !obj.patterns.iter().any(|p| p.contains(token))
                        && !self
                            .files
                            .keys()
                            .any(|(owner, p)| *owner == j && p.contains(token))
                })
                .unwrap();
            for fill in [stem.clone(), format!(".{stem}")] {
                let mut witness = pattern.replace("**", &fill).replace('*', &fill);
                if witness.ends_with('/') {
                    witness.push_str(&fill);
                }
                if path::has_wildcard(&witness)
                    || path::matches(pattern, &witness) != Some(true)
                    || Self::selects_file(obj, &witness)
                    || self.files.contains_key(&(j, witness.clone()))
                {
                    continue;
                }
                let key = (j, witness.clone());
                if !self.filtered_inputs.contains_key(&key) {
                    let symbol = format!("upload_filtered_j{j}_{}", self.filtered_inputs.len());
                    self.filtered_inputs.insert(key, symbol);
                }
                break;
            }
        }
    }

    // 元の保存候補が空でも，正の指定に一致する入力が隠し・除外規則で落ちた場合がある．
    fn filtered_present(&self, j: usize, obj: &SharedObject) -> String {
        use crate::artifact_path as path;
        let positive: Vec<_> = obj
            .patterns
            .iter()
            .filter(|p| !path::is_excluded(p))
            .cloned()
            .collect();
        let outside =
            |p: &str| path::selects(&positive, p) == Some(true) && !Self::selects_file(obj, p);
        or(self
            .files
            .iter()
            .chain(self.filtered_inputs.iter())
            .filter(|((owner, p), _)| *owner == j && path::is_within(p, &obj.path) && outside(p))
            .map(|(_, v)| v.clone()))
    }
}

impl Compiler {
    // 型の仮説が，既存の別候補と同一の展開先を取り得る集合の判定を
    // 変えないようにする．選択とrunの列挙は本体と共通にする．
    fn upload_kind_overlap(&self) -> std::collections::BTreeSet<String> {
        use crate::ir::{ArtifactCollection, Operation};
        let mut excluded = std::collections::BTreeSet::new();
        for (j, job) in self.input.jobs.iter().enumerate() {
            for (s, step) in job.steps.iter().enumerate() {
                for op in &step.operations {
                    let Operation::Download {
                        collection: Some(selector),
                        merge_multiple: true,
                        upstream,
                        source_run,
                        authenticated,
                        ..
                    } = op
                    else {
                        continue;
                    };
                    let runs = self.download_source(
                        job.run,
                        *upstream,
                        source_run.as_deref(),
                        *authenticated,
                    );
                    let candidates = self.collection_candidates(j, s, selector, &runs);
                    if candidates.len() > 1 {
                        excluded.extend(candidates.into_iter().map(|(_, obj, _)| obj.id));
                    }
                }
            }
        }
        // 再保存時のメンバー構成を型の仮説から決めない．
        for obj in &self.objects {
            let (Some(spec), Some(j), Some(s)) = (&obj.merge, obj.job, obj.step) else {
                continue;
            };
            let selector = ArtifactCollection::Pattern {
                pattern: spec.pattern.clone(),
            };
            let candidates =
                self.collection_candidates(j, s, &selector, &[(self.input.jobs[j].run, None)]);
            excluded.extend(candidates.into_iter().map(|(_, obj, _)| obj.id));
        }
        excluded
    }

    /// 具体名の手掛かりがない保存にだけ，単一ファイルの条件付き観測を追加する．
    /// 通常ファイルでない側は従来の領域抽象を保つ．同名の子が無いとは主張しない．
    pub(super) fn prepare_upload_kinds(&mut self) {
        use crate::{artifact_path as path, ir::Operation};
        let mut choices = std::collections::BTreeMap::new();
        let excluded = self.upload_kind_overlap();
        let mut additions = Vec::new();
        for o in &self.objects {
            let (Some(job), Some(step)) = (o.job, o.step) else {
                continue;
            };
            let p = &o.path;
            if o.cache
                || o.merge.is_some()
                || o.patterns.as_slice() != std::slice::from_ref(p)
                || path::has_wildcard(p)
                || matches!(
                    p.as_str(),
                    "/" | "/workspace"
                        | "/runner-home"
                        | "/runner-tool-cache"
                        | "/tmp"
                        | "/tmp/runner"
                )
                || !Self::selects_file(o, p)
                || self.members.iter().any(|m| m.object == o.id)
                || self
                    .files
                    .keys()
                    .any(|(j, q)| *j == job && p != q && path::is_within(q, p))
            {
                continue;
            }
            let steps = &self.input.jobs[job].steps;
            // 既知の展開先，作業ディレクトリ，他のArtifactやCacheが必要とする子を優先する．
            let directory = steps.iter().any(|s| {
                s.directory_hints
                    .iter()
                    .chain(s.working_directory.iter())
                    .any(|q| path::is_within(q, p))
                    || s.operations.iter().any(|op| match op {
                        Operation::Download { path: q, .. } => {
                            path::is_within(q, p) || path::is_within(p, q)
                        }
                        Operation::Upload { paths, .. } => paths
                            .iter()
                            .any(|q| !path::is_excluded(q) && q != p && path::is_within(q, p)),
                        Operation::Cache {
                            path: q,
                            cache_paths,
                            ..
                        } => {
                            path::is_within(q, p)
                                || cache_paths
                                    .iter()
                                    .any(|q| path::is_within(path::body(q), p))
                        }
                        _ => false,
                    })
            });
            if directory {
                continue;
            }
            let Some(relative) = p.rsplit('/').next().filter(|s| !s.is_empty()) else {
                continue;
            };
            let Some(file) = self.files.get(&(job, p.clone())).cloned() else {
                continue;
            };
            let source = steps[step].source.clone();
            if excluded.contains(&o.id) {
                self.input.diagnostic(
                    "upload-kind-overlap",
                    &source,
                    "結合・同一展開先の複数候補を型の仮説で変えないため，個別名の追加を保留",
                );
                continue;
            }
            let next = choices.len();
            let regular = choices
                .entry((job, p.clone()))
                .or_insert_with(|| {
                    let name = format!("upload_regular_j{job}_{next}");
                    self.ts.frozen(&name, "boolean", &source);
                    name
                })
                .clone();
            self.upload_kind_conditions
                .insert(o.id.clone(), regular.clone());
            additions.push((o.id.clone(), relative.to_owned(), file));
            self.input.diagnostic("upload-kind-conditional",&source,&format!(
                "{}: {regular} が真なら単一ファイルと仮定．同一job・パスで型は固定．偽なら領域内の名前は未確定",o.id));
        }
        for (id, relative, file) in additions {
            self.add_shape_member(&id, &relative, file);
        }
        self.relay_upload_kinds(&excluded);
    }

    pub(super) fn add_shape_member(&mut self, id: &str, relative: &str, file: String) {
        let prefix = format!("{}_member_{}", id, atom(relative));
        let presence = format!("{prefix}_present");
        let origin = format!("{prefix}_untrusted");
        self.ts.boolean(&presence, false, id);
        self.ts.boolean(&origin, false, id);
        self.members.push(super::MemberSnapshot {
            object: id.to_owned(),
            relative_path: relative.into(),
            presence,
            origin,
            source_file: Some(file),
            ws_file: None,
            initial: false,
            contents: Vec::new(),
        });
    }
}
