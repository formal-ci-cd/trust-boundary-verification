//! 本体の遷移を変えず，利用の時点で共有由来と特定メンバーの由来を照合する．
//! 二つの履歴フラグの積では別の時点，別のファイルが混ざるため，更新前の式を使う．
use super::{Compiler, Lineage, and, not, or};
use serde::Serialize;
use std::collections::BTreeSet;

#[derive(Serialize)]
pub struct ReceivedRead {
    /// use_sites の観測記号．job, step, path はそちらで参照する．
    pub site: String,
    pub shared_read: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub shared_not_read: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub member_read: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub member_not_read: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub member_privileged_untrusted_read: Option<String>,
}

#[derive(Serialize)]
pub struct ReceivedReads {
    pub member: Option<String>,
    pub expanded: bool,
    pub added: BTreeSet<(usize, String)>,
    pub missing: BTreeSet<(usize, String)>,
    pub explicit: Vec<ReceivedRead>,
    pub opaque: Vec<ReceivedRead>,
}

impl Compiler {
    pub(super) fn attach_received_reads(
        &mut self,
        trace: Option<&Lineage>,
        added: BTreeSet<(usize, String)>,
    ) -> Result<Option<ReceivedReads>, String> {
        if !self.restrictions.trace_received_reads {
            return Ok(None);
        }
        let mut study = ReceivedReads {
            member: trace.map(|l| l.source.clone()),
            expanded: self.restrictions.track_received_paths,
            added,
            missing: self
                .member_receipts
                .keys()
                .map(|k| (k.job, k.destination.clone()))
                .filter(|k| !self.files.contains_key(k))
                .collect(),
            explicit: vec![],
            opaque: vec![],
        };
        for (i, (shared, untrusted)) in std::mem::take(&mut self.explicit_inputs) {
            let site = &self.use_sites[i];
            let name = format!("received_explicit_{i}");
            self.ts.boolean(&name, false, &site.source);
            self.ts.latch(&name, shared);
            let mut row = ReceivedRead {
                site: site.symbol.clone(),
                shared_read: name,
                shared_not_read: None,
                member_read: None,
                member_not_read: None,
                member_privileged_untrusted_read: None,
            };
            if let Some(l) = trace {
                let tag = &l.reads[&site.symbol];
                // 指定された読取り命令のframeから得たguardを再利用する．
                let Some([(guard, value)]) = self.ts.updates.get(tag).map(Vec::as_slice) else {
                    return Err("明示読取りの由来の更新を一意に特定できません".into());
                };
                if value != "TRUE" {
                    return Err("明示読取りの由来の履歴形式が異なります".into());
                }
                let joint = and([guard.clone(), untrusted, site.privilege_guard.clone()]);
                let flag = format!("received_member_explicit_privileged_{i}");
                self.ts.boolean(&flag, false, &site.source);
                self.ts.latch(&flag, joint);
                row.member_read = Some(tag.clone());
                row.member_privileged_untrusted_read = Some(flag);
            }
            study.explicit.push(row);
        }
        for pending in &self.opaque_inputs {
            let i = pending.site;
            let site = &self.use_sites[i];
            let mut row = ReceivedRead {
                site: site.symbol.clone(),
                shared_read: format!("opaque_shared_read_{i}"),
                shared_not_read: Some(format!("opaque_shared_not_read_{i}")),
                member_read: None,
                member_not_read: None,
                member_privileged_untrusted_read: None,
            };
            if let Some(l) = trace {
                let mut matching = vec![];
                let mut untrusted = vec![];
                let mut selected = vec![];
                for ((j, _), file) in &self.files {
                    if *j != site.job {
                        continue;
                    }
                    let shared = format!("{file}_shared");
                    let tag = l
                        .states
                        .get(&shared)
                        .ok_or("共有由来の追跡変数がありません")?;
                    let member = and([file.clone(), shared, tag.clone()]);
                    matching.push(member.clone());
                    let chosen = if pending.masks.is_some() {
                        and([member, super::opaque::mask(file)])
                    } else {
                        member
                    };
                    selected.push(chosen.clone());
                    untrusted.push(and([chosen, format!("{file}_untrusted")]));
                }
                let any = or(matching);
                let select = format!("may_read_j{}", site.job);
                let mut latch = |kind: &str, guards: Vec<String>| {
                    let name = format!("received_member_opaque_{kind}_{i}");
                    self.ts.boolean(&name, false, &site.source);
                    self.ts
                        .latch(&name, and([pending.execute.clone(), and(guards)]));
                    Some(name)
                };
                let declined = if pending.masks.is_some() {
                    not(&and([select.clone(), or(selected.clone())]))
                } else {
                    not(&select)
                };
                row.member_read = latch("read", vec![or(selected), select.clone()]);
                row.member_not_read = latch("declined", vec![any, declined]);
                row.member_privileged_untrusted_read = latch(
                    "privileged",
                    vec![or(untrusted), select, site.privilege_guard.clone()],
                );
            }
            study.opaque.push(row);
        }
        for (kind, rows) in [("explicit", &study.explicit), ("opaque", &study.opaque)] {
            let mut observations = vec![(
                "shared_read",
                or(rows.iter().map(|r| r.shared_read.clone())),
            )];
            if kind == "opaque" {
                observations.push((
                    "shared_not_read",
                    or(rows.iter().filter_map(|r| r.shared_not_read.clone())),
                ));
            }
            // 未追跡の宛先がある場合，集約の不達を利用なしと扱えない．
            if trace.is_some() && study.missing.is_empty() {
                observations.push((
                    "member_read",
                    or(rows.iter().filter_map(|r| r.member_read.clone())),
                ));
                observations.push((
                    "member_privileged_untrusted_read",
                    or(rows
                        .iter()
                        .filter_map(|r| r.member_privileged_untrusted_read.clone())),
                ));
                if kind == "opaque" {
                    observations.push((
                        "member_not_read",
                        or(rows.iter().filter_map(|r| r.member_not_read.clone())),
                    ));
                }
            }
            for (kind_of_read, expr) in observations {
                let symbol = format!("received_{kind}_{kind_of_read}");
                self.ts.defines.insert(symbol.clone(), expr);
                // 記号が候補なしのFALSEでもsite数を対応表で区別できる．
                self.ts
                    .properties
                    .insert(format!("no_{symbol}"), format!("AG !{symbol}"));
            }
        }
        Ok(Some(study))
    }
}
