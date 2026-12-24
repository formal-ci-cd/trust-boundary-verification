//! 実験用の上書き分離．既定は従来通り削除と作成を同じ1遷移で扱う．
use super::{Compiler, Operation, Step, and, not, or, symbolic};

impl Compiler {
    /// 同一step内の全ての候補・削除・作成準備で同じ削除結果を参照する．
    pub(super) fn overwrite_delete_input(&mut self, j: usize, s: usize) -> String {
        let deletion = format!("artifact_delete_j{j}_s{s}");
        if !self.ts.variables.contains_key(&deletion) {
            self.ts.input(&deletion, "boolean");
            if self.restrictions.assume_overwrite_delete {
                self.ts.constraints.push(deletion.clone());
            }
        }
        deletion
    }

    pub(super) fn delete_artifact(&mut self, j: usize, s: usize, name: &str, guard: String) {
        let overwritten: Vec<_> = self
            .objects
            .iter()
            .filter(|o| {
                !o.cache
                    && self.object_run(o) == Some(self.input.jobs[j].run)
                    && !(o.job == Some(j) && o.step == Some(s))
            })
            .filter_map(|o| Some((o.id.clone(), self.names.equal(&o.name, name)?)))
            .collect();
        for (other, eq) in overwritten {
            self.ts
                .update(&other, symbolic::guard(guard.clone(), eq), "FALSE".into());
        }
    }

    /// 戻り値はstepを終える遷移での選択と実行条件．先行する削除では
    /// PCもoutcomeも進めない．同じjobで次に選択できるのはこのstepだけ．
    pub(super) fn overwrite_phases(
        &mut self,
        j: usize,
        s: usize,
        step: &Step,
        selected: String,
        enabled: String,
    ) -> Result<(String, String), String> {
        if !self.restrictions.split_artifact_overwrite
            || !step.operations.iter().any(|op| {
                matches!(
                    op,
                    Operation::Upload {
                        overwrite: true,
                        ..
                    }
                )
            })
        {
            return Ok((selected, enabled));
        }
        let unsupported = || {
            format!(
                "split-artifact-overwrite: 固定名と静的パスを持つ単一のuploadに限ります: {}",
                step.source
            )
        };
        let [Operation::Upload { name, .. }] = step.operations.as_slice() else {
            return Err(unsupported());
        };
        if !step.path_inputs.is_empty()
            || !step.path_cases.is_empty()
            || name.contains("${{")
            || name.contains("__tbv_")
        {
            return Err(unsupported());
        }
        let candidates = self.artifact_save_candidates(j, s, name);
        let [(object, None)] = candidates.as_slice() else {
            return Err(unsupported());
        };
        if self.selector_errors.contains_key(&object.id)
            || object
                .patterns
                .iter()
                .any(|path| path.contains("${{") || path.contains("__tbv_"))
        {
            return Err(unsupported());
        }
        let pending = format!("artifact_pending_j{j}_s{s}");
        let deletion = self.overwrite_delete_input(j, s);
        self.ts.boolean(&pending, false, &step.source);
        // 対象がない場合には通常の空入力の経路だけを使う．
        let begin = format!("artifact_begin_j{j}_s{s}");
        self.ts.defines.insert(
            begin.clone(),
            and([
                selected.clone(),
                not(&pending),
                enabled.clone(),
                self.save_present(j, object),
            ]),
        );
        self.delete_artifact(j, s, name, and([begin.clone(), deletion]));
        self.ts.update(&pending, begin.clone(), "TRUE".into());
        self.ts.update(
            &pending,
            and([pending.clone(), selected.clone()]),
            "FALSE".into(),
        );
        // 削除の後に改めてifや削除の成否を選び直さない．
        // 割込みで取消済みになった場合の新規作成は行わない．
        let finish = and([selected, not(&begin)]);
        let execute = or([
            and([not(&pending), enabled]),
            and([pending, not(&format!("cancelled_j{j}"))]),
        ]);
        Ok((finish, execute))
    }
}
