//! 保存時のmember在庫をsnapshotし，同じobjectの再取得で存在・由来が変わらないようにする．
//! 元fileの既知在庫と未知regionを区別し，静的fileを別名のmemberとして復元しない．
use super::{Compiler, MemberSnapshot, MergeBlocker, MergeMember, MergePlan, SharedObject};
use crate::{
    artifact_path,
    ir::{ArtifactCollection, Operation},
    smv::{and, atom, or},
};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
};

use std::sync::LazyLock;
static TOKEN: LazyLock<regex::Regex> =
    LazyLock::new(|| regex::Regex::new(r"\[[^\]/]*\]|\*\*/|\*\*?|\?").unwrap());

// 同じ workspace の反復保存は，クラスの記載順や範囲表記が違っても同じ非空性を読む．
fn canonical_pattern(pattern: &str) -> String {
    if !pattern.contains('[') || pattern.len() > 256 {
        return pattern.to_owned();
    }
    TOKEN
        .replace_all(pattern, |cap: &regex::Captures<'_>| {
            let raw = &cap[0];
            let Some(class) = raw.strip_prefix('[').and_then(|s| s.strip_suffix(']')) else {
                return raw.to_owned();
            };
            let body = class.strip_prefix('!').unwrap_or(class);
            if !body.is_ascii() || body.is_empty() || body.contains('[') {
                return raw.to_owned();
            }
            let positive = format!("[{body}]");
            let values: String = (' '..='~')
                .filter(|c| artifact_path::matches(&positive, &c.to_string()) == Some(true))
                .collect();
            // ハイフンは先頭なら単独の文字．再解釈が曖昧なクラスは元のまま残す．
            if values.is_empty()
                || !values
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
                || !body
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
            {
                return raw.to_owned();
            }
            format!(
                "[{}{values}]",
                if class.starts_with('!') { "!" } else { "" }
            )
        })
        .into_owned()
}

// 正規化済みパスは先頭成分が固定．Checkout が更新する範囲とそれ以外は独立に保持する．
fn region_patterns(obj: &SharedObject, workspace: bool) -> impl Iterator<Item = &String> {
    obj.patterns.iter().filter(move |p| {
        artifact_path::is_within(artifact_path::body(p), "/workspace") == workspace
    })
}

pub(super) fn residual_key(
    owner: usize,
    obj: &SharedObject,
    workspace: bool,
) -> (usize, Vec<String>, bool) {
    (
        owner,
        region_patterns(obj, workspace)
            .map(|p| canonical_pattern(p))
            .collect(),
        obj.include_hidden_files,
    )
}

// shortcut: 各patternで最大512候補．非空の証人だけに使い，複雑な差集合の空性は判定しない．
pub(super) fn region_examples<'a>(
    pattern: &'a str,
    fill: &'a str,
) -> impl Iterator<Item = String> + 'a {
    let mut count = usize::from(pattern.len() <= 256);
    let mut fields = Vec::new();
    for token in TOKEN.find_iter(pattern) {
        if count == 0 {
            break;
        }
        let values = match token.as_str() {
            "**/" => vec![format!("{fill}/"), String::new(), "x/".into()],
            "*" | "**" => vec![fill.to_owned(), "x".into(), String::new()],
            class => {
                // 文字クラスの記述順に依存せず，否定・範囲も既存の照合器に委ねる．
                let alphabet: BTreeSet<char> = ('!'..='~').chain(class.chars()).collect();
                alphabet
                    .into_iter()
                    .filter(|c| !matches!(c, '/' | '\\' | '*' | '?' | '['))
                    .map(|c| c.to_string())
                    .filter(|c| artifact_path::matches(class, c) == Some(true))
                    .collect()
            }
        };
        count = (count * values.len()).min(512);
        fields.push((token.range(), values));
    }
    (0..count).filter_map(move |mut index| {
        let mut path = String::new();
        let mut start = 0;
        for (range, values) in &fields {
            path.push_str(&pattern[start..range.start]);
            path.push_str(&values[index % values.len()]);
            index /= values.len();
            start = range.end;
        }
        path.push_str(&pattern[start..]);
        if pattern.ends_with('/') || !artifact_path::has_wildcard(pattern) {
            path = artifact_path::join(path.trim_end_matches('/'), fill);
        }
        (!path.ends_with('/')
            && !path.contains("//")
            && !artifact_path::has_wildcard(&path)
            && !path.split('/').any(|s| matches!(s, "." | ".."))
            && artifact_path::matches(pattern, &path) == Some(true))
        .then_some(path)
    })
}

impl Compiler {
    /// 保存 step より前（combined の post 保存なら全 step）に、解決できない処理（`Opaque`）または
    /// Checkout があるか。既定 merge の未知 member 候補（この module）と保存存在条件（`save`）が
    /// 「未知処理が pattern 領域へ書く可能性」を同じ見立てで使うための共通判定（CPS-3）。
    pub(super) fn unresolved_update_before(&self, owner: usize, obj: &SharedObject) -> bool {
        self.input.jobs[owner]
            .steps
            .iter()
            .take(if obj.post {
                usize::MAX
            } else {
                obj.step.expect("宣言 object は step を持つ")
            })
            .flat_map(|s| &s.operations)
            .any(|op| matches!(op, Operation::Opaque { .. } | Operation::Checkout))
    }

