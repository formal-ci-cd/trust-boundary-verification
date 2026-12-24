//! 失敗したstepの処理は継続させず，jobの外へ伝わる結果だけを区別する．
use super::{Compiler, and, or, pc};
use std::collections::BTreeSet;

impl Compiler {
    pub(super) fn propagated_failures(&self, jobs: impl IntoIterator<Item = usize>) -> String {
        or(jobs
            .into_iter()
            .filter(|j| !self.input.jobs[*j].continue_on_error)
            .map(|j| format!("{} = failed", pc(j))))
    }

    pub(super) fn upstream_failure(&self, run: usize) -> String {
        self.propagated_failures(self.input.workflows[run].jobs.iter().copied())
    }

    pub(super) fn direct_needs(&self, j: usize) -> Vec<usize> {
        let job = &self.input.jobs[j];
        job.needs
            .iter()
            .filter_map(|name| {
                self.input
                    .jobs
                    .iter()
                    .position(|n| n.run == job.run && n.id == *name)
            })
            .collect()
    }

    /// 依存先の成功確認だけを切り替える．needsの可視範囲や出力は増やさない．
    pub(super) fn job_success_condition(&self, j: usize, direct: &[usize]) -> String {
        if self.restrictions.require_successful_ancestors {
            let mut earlier = BTreeSet::new();
            self.ancestors(j, &mut earlier);
            return and(earlier.into_iter().map(|i| self.job_success_for_needs(i)));
        }
        and(direct.iter().map(|i| self.job_success_for_needs(*i)))
    }

    pub(super) fn job_success_for_needs(&self, j: usize) -> String {
        let state = pc(j);
        if self.input.jobs[j].continue_on_error {
            format!("({state} = done | {state} = failed)")
        } else {
            format!("{state} = done")
        }
    }
}
