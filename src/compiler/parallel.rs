//! 平行な保存の順番を初期状態に固定しない．1遷移で未処理の保存を1つだけ決定し，
//! 最後の子で失敗を合流させる．群の途中で他のjobが動くことも妨げない．
use super::{
    Compiler, ModelInput, Operation, ParallelUploads, PrPlacement, Restrictions, and, atom, or, pc,
};

pub(super) fn validate(input: &ModelInput, settings: &Restrictions) -> Result<(), String> {
    for job in &input.jobs {
        let mut next = 0;
        for (s, step) in job.steps.iter().enumerate() {
            let Some(g) = step.parallel else { continue };
            let invalid = || {
                format!(
                    "{}: unsupported-step-scheduling: 固定した上書きなしのUpload群に限り，取消し無効が必要です．matrixの一括中止や世代別の直後PC観測には未対応です",
                    step.source
                )
            };
            if !settings.disable_cancel_input
                || job.fail_fast
                || settings.trace_pr_placement == Some(PrPlacement::Generations)
                || !(1..=10).contains(&g.count)
                || g.foreground_mask
                    .is_some_and(|m| g.join.is_none() || m == 0 || m & 1 != 0 || m >> g.count != 0)
                || !step.condition.is_empty()
                || !step.path_inputs.is_empty()
                || !step.path_cases.is_empty()
                || !step.matrix_output_rows.is_empty()
                || !matches!(step.operations.as_slice(),[Operation::Upload {raw_file:false,overwrite:false,name,paths,..}] if !name.contains("${{")&&!name.contains("__tbv_")&&paths.iter().all(|p|!p.contains("${{")))
            {
                return Err(invalid());
            }
            if s >= next {
                next = s.checked_add(g.count).ok_or_else(invalid)?;
                if g.first != s
                    || next > job.steps.len()
                    || job.steps[s..next].iter().any(|t| t.parallel != Some(g))
                {
                    return Err(invalid());
                }
            }
        }
    }
    Ok(())
}

impl ParallelUploads {
    fn selector(self, j: usize) -> String {
        format!("parallel_choice_j{j}_s{}", self.first)
    }
    // 前景は完了後にだけ後続を起動する．背景はここでは待たない．
    fn preceding_foreground(self, s: usize) -> impl Iterator<Item = usize> {
        let mask = self.foreground_mask.unwrap_or(0);
        (self.first..s).filter(move |i| mask & (1 << (i - self.first)) != 0)
    }

    pub(super) fn active(self, j: usize, s: usize) -> String {
        let pending = atom("pending");
        let current = format!(
            "(pc_j{j} = s{} & outcome_j{j}_s{s} = {pending})",
            self.first
        );
        if self.foreground_mask.is_none() {
            return current;
        }
        and(std::iter::once(current).chain(
            self.preceding_foreground(s)
                .map(|i| format!("outcome_j{j}_s{i} != {pending}")),
        ))
    }

    // failureはcontinue-on-error反映後のもの．前景の失敗時に起動済みの
    // 背景まで停止させないため，job全体の履歴は従来通り同期時に更新する．
    pub(super) fn enabled(self, j: usize, s: usize, enabled: String) -> String {
        if self.foreground_mask.is_none() {
            return enabled;
        }
        and(std::iter::once(enabled).chain(
            self.preceding_foreground(s)
                .map(|i| format!("conclusion_j{j}_s{i} != {}", atom("failure"))),
        ))
    }

    pub(super) fn picked(self, j: usize, s: usize) -> String {
        if self.count == 1 {
            "TRUE".into()
        } else {
            format!("{} = {}", self.selector(j), s - self.first)
        }
    }
}

impl Compiler {
    pub(super) fn parallel_selection(
        &mut self,
        g: ParallelUploads,
        j: usize,
        s: usize,
        enabled: &str,
    ) -> String {
        if s == g.first && g.count > 1 {
            self.ts
                .input(&g.selector(j), &format!("0..{}", g.count - 1));
        }
        let selected = and([g.active(j, s), g.picked(j, s)]);
        if s == g.first {
            return selected;
        }
        // 起動済みの子の完了順は自由だが，未起動の後続をスキップする順番は
        // YAMLの記載順．失敗した前景より前の背景はまだ処理中でもよい．
        let previous = format!("outcome_j{j}_s{} != {}", s - 1, atom("pending"));
        and([selected, or([enabled.to_owned(), previous])])
    }

    pub(super) fn join_uploads(
        &mut self,
        j: usize,
        s: usize,
        g: ParallelUploads,
        selected: String,
        current_failure: String,
        has_post: bool,
    ) {
        let end = g.first + g.count;
        let others = (g.first..end).filter(|i| *i != s);
        let done = and(others
            .clone()
            .map(|i| format!("outcome_j{j}_s{i} != {}", atom("pending"))));
        let joining = and([selected, done]);
        // 既に完了した子はcontinue-on-error反映後の結果を見る．選択中の子の
        // conclusionは次状態に現れるため，今回は失敗条件を直接利用する．
        let errors = or(others
            .map(|i| format!("conclusion_j{j}_s{i} = {}", atom("failure")))
            .chain([current_failure]));
        self.ts.latch(
            &format!("had_failure_j{j}"),
            and([joining.clone(), errors.clone()]),
        );
        let next = if end < self.input.jobs[j].steps.len() {
            format!("s{end}")
        } else {
            let pass = if has_post { "post0" } else { "done" };
            format!(
                "case cancelled_j{j} : cancelled; had_failure_j{j} | {errors} : failed; TRUE : {pass}; esac"
            )
        };
        self.ts.update(&pc(j), joining, next);
    }
}
