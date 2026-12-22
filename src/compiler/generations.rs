//! P1・P2・P2wを保存操作と受信先に束縛し，同じ保存状態からの分岐をCTLで問う．
//! 既存の状態と履歴を参照するだけで，遷移，初期条件，権限の仮定を増やさない．
use super::{Compiler, ObjectReceipt, and};
use serde::Serialize;
use std::collections::BTreeMap;

#[derive(Debug, Clone, Serialize)]
pub struct ArtifactQueries {
    /// object ID → 保存が成立している状態の記号（履歴ではない）．
    pub saves: BTreeMap<String, String>,
    /// 受信記号 → 指定世代を指定箇所で復元した履歴．
    pub restored: BTreeMap<String, String>,
    /// 受信記号 → 同じ受信jobに実効contents書込み権限もある．
    pub writable: BTreeMap<String, String>,
    pub branches: Vec<ArtifactBranch>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ArtifactBranch {
    /// 同じjob内の保存順．別jobの番号を実行順と解釈しない．
    pub earlier_receipt: String,
    pub later_receipt: String,
    pub checkpoint: String,
    pub together: String,
    /// この項目だけは状態述語ではなく，分岐を否定するCTL式の名前．
    pub no_branch_property: String,
}

impl Compiler {
    fn generation_probe(&mut self, symbol: String, value: String) -> String {
        self.ts.defines.insert(symbol.clone(), value);
        self.ts
            .properties
            .insert(format!("no_{symbol}"), format!("AG !{symbol}"));
        symbol
    }

    pub(super) fn artifact_queries(
        &mut self,
        from: usize,
        receipts: &[&ObjectReceipt],
        histories: &BTreeMap<String, String>,
    ) -> Result<ArtifactQueries, String> {
        let mut out = ArtifactQueries {
            saves: BTreeMap::new(),
            restored: BTreeMap::new(),
            writable: BTreeMap::new(),
            branches: Vec::new(),
        };
        // 通常uploadだけを扱う．取得候補にない保存もP1の評価から落とさない．
        let sources: BTreeMap<_, _> = self
            .objects
            .iter()
            .filter_map(|o| {
                let (j, s) = (o.job?, o.step?);
                (!o.cache
                    && !o.initial
                    && !o.saturation_rep
                    && o.merge.is_none()
                    && self.input.jobs[j].run == from)
                    .then(|| (o.id.clone(), (j, s, o.name.clone())))
            })
            .collect();
        for id in sources.keys() {
            let p1 = self.generation_probe(
                format!("pr_gen_saved_{id}"),
                and([
                    "pr_placement_context".into(),
                    id.clone(),
                    format!("{id}_untrusted"),
                ]),
            );
            out.saves.insert(id.clone(), p1);
        }
        let mut groups = BTreeMap::new();
        for &r in receipts {
            let Some((j, s, name)) = sources.get(&r.key.object) else {
                continue;
            };
            let alias = format!("pr_gen_{}", r.received);
            let restored = self.generation_probe(alias.clone(), histories[&r.received].clone());
            let writable = self.generation_probe(
                format!("{alias}_write"),
                and([restored.clone(), self.privilege(r.key.job, "contents")]),
            );
            out.restored.insert(r.received.clone(), restored);
            out.writable.insert(r.received.clone(), writable);
            let site = (*j, name, r.key.job, r.key.step, &r.key.destination);
            groups.entry(site).or_insert_with(Vec::new).push((*s, r));
        }
        if out.restored.is_empty() {
            return Err("trace-pr-placement generations: 通常のArtifact受信候補が必要です".into());
        }
        for ((sender, _, reader, _, _), mut sites) in groups {
            sites.sort_by_key(|&(step, _)| step);
            for (i, &(step, a)) in sites.iter().enumerate() {
                for &(later, b) in &sites[i + 1..] {
                    if step == later {
                        continue;
                    }
                    let tag = format!("pr_gen_pair_{}", out.branches.len());
                    let old = &out.restored[&a.received];
                    let new = &out.restored[&b.received];
                    // 次のstepが分離した上書きなら，既に削除を試した中間状態を除く．
                    let next_pending = format!("artifact_pending_j{sender}_s{}", step + 1);
                    let fresh = self
                        .ts
                        .variables
                        .contains_key(&next_pending)
                        .then(|| format!("!{next_pending}"));
                    let checkpoint = self.generation_probe(
                        format!("{tag}_ready"),
                        and([
                            format!("pc_j{sender} = s{}", step + 1),
                            format!("pc_j{reader} = waiting"),
                            out.saves[&a.key.object].clone(),
                            format!("!{}", b.key.object),
                            format!("!{old}"),
                            format!("!{new}"),
                        ]
                        .into_iter()
                        .chain(fresh)),
                    );
                    let together = self
                        .generation_probe(format!("{tag}_both"), and([old.clone(), new.clone()]));
                    let no_branch_property = format!("no_{tag}_branch");
                    // NuSMVの出力と同じ括弧付けで，通常のverifyの回答照合を維持する．
                    self.ts.properties.insert(
                        no_branch_property.clone(),
                        format!("AG !(({checkpoint} & EF {old}) & EF {new})"),
                    );
                    out.branches.push(ArtifactBranch {
                        earlier_receipt: a.received.clone(),
                        later_receipt: b.received.clone(),
                        checkpoint,
                        together,
                        no_branch_property,
                    });
                }
            }
        }
        Ok(out)
    }
}