    // 採用され得る未列挙の子を一つ構成できる場合にだけ，存在を抽象化する．
    // 候補列挙が外れたときだけ，追跡名と通常ファイルを引いた言語を探索する．
    fn prepare_residual(
        &mut self,
        j: usize,
        obj: &SharedObject,
        regular: &BTreeSet<(usize, String)>,
        workspace: bool,
    ) {
        let key = residual_key(j, obj, workspace);
        if key.1.iter().all(|p| artifact_path::is_excluded(p)) || self.residuals.contains_key(&key)
        {
            return;
        }
        let fresh = (0..)
            .map(|i| format!("__other_{i}"))
            .find(|s| {
                !obj.patterns.iter().any(|p| p.contains(s))
                    && !self
                        .files
                        .keys()
                        .any(|(owner, p)| *owner == j && p.contains(s))
            })
            .unwrap();
        use artifact_path::region::{Decision, decide};
        let eligible = |path: &str| {
            !path.contains('\0')
                && !self.files.contains_key(&(j, path.to_owned()))
                && !regular
                    .iter()
                    .any(|(owner, p)| *owner == j && artifact_path::is_within(path, p))
                && Self::file_selection(obj, path) == Some(true)
        };
        let outcome = region_patterns(obj, workspace)
            .filter(|p| !artifact_path::is_excluded(p))
            .flat_map(|p| region_examples(p, &fresh))
            .find(|path| eligible(path))
            .map(Decision::Witness)
            .unwrap_or_else(|| {
                decide(
                    &region_patterns(obj, workspace).cloned().collect::<Vec<_>>(),
                    obj.include_hidden_files,
                    self.files
                        .keys()
                        .filter(|(owner, _)| *owner == j)
                        .map(|(_, p)| p.as_str()),
                    regular
                        .iter()
                        .filter(|(owner, _)| *owner == j)
                        .map(|(_, p)| p.as_str()),
                )
            });
        let (code, message) = match outcome {
            Decision::Witness(path) if eligible(&path) => {
                let flag = format!("artifact_other_j{j}_{}", self.residuals.len());
                self.ts.boolean(&flag, false, &obj.path);
                self.residuals.insert(key, flag);
                return;
            }
            Decision::Empty => {
                if !key.1.iter().any(|p| artifact_path::has_wildcard(p))
                    || !self.object_files(obj).is_empty()
                {
                    return;
                }
                let excluded = key.1.iter().enumerate().all(|(i, p)| {
                    artifact_path::is_excluded(p)
                        || key.1[i + 1..].iter().any(|q| {
                            artifact_path::is_excluded(q)
                                && artifact_path::body(p) == artifact_path::body(q)
                        })
                });
                if excluded {
                    (
                        "artifact-region-excluded",
                        "全ての正の検索指定が後続の同一指定で除外される",
                    )
                } else {
                    (
                        "artifact-region-empty",
                        "モデル内の通常ファイル・追跡名・隠しファイルの制約下で，256バイト以内の未追跡の一致名はない",
                    )
                }
            }
            Decision::Unknown | Decision::Witness(_) => (
                "artifact-region-witness-unresolved",
                "未追跡ファイルの一致名が未確定（照合範囲外，探索予算超過または照合器の不一致）．復元の不達を結論しない",
            ),
        };
        let source = self.input.jobs[j].steps[obj.step.expect("upload")]
            .source
            .clone();
        let scope = if workspace {
            "workspace 内"
        } else {
            "workspace 外"
        };
        self.input
            .diagnostic(code, &source, &format!("{scope}の未追跡領域で，{message}"));
    }

    /// Cacheの非空性の抽象化．単一の固定pathは既存fileの状態を使う．
    /// 検索rootが選ばれない場合，未追跡の一致例を構成できた領域にだけ状態を足す．
    /// Artifactとは除外・再帰・隠しファイルの扱いが違うため同じ照合器で代用しない．
    fn prepare_cache_residual(
        &mut self,
        owner: usize,
        obj: &SharedObject,
        regular: &BTreeSet<(usize, String)>,
    ) {
        if obj.patterns.as_slice() == std::slice::from_ref(&obj.path) {
            return;
        }
        let fresh = (0..)
            .map(|i| format!("__cache_other_{i}"))
            .find(|s| {
                !obj.patterns.iter().any(|p| p.contains(s))
                    && !self.files.keys().any(|(j, p)| *j == owner && p.contains(s))
            })
            .unwrap();
        for pattern in obj
            .patterns
            .iter()
            .filter(|p| !artifact_path::is_excluded(p))
        {
            let mut witness = pattern
                .replace("**", &fresh)
                .replace('*', &fresh)
                .replace('?', "x");
            if !artifact_path::has_wildcard(pattern) || witness.ends_with('/') {
                witness = artifact_path::join(witness.trim_end_matches('/'), &fresh);
            }
            if artifact_path::has_wildcard(&witness)
                || self.files.contains_key(&(owner, witness.clone()))
                || regular
                    .iter()
                    .any(|(j, p)| *j == owner && artifact_path::is_within(&witness, p))
                || artifact_path::cache_selects(&obj.patterns, &witness) != Some(true)
            {
                continue;
            }
            let workspace = artifact_path::is_within(&witness, "/workspace");
            let key = (owner, obj.patterns.clone(), workspace);
            if !self.cache_residuals.contains_key(&key) {
                let flag = format!("cache_other_j{owner}_{}", self.cache_residuals.len());
                self.ts.boolean(&flag, false, &obj.path);
                self.cache_residuals.insert(key, flag);
            }
        }
    }

    pub(super) fn update_residuals(&mut self, j: usize, guard: &str, checkout: bool) {
        for ((owner, _, workspace), flag) in &self.cache_residuals {
            if *owner != j || (checkout && !workspace) {
                continue;
            }
            let input = format!("choose_{flag}");
            if checkout {
                self.ts.frozen(&input, "boolean", "checkout cache region");
            } else {
                self.ts.input(&format!("write_{flag}"), "boolean");
            }
            self.ts.update(
                flag,
                guard.into(),
                if checkout {
                    input
                } else {
                    format!("write_{flag}")
                },
            );
        }
        for ((owner, witness), flag) in &self.filtered_inputs {
            if *owner != j || (checkout && !artifact_path::is_within(witness, "/workspace")) {
                continue;
            }
            self.ts.update(flag, guard.into(), format!("choose_{flag}"));
        }
        for ((owner, patterns, _), flag) in &self.residuals {
            if *owner != j
                || (checkout
                    && !patterns.iter().any(|p| {
                        !artifact_path::is_excluded(p) && artifact_path::is_within(p, "/workspace")
                    }))
            {
                continue;
            }
            let input = format!("choose_{flag}");
            self.ts.input(&input, "boolean");
            self.ts.update(flag, guard.into(), input);
        }
    }

    // 未知メンバーを復元側から逆引きする場合の候補．共有物の実際の選択は
    // これまでどおりSMV上で時刻・scope・version・存在を使って判定する．
    fn cache_demand_layouts(&self) -> BTreeSet<(usize, usize, String, String)> {
        let mut layouts = BTreeSet::new();
        if !self.restrictions.match_cache_demands {
            return layouts;
        }
        for (j, job) in self.input.jobs.iter().enumerate() {
            for (s, step) in job.steps.iter().enumerate() {
                for op in &step.operations {
                    if matches!(
                        op,
                        Operation::Cache {
                            restore: true,
                            lookup: false,
                            ..
                        }
                    ) {
                        for (id, layout) in self.relay_sources(j, s, op) {
                            layouts.insert((j, s, id, layout));
                        }
                    }
                }
            }
        }
        layouts
    }

