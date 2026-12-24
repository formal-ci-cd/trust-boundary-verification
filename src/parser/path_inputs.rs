//! with.path の式のうち，先行stepが成功したときの文字列を有限に置けるもの．
//! ファイルが存在するかや転送の成否は決めない．列挙した候補は実行時のslotでも照合する．
use super::{Operation, Step, closed_step_reference, expansion, expression, root_pattern};
use crate::{
    ir::{ModelInput, PathInput, PathSource},
    shell::{Instruction, Value},
};
use expression::Expr;
use serde_json::Value as Json;
use std::collections::BTreeSet;

fn literal(value: &Value) -> Option<&str> {
    let (Value::Literal(s) | Value::Template(s)) = value;
    // 再解釈，親参照，glob，改行による別パスの混入を許さない．
    // ./と終端の/はスロット・Cache版の照合まで元の表記を保つ．
    (!s.starts_with('/')
        && s.split('/').any(|p| !matches!(p, "" | "."))
        && s.split('/').all(|part| {
            part != ".."
                && part
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        }))
    .then_some(s)
}

// 同じ直列区間で直近に固定した単一のShell変数だけを参照する．
fn assigned<'a>(value: &'a Value, before: &'a [Instruction]) -> Option<&'a str> {
    let Value::Template(s) = value else {
        return literal(value);
    };
    let Some(tail) = s.strip_prefix('$') else {
        return literal(value);
    };
    let key = tail
        .strip_prefix('{')
        .and_then(|v| v.strip_suffix('}'))
        .unwrap_or(tail);
    for op in before.iter().rev() {
        match op {
            Instruction::Assign { variable, value } if variable == key => return literal(value),
            Instruction::Read { variable, .. } | Instruction::Digest { variable, .. }
                if variable == key =>
            {
                return None;
            }
            Instruction::Branch { .. } => return None,
            _ => {}
        }
    }
    None
}

// 成功しても末尾まで実行しないexitを含むプログラムは別扱い．
// 未設定をNoneとして残す．分岐の後に必ず実行する再代入は両分岐の値を上書きする．
fn final_value<'a>(
    ops: &'a [Instruction],
    key: &str,
    env: bool,
    mut current: BTreeSet<Option<&'a str>>,
) -> Result<BTreeSet<Option<&'a str>>, ()> {
    for (i, ins) in ops.iter().enumerate() {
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
                current = BTreeSet::from([assigned(value, &ops[..i])]);
            }
            Instruction::Environment { key: k, value } if env && k.eq_ignore_ascii_case(key) => {
                if k != key {
                    return Err(());
                }
                current = BTreeSet::from([assigned(value, &ops[..i])]);
            }
            _ => {}
        }
    }
    Ok(current)
}

fn on_success(expr: &Expr) -> bool {
    matches!(expr, Expr::Bool(true)) || matches!(expr, Expr::Function(name) if name == "success")
}

// 使用点から逆にたどり，全分岐で値を設定する最も近いstepを成功条件の起点にする．
// 後の条件付き再設定は候補を足すだけで，どれを使うかは実行時のenvスロットが決める．
fn environment<'a>(prior: &'a [Step], key: &str) -> Option<(usize, BTreeSet<Option<&'a str>>)> {
    let mut later: Vec<(&[Instruction], bool)> = Vec::new();
    for (i, step) in prior.iter().enumerate().rev() {
        let condition = expression::parse(&step.condition);
        if matches!(condition, Expr::Bool(false)) {
            continue;
        }
        let program = match step.operations.as_slice() {
            [Operation::Program { program }] => program,
            [
                Operation::Checkout
                | Operation::Upload { .. }
                | Operation::Download { .. }
                | Operation::Cache { .. }
                | Operation::NoEffect,
            ] => continue,
            _ => return None,
        };
        if !program
            .slots()
            .1
            .iter()
            .any(|k| k.eq_ignore_ascii_case(key))
        {
            continue;
        }
        if step.continue_on_error {
            return None;
        }
        let conditional = !on_success(&condition);
        let mut values =
            final_value(&program.instructions, key, true, BTreeSet::from([None])).ok()?;
        if conditional || values.contains(&None) {
            later.push((&program.instructions, conditional));
            continue;
        }
        for (ops, may_skip) in later.into_iter().rev() {
            let mut next = final_value(ops, key, true, values.clone()).ok()?;
            if may_skip {
                next.extend(values);
            }
            values = next;
        }
        return Some((i, values));
    }
    None
}

