//! 指定した別run間の配置を観測する．受信先ファイルの更新優先順位をそのまま使う．
//! 外部PR由来と権限は明示指定時のみ追加する．初期在庫と領域だけの受信は区別する．
use super::{Compiler, ObjectReceipt, ReceiptKey, SharedObject, and, or};
use crate::artifact_path;
use serde::Serialize;
use std::collections::BTreeSet;

#[derive(Debug, Clone, Serialize)]
pub struct RunPair {
    pub from: usize,
    pub to: usize,
    pub object_receipts: Vec<String>,
    pub without_named_member: Vec<String>,
    pub placements: Vec<RunPlacement>,
    /// 個別の配置履歴を指定する場合だけ出す．メンバーの受信キー全体で照合済み．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub selected: Option<String>,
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
        let sources: BTreeSet<_> = self
            .objects
            .iter()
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
            placements,
        }))
    }
}