    // 静的に分かる復元元と配置先だけを列挙する．実際の存在，選択，権限，
    // 成否はここでは確定しない．値を変更するのは従来の restore_at だけ．
    fn relay_sources(&self, j: usize, s: usize, op: &Operation) -> BTreeSet<(String, String)> {
        let mut sources = BTreeSet::new();
        match op {
            Operation::Download {
                name,
                path,
                upstream,
                authenticated,
                source_run,
                collection,
                merge_multiple,
                nested_single,
                ..
            } => {
                let runs = self.download_source(
                    self.input.jobs[j].run,
                    *upstream,
                    source_run.as_deref(),
                    *authenticated,
                );
                let candidates = match collection {
                    Some(selector) => self.collection_candidates(j, s, selector, &runs),
                    None => self.artifact_candidates(j, s, name, &runs),
                };
                let nested = *nested_single
                    || (collection.is_some() && !merge_multiple && candidates.len() > 1);
                for (_, obj, _) in candidates {
                    if nested {
                        sources.insert((obj.id.clone(), artifact_path::join(path, &obj.name)));
                    }
                    if !nested_single {
                        sources.insert((obj.id, path.clone()));
                    }
                }
            }
            Operation::Cache {
                key,
                path,
                restore_keys,
                restore: true,
                lookup: false,
                ..
            } => {
                for (key, _) in self.save_selectors(j, s, key) {
                    for (obj, _, _, _) in self.cache_candidates(j, s, path, &key, restore_keys, "")
                    {
                        let layout = if obj.initial { obj.path } else { path.clone() };
                        sources.insert((obj.id, layout));
                    }
                }
            }
            _ => {}
        }
        sources
    }

    /// 取得先と重なる領域を再保存する時，末端で初めて現れた相対名を上流まで戻す．
    /// ファイルの状態変数を宣言するだけで，存在や受信の成立は仮定しない．
    /// 一回の実行で各宣言を通るのは高々一度．根がずれる循環でも保存物数までで停止する．
    fn relay_demands(
        &self,
        regular: &BTreeSet<(usize, String)>,
        edges: &BTreeMap<String, BTreeSet<(usize, String)>>,
        forwarded: &[BTreeSet<String>],
    ) -> BTreeSet<(usize, String)> {
        let indices: BTreeMap<_, _> = self
            .objects
            .iter()
            .enumerate()
            .map(|(i, o)| (o.id.as_str(), i))
            .collect();
        let mut incoming: BTreeMap<usize, BTreeSet<(usize, &str)>> = BTreeMap::new();
        for (name, targets) in edges {
            let from = indices[name.as_str()];
            for (to, layout) in targets {
                let dst = &self.objects[*to];
                // 既に復元した通常ファイルを単独で再保存するなら，検索ルートは
                // ディレクトリではない．末端の basename をさらに連結しない．
                if !forwarded[*to].contains(&dst.path)
                    && !regular.contains(&(dst.job.unwrap(), dst.path.clone()))
                {
                    incoming.entry(*to).or_default().insert((from, layout));
                }
            }
        }
        let mut needed = BTreeSet::new();
        if incoming.is_empty() || regular.is_empty() {
            return needed;
        }
        let mut queue = BTreeSet::new();
        for (j, job) in self.input.jobs.iter().enumerate() {
            let paths: Vec<_> = regular.iter().filter(|(owner, _)| *owner == j).collect();
            if paths.is_empty() {
                continue;
            }
            for (s, step) in job.steps.iter().enumerate() {
                for op in &step.operations {
                    for (name, layout) in self.relay_sources(j, s, op) {
                        let id = indices[name.as_str()];
                        if !incoming.contains_key(&id) {
                            continue;
                        }
                        for (_, p) in &paths {
                            if p != &layout && artifact_path::is_within(p, &layout) {
                                queue.insert((1usize, id, artifact_path::relative_to(p, &layout)));
                            }
                        }
                    }
                }
            }
        }
        let mut seen = BTreeSet::new();
        // 短い経路から処理する．同じ保存物・相対名の長い経路は探索済みになる．
        while let Some((depth, id, relative)) = queue.pop_first() {
            if depth >= self.objects.len() || !seen.insert((id, relative.clone())) {
                continue;
            }
            let Some(parents) = incoming.get(&id) else {
                continue;
            };
            let dst = &self.objects[id];
            let path = artifact_path::join(&dst.path, &relative);
            if !Self::selects_file(dst, &path) {
                continue;
            }
            for &(parent, layout) in parents {
                // 例：box に取得し box/sub を再保存した場合，item は元の sub/item．
                if path == layout || !artifact_path::is_within(&path, layout) {
                    continue;
                }
                let earlier = artifact_path::relative_to(&path, layout);
                let src = &self.objects[parent];
                let Some(owner) = src.job else { continue };
                if src.merge.is_some()
                    || forwarded[parent].contains(&src.path)
                    || regular.contains(&(owner, src.path.clone()))
                    || !Self::selects_file(src, &artifact_path::join(&src.path, &earlier))
                {
                    continue;
                }
                needed.insert((dst.job.unwrap(), path.clone()));
                queue.insert((depth + 1, parent, earlier));
            }
        }
        needed
    }

    fn relay_edges(&self) -> BTreeMap<String, BTreeSet<(usize, String)>> {
        let mut edges: BTreeMap<String, BTreeSet<(usize, String)>> = BTreeMap::new();
        for (j, job) in self.input.jobs.iter().enumerate() {
            let saves: Vec<_> = self
                .objects
                .iter()
                .enumerate()
                .filter(|(_, o)| o.job == Some(j) && o.merge.is_none())
                .collect();
            for (s, step) in job.steps.iter().enumerate() {
                let later: Vec<_> = saves
                    .iter()
                    .filter(|(_, o)| o.post || o.step > Some(s))
                    .collect();
                if later.is_empty() {
                    continue;
                }
                for op in &step.operations {
                    for (src, layout) in self.relay_sources(j, s, op) {
                        for &&(index, dst) in &later {
                            if src != dst.id
                                && (artifact_path::is_within(&dst.path, &layout)
                                    || artifact_path::is_within(&layout, &dst.path))
                            {
                                edges
                                    .entry(src.clone())
                                    .or_default()
                                    .insert((index, layout.clone()));
                            }
                        }
                    }
                }
            }
        }
        edges
    }