fn candidates(span: &str, local: &Json, prior: &[Step]) -> Option<Vec<PathInput>> {
    let (source, domain) = if let Some((id, key)) = closed_step_reference(span) {
        let mut matching = prior
            .iter()
            .enumerate()
            .filter(|(_, s)| s.explicit_id && s.id.eq_ignore_ascii_case(id));
        let (i, _) = matching.next()?;
        if matching.next().is_some() {
            return None;
        }
        let step = &prior[i];
        if !on_success(&expression::parse(&step.condition)) || step.continue_on_error {
            return None;
        }
        let [Operation::Program { program }] = step.operations.as_slice() else {
            return None;
        };
        let domain = final_value(&program.instructions, key, false, BTreeSet::from([None])).ok()?;
        (
            PathSource::Output {
                step: i,
                key: key.to_owned(),
            },
            domain,
        )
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
        let (step, domain) = environment(prior, key)?;
        (
            PathSource::Environment {
                step,
                key: key.to_owned(),
            },
            domain,
        )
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

// 直前のstepが既知のrunnerルートを単一の命令で書き出した場合だけ，
// 同じjobでパス全体として参照する．出力を別のrunnerへ持ち越さない．
fn rooted_slot(path: &str, local: &Json, prior: &[Step]) -> Option<PathInput> {
    let (last, rest) = prior.split_last()?;
    if last.continue_on_error || !on_success(&expression::parse(&last.condition)) {
        return None;
    }
    let [Operation::Program { program }] = last.operations.as_slice() else {
        return None;
    };
    let step = rest.len();
    let (source, template) = match program.instructions.as_slice() {
        [
            Instruction::Environment {
                key,
                value: Value::Template(s),
            },
        ] => {
            let name = path
                .strip_prefix("${{")?
                .strip_suffix("}}")?
                .trim()
                .strip_prefix("env.")?;
            let upper = name.to_ascii_uppercase();
            if name != key
                || !expression::is_legal_keyword(name)
                || local.get(name).is_some()
                || upper.starts_with("GITHUB_")
                || upper.starts_with("RUNNER_")
                || matches!(upper.as_str(), "NODE_OPTIONS" | "CI")
            {
                return None;
            }
            (
                PathSource::Environment {
                    step,
                    key: key.clone(),
                },
                s,
            )
        }
        [
            Instruction::Output {
                key,
                value: Value::Template(s),
            },
        ] => {
            let (id, name) = closed_step_reference(path)?;
            if !last.explicit_id
                || !last.id.eq_ignore_ascii_case(id)
                || name != key
                || rest
                    .iter()
                    .any(|p| p.explicit_id && p.id.eq_ignore_ascii_case(id))
            {
                return None;
            }
            (
                PathSource::Output {
                    step,
                    key: key.clone(),
                },
                s,
            )
        }
        _ => return None,
    };
    let (prefix, suffix) = template.split_once('/')?;
    let var = prefix.strip_prefix('$')?;
    let var = var
        .strip_prefix('{')
        .and_then(|s| s.strip_suffix('}'))
        .unwrap_or(var);
    if !matches!(
        var,
        "RUNNER_TEMP" | "RUNNER_TOOL_CACHE" | "GITHUB_WORKSPACE"
    ) {
        return None;
    }
    let root = last.shell_roots.get(var)?;
    literal(&Value::Literal(suffix.to_owned()))?;
    Some(PathInput {
        source,
        value: format!("{root}/{suffix}"),
    })
}

// 失敗後にも実行され得る式では，書込みの成功を使用点の前提にできない．
fn requires_success(raw: &Json) -> bool {
    // status関数が無い式はSMV上で暗黙のsuccess()と結合される．
    // 明示したsuccess()は必須のAND項だけを受け入れる．
    fn allowed(e: &Expr, required: bool) -> bool {
        match e {
            Expr::And(a, b) => allowed(a, required) && allowed(b, required),
            Expr::Equal(a, b, _) | Expr::Or(a, b) => allowed(a, false) && allowed(b, false),
            Expr::Not(a) => allowed(a, false),
            Expr::Function(name) => required && name == "success",
            Expr::Unsupported(_) => false,
            _ => true,
        }
    }
    match &raw["if"] {
        Json::Null | Json::Bool(_) => true,
        Json::String(s) if !s.trim().is_empty() => allowed(&expression::parse(s), true),
        _ => false,
    }
}

pub(super) fn resolve(
    raw: &Json,
    prior: &[Step],
    linked: Option<(&ModelInput, usize)>,
) -> Option<(String, Vec<PathInput>)> {
    if !requires_success(raw) {
        return None;
    }
    let mut rest = raw["with"]["path"].as_str()?;
    if let Some(slot) = rooted_slot(rest, &raw["env"], prior) {
        return Some((slot.value.clone(), vec![slot]));
    }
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
        if !requires_success(&self.raw) {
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
        // 保留中のenvはjob既定値を含む．実行時の値に優先するのは当該stepの上書きだけ．
        if let Some(env) = self.raw["env"].as_object_mut() {
            env.retain(|key, _| job.steps[self.step].env_overrides.contains_key(key));
        }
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
                None,
                None,
                false,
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

/// C:\Users 以下など，先頭から固定された絶対パス．内部名はworkspaceやHOMEに重ねない．
pub(super) fn windows_absolute(entry: &str) -> Option<String> {
    let body = crate::artifact_path::body(entry);
    let clean = body.replace('\\', "/");
    let (drive, rest) = clean.split_once(":/")?;
    if drive.len() != 1 || !drive.as_bytes()[0].is_ascii_alphabetic() {
        return None;
    }
    let components: Vec<_> = rest.trim_end_matches('/').split('/').collect();
    let min = match components[0] {
        "Users" => 3,
        "Program Files" | "Program Files (x86)" => 2,
        _ => return None,
    };
    if components.len() < min
        || components.iter().any(|part| {
            part.is_empty()
                || matches!(
                    part.split('.')
                        .next()
                        .unwrap_or_default()
                        .to_ascii_uppercase()
                        .as_str(),
                    "CON"
                        | "PRN"
                        | "AUX"
                        | "NUL"
                        | "COM1"
                        | "COM2"
                        | "COM3"
                        | "COM4"
                        | "COM5"
                        | "COM6"
                        | "COM7"
                        | "COM8"
                        | "COM9"
                        | "LPT1"
                        | "LPT2"
                        | "LPT3"
                        | "LPT4"
                        | "LPT5"
                        | "LPT6"
                        | "LPT7"
                        | "LPT8"
                        | "LPT9"
                )
                || part.ends_with(['.', ' '])
                || !part
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._- ()".contains(&b))
        })
    {
        return None;
    }
    let sign = if crate::artifact_path::is_excluded(entry) {
        "!"
    } else {
        ""
    };
    Some(format!(
        "{sign}/windows-drive/{}/{rest}",
        drive.to_ascii_uppercase()
    ))
}
