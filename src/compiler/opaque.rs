//! 未知の処理が復元由来の状態を読む可能性と，明示的な読取りを分ける．
//! 通常はjobの選択入力を使い，個別選択時は各追跡パスの入力との積を使う．
use super::{Compiler, and, not, or};
use crate::{ir::OpaqueFlow, smv::TransitionSystem};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};

pub(super) fn mask(file: &str) -> String {
    format!("select_read_{file}")
}

pub(super) struct Selection {
    pub shared: String,
    pub untrusted: String,
}
impl Selection {
    pub(super) fn from_files(files: &[String]) -> Self {
        let present = |f: &String| and([f.clone(), format!("{f}_shared"), mask(f)]);
        Self {
            shared: or(files.iter().map(present)),
            untrusted: or(files
                .iter()
                .map(|f| and([present(f), format!("{f}_untrusted")]))),
        }
    }
}

pub(super) struct Pending {
    pub site: usize,
    pub masks: Option<Selection>,
    pub execute: String,
    pub shared: String,
    pub untrusted: String,
}

#[derive(Serialize)]
pub struct OpaqueRead {
    pub job: usize,
    pub step: usize,
    pub source: String,
    pub choice: String,
    /// 共有由来の追跡対象が存在し，未知処理を実行したときの選択履歴．
    pub shared_read: String,
    pub shared_not_read: String,
    /// 未信頼な共有由来の入力がある場合に限定した履歴．
    pub untrusted_read: String,
    pub untrusted_not_read: String,
    pub privileged_untrusted_read: String,
}

#[derive(Serialize)]
pub struct OpaqueReadStudy {
    pub disabled: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub flow: Option<OpaqueFlow>,
    pub sites: Vec<OpaqueRead>,
    /// 追跡対象の状態変数 → そのパスの読取り選択入力．jobの許可との積で使用する．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub path_choices: Option<BTreeMap<String, String>>,
}

impl Compiler {
    pub(super) fn attach_opaque_reads(&mut self) -> Option<OpaqueReadStudy> {
        if !self.restrictions.trace_opaque_reads {
            return None;
        }
        let disabled = self.restrictions.no_opaque_reads;
        let mut jobs = BTreeSet::new();
        let mut sites = Vec::new();
        // 必ず遷移生成後に追加する．Cache等の補助記号の採番にも影響させない．
        for pending in std::mem::take(&mut self.opaque_inputs) {
            let site = &self.use_sites[pending.site];
            let j = site.job;
            let choice = format!("may_read_j{j}");
            if disabled && jobs.insert(j) {
                self.ts.constraints.push(format!("!{choice}"));
            }
            let mut history =
                |name: &str, source: &str, selected: bool, path_guard: Option<&String>| {
                    let decision = match path_guard {
                        Some(filter) => and([choice.clone(), filter.clone()]),
                        None => choice.clone(),
                    };
                    let flag = format!("opaque_{name}_{}", pending.site);
                    self.ts.boolean(&flag, false, &site.source);
                    self.ts.latch(
                        &flag,
                        and([
                            pending.execute.clone(),
                            source.to_owned(),
                            if selected { decision } else { not(&decision) },
                        ]),
                    );
                    self.ts
                        .properties
                        .insert(format!("no_{flag}"), format!("AG !{flag}"));
                    flag
                };
            let shared = pending.masks.as_ref().map(|m| &m.shared);
            let untrusted = pending.masks.as_ref().map(|m| &m.untrusted);
            sites.push(OpaqueRead {
                job: j,
                step: site.step,
                source: site.source.clone(),
                choice: choice.clone(),
                shared_read: history("shared_read", &pending.shared, true, shared),
                shared_not_read: history("shared_not_read", &pending.shared, false, shared),
                untrusted_read: site.symbol.clone(),
                untrusted_not_read: history(
                    "untrusted_not_read",
                    &pending.untrusted,
                    false,
                    untrusted,
                ),
                privileged_untrusted_read: site.privileged_symbol.clone(),
            });
        }
        let explicit = or(self
            .use_sites
            .iter()
            .filter(|s| s.kind == "file-read")
            .map(|s| s.privileged_symbol.clone()));
        let possible = or(sites.iter().map(|s| s.privileged_untrusted_read.clone()));
        for (symbol, expr) in [
            ("privileged_explicit_file_read", explicit),
            ("privileged_opaque_may_read", possible),
        ] {
            self.ts.defines.insert(symbol.into(), expr);
            self.ts
                .properties
                .insert(format!("no_{symbol}"), format!("AG !{symbol}"));
        }
        if disabled && !jobs.is_empty() {
            self.input.diagnostic("opaque-reads-disabled","model",
                "感度対照として全jobの未知処理の may_read を禁止．この制限下の不達を一般の安全性と解釈しない");
        }
        let path_choices = self.restrictions.per_path_opaque_reads.then(|| {
            self.files
                .values()
                .filter_map(|file| {
                    let name = mask(file);
                    self.ts
                        .variables
                        .contains_key(&name)
                        .then(|| (file.clone(), name))
                })
                .collect()
        });
        Some(OpaqueReadStudy {
            disabled,
            flow: self.restrictions.opaque_flow,
            sites,
            path_choices,
        })
    }
}

