//! 指定した別run間の配置を観測する．受信先ファイルの更新優先順位をそのまま使う．
//! 外部PR由来と権限は明示指定時のみ追加する．初期在庫と領域だけの受信は区別する．
use super::{Compiler, ObjectReceipt, ReceiptKey, SharedObject, and, or};
use crate::{
    artifact_path,
    ir::{DeniedArtifactRoute, Operation},
};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Debug, Clone, Serialize)]
pub struct RunPair {
    pub from: usize,
    pub to: usize,
    pub object_receipts: Vec<String>,
    /// objects では具体名の候補自体がない受信，詳細検査では配置履歴を作れなかった受信．
    pub without_named_member: Vec<String>,
    /// 入力仮定下で具体名を列挙できない通常Artifactの受信記号 → 保存時の非空性候補．
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub assumed_artifact_regions: BTreeMap<String, Vec<String>>,
    pub placements: Vec<RunPlacement>,
    /// 保存物の受信記号 → 同じ保存物の内容を外部PR由来として復元した履歴．
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub object_restorations: BTreeMap<String, String>,
    /// generations のときだけ追加する．各記号が参照する状態は objects と共通．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub artifact_queries: Option<super::ArtifactQueries>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub denied_artifact_route: Option<BoundArtifactRoute>,
    /// 個別の配置履歴を指定する場合だけ出す．メンバーの受信キー全体で照合済み．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub selected: Option<String>,
}

/// 規則と同一モデル上の保存・受信を対応させる．object番号は他のモデルに持ち越さない．
#[derive(Debug, Clone, Serialize)]
pub struct BoundArtifactRoute {
    pub rule: DeniedArtifactRoute,
    pub source: String,
    pub receiver: String,
    pub object: String,
    pub received: String,
    pub history: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct RunPlacement {
    pub receipt: ReceiptKey,
    pub member_receipt: String,
    pub file: String,
    pub placed: String,
    /// 配置した遷移で当該メンバーが外部PR由来だったことを記録する履歴．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pr_placed: Option<String>,
}

impl Compiler {
    pub(super) fn record_pair_update(
        &mut self,
        job: usize,
        layout: &str,
        obj: &SharedObject,
        path: &str,
        file: &str,
    ) {
        let Some([from, to]) = self.restrictions.trace_run_pair else {
            return;
        };
        if self.input.jobs[job].run != to
            || self.object_run(obj) != Some(from)
            || obj.initial
            || obj.saturation_rep
        {
            return;
        }
        let relative_path = artifact_path::relative_to(path, layout);
        let key = ReceiptKey {
            job,
            step: self.evaluating_step.expect("restore step"),
            object: obj.id.clone(),
            root_file: relative_path.is_empty(),
            relative_path,
            destination: path.into(),
            cache_kind_condition: self.cache_kind_conditions.get(&obj.id).cloned(),
        };
        if self.member_receipts.contains_key(&key) {
            self.pair_updates
                .entry(key)
                .or_default()
                .push(self.ts.updates.get(file).map_or(0, Vec::len));
        }
    }

