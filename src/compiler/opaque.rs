//! 未知の処理が復元由来の状態を読む可能性と，明示的な読取りを分ける．
//! 既存の選択入力を観測し，追加の選択や作業領域の変更は行わない．
use super::{Compiler, and, not, or};
use serde::Serialize;
use std::collections::BTreeSet;

pub(super) struct Pending {
    pub site: usize,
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
    pub sites: Vec<OpaqueRead>,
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
            let mut history = |name: &str, source: &str, selected: bool| {
                let flag = format!("opaque_{name}_{}", pending.site);
                self.ts.boolean(&flag, false, &site.source);
                self.ts.latch(
                    &flag,
                    and([
                        pending.execute.clone(),
                        source.to_owned(),
                        if selected {
                            choice.clone()
                        } else {
                            not(&choice)
                        },
                    ]),
                );
                self.ts
                    .properties
                    .insert(format!("no_{flag}"), format!("AG !{flag}"));
                flag
            };
            sites.push(OpaqueRead {
                job: j,
                step: site.step,
                source: site.source.clone(),
                choice: choice.clone(),
                shared_read: history("shared_read", &pending.shared, true),
                shared_not_read: history("shared_not_read", &pending.shared, false),
                untrusted_read: site.symbol.clone(),
                untrusted_not_read: history("untrusted_not_read", &pending.untrusted, false),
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
        Some(OpaqueReadStudy { disabled, sites })
    }
}