/// 遷移前の入力しか参照しない．同じ遷移で別の出力へ書いた結果を読み直さない．
pub(super) struct Flow {
    rule: OpaqueFlow,
    // 入力の状態記号，その入力を読んだ条件，そのうち未信頼である条件．
    sources: Vec<(String, String, String)>,
}

impl Compiler {
    pub(super) fn opaque_flow_inputs(
        &mut self,
        j: usize,
        s: usize,
        rule: OpaqueFlow,
        files: &[String],
    ) -> Flow {
        let mut inputs = vec![];
        let stem = format!("flow_j{j}_s{s}");
        for (i, file) in files.iter().enumerate() {
            let mut guards = vec![
                format!("may_read_j{j}"),
                file.clone(),
                format!("{file}_shared"),
            ];
            if self.restrictions.per_path_opaque_reads {
                guards.push(mask(file));
            }
            let chosen = format!("{stem}_input_{i}");
            let unsafe_source = format!("{stem}_untrusted_{i}");
            self.ts.defines.insert(chosen.clone(), and(guards));
            self.ts.defines.insert(
                unsafe_source.clone(),
                and([chosen.clone(), format!("{file}_untrusted")]),
            );
            inputs.push((file.clone(), chosen, unsafe_source));
        }
        if self.restrictions.group_opaque_edges && !inputs.is_empty() {
            inputs = self.group_inputs(&stem, &inputs);
        } else if rule != OpaqueFlow::PerEdge {
            let any = format!("{stem}_any");
            let tainted = format!("{stem}_untrusted");
            self.ts
                .defines
                .insert(any.clone(), or(inputs.iter().map(|(_, x, _)| x.clone())));
            self.ts.defines.insert(
                tainted.clone(),
                or(inputs.iter().map(|(_, _, x)| x.clone())),
            );
            inputs = vec![(String::new(), any, tainted)];
        }
        Flow {
            rule,
            sources: inputs,
        }
    }
}

impl Flow {
    pub(super) fn for_output(
        &self,
        ts: &mut TransitionSystem,
        dest: &str,
        influence: &str,
    ) -> (String, String) {
        let mut shared = vec![];
        let mut untrusted = vec![influence.to_owned()];
        for (file, source, origin) in &self.sources {
            let dep = match self.rule {
                OpaqueFlow::All => None,
                OpaqueFlow::PerOutput => Some(format!("depends_{dest}")),
                OpaqueFlow::PerEdge => Some(format!("depends_{file}_to_{dest}")),
            };
            if let Some(bit) = dep {
                ts.input(&bit, "boolean");
                shared.push(and([bit.clone(), source.clone()]));
                untrusted.push(and([bit, origin.clone()]));
            } else {
                shared.push(source.clone());
                untrusted.push(origin.clone());
            }
        }
        (or(shared), or(untrusted))
    }
}

impl Compiler {
    /// 非零の寄与 (共有, 共有かつ未信頼, 指定した起点のタグ) ごとに，読まれた入力が
    /// 一つでもあればその寄与を選べる．同じ寄与を何回ORしても結果は同じ．
    /// 依存ビット自体を外部から観測・固定する実験には使わない．
    fn group_inputs(
        &mut self,
        stem: &str,
        inputs: &[(String, String, String)],
    ) -> Vec<(String, String, String)> {
        let tagged = self.restrictions.trace_lineage.is_some();
        // UならS．タグはSとは独立に許すため，001も省略しない．
        let classes: &[u8] = if tagged { &[1, 4, 5, 6, 7] } else { &[4, 6] };
        let mut result = Vec::new();
        for class in classes {
            let mut candidates = vec![];
            for (i, (file, chosen, _)) in inputs.iter().enumerate() {
                let name = format!("{stem}_in_{i}_class_{class}");
                let signed = |bit, expr: String| if class & bit != 0 { expr } else { not(&expr) };
                let mut conditions = vec![signed(4, format!("{file}_shared"))];
                if class & 4 != 0 {
                    conditions.push(signed(2, format!("{file}_untrusted")));
                }
                if tagged {
                    conditions.push(signed(1, format!("lineage_{file}_shared")));
                }
                self.edge_classes.insert(name.clone(), and(conditions));
                candidates.push(and([name, chosen.clone()]));
            }
            // shadow側はchosen中の共有だけを起点タグに置き換える．
            let any = format!("{stem}_class_{class}");
            self.ts.defines.insert(any.clone(), or(candidates));
            let tainted = if class & 2 != 0 {
                any.clone()
            } else {
                "FALSE".into()
            };
            result.push((format!("class{class}"), any, tainted));
        }
        result
    }
}