    pub(super) fn attach_run_pair(
        &mut self,
        receipts: &[ObjectReceipt],
        lineage: Option<&super::Lineage>,
    ) -> Result<Option<RunPair>, String> {
        let Some([from, to]) = self.restrictions.trace_run_pair else {
            return Ok(None);
        };
        let artifact_only =
            self.restrictions.trace_pr_placement == Some(super::PrPlacement::Boundary);
        let sources: BTreeSet<_> = self
            .objects
            .iter()
            .filter(|o| !artifact_only || !o.cache)
            .filter(|o| !o.initial && !o.saturation_rep && self.object_run(o) == Some(from))
            .map(|o| o.id.as_str())
            .collect();
        let selected =
            |job: usize, object: &str| self.input.jobs[job].run == to && sources.contains(object);
        let objects: Vec<_> = receipts
            .iter()
            .filter(|r| selected(r.key.job, &r.key.object))
            .collect();
        if objects.is_empty() {
            if let Some(rule) = &self.restrictions.denied_artifact_route {
                // 名前不一致と未対応の受信を区別する．どちらも不達判定には使わない．
                self.denied_sites(from, to, rule)?;
            }
            if self
                .input
                .jobs
                .iter()
                .filter(|j| j.run == to)
                .flat_map(|j| &j.steps)
                .any(|s| self.unresolved_repository(&s.source))
            {
                return Err("trace-run-pair: artifact-repository 取得元が同一リポジトリか確認できません（未判定）".into());
            }
            return Err(
                "trace-run-pair: no-object-candidate 指定run間に保存物の受信候補がありません"
                    .into(),
            );
        }
        let mut placements = Vec::new();
        let mut covered = BTreeSet::new();
        let trace_pr = self.restrictions.trace_pr_placement.is_some();
        let stages = self.restrictions.trace_pr_placement == Some(super::PrPlacement::Stages);
        let mut available = BTreeSet::new();
        if trace_pr {
            self.ts.defines.insert(
                "pr_placement_context".into(),
                and([
                    format!("event_r{from} = {}", super::atom("pull_request")),
                    format!("fork_r{from}"),
                ]),
            );
        }
        if self
            .restrictions
            .trace_pr_placement
            .is_some_and(super::PrPlacement::observes_objects)
        {
            return self
                .attach_object_restorations(from, to, &objects)
                .map(Some);
        }
        for (key, r) in &self.member_receipts {
            if !selected(key.job, &key.object) {
                continue;
            }
            let missing = || {
                "trace-run-pair: placement-unexpressed 配置先の状態更新を照合できません".to_string()
            };
            let file = self
                .files
                .get(&(key.job, key.destination.clone()))
                .ok_or_else(missing)?;
            let slots = self.pair_updates.get(key).ok_or_else(missing)?;
            let updates = self.ts.updates.get(file).ok_or_else(missing)?;
            let last = slots
                .last()
                .copied()
                .filter(|&i| i < updates.len())
                .ok_or_else(missing)?;
            let updates = updates[..=last].to_vec();
            let mut members = self
                .members
                .iter()
                .filter(|m| m.object == key.object && m.relative_path == key.relative_path);
            let member = members.next().ok_or_else(missing)?;
            if members.next().is_some() {
                return Err(missing());
            }
            let placed = format!("run_pair_placed_{}", placements.len());
            let pr_placed = trace_pr.then(|| format!("{placed}_pr"));
            if stages && lineage.is_none_or(|trace| trace.via_receipt.as_ref() == Some(key)) {
                // object は上書きで消えるが，メンバーの印は残り得る．
                // 同じ状態で両方が成立することを要求し，保存段階には受信側の権限を課さない．
                available.insert(and([
                    key.object.clone(),
                    member.presence.clone(),
                    member.origin.clone(),
                ]));
            }
            // caseの先行分岐が同じ遷移で選ばれれば，後の候補は配置の証拠にならない．
            // 非該当分岐でも履歴は保持する．更新前のmember存在と型を要求する．
            self.ts.boolean(
                &placed,
                false,
                &self.input.jobs[key.job].steps[key.step].source,
            );
            if let Some(symbol) = &pr_placed {
                self.ts.boolean(
                    symbol,
                    false,
                    &self.input.jobs[key.job].steps[key.step].source,
                );
            }
            for (i, (guard, value)) in updates.iter().enumerate() {
                let evidence = slots.binary_search(&i).is_ok().then(|| {
                    let mut evidence = vec![value.clone(), member.presence.clone()];
                    evidence.extend(key.cache_kind_condition.clone());
                    and(evidence)
                });
                // 二つの独立な履歴の積では，違う遷移の受信を結ぶ恐れがある．
                // 同じcase優先順位で選ばれた更新の直前に由来を調べる．
                let history = |symbol: &str, external: bool| match &evidence {
                    None => symbol.to_owned(),
                    Some(hit) => or([
                        symbol.to_owned(),
                        if external {
                            and([
                                hit.clone(),
                                "pr_placement_context".into(),
                                member.origin.clone(),
                            ])
                        } else {
                            hit.clone()
                        },
                    ]),
                };
                self.ts
                    .update(&placed, guard.clone(), history(&placed, false));
                if let Some(symbol) = &pr_placed {
                    self.ts.update(symbol, guard.clone(), history(symbol, true));
                }
            }
            for r in &objects {
                if r.key.job == key.job
                    && r.key.step == key.step
                    && r.key.object == key.object
                    && artifact_path::join(&r.key.destination, &key.relative_path)
                        == key.destination
                {
                    covered.insert(r.received.clone());
                }
            }
            placements.push(RunPlacement {
                receipt: key.clone(),
                member_receipt: r.received.clone(),
                file: file.clone(),
                placed,
                pr_placed,
            });
        }
        if placements.is_empty() {
            return Err(
                "trace-run-pair: no-named-member 具体メンバーを持つ受信候補がありません".into(),
            );
        }
        let without_named_member: Vec<_> = objects
            .iter()
            .filter(|r| !covered.contains(&r.received))
            .map(|r| r.received.clone())
            .collect();
        if !without_named_member.is_empty() {
            self.input.diagnostic(
                "run-pair-partial",
                "model",
                "具体メンバーのない受信候補を含む．配置の不達を全体に拡張できない",
            );
        }
        self.ts.defines.insert(
            "run_pair_placement".into(),
            or(placements.iter().map(|p| p.placed.clone())),
        );
        self.ts.properties.insert(
            "no_run_pair_placement".into(),
            "AG !run_pair_placement".into(),
        );
        let selected = if let Some(trace) = lineage {
            let placed = placements
                .iter()
                .find(|p| Some(&p.receipt) == trace.via_receipt.as_ref())
                .ok_or("trace-run-pair: 選択したメンバーの受信が指定run対に属しません")?;
            self.ts.properties.insert(
                "no_run_pair_selected".into(),
                format!("AG !{}", placed.placed),
            );
            Some(placed.placed.clone())
        } else {
            None
        };
        if stages {
            if available.is_empty() {
                return Err("trace-pr-placement: 保存したメンバーを特定できません".into());
            }
            self.ts.defines.insert(
                "pr_member_available".into(),
                and(["pr_placement_context".into(), or(available)]),
            );
            for symbol in ["pr_placement_context", "pr_member_available"] {
                self.ts
                    .properties
                    .insert(format!("no_{symbol}"), format!("AG !{symbol}"));
            }
        }
        if trace_pr {
            let targets = placements
                .iter()
                .filter(|p| selected.as_ref().is_none_or(|s| s == &p.placed));
            for (symbol, scoped) in [
                ("pr_placement", false),
                ("pr_placement_contents_write", true),
            ] {
                // 権限式の入力は同一実行中に固定．別jobの権限を混ぜない．
                let terms = targets.clone().map(|p| {
                    let hit = p.pr_placed.clone().expect("PR観測を指定済み");
                    if scoped {
                        and([hit, self.privilege(p.receipt.job, "contents")])
                    } else {
                        hit
                    }
                });
                let predicate = or(terms);
                self.ts.defines.insert(symbol.into(), predicate);
                self.ts
                    .properties
                    .insert(format!("no_{symbol}"), format!("AG !{symbol}"));
            }
        }
        Ok(Some(RunPair {
            selected,
            from,
            to,
            object_receipts: objects.iter().map(|r| r.received.clone()).collect(),
            without_named_member,
            assumed_artifact_regions: BTreeMap::new(),
            object_restorations: BTreeMap::new(),
            artifact_queries: None,
            denied_artifact_route: None,
            placements,
        }))
    }
    /// 指定された2run内での終了を扱う．対象は指定した保存・受信の組または候補全体．世代の一致は
    /// 個々の復元履歴で確認済み．検査するCTL式を制約や状態変数には加えない．
    fn receipt_outcomes(
        &mut self,
        from: usize,
        to: usize,
        prefix: &str,
        available: &str,
        restored: &str,
    ) {
        let jobs = |run| {
            self.input
                .jobs
                .iter()
                .enumerate()
                .filter_map(move |(i, j)| (j.run == run).then_some(i))
        };
        let send_end = and(jobs(from).map(super::finished));
        let recv_end = and(jobs(to).map(super::finished));
        let waiting = and(jobs(to).map(|j| format!("pc_j{j} = waiting")));
        let saved = format!("{prefix}_saved");
        let sent = format!("{prefix}_sent");
        let end = format!("{prefix}_end");
        let yes = format!("{prefix}_yes");
        let no = format!("{prefix}_no");
        self.ts.defines.extend([
            (saved.clone(), and([available.into(), waiting])),
            (sent.clone(), and([saved.clone(), send_end.clone()])),
            (end.clone(), and([send_end, recv_end])),
            (yes.clone(), format!("({end} & {restored})")),
            (no.clone(), format!("({end} & !{restored})")),
        ]);
        for at in [saved, sent] {
            if self.restrictions.compare_initial_outcomes
                && self.restrictions.trace_pr_placement == Some(super::PrPlacement::Outcomes)
            {
                // 2つのEFを一つの初期状態で評価する．atに至るまでの履歴は異なってよい．
                let name = format!("no_{at}_same_initial");
                let expr = crate::smv::initial_outcome(&name).expect("known outcome checkpoint");
                self.ts.properties.insert(name, expr);
            }
            for (suffix, formula) in
                crate::smv::outcome_queries(prefix, &at, self.restrictions.classify_completions)
            {
                self.ts
                    .properties
                    .insert(format!("no_{at}{suffix}"), formula);
            }
        }
    }

