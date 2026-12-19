//! with.path の式のうち，先行stepが成功したときの文字列を有限に置けるもの．
//! ファイルが存在するかや転送の成否は決めない．印字した候補は実行時のslotでも照合する．
use super::{Operation, Step, closed_step_reference, expansion, expression, root_pattern};
use crate::{
    ir::{ModelInput, PathInput, PathSource},
    shell::{Instruction, Value},
};
use serde_json::Value as Json;

fn literal(value: &Value) -> Option<&str> {
    let (Value::Literal(s) | Value::Template(s)) = value;
    // 再解釈，親参照，glob，改行による別パスの混入を許さない．
    s.split('/')
        .all(|part| {
            !matches!(part, "" | "." | "..")
                && part
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        })
        .then_some(s)
}

// 成功しても末尾まで実行しないexitを含むプログラムは別扱い．
// 代入が両分岐で同じ値に収束したときだけ次の命令へその値を渡す．
fn final_value<'a>(
    ops: &'a [Instruction],
    key: &str,
    env: bool,
    mut current: Option<&'a str>,
) -> Result<Option<&'a str>, ()> {
    for ins in ops {
        match ins {
            Instruction::Exit { .. } => return Err(()),
            Instruction::Branch { yes, no, .. } => {
                let left = final_value(yes, key, env, current)?;
                let right = final_value(no, key, env, current)?;
                current = if left == right { left } else { None };
            }
            Instruction::Output { key: k, value } if !env && k.eq_ignore_ascii_case(key) => {
                if k != key {
                    return Err(());
                }
                current = literal(value);
            }
            Instruction::Environment { key: k, value } if env && k.eq_ignore_ascii_case(key) => {
                if k != key {
                    return Err(());
                }
                current = literal(value);
            }
            _ => {}
        }
    }
    Ok(current)
}

fn source(span: &str, local: &Json, prior: &[Step]) -> Option<PathInput> {
    let (owner, key, env) = if let Some((id, key)) = closed_step_reference(span) {
        let mut matching = prior
            .iter()
            .enumerate()
            .filter(|(_, s)| s.explicit_id && s.id.eq_ignore_ascii_case(id));
        let (i, _) = matching.next()?;
        if matching.next().is_some() {
            return None;
        }
        (i, key, false)
    } else {
        let key = span
            .strip_prefix("${{")?
            .strip_suffix("}}")?
            .trim()
            .strip_prefix("env.")?;
        let upper = key.to_ascii_uppercase();
        if !expression::is_legal_keyword(key)
            || local.get(key).is_some()
            || upper.starts_with("GITHUB_")
            || upper.starts_with("RUNNER_")
            || matches!(upper.as_str(), "NODE_OPTIONS" | "CI")
        {
            return None;
        }
        (prior.len().checked_sub(1)?, key, true)
    };
    let step = &prior[owner];
    if !step.condition.is_empty() || step.continue_on_error {
        return None;
    }
    let [Operation::Program { program }] = step.operations.as_slice() else {
        return None;
    };
    let value = final_value(&program.instructions, key, env, None).ok()??;
    Some(PathInput {
        source: if env {
            PathSource::Environment {
                step: owner,
                key: key.to_owned(),
            }
        } else {
            PathSource::Output {
                step: owner,
                key: key.to_owned(),
            }
        },
        value: value.to_owned(),
    })
}

pub(super) fn resolve(
    raw: &Json,
    prior: &[Step],
    linked: Option<(&ModelInput, usize)>,
) -> Option<(String, Vec<PathInput>)> {
    if !raw["if"].is_null() {
        return None;
    }
    let mut rest = raw["with"]["path"].as_str()?;
    let mut result = String::new();
    let mut inputs = Vec::new();
    while let Some(i) = rest.find("${{") {
        let end = expansion::expression_end(rest, i + 3)?;
        let span = &rest[i..end + 2];
        result.push_str(&rest[..i]);
        if root_pattern()
            .find(span)
            .is_some_and(|m| m.as_str() == span)
        {
            result.push_str(span);
        } else {
            let input = source(span, &raw["env"], prior).or_else(|| {
                let (model, consumer) = linked?;
                job_source(model, consumer, span)
            })?;
            result.push_str(&input.value);
            if !inputs.contains(&input) {
                inputs.push(input)
            }
        }
        rest = &rest[end + 2..];
    }
    result.push_str(rest);
    (!inputs.is_empty()).then_some((result, inputs))
}

// 入力順には依存しない．全jobを得た後，直接のneedsにただ一つの生産元を要求する．
fn job_source(model: &ModelInput, consumer: usize, span: &str) -> Option<PathInput> {
    let name = span.strip_prefix("${{")?.strip_suffix("}}")?.trim();
    let (id, key) = name.strip_prefix("needs.")?.split_once(".outputs.")?;
    if !expression::is_legal_keyword(id) || !expression::is_legal_keyword(key) {
        return None;
    }
    let job = &model.jobs[consumer];
    if !job.needs.iter().any(|j| j == id) || !job.condition.is_empty() {
        return None;
    }
    let mut matches = model
        .jobs
        .iter()
        .filter(|j| j.run == job.run && j.original_id == id);
    let owner = matches.next()?;
    if matches.next().is_some()
        || owner.id != id
        || !owner.matrix.is_empty()
        || owner.unresolved_call.is_some()
        || owner.call_completion.is_some()
    {
        return None;
    }
    let assignment = owner.outputs.get(key)?;
    let value = if let Some(value) = expression::literal_template(assignment) {
        literal(&Value::Literal(value))?.to_owned()
    } else {
        closed_step_reference(assignment)?;
        source(assignment, &Json::Null, &owner.steps)?.value
    };
    Some(PathInput {
        source: PathSource::Needs {
            job: id.into(),
            key: key.into(),
        },
        value,
    })
}

pub(super) struct Pending {
    pub job: usize,
    pub step: usize,
    pub raw: Json,
    pub selectors: expansion::Bindings,
    pub matrix: Option<expansion::Bindings>,
    pub diagnostic: usize,
}

impl Pending {
    pub(super) fn finish(mut self, model: &mut ModelInput) {
        let job = &model.jobs[self.job];
        let prior = &job.steps[..self.step];
        let Some((path, inputs)) = resolve(&self.raw, prior, Some((model, self.job))) else {
            return;
        };
        self.raw["with"]["path"] = Json::String(path);
        let pos = job.steps[self.step].source.clone();
        // 再解決するのは版と入力構文の検査を通過した公式Actionだけ．
        let mut fresh = ModelInput {
            jobs: vec![],
            workflows: vec![],
            diagnostics: vec![],
        };
        let ops = super::operation(
            &self.raw,
            "",
            &super::RunContract {
                directory_resolved: true,
                fail_fast: crate::shell::FailFast::Unknown,
                shell: String::new(),
            },
            &self.selectors,
            self.matrix.as_ref(),
            &pos,
            prior,
            None,
            &mut fresh,
        );
        if !ops.iter().any(transfer) {
            return;
        }
        let step = &mut model.jobs[self.job].steps[self.step];
        step.operations = ops;
        step.path_inputs = inputs;
        // pendingは逆順で処理するため，保存した添字はそれ以前の診断を指し続ける．
        model
            .diagnostics
            .splice(self.diagnostic..=self.diagnostic, fresh.diagnostics);
    }
}

pub(super) fn transfer(op: &Operation) -> bool {
    matches!(
        op,
        Operation::Upload { .. } | Operation::Download { .. } | Operation::Cache { .. }
    )
}
