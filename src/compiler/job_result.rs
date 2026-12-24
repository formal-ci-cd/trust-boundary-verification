//! 失敗したstepの処理は継続させず，jobの外へ伝わる結果だけを区別する．
use super::{Compiler, or, pc};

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

    pub(super) fn job_success_for_needs(&self, j: usize) -> String {
        let state = pc(j);
        if self.input.jobs[j].continue_on_error {
            format!("({state} = done | {state} = failed)")
        } else {
            format!("{state} = done")
        }
    }
}