    fn unresolved_repository(&self, source: &str) -> bool {
        self.input
            .diagnostics
            .iter()
            .any(|d| d.code == "artifact-repository" && d.source == source)
    }

    fn denied_sites(
        &self,
        from: usize,
        to: usize,
        rule: &DeniedArtifactRoute,
    ) -> Result<[[usize; 2]; 2], String> {
        let job = |run: usize, id: &str| -> Result<usize, String> {
            let mut matches = self
                .input
                .jobs
                .iter()
                .enumerate()
                .filter(|(_, j)| j.run == run && j.original_id == id);
            let fail =
                || format!("denied_artifact_route: run{run}の単一の通常job {id} を特定できません");
            let (i, j) = matches.next().ok_or_else(fail)?;
            if matches.next().is_some()
                || j.id != id
                || !j.matrix.is_empty()
                || !j.matrix_conditions.is_empty()
                || !j.call_gates.is_empty()
                || j.call_completion.is_some()
            {
                return Err(fail());
            }
            Ok(i)
        };
        let src = job(from, &rule.from_job)?;
        let dst = job(to, &rule.to_job)?;
        let from_step = rule.from_step.resolve(&self.input.jobs[src])?;
        let to_step = rule.to_step.resolve(&self.input.jobs[dst])?;
        let upload = &self.input.jobs[src].steps[from_step];
        let download = &self.input.jobs[dst].steps[to_step];
        if self.unresolved_repository(&download.source) {
            return Err("denied_artifact_route: artifact-repository 取得元が同一リポジトリか確認できません（未判定）".into());
        }
        if rule.name.trim().is_empty()
            || rule.name.contains("${{")
            || !matches!(upload.operations.as_slice(),[Operation::Upload{name,..}] if name==&rule.name)
            || !matches!(download.operations.as_slice(),[Operation::Download{name,collection:None,..}] if name==&rule.name)
        {
            return Err("denied_artifact_route: 保存と受信の両方で同じ固定名の通常Artifactを指定してください".into());
        }
        if let [
            Operation::Download {
                upstream: true,
                authenticated: true,
                ..
            },
        ] = download.operations.as_slice()
            && to != 0
        {
            let names: Vec<_> = self.input.workflows[to]
                .triggers
                .iter()
                .filter(|t| t.event == "workflow_run")
                .flat_map(|t| t.upstream_names.iter().map(String::as_str))
                .collect();
            if !names.is_empty() && !names.contains(&self.input.workflows[from].name.as_str()) {
                return Err(format!(
                    "denied_artifact_route: no-object-candidate workflow-run-name-mismatch: run{from} の名前 {:?} は run{to} の workflow_run.workflows {names:?} にありません．生成側と起動元を確認してください（未判定）",
                    self.input.workflows[from].name
                ));
            }
        }
        Ok([[src, from_step], [dst, to_step]])
    }

