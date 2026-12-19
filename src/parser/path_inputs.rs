//! with.path の式のうち，先行stepが成功したときの文字列を有限に置けるもの．
//! ファイルが存在するかや転送の成否は決めない．列挙した候補は実行時のslotでも照合する．
use super::{Operation, Step, closed_step_reference, expansion, expression, root_pattern};
use crate::{
    ir::{ModelInput, PathInput, PathSource},
    shell::{Instruction, Value},
};
use serde_json::Value as Json;
use std::collections::BTreeSet;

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
// 未設定をNoneとして残す．分岐の後に必ず実行する再代入は両分岐の値を上書きする．
fn final_value<'a>(
    ops: &'a [Instruction],
    key: &str,
    env: bool,
    mut current: BTreeSet<Option<&'a str>>,
) -> Result<BTreeSet<Option<&'a str>>, ()> {
    for ins in ops {
        match ins {
            Instruction::Exit { .. } => return Err(()),
            Instruction::Branch { yes, no, .. } => {
                let left = final_value(yes, key, env, current.clone())?;
                current = final_value(no, key, env, current)?;
                current.extend(left);
            }
            Instruction::Output { key: k, value } if !env && k.eq_ignore_ascii_case(key) => {
                if k != key {
                    return Err(());
                }
                current = BTreeSet::from([literal(value)]);
            }
            Instruction::Environment { key: k, value } if env && k.eq_ignore_ascii_case(key) => {
                if k != key {
                    return Err(());
                }
                current = BTreeSet::from([literal(value)]);
            }
            _ => {}
        }
    }
    Ok(current)
}

fn candidates(span: &str, local: &Json, prior: &[Step]) -> Option<Vec<PathInput>> {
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
    let domain = final_value(&program.instructions, key, env, BTreeSet::from([None])).ok()?;
    let source = if env {
        PathSource::Environment {
            step: owner,
            key: key.to_owned(),
        }
    } else {
        PathSource::Output {
            step: owner,
            key: key.to_owned(),
        }
    };
    domain
        .into_iter()
        .map(|value| {
            Some(PathInput {
                source: source.clone(),
                value: value?.to_owned(),
            })
        })
        .collect()
}

fn source(span: &str, local: &Json, prior: &[Step]) -> Option<PathInput> {
    let mut options = candidates(span, local, prior)?;
    (options.len() == 1).then(|| options.pop().unwrap())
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
    /// 1つの参照が複数の値を取り得るとき，パスの候補を有限個に分ける．
    /// コマンド中の異なる代入を同時に実行されたと仮定しない．
    fn alternatives(&self, prior: &[Step]) -> Option<Vec<(String, PathInput)>> {
        if !self.raw["if"].is_null() {
            return None;
        }
        let with = &self.raw["with"];
        let expr = with["path"].as_str()?;
        if expr.contains(['\n', '\r'])
            || ["name", "key", "restore-keys", "artifact-ids", "pattern"]
                .iter()
                .any(|k| with[*k].as_str().is_some_and(|s| s.contains("${{")))
        {
            return None;
        }
        let i = expr.find("${{")?;
        let end = expansion::expression_end(expr, i + 3)? + 2;
        if expr[end..].contains("${{") {
            return None;
        }
        let options = candidates(&expr[i..end], &self.raw["env"], prior)?;
        if options.len() < 2 {
            return None;
        }
        Some(
            options
                .into_iter()
                .map(|arg| (format!("{}{}{}", &expr[..i], arg.value, &expr[end..]), arg))
                .collect(),
        )
    }

    pub(super) fn finish(mut self, model: &mut ModelInput) {
        let job = &model.jobs[self.job];
        let prior = &job.steps[..self.step];
        let mut fixed = Vec::new();
        let mut cases = Vec::new();
        let paths = if let Some((path, inputs)) = resolve(&self.raw, prior, Some((model, self.job)))
        {
            fixed = inputs;
            vec![path]
        } else if let Some(variants) = self.alternatives(prior) {
            let (paths, bindings) = variants.into_iter().unzip();
            cases = bindings;
            paths
        } else {
            return;
        };
        let pos = job.steps[self.step].source.clone();
        let mut fresh = ModelInput {
            jobs: vec![],
            workflows: vec![],
            diagnostics: vec![],
        };
        let mut ops = Vec::new();
        let mut roots = BTreeSet::new();
        for path in paths {
            self.raw["with"]["path"] = Json::String(path);
            let mut row = super::operation(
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
            if row.len() != 1 || !transfer(&row[0]) {
                return;
            }
            if !cases.is_empty() {
                let path = match &row[0] {
                    Operation::Upload { paths, .. } if paths.len() == 1 => &paths[0],
                    Operation::Cache {
                        path, cache_paths, ..
                    } if cache_paths.is_empty() => path,
                    Operation::Download {
                        path,
                        collection: None,
                        ..
                    } => path,
                    _ => return,
                };
                if !roots.insert(path.clone()) {
                    return;
                }
            }
            ops.append(&mut row);
        }
        let step = &mut model.jobs[self.job].steps[self.step];
        step.operations = ops;
        step.path_inputs = fixed;
        step.path_cases = cases;
        // pendingは逆順で処理し，元の診断位置を保つ．
        fresh
            .diagnostics
            .dedup_by(|a, b| a.code == b.code && a.message == b.message);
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
