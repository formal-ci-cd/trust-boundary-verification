//! 受信と未知処理の順序だけを検査する．ファイルの存在，利用，由来には書き込まない．
use super::{Compiler, ObjectReceipt, and, atom, not, or};
use serde::Serialize;
use std::collections::BTreeMap;

#[derive(Serialize)]
pub struct Site {
    pub job: usize,
    pub step: usize,
    pub choice: String,
    /// いずれも当該step実行前の状態式．None は直前に受信箇所がない場合．
    pub adjacent: Option<String>,
    pub skip_only: String,
}

impl Compiler {
    pub(super) fn attach_receipt_windows(
        &mut self,
        receipts: &[ObjectReceipt],
    ) -> Option<Vec<Site>> {
        if !self.restrictions.trace_receipt_windows {
            return None;
        }
        let mut by_step: BTreeMap<_, Vec<String>> = BTreeMap::new();
        for r in receipts {
            by_step
                .entry((r.key.job, r.key.step))
                .or_default()
                .push(r.received.clone());
        }
        Some(self.window_sites(by_step, ""))
    }

    pub(super) fn attach_cache_residual_windows(
        &mut self,
        receipts: &[ObjectReceipt],
    ) -> Option<Vec<Site>> {
        if !self.restrictions.trace_cache_residuals {
            return None;
        }
        // Cacheの補助変数の採番を変えないよう，すべての保存・取得を展開した後に履歴を作る．
        for (id, event) in std::mem::take(&mut self.pending_cache_residuals) {
            let stored = format!("cache_residual_saved_{id}");
            self.ts.boolean(&stored, false, &id);
            self.ts.latch(&stored, event);
        }
        let mut by_step: BTreeMap<_, Vec<String>> = BTreeMap::new();
        for r in receipts {
            let stored = format!("cache_residual_saved_{}", r.key.object);
            if self.ts.variables.contains_key(&stored) {
                by_step
                    .entry((r.key.job, r.key.step))
                    .or_default()
                    .push(and([r.received.clone(), stored]));
            }
        }
        Some(self.window_sites(by_step, "cache_residual_"))
    }

    fn window_sites(
        &mut self,
        by_step: BTreeMap<(usize, usize), Vec<String>>,
        prefix: &str,
    ) -> Vec<Site> {
        // W(s+1) = receipt(s) ∨ (skipped(s) ∧ W(s))．
        // 各stepは一度だけ処理する．同一jobにある他の受信で古い履歴を復活させない．
        let mut windows = BTreeMap::new();
        for (j, job) in self.input.jobs.iter().enumerate() {
            let mut previous: Option<String> = None;
            for s in 0..job.steps.len() {
                let direct = by_step.get(&(j, s)).map(|r| {
                    let symbol = format!("{prefix}window_received_j{j}_s{s}");
                    self.ts.defines.insert(symbol.clone(), or(r.clone()));
                    symbol
                });
                let carried = previous
                    .take()
                    .map(|prior| and([prior, format!("outcome_j{j}_s{s} = {}", atom("skipped"))]));
                if direct.is_none() && carried.is_none() {
                    continue;
                }
                let key = format!("{prefix}window_before_j{j}_s{}", s + 1);
                self.ts
                    .defines
                    .insert(key.clone(), or(direct.clone().into_iter().chain(carried)));
                windows.insert((j, s + 1), (direct, key.clone()));
                previous = Some(key);
            }
        }
        let mut sites = vec![];
        for event in &self.opaque_inputs {
            let site = &self.use_sites[event.site];
            let Some((direct, carried)) = windows.get(&(site.job, site.step)) else {
                continue;
            };
            let choice = format!("may_read_j{}", site.job);
            for (mode, condition) in [("adjacent", direct.as_ref()), ("skip_only", Some(carried))] {
                let Some(condition) = condition else { continue };
                for (suffix, selected) in [("allow", choice.clone()), ("deny", not(&choice))] {
                    let flag = format!("{prefix}receipt_window_{mode}_{suffix}");
                    self.ts.boolean(&flag, false, "receipt order");
                    self.ts.latch(
                        &flag,
                        and([event.execute.clone(), condition.clone(), selected]),
                    );
                    self.ts
                        .properties
                        .insert(format!("no_{flag}"), format!("AG !{flag}"));
                }
            }
            sites.push(Site {
                job: site.job,
                step: site.step,
                choice,
                adjacent: direct.clone(),
                skip_only: carried.clone(),
            });
        }
        sites
    }
}