    fn bind_denied_route(
        &mut self,
        from: usize,
        to: usize,
        receipts: &[&ObjectReceipt],
        histories: &BTreeMap<String, String>,
        rule: DeniedArtifactRoute,
    ) -> Result<BoundArtifactRoute, String> {
        let [[src, from_step], [dst, to_step]] = self.denied_sites(from, to, &rule)?;
        let upload = &self.input.jobs[src].steps[from_step];
        let download = &self.input.jobs[dst].steps[to_step];
        let mut objects = self.objects.iter().filter(|o| {
            !o.initial
                && !o.cache
                && !o.saturation_rep
                && o.merge.is_none()
                && o.job == Some(src)
                && o.step == Some(from_step)
                && o.name == rule.name
        });
        let unbound = "denied_artifact_route: 指定した保存元と受信先を一意に対応付けられません";
        let obj = objects.next().ok_or(unbound)?;
        let mut candidates = receipts
            .iter()
            .filter(|r| r.key.job == dst && r.key.step == to_step && r.key.object == obj.id);
        let receipt = candidates.next().ok_or(unbound)?;
        if objects.next().is_some() || candidates.next().is_some() {
            return Err(unbound.into());
        }
        let history = histories.get(&receipt.received).ok_or(unbound)?.clone();
        let bound = BoundArtifactRoute {
            rule,
            source: upload.source.clone(),
            receiver: download.source.clone(),
            object: obj.id.clone(),
            received: receipt.received.clone(),
            history: history.clone(),
        };
        let write = self.privilege(dst, "contents");
        for (key, value) in [
            (
                "denied_artifact_available",
                and([
                    "pr_placement_context".into(),
                    obj.id.clone(),
                    format!("{}_untrusted", obj.id),
                ]),
            ),
            ("denied_artifact_restored", history.clone()),
            (
                "denied_artifact_restored_contents_write",
                and([history, write]),
            ),
        ] {
            self.ts.defines.insert(key.into(), value);
            self.ts
                .properties
                .insert(format!("no_{key}"), format!("AG !{key}"));
        }
        self.receipt_outcomes(
            from,
            to,
            "denied_outcome",
            "denied_artifact_available",
            "denied_artifact_restored",
        );
        Ok(bound)
    }