    /// 復元した後に再保存する file は，Shell からの参照がなくても観測対象になる．
    /// 保存物ごとに具体的な workspace path を集め，job の宣言順に依存せず中継する．
    fn relay_files(
        &mut self,
        regular: &mut BTreeSet<(usize, String)>,
        observed: &mut BTreeSet<(usize, String)>,
    ) -> Vec<BTreeSet<String>> {
        let edges = self.relay_edges();
        if edges.is_empty() {
            return vec![BTreeSet::new(); self.objects.len()];
        }
        // まず，既に名前の分かっているファイルだけで配置を求める．
        // 読取り側から追加の名前が必要になった場合だけ，再度伝搬する．
        let mut added = self.forward_relays(regular, &edges);
        let demands = self.relay_demands(regular, &edges, &added);
        if !demands.is_empty() {
            for (owner, path) in demands {
                self.file(owner, &path);
                observed.insert((owner, path.clone()));
                regular.insert((owner, path));
            }
            added = self.forward_relays(regular, &edges);
        }
        for (i, paths) in added.iter().enumerate() {
            for path in paths {
                self.file(self.objects[i].job.unwrap(), path);
            }
        }
        added
    }

    fn forward_relays(
        &self,
        regular: &BTreeSet<(usize, String)>,
        edges: &BTreeMap<String, BTreeSet<(usize, String)>>,
    ) -> Vec<BTreeSet<String>> {
        let mut pending = BTreeSet::new();
        for member in &self.members {
            if member.initial {
                pending.insert((member.object.clone(), member.relative_path.clone()));
            }
        }
        for obj in &self.objects {
            if obj.initial || !edges.contains_key(&obj.id) || obj.merge.is_some() {
                continue;
            }
            for (path, _) in self.object_files(obj) {
                if regular.contains(&(obj.job.unwrap(), path.clone())) {
                    pending.insert((obj.id.clone(), Self::member_name(obj, &path)));
                }
            }
        }
        self.propagate_paths(pending, regular, edges)
    }

    fn propagate_paths(
        &self,
        mut pending: BTreeSet<(String, String)>,
        regular: &BTreeSet<(usize, String)>,
        edges: &BTreeMap<String, BTreeSet<(usize, String)>>,
    ) -> Vec<BTreeSet<String>> {
        let mut added = vec![BTreeSet::new(); self.objects.len()];
        // 各宣言の保存は高々一度．循環する静的候補でも，同じ保存を繰り返して
        // 無限に深い相対パスを作らない．不透明処理用の自由な存在選択も追加しない．
        for _ in 0..self.objects.len() {
            if pending.is_empty() {
                break;
            }
            for (src, relative) in std::mem::take(&mut pending) {
                let Some(targets) = edges.get(&src) else {
                    continue;
                };
                for (i, layout) in targets {
                    let dst = &self.objects[*i];
                    let path = artifact_path::join(layout, &relative);
                    let owner = dst.job.unwrap();
                    if !artifact_path::is_within(&path, &dst.path)
                        || !Self::selects_file(dst, &path)
                        || regular.contains(&(owner, path.clone()))
                        || !added[*i].insert(path.clone())
                    {
                        continue;
                    }
                    pending.insert((dst.id.clone(), Self::member_name(dst, &path)));
                }
            }
        }
        added
    }

    /// 追加の型仮説がある場合も，中継するメンバーを宛先の観測オプションに依存させない．
    /// 候補の名前だけを前向きに伝え，再保存時の存在と由来はその時点のfileから取る．
    pub(super) fn relay_upload_kinds(&mut self, excluded: &BTreeSet<String>) {
        if self.upload_kind_conditions.is_empty() {
            return;
        }
        let mut edges = self.relay_edges();
        for targets in edges.values_mut() {
            targets.retain(|(i, _)| {
                let target = &self.objects[*i];
                !excluded.contains(&target.id)
                    && !self.upload_kind_conditions.contains_key(&target.id)
            });
        }
        let pending = self
            .members
            .iter()
            .filter(|m| self.upload_kind_conditions.contains_key(&m.object))
            .map(|m| (m.object.clone(), m.relative_path.clone()))
            .collect();
        let forwarded = self.propagate_paths(pending, &BTreeSet::new(), &edges);
        for (i, paths) in forwarded.into_iter().enumerate() {
            if paths.is_empty() {
                continue;
            }
            let obj = self.objects[i].clone();
            let owner = obj.job.unwrap();
            for path in paths {
                let relative = Self::member_name(&obj, &path);
                if self
                    .members
                    .iter()
                    .any(|m| m.object == obj.id && m.relative_path == relative)
                {
                    continue;
                }
                let file = self.file(owner, &path);
                self.add_shape_member(&obj.id, &relative, file);
                let source = &self.input.jobs[owner].steps[obj.step.unwrap()]
                    .source
                    .clone();
                self.input.diagnostic(
                    "upload-kind-relay",
                    source,
                    "型を仮定した受信から再保存先の候補名を追加．同一の由来かは別途検査する",
                );
            }
        }
    }

    fn member_name(obj: &SharedObject, path: &str) -> String {
        if path == obj.path && !obj.cache {
            Path::new(path)
                .file_name()
                .unwrap()
                .to_string_lossy()
                .into_owned()
        } else {
            artifact_path::relative_to(path, &obj.path)
        }
    }

    /// 具体的な別ファイルだけがある領域で，明示された観測名を追跡する．
    /// 観測名は保存内容の仮定ではない．通常のfileと同じ初期値・更新式を使う．
    fn observe_closed_member(
        &mut self,
        obj: &SharedObject,
        owner: usize,
        target: &str,
        members: &mut Vec<(String, Option<String>)>,
    ) {
        let Some((object, name)) = target.split_once(':') else {
            return;
        };
        if object != obj.id
            || members.is_empty()
            || obj.patterns.len() != 1
            || obj.patterns[0].strip_suffix('/') != Some(obj.path.as_str())
            || artifact_path::has_wildcard(&obj.path)
            || obj.path.contains('$')
            || self.restrictions.saturation
            || !self.restrictions.artifact_assumptions.is_empty()
            || members.iter().any(|(other, _)| {
                artifact_path::is_within(other, name) || artifact_path::is_within(name, other)
            })
        {
            return;
        }
        let path = artifact_path::join(&obj.path, name);
        if !Self::selects_file(obj, &path) || self.files.contains_key(&(owner, path.clone())) {
            return;
        }
        let Some(step) = obj.step else { return };
        let job = &self.input.jobs[owner];
        let before = if obj.post { job.steps.len() } else { step };
        if job.steps[..before]
            .iter()
            .flat_map(|s| &s.operations)
            .any(|op| {
                !matches!(
                    op,
                    Operation::NoEffect
                        | Operation::Program { .. }
                        | Operation::Write { .. }
                        | Operation::Read { .. }
                        | Operation::Remove { .. }
                        | Operation::Copy { .. }
                        | Operation::Upload { .. }
                        | Operation::Cache { restore: false, .. }
                )
            })
        {
            return;
        }
        let source = job.steps[step].source.clone();
        let file = self.file(owner, &path);
        members.push((name.to_owned(), Some(file)));
        self.input.diagnostic("observed-member-path",&source,
            "明示された観測名を保存元のファイルとして追跡．初期値は不存在で，書込みや保存成功は仮定しない");
    }

    pub(super) fn prepare_members(&mut self, observed_pair: Option<&str>) -> Result<(), String> {
        let mut regular = BTreeSet::new();
        // 静的なfile操作で参照するpathはregular fileとして追跡する．
        for (j, job) in self.input.jobs.iter().enumerate() {
            for step in &job.steps {
                for op in &step.operations {
                    match op {
                        Operation::FileCandidate { path, role } if role == "writer" => {
                            regular.insert((j, path.clone()));
                        }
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
        // 外部から明示された通常ファイルだけを順方向の名前伝搬へ加える．
        self.declare_file_roots(&mut regular)?;
        // 観測用に追加する保存元パスを後続の復元要求に再投入しない．
        let mut observed: BTreeSet<_> = self.files.keys().cloned().collect();
        let relays = self.relay_files(&mut regular, &mut observed);
        let cache_layouts = self.cache_demand_layouts();
        let mut residuals = Vec::new();
        for (obj, relayed) in self.objects.clone().into_iter().zip(relays) {
            // 初期 remote Cache 在庫の member は入力在庫から直接登録する（inventory.rs）。
            // ここでは既知file在庫と未知regionから member を導くので、対象にしない。
            if obj.initial {
                continue;
            }
            // merge サブAction の合成 object は候補の member から在庫を決める
            // （[`Self::prepare_merge_members`]）。workspace の検索 root は持たない。
            if obj.merge.is_some() {
                continue;
            }
            let owner = obj.job.expect("宣言 object は job を持つ");
            self.diagnose_search_parents(owner, &obj);
            let mut members = Vec::new();
            // 検索 root 自身が既知 file で，pattern も root を選ぶ場合だけ単一 member とする．
            // Cache は領域全体を 1 つの member（relative が空）とし，Artifact の単一 file 指定は
            // basename を入れる（search.ts が単一 file の root を親 directory にする規則）．
            // 明示的な末尾 ** は root 自身にも一致する。除外と再包含の順序も保存時と合わせる。
            let root_match = Self::file_selection(&obj, &obj.path);
            let selects_root = root_match.unwrap_or(true);
            let known =
                |path: &String| regular.contains(&(owner, path.clone())) || relayed.contains(path);
            if selects_root && known(&obj.path) {
                if self.restrictions.trace_member_receipts && self.explicit_cache_file(owner, &obj)
                {
                    self.cache_file_roots.insert(obj.id.clone());
                }
                members.push((
                    Self::member_name(&obj, &obj.path),
                    Some(self.files[&(owner, obj.path.clone())].clone()),
                ));
            } else {
                for (path, symbol) in self.object_files(&obj) {
                    if path != obj.path && known(&path) {
                        members.push((Self::member_name(&obj, &path), Some(symbol)));
                    }
                }
            }
            let unresolved = self.unresolved_update_before(owner, &obj);
            if obj.cache && unresolved {
                self.prepare_cache_residual(owner, &obj, &regular);
            }
            let unknown_region = !known(&obj.path) && unresolved;
            if !unresolved
                && !known(&obj.path)
                && let Some(target) = observed_pair
            {
                self.observe_closed_member(&obj, owner, target, &mut members);
            }
            if members.is_empty() || unknown_region {
                // 未知プログラムが作るregionについて，観測する各memberを復元先から列挙する．
                let mut names = BTreeSet::new();
                // 観測名は未知の子の候補だけに加える．既知fileに子を作らず，
                // 以降の除外・隠し・書込みの各条件をYAML中の参照と共有する．
                // 単一パスの型を分岐する分析では，観測のためだけに子を作ると
                // 通常ファイルの仮説が消える．型付きの登録を優先する．
                let branch_root = obj.patterns.as_slice() == std::slice::from_ref(&obj.path)
                    && !artifact_path::has_wildcard(&obj.path)
                    && if obj.cache {
                        self.restrictions.branch_cache_kind
                    } else {
                        self.restrictions.branch_upload_kind
                    };
                if unknown_region && !branch_root {
                    for value in &self.restrictions.observe_members {
                        if let Some((object, name)) = value.split_once(':')
                            && object == obj.id
                        {
                            names.insert(name.to_owned());
                        }
                    }
                }
                for (j, job) in self.input.jobs.iter().enumerate() {
                    for (si, step) in job.steps.iter().enumerate() {
                        for op in &step.operations {
                            // v4の集合取得は常に，v5以降（既定 merge-multiple: false）は2件以上のときだけ
                            // destination/<artifact名>/ へ展開する。member 名は両配置から導き、
                            // 効果側だけ変えて snapshot の配置を置き去りにしない。
                            // merge-multiple: true は常に destination 直下（download-artifact.ts
                            // L189-195）なので、名前別 dir を member の来源にしない（次の arm に落ちる）。
                            let destinations: Vec<String> = match op {
                                // 候補名はこの object を取得し得る Download だけから立てる（レビュー P1-2）。
                                // 取得し得るかの判定は取得側の選択規則を鏡写しにした `download_may_select`
                                // （別名固定名・動的名・pattern・IDs を取得側とそろえる。第3回レビュー P1）。
                                Operation::Download {
                                    path,
                                    collection: Some(_),
                                    merge_multiple: false,
                                    nested_single,
                                    ..
                                } if !obj.cache && self.download_may_select(j, si, op, &obj) => {
                                    let nested = artifact_path::join(path, &obj.name);
                                    if *nested_single {
                                        vec![nested]
                                    } else {
                                        vec![path.clone(), nested]
                                    }
                                }
                                Operation::Download { path, .. }
                                    if !obj.cache && self.download_may_select(j, si, op, &obj) =>
                                {
                                    vec![path.clone()]
                                }
                                Operation::Cache {
                                    path,
                                    restore: true,
                                    lookup,
                                    key,
                                    save,
                                    ..
                                } if obj.cache
                                    && (!self.restrictions.match_cache_demands
                                        || (!lookup
                                            && (
                                                // 動的取得キーの値域は保存側のliteral列挙より広い．
                                                // 候補を取りこぼさないよう，この場合は従来の候補を保つ．
                                                (!save
                                                    && crate::expression::step_output_template(key)
                                                        .is_some())
                                                    || cache_layouts.contains(&(
                                                        j,
                                                        si,
                                                        obj.id.clone(),
                                                        path.clone(),
                                                    ))
                                            ))) =>
                                {
                                    vec![path.clone()]
                                }
                                _ => Vec::new(),
                            };
                            for destination in &destinations {
                                for (owner, path) in &observed {
                                    if *owner != j || !artifact_path::is_within(path, destination) {
                                        continue;
                                    }
                                    if path == destination.as_str() {
                                        if obj.cache {
                                            names.insert(String::new());
                                        }
                                    } else {
                                        names.insert(artifact_path::relative_to(path, destination));
                                    }
                                }
                            }
                        }
                    }
                }
                for name in names {
                    if members.iter().any(|(existing, _)| existing == &name) {
                        continue;
                    }
                    // 未知領域の candidate 名も pattern で絞り，除外指定を無視しない．
                    let candidate = artifact_path::join(&obj.path, &name);
                    if !Self::selects_file(&obj, &candidate) {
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
            if !obj.cache && unresolved && members.is_empty() {
                // 列挙外の子の存在から復元先の具体名は導けない．
                if let Some(step) = obj.step {
                    let source = self.input.jobs[owner].steps[step].source.clone();
                    let message = if self.assumes_input(owner, step)
                        && self.restrictions.trace_pr_placement
                            == Some(super::PrPlacement::Boundary)
                    {
                        "具体名の候補がなく個別ファイルの復元は未確定．入力仮定を適用できる領域の受信候補は run_pair.assumed_artifact_regions に示す．保存・復元の成功は仮定しない"
                    } else {
                        "Checkout または解析不能な処理が pattern 配下へ member を書き得るが，具体名を指す member 候補が無い。保存の可能性は unknown で，不達の証明ではない"
                    };
                    self.input
                        .diagnostic("artifact-region-unexpressed", &source, message);
                }
            }
            if !obj.cache
                && unresolved
                && !known(&obj.path)
                && obj.step.is_some_and(|s| self.assumes_input(owner, s))
            {
                self.prepare_filtered_inputs(owner, &obj);
            }
            for (relative, source_file) in members {
                let prefix = format!("{}_member_{}", obj.id, atom(&relative));
                let presence = format!("{prefix}_present");
                let origin = format!("{prefix}_untrusted");
                self.ts.boolean(&presence, false, &obj.id);
                self.ts.boolean(&origin, false, &obj.id);
                // 未知 member は保存元の workspace path（検索 root と member 相対名の連結）を
                // 既知 file と同じ `file()` registry に登録し、存在・内容・digest・由来を
                // job/path 単位で共有する状態変数を結ぶ。登録だけなら Checkout/Opaque/既知書込みの
                // 更新経路は追跡 file と完全に同一で、member 側の配線（save_members /
                // snapshot_contents / save_present）がこの状態を読む。
                let ws_file = if source_file.is_none() && unresolved && !relative.is_empty() {
                    Some(self.file(owner, &artifact_path::join(&obj.path, &relative)))
                } else {
                    None
                };
                self.members.push(MemberSnapshot {
                    object: obj.id.clone(),
                    relative_path: relative,
                    presence,
                    origin,
                    source_file,
                    ws_file,
                    initial: false,
                    contents: Vec::new(),
                });
            }
            if !obj.cache && unresolved && root_match != Some(true) {
                residuals.push((owner, obj));
            }
        }
        // 後の保存で逆引きした名前も，全ての保存で未列挙の代表から外す．
        // 復元先の通常ファイル名から逆引きした名前も，追加の子の親にはできない．
        let mapped: BTreeSet<_> = self
            .members
            .iter()
            .filter_map(|m| m.ws_file.as_ref())
            .collect();
        regular.extend(
            self.files
                .iter()
                .filter(|(_, symbol)| mapped.contains(*symbol))
                .map(|(k, _)| k.clone()),
        );
        for (owner, obj) in residuals {
            for workspace in [true, false] {
                self.prepare_residual(owner, &obj, &regular, workspace);
            }
        }
        // 復元先からの逆引きで新たに判明した子との矛盾も見落とさない．
        self.check_file_roots()
    }

    /// `actions/upload-artifact/merge` の合成 object について、候補から member 在庫と配置可否を決める。
    /// 公式は候補を一時 dir へ展開し、その中身をそのまま 1 つの artifact に再保存する
    /// （`src/merge/merge-artifacts.ts` L43-49・L65-75）。`separate-directories: true` は
    /// `tmpDir/<artifact名>/`、false は `tmpDir` 直下へ展開し、再保存時の検索 root は tmpDir
    /// （`src/shared/search.ts` L154-157）なので、合成後の archive entry 名は候補の member 相対パスに
    /// 候補名を足すか、そのままになる。候補同士が同じ名前に重なると、後着は並列完了順で決まる
    /// （`merge-artifacts.ts` L43-54）ので、勝者を作らず診断だけ立てる。
    pub(super) fn prepare_merge_members(&mut self) {
        let targets: Vec<SharedObject> = self
            .objects
            .iter()
            .filter(|obj| obj.merge.is_some())
            .cloned()
            .collect();
        for obj in targets {
            let spec = obj.merge.clone().expect("merge object は MergeSpec を持つ");
            let j = obj.job.expect("宣言 object は job を持つ");
            let s = obj.step.expect("宣言 object は step を持つ");
            let r = self.input.jobs[j].run;
            let selector = ArtifactCollection::Pattern {
                pattern: spec.pattern.clone(),
            };
            // listArtifacts は再保存より前に走る（merge-artifacts.ts L23-25 → L70-75）ので、この step
            // 自身が宣言した合成 object は候補になり得ない。素のまま入れると合成先名が pattern に
            // 当たったとき自分で自分を候補にしてしまう。
            let candidates: Vec<(usize, SharedObject, Option<String>)> = self
                .collection_candidates(j, s, &selector, &[(r, None)])
                .into_iter()
                .filter(|(_, cand, _)| !(cand.job == Some(j) && cand.step == Some(s)))
                .collect();
            let mut plan = MergePlan {
                candidates: candidates
                    .iter()
                    .map(|(_, cand, _)| cand.id.clone())
                    .collect(),
                ambiguous_names: Vec::new(),
                members: Vec::new(),
                blocker: None,
                reusability: String::new(),
            };
            // listArtifacts({latest: true}) は name 別1件なので、モデル上の同名 object が2件候補に
            // なると、どちらが候補として残るか（＝どの member が合成物に入るか）が実行時の採番順に
            // 依存する。静的に決められないので合成物を作らない。
            let mut counts: BTreeMap<&str, usize> = BTreeMap::new();
            for (_, cand, _) in &candidates {
                *counts.entry(cand.name.as_str()).or_default() += 1;
            }
            plan.ambiguous_names = counts
                .into_iter()
                .filter(|(_, count)| *count > 1)
                .map(|(name, _)| name.to_owned())
                .collect();
            if let Some(name) = plan.ambiguous_names.first() {
                plan.blocker = Some(MergeBlocker::Unverifiable(format!(
                    "候補に同じ artifact 名 {name} が2件以上あり、listArtifacts({{latest: true}}) がどれを残すか静的に決まらない"
                )));
            }
            struct Placed {
                /// 合成 object での member 名（一時展開後の相対パス）。
                relative: String,
                /// 由来となる候補 object の id。
                source_object: String,
                /// 候補の artifact 名。
                source_name: String,
                /// 由来となる候補 member の presence 記号。
                source_presence: String,
                /// 由来となる候補 member の由来記号。
                source_origin: String,
                /// 候補 member が既知 file 由来（内容を決められる）か。
                known: bool,
            }
            let mut placed: Vec<Placed> = Vec::new();
            for (_, cand, _) in &candidates {
                let known: Vec<(String, String, String, bool)> = self
                    .members
                    .iter()
                    .filter(|member| member.object == cand.id && !member.initial)
                    .map(|member| {
                        (
                            member.relative_path.clone(),
                            member.presence.clone(),
                            member.origin.clone(),
                            member.source_file.is_some(),
                        )
                    })
                    .collect();
                if known.is_empty() {
                    super::raise_blocker(&mut plan.blocker, {
                        MergeBlocker::Unverifiable(format!(
                            "候補 {} の内容を列挙できない（既知 member が無い）ため、合成物の member も展開後 file 件数も決められない",
                            cand.name
                        ))
                    });
                }
                for (relative, presence, origin, is_known) in known {
                    let relative = if spec.separate_directories {
                        artifact_path::join(&cand.name, &relative)
                    } else {
                        relative
                    };
                    placed.push(Placed {
                        relative,
                        source_object: cand.id.clone(),
                        source_name: cand.name.clone(),
                        source_presence: presence,
                        source_origin: origin,
                        known: is_known,
                    });
                }
            }
            // include-hidden-files: false は glob の既定で dot 成分を持つ file を拾わない
            // （`merge-artifacts.ts` L65-68 → `search.ts` L82-90）。
            if !spec.include_hidden_files {
                placed.retain(|item| !item.relative.split('/').any(|part| part.starts_with('.')));
            }
            for (i, item) in placed.iter().enumerate() {
                if !item.known {
                    super::raise_blocker(&mut plan.blocker, {
                        MergeBlocker::Unverifiable(format!(
                            "候補 {} の member {} は未知 region 由来のため、他の候補と重ならないことも、展開後 file が 0 件でないことも証明できない",
                            item.source_name, item.relative
                        ))
                    });
                    continue;
                }
                for other in placed.iter().skip(i + 1) {
                    if other.source_object == item.source_object || !other.known {
                        continue;
                    }
                    // 同じ regular file 名は上書き（公式は既存 file へ createWriteStream を開く）。
                    // dir と file が逆になる祖先・子孫（`a` と `a/b.txt`）だけが同時に置けない名前。
                    // `ab` は `a` の子ではないので string prefix でなく成分単位で比べる。
                    match super::member_overlap(&item.relative, &other.relative) {
                        Some(super::MemberOverlap::DirectoryToFile) => super::raise_blocker(
                            &mut plan.blocker,
                            MergeBlocker::Collision(format!(
                                "既知の member {} と {} が候補 {} と {} で、dir と file が逆になる祖先・子孫として重なる",
                                item.relative, other.relative, item.source_name, other.source_name
                            )),
                        ),
                        Some(super::MemberOverlap::SameName) => super::raise_blocker(
                            &mut plan.blocker,
                            MergeBlocker::Overwrite(format!(
                                "既知の member {} と {} が候補 {} と {} で同じ regular file 名に重なる。\
                                 公式は unzip-stream の Extract._processEntry（dist/merge/index.js \
                                 L68899-68941）で既存 regular file へ fs.createWriteStream を開くので、\
                                 これは上書きであり必ず失敗する条件にはならない。勝者と内容は並列完了順で\
                                 決まるため SMV の case 順（候補の登録順）を勝者にしない",
                                item.relative, other.relative, item.source_name, other.source_name
                            )),
                        ),
                        None => {}
                    }
                }
            }
            if plan.blocker.is_none() {
                let mut declared: BTreeSet<String> = BTreeSet::new();
                for item in &placed {
                    if !item.known || !declared.insert(item.relative.clone()) {
                        continue;
                    }
                    let prefix = format!("{}_member_{}", obj.id, atom(&item.relative));
                    let presence = format!("{prefix}_present");
                    let origin = format!("{prefix}_untrusted");
                    self.ts.boolean(&presence, false, &obj.id);
                    self.ts.boolean(&origin, false, &obj.id);
                    self.members.push(MemberSnapshot {
                        object: obj.id.clone(),
                        relative_path: item.relative.clone(),
                        presence: presence.clone(),
                        origin: origin.clone(),
                        // 合成 member の内容は候補 member の snapshot を書き写す（file 経由ではない）。
                        source_file: None,
                        ws_file: None,
                        initial: false,
                        contents: Vec::new(),
                    });
                    plan.members.push(MergeMember {
                        presence: presence.clone(),
                        origin: origin.clone(),
                        source_object: item.source_object.clone(),
                        source_presence: item.source_presence.clone(),
                        source_origin: item.source_origin.clone(),
                    });
                }
            }
            // 候補の中身が列挙できていて、残った member が 0 件なら、公式は listArtifacts の候補 0 件
            // とは別に uploadArtifact 内で失敗する（artifact631/ul.js L42-48 の
            // getUploadZipSpecification(...).length === 0）。
            if !candidates.is_empty() && plan.blocker.is_none() && placed.is_empty() {
                super::raise_blocker(&mut plan.blocker, MergeBlocker::NoFiles);
            }
            // 隠し file を除外後に残る member が「実際に再保存対象の file を持つか」は、静的な
            // 宣言の非空では決まらない。宣言済み member でも source_presence が現在の状態で
            // FALSE のことがある（`ul.js` L42-48 は実ファイル仕様が 0 件なら FilesNotFoundError）。
            // よって、残る既知 member ごとに「候補 object が存在し、且つその member の presence が
            // 現在の状態で成立」の論理和を再保存対象がある条件として立てる。
            // 未知 region 由来の member が残るときは列挙が閉じないので、空だと断定しない
            // （条件を足さず、Unverifiable の自由入力に成否を預ける）。
            let enumeration_closed = placed.iter().all(|item| item.known);
            let resaved_files = if enumeration_closed {
                or(placed
                    .iter()
                    .map(|item| and([item.source_object.clone(), item.source_presence.clone()])))
            } else {
                "TRUE".into()
            };
            // 「そのまま再保存できるか」を1つの条件式にまとめる。step 成否、合成 object、member、
            // artifact-id、delete-merged の削除はすべてこの式を共有する。
            let reusability = match &plan.blocker {
                None => resaved_files,
                // 列挙不能は成否を決めない。公式は file 0 件で失敗し、1件以上なら成功する可能性が
                // 残るので、両値を取り得る自由入力を立てる（unknown を成功扱いしない）。
                // 未知 member が残るときは列挙が閉じないので resaved_files は TRUE。
                Some(MergeBlocker::Unverifiable(_)) => {
                    let choice = format!("merge_reusable_j{j}_s{s}");
                    self.ts.input(&choice, "boolean");
                    choice
                }
                // 同名 file の上書きは成否を決めない（勝者・内容が並列完了順）。ただし再保存対象が
                // 現状態で存在することまでは公式の条件なので、両方の論理積として立てる。
                Some(MergeBlocker::Overwrite(_)) => {
                    let choice = format!("merge_reusable_j{j}_s{s}");
                    self.ts.input(&choice, "boolean");
                    and([choice, resaved_files])
                }
                Some(_) => "FALSE".into(),
            };
            plan.reusability = reusability;
            self.merge_plans.insert(obj.id.clone(), plan);
        }
    }

    pub(super) fn save_members(&mut self, object: &str, guard: &str, region_origin: &str) {
        for member in self.members.clone().iter().filter(|m| m.object == object) {
            let owner_obj = self
                .objects
                .iter()
                .find(|o| o.id == object)
                .expect("save 対象 object は登録済み");
            let owner = owner_obj.job.expect("save 対象の object は job を持つ");
            let (present, origin) =
                if let Some(file) = member.source_file.as_ref().or(member.ws_file.as_ref()) {
                    (
                        file.clone(),
                        or([format!("{file}_untrusted"), self.influence(owner)]),
                    )
                } else if owner_obj.cache {
                    // 空相対名はファイル領域の集約値．空ディレクトリしか
                    // 格納されない場合はファイルの存在を立てない．
                    // 具体名で生成機会があるものは上の ws_file 分岐で扱う．
                    let aggregate = if !member.relative_path.is_empty() {
                        "FALSE".into()
                    } else if self.selected_directories(owner, owner_obj).next().is_some() {
                        or(self.file_candidates(owner, owner_obj))
                    } else {
                        "TRUE".into()
                    };
                    (aggregate, region_origin.into())
                } else if self.is_fork_member(owner_obj, &member.relative_path) {
                    // 正規の保存が成立した時だけ，保存時に一度選択し，すべての取得で共有する．
                    let run = self.input.jobs[owner].run;
                    let choice = format!("{}_fork_choice", member.presence);
                    self.ts.input(&choice, "boolean");
                    (
                        and([self.merge_event(run), format!("fork_r{run}"), choice]),
                        "TRUE".into(),
                    )
                } else {
                    ("FALSE".into(), region_origin.into())
                };
            // 単独の型仮説で加えたメンバーだけを制限する．保存元の存在をこの条件だけで作らない．
            let present = if let Some(regular) = self.upload_kind_conditions.get(object) {
                and([regular.clone(), present])
            } else {
                present
            };
            self.snapshot_contents(member, guard);
            self.ts
                .update(&member.presence, guard.into(), present.clone());
            self.ts
                .update(&member.origin, guard.into(), and([present, origin]));
        }
    }

    /// Cache 複数 path の復元値（[`Self::member_value`] の Cache 専用版）。
    /// 公式は manifest へ glob 一致 entry を並べ、tar がそこから再帰して展開する（dist L94241）。
    /// そのため archive 内の中间 directory 自体は member にならないので、exact member が無い path には
    /// 「その配下の member が存在する」と同じ存在・由来を与える（無ければ存在しない＝FALSE）。
    pub(super) fn cache_subtree_value(
        &self,
        object: &str,
        destination: &str,
        path: &str,
    ) -> (String, String) {
        // 相対名は保存側（prepare_members）と同じ relative_to の規則を使う（root=/ でも対応がずれない）。
        let relative = artifact_path::relative_to(path, destination);
        let exact: Vec<_> = self
            .members
            .iter()
            .filter(|m| m.object == object && m.relative_path == relative)
            .collect();
        let chosen: Vec<&MemberSnapshot> = if !exact.is_empty() {
            exact
        } else {
            let prefix = format!("{relative}/");
            self.members
                .iter()
                .filter(|m| m.object == object && m.relative_path.starts_with(&prefix))
                .collect()
        };
        (
            or(chosen.iter().map(|m| m.presence.clone())),
            or(chosen.iter().map(|m| m.origin.clone())),
        )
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
        let relative = artifact_path::relative_to(path, destination);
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

#[test]
fn residual_witness_outside_the_fast_sample() {
    let patterns = [
        String::from("/workspace/dist/????.txt"),
        String::from("!/workspace/dist/??!!.txt"),
    ];
    let sample = region_examples(&patterns[0], "__other_0");
    assert_eq!(
        sample
            .inspect(|s| {
                assert_eq!(artifact_path::selects(&patterns, s), Some(false));
            })
            .count(),
        512
    );
    let artifact_path::region::Decision::Witness(path) =
        artifact_path::region::decide(&patterns, false, std::iter::empty(), std::iter::empty())
    else {
        panic!("expected a residual file")
    };
    assert_eq!(artifact_path::selects(&patterns, &path), Some(true));
}