    /// P2の保存物単位の検査．ファイル名の候補や受信側の読取りを新たに仮定しない．
    fn attach_object_restorations(
        &mut self,
        from: usize,
        to: usize,
        receipts: &[&ObjectReceipt],
    ) -> Result<RunPair, String> {
        let mut available = BTreeSet::new();
        let mut histories = BTreeMap::new();
        let mut writes = Vec::new();
        let mut crossings = Vec::new();
        let mut regions = BTreeMap::new();
        let mut region_crossings = Vec::new();
        let named: BTreeSet<_> = self.members.iter().map(|m| m.object.clone()).collect();
        let mut deliveries = BTreeMap::<String, super::delivery::Delivery>::new();
        let boundary = self.restrictions.trace_pr_placement == Some(super::PrPlacement::Boundary);
        for r in receipts {
            let id = &r.key.object;
            let obj = self
                .objects
                .iter()
                .find(|o| &o.id == id)
                .ok_or("trace-run-pair: 保存物の宣言がありません")?;
            let files = if obj.cache {
                let flag = format!("{id}_has_files");
                // 保存条件を生成しない操作は初期値のまま．
                self.ts.boolean(&flag, false, id);
                flag
            } else if obj.merge.is_some() {
                // 合成の成功だけではメンバーの存在を確認できない場合がある．
                let present: Vec<_> = self
                    .members
                    .iter()
                    .filter(|m| &m.object == id)
                    .map(|m| m.presence.clone())
                    .collect();
                if present.is_empty() {
                    return Err(
                        "trace-run-pair: merge-content-unexpressed 合成物の非空性が未表現です"
                            .into(),
                    );
                }
                or(present)
            } else {
                // 通常のArtifactの存在は save_present（除外後のファイル候補）を含む．
                "TRUE".into()
            };
            let saved = and([
                "pr_placement_context".into(),
                id.clone(),
                format!("{id}_untrusted"),
                files,
            ]);
            available.insert(saved.clone());
            let history = format!("{}_pr_restored", r.received);
            self.ts.boolean(
                &history,
                false,
                &self.input.jobs[r.key.job].steps[r.key.step].source,
            );
            // 受信済みの履歴と後の保存状態をANDしない．実際の復元遷移の直前に同じobjectを確認する．
            let effects = self
                .ts
                .updates
                .get(&r.received)
                .ok_or("trace-run-pair: 保存物の受信遷移がありません")?;
            let restore = or(effects.iter().map(|(guard, _)| guard.clone()));
            self.ts.latch(&history, and([saved.clone(), restore]));
            let with_write = and([history.clone(), self.privilege(r.key.job, "contents")]);
            if boundary {
                // 権限はrunの初期値とjobの定義に依存し，このモデルの実行中に変化しない．
                // 送信元の権限を別の保存物から持ってこないように，選言を取る前に束縛する．
                let src = obj
                    .job
                    .ok_or("boundary: 生成jobのないArtifactは未判定です")?;
                let gain = and([
                    with_write.clone(),
                    crate::smv::not(&self.privilege(src, "contents")),
                ]);
                // 未列挙の子の存在と具体名を分ける．履歴は同じ世代・同じ受信遷移を再利用する．
                if !named.contains(id)
                    && self
                        .upload_presence
                        .iter()
                        .any(|u| u.assumed && u.input_empty.is_some() && u.objects.contains(id))
                    && self.unresolved_update_before(src, obj)
                {
                    let candidates = self.file_candidates(src, obj);
                    if !candidates.is_empty() {
                        regions.insert(r.received.clone(), candidates);
                        region_crossings.push(gain.clone());
                    }
                }
                if self.restrictions.classify_receipts {
                    deliveries
                        .entry(id.clone())
                        .or_insert_with(|| super::delivery::Delivery::new(saved))
                        .add(&history, &gain);
                }
                crossings.push(gain);
            }
            writes.push(with_write);
            histories.insert(r.received.clone(), history);
        }
        for (id, delivery) in deliveries {
            self.classify_delivery(from, to, &id, delivery);
        }
        self.ts
            .defines
            .insert("pr_object_available".into(), or(available));
        self.ts
            .defines
            .insert("pr_object_restored".into(), or(histories.values().cloned()));
        self.ts
            .defines
            .insert("pr_object_restored_contents_write".into(), or(writes));
        if boundary {
            if !regions.is_empty() {
                for (name, value) in [
                    (
                        "pr_unnamed_artifact_restored",
                        or(regions.keys().map(|k| histories[k].clone())),
                    ),
                    ("pr_unnamed_artifact_boundary", or(region_crossings)),
                ] {
                    self.ts.defines.insert(name.into(), value);
                    self.ts
                        .properties
                        .insert(format!("no_{name}"), format!("AG !{name}"));
                }
            }
            self.ts
                .defines
                .insert("pr_artifact_boundary".into(), or(crossings));
            self.ts.properties.insert(
                "no_pr_artifact_boundary".into(),
                "AG !pr_artifact_boundary".into(),
            );
            if self.restrictions.classify_completions {
                self.receipt_outcomes(
                    from,
                    to,
                    "boundary_outcome",
                    "pr_object_available",
                    "pr_artifact_boundary",
                );
            }
        }
        for name in [
            "pr_placement_context",
            "pr_object_available",
            "pr_object_restored",
            "pr_object_restored_contents_write",
        ] {
            self.ts
                .properties
                .insert(format!("no_{name}"), format!("AG !{name}"));
        }
        let without_named_member = receipts
            .iter()
            .filter(|r| !named.contains(r.key.object.as_str()))
            .map(|r| r.received.clone())
            .collect();
        if self.restrictions.trace_pr_placement == Some(super::PrPlacement::Outcomes) {
            self.receipt_outcomes(
                from,
                to,
                "pr_outcome",
                "pr_object_available",
                "pr_object_restored",
            );
        }
        let denied_artifact_route = self
            .restrictions
            .denied_artifact_route
            .clone()
            .map(|rule| self.bind_denied_route(from, to, receipts, &histories, rule))
            .transpose()?;
        Ok(RunPair {
            denied_artifact_route,
            from,
            to,
            object_receipts: receipts.iter().map(|r| r.received.clone()).collect(),
            without_named_member,
            assumed_artifact_regions: regions,
            artifact_queries: if self.restrictions.trace_pr_placement
                == Some(super::PrPlacement::Generations)
            {
                Some(self.artifact_queries(from, receipts, &histories)?)
            } else {
                None
            },
            object_restorations: histories,
            placements: Vec::new(),
            selected: None,
        })
    }
}
