//! 再利用workflowを同じrun内の独立jobへ展開する．呼出し前後の待機点もIRへ残す．
use super::{permissions, strings};
use crate::{expansion, ir::*};
use serde_json::{Map, Value, json};
use std::{
    collections::BTreeMap,
    fs,
    path::{Path, PathBuf},
};

#[derive(Clone, Default)]
pub(super) struct Context {
    pub control_only: bool,
    pub unresolved_call: Option<String>,
    pub source: String,
    pub gates: Vec<String>,
    pub completion: Option<CallCompletion>,
    pub ceilings: Vec<Option<BTreeMap<String, String>>>,
    pub env: Option<Value>,
    pub defaults: Option<Value>,
    pub notes: Vec<(String, String)>,
    pub job_limit: Option<usize>,
}

pub(super) fn expand(
    source: &Path,
    raw: &mut Value,
    sources: &BTreeMap<String, PathBuf>,
    job_limit: Option<usize>,
    control_only: bool,
) -> Result<BTreeMap<String, Context>, String> {
    let mut contexts = BTreeMap::new();
    let mut stack = vec![fs::canonicalize(source).map_err(|e| e.to_string())?];
    let original = raw["jobs"]
        .as_object()
        .ok_or("jobs mappingが必要です")?
        .clone();
    let mut jobs = Map::new();
    for (id, job) in original {
        visit(
            source,
            &id,
            job,
            raw,
            Context {
                job_limit,
                control_only,
                ..Default::default()
            },
            sources,
            &mut stack,
            &mut jobs,
            &mut contexts,
        )?;
    }
    raw["jobs"] = Value::Object(jobs);
    Ok(contexts)
}

fn insert(
    jobs: &mut Map<String, Value>,
    contexts: &mut BTreeMap<String, Context>,
    id: &str,
    job: Value,
    context: Context,
) -> Result<(), String> {
    if jobs.insert(id.into(), job).is_some() {
        return Err(format!("再利用workflowの展開job名が衝突しました: {id}"));
    }
    contexts.insert(id.into(), context);
    Ok(())
}

// needs参照だけを名前空間へ移し，run本文の任意文字列は書き換えない．
fn rewrite(
    expression: &str,
    prefix: &str,
    target: &str,
    names: &BTreeMap<String, String>,
) -> String {
    let mut output = String::new();
    let mut quoted = false;
    let mut i = 0;
    while i < expression.len() {
        let ch = expression[i..].chars().next().unwrap();
        if ch == '\'' {
            if quoted && expression[i..].starts_with("''") {
                output.push_str("''");
                i += 2;
                continue;
            }
            quoted = !quoted;
        }
        let replacement = if !quoted {
            names.iter().find_map(|(old, new)| {
                let key = if prefix == "inputs" {
                    format!("inputs.{old}")
                } else {
                    format!("{prefix}.{old}.")
                };
                let boundary = prefix != "inputs"
                    || expression
                        .get(i + key.len()..)
                        .and_then(|rest| rest.chars().next())
                        .is_none_or(|ch| {
                            !(ch.is_ascii_alphanumeric() || matches!(ch, '_' | '-' | '.'))
                        });
                (expression[i..].starts_with(&key) && boundary).then(|| {
                    (
                        key.len(),
                        if prefix == "inputs" {
                            format!("({new})")
                        } else {
                            format!("{target}.{new}.")
                        },
                    )
                })
            })
        } else {
            None
        };
        if let Some((length, text)) = replacement {
            output.push_str(&text);
            i += length;
        } else {
            output.push(ch);
            i += ch.len_utf8();
        }
    }
    output
}
fn rename(value: &mut Value, names: &BTreeMap<String, String>) {
    match value {
        Value::String(text) => {
            *text =
                expansion::rewrite_expressions(text, |expr| rewrite(expr, "needs", "needs", names));
        }
        Value::Array(items) => items.iter_mut().for_each(|v| rename(v, names)),
        Value::Object(items) => {
            for (key, value) in items {
                if key == "if" {
                    if let Value::String(text) = value {
                        if !text.contains("${{") {
                            *text = rewrite(text, "needs", "needs", names);
                            continue;
                        }
                    }
                }
                rename(value, names);
            }
        }
        _ => {}
    }
}

// 入力値のテキストを再評価せず，入力参照そのものを呼出し待機点のoutput参照へ移す．
fn alias_inputs(value: &mut Value, names: &BTreeMap<String, String>) {
    match value {
        Value::String(text) => {
            *text = expansion::rewrite_expressions(text, |expr| rewrite(expr, "inputs", "", names));
        }
        Value::Array(items) => items.iter_mut().for_each(|v| alias_inputs(v, names)),
        Value::Object(items) => items.values_mut().for_each(|v| alias_inputs(v, names)),
        _ => {}
    }
}

fn boolean_expression(expr: &crate::expression::Expr, workflow: &Value) -> bool {
    use crate::expression::Expr;
    match expr {
        Expr::Bool(_) | Expr::Equal(..) | Expr::Not(_) => true,
        Expr::And(a, b) | Expr::Or(a, b) => {
            boolean_expression(a, workflow) && boolean_expression(b, workflow)
        }
        Expr::Reference(name) if name == "github.event.pull_request.draft" => true,
        Expr::Reference(name) => name.strip_prefix("inputs.").is_some_and(|key| {
            ["workflow_call", "workflow_dispatch"]
                .into_iter()
                .any(|event| workflow["on"][event]["inputs"][key]["type"] == "boolean")
        }),
        _ => false,
    }
}

// 既定のneeds成功待機がproducerの実行を保証する場合だけ，定数outputをwithへ埋め込む．
fn bind_needed_literals(job: &mut Value, workflow: &Value) {
    if !matches!(
        crate::expression::parse(&super::text(&job["if"])),
        crate::expression::Expr::Bool(_)
    ) {
        return;
    }
    let mut values = BTreeMap::new();
    for owner in strings(&job["needs"]) {
        let producer = &workflow["jobs"][&owner];
        if !producer["uses"].is_null() || !producer["strategy"]["matrix"].is_null() {
            continue;
        }
        if let Some(outputs) = producer["outputs"].as_object() {
            for (key, value) in outputs {
                if let Some(value) = value.as_str().and_then(crate::expression::literal_template) {
                    values.insert(format!("needs.{owner}.outputs.{key}"), value);
                }
            }
        }
    }
    if let Some(inputs) = job["with"].as_object_mut() {
        for value in inputs.values_mut() {
            if let Some(text) = value.as_str() {
                *value = Value::String(expansion::render_template(text, |key| {
                    values.get(key).map(String::as_str)
                }));
            }
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn visit(
    source: &Path,
    id: &str,
    mut job: Value,
    workflow: &Value,
    context: Context,
    sources: &BTreeMap<String, PathBuf>,
    stack: &mut Vec<PathBuf>,
    jobs: &mut Map<String, Value>,
    contexts: &mut BTreeMap<String, Context>,
) -> Result<(), String> {
    let Some(reference) = job["uses"].as_str().map(str::to_owned) else {
        return insert(jobs, contexts, id, job, context);
    };
    if job.get("continue-on-error").is_some() {
        return Err(format!(
            "{id}: unsupported-job-failure-policy: 再利用workflow呼出し側のcontinue-on-errorには未対応です"
        ));
    }
    // 入れ子の呼出しやstatus関数を含む条件へ，この限定した事前評価を広げない．
    if context.gates.is_empty() {
        bind_needed_literals(&mut job, workflow);
    }
    if !job["strategy"].is_null() {
        let choices = expansion::matrix_with_limit(&job["strategy"]["matrix"], context.job_limit)?;
        let gate = format!("{id}__matrix_enter");
        let enter =
            json!({"runs-on":"ubuntu-latest","steps":[],"needs":job["needs"],"if":job["if"]});
        insert(jobs, contexts, &gate, enter, context.clone())?;
        let mut children = Vec::new();
        for (mi, matrix) in choices.into_iter().enumerate() {
            let bindings = matrix
                .into_iter()
                .map(|(key, value)| (format!("matrix.{key}"), value))
                .collect();
            let mut instance = expansion::value(&job, &bindings);
            instance.as_object_mut().unwrap().remove("strategy");
            instance["if"] = Value::Null;
            let mut needs = strings(&instance["needs"]);
            needs.push(gate.clone());
            instance["needs"] = json!(needs);
            let child = format!("{id}__matrix{mi}");
            let mut child_context = context.clone();
            child_context.gates.push(gate.clone());
            child_context.notes.push(("reusable-matrix".into(),
                "呼出しmatrixの各jobを展開．呼出し間のfail-fast・max-parallel・最終output集約は未モデル化".into()));
            visit(
                source,
                &child,
                instance,
                workflow,
                child_context,
                sources,
                stack,
                jobs,
                contexts,
            )?;
            children.push(child);
        }
        let mut needs = children.clone();
        needs.push(gate.clone());
        let mut summary = context;
        summary.completion = Some(CallCompletion { gate, children });
        summary.notes.push((
            "reusable-matrix".into(),
            "再利用workflowのmatrix outputの最終完了順による集約は未モデル化".into(),
        ));
        return insert(
            jobs,
            contexts,
            id,
            json!({"runs-on":"ubuntu-latest","steps":[],"needs":needs,"if":"always()","permissions":{}}),
            summary,
        );
    }
    // 原本がない外部参照だけに適用．登録済みの参照は必ず実際の入力を検査する．
    static EXTERNAL: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"^[a-zA-Z0-9][a-zA-Z0-9-]*/[a-zA-Z0-9_.-]+/\.github/workflows/[a-zA-Z0-9_.-]+\.ya?ml@[a-zA-Z0-9_][a-zA-Z0-9_./-]*$").unwrap()
    });
    if context.control_only
        && !sources.contains_key(&reference)
        && EXTERNAL.is_match(&reference)
        && !reference.contains("..")
        && !reference.contains("//")
        && !reference.contains("/./")
        && !reference.ends_with('/')
        && !reference.ends_with('.')
    {
        if job.get("steps").is_some() || job.get("runs-on").is_some() {
            return Err(format!(
                "{id}: workflow呼出しにstepsまたはruns-onを混在できません"
            ));
        }
        let mut boundary = context;
        boundary.unresolved_call = Some(reference.clone());
        boundary.notes.push((
            "external-call-control-only".into(),
            format!(
                "{reference} の原本なし．呼出しの成否だけを表現し，内部の処理・共有物・出力は未表現"
            ),
        ));
        let summary = json!({"steps":[], "if":job["if"],"needs":job["needs"],
            "permissions":job["permissions"]});
        return insert(jobs, contexts, id, summary, boundary);
    }
    let target = if let Some(name) = reference.strip_prefix("./.github/workflows/") {
        if name.contains('/') || name.contains('\\') || name == ".." {
            return Err("再利用workflowのローカル参照が不正です".into());
        }
        let directory = source.parent().ok_or("workflowの親directoryがありません")?;
        let target =
            fs::canonicalize(directory.join(name)).map_err(|e| format!("{reference}: {e}"))?;
        if !target.starts_with(fs::canonicalize(directory).map_err(|e| e.to_string())?) {
            return Err("再利用workflow参照が入力directory外を指しています".into());
        }
        target
    } else {
        sources.get(&reference).cloned().ok_or(format!(
            "{id}: 外部再利用workflowの原本が必要です: {reference}（--workflow-source REF=PATH）"
        ))?
    };
    let target = fs::canonicalize(target).map_err(|e| e.to_string())?;
    if stack.contains(&target) || stack.len() >= 10 {
        return Err("再利用workflowが循環しているか，呼出し階層が10を超えています".into());
    }
    if fs::metadata(&target).map_err(|e| e.to_string())?.len() > 4 * 1024 * 1024 {
        return Err("再利用workflowのYAMLは4 MiB以下にしてください".into());
    }
    let mut called: Value =
        super::action_yaml(&fs::read_to_string(&target).map_err(|e| e.to_string())?)?;
    if !called["on"]
        .as_object()
        .is_some_and(|m| m.contains_key("workflow_call"))
        && called["on"] != "workflow_call"
        && !called["on"].as_array().is_some_and(|events| {
            events.iter().all(Value::is_string) && events.iter().any(|e| e == "workflow_call")
        })
    {
        return Err(format!("{reference}: workflow_call宣言がありません"));
    }
    let spec = called["on"]["workflow_call"].clone();
    let input_specs = spec["inputs"].as_object().cloned().unwrap_or_default();
    let passed = job["with"].as_object().cloned().unwrap_or_default();
    if passed.keys().any(|key| !input_specs.contains_key(key)) {
        return Err(format!("{id}: 再利用workflowに未定義inputを渡しています"));
    }
    let gate = format!("{id}__enter");
    let mut captured_inputs = Map::new();
    let mut input_expressions = BTreeMap::new();
    let mut bindings = expansion::Bindings::new();
    for (name, definition) in input_specs {
        let value = passed
            .get(&name)
            .cloned()
            .unwrap_or_else(|| definition["default"].clone());
        if value.is_null() && definition["required"] == true {
            return Err(format!("{id}: 必須inputがありません: {name}"));
        }
        if value.as_str().is_some_and(|s| s.contains("${{")) {
            if definition["type"] != "string"
                && !(definition["type"] == "boolean"
                    && boolean_expression(
                        &crate::expression::parse(value.as_str().unwrap()),
                        workflow,
                    ))
            {
                return Err(format!("{id}: 動的inputの型を確認できません: {name}"));
            }
            captured_inputs.insert(name.clone(), value);
            input_expressions.insert(
                name.clone(),
                format!(
                    "needs.{gate}.outputs.{name}{}",
                    if definition["type"] == "boolean" {
                        " == 'true'"
                    } else {
                        ""
                    }
                ),
            );
            bindings.insert(
                format!("inputs.{name}"),
                expansion::Binding::string(format!("${{{{ needs.{gate}.outputs.{name} }}}}")),
            );
            continue;
        }
        let value = if value.is_null() {
            match definition["type"].as_str() {
                Some("boolean") => Value::Bool(false),
                Some("number") => json!(0),
                _ => json!(""),
            }
        } else {
            value
        };
        let valid = match definition["type"].as_str() {
            Some("boolean") => value.is_boolean(),
            Some("number") => value.is_number(),
            Some("string") => value.is_string(),
            _ => false,
        };
        if !valid {
            return Err(format!("{id}: inputの型が一致しません: {name}"));
        }
        input_expressions.insert(
            name.clone(),
            if let Some(text) = value.as_str() {
                format!("'{}'", text.replace('\'', "''"))
            } else {
                value.to_string()
            },
        );
        let env = json!({format!("inputs.{name}"):value});
        bindings.extend(expansion::environment(&env)?);
    }
    if let Some(jobs) = called["jobs"].as_object_mut() {
        for inner in jobs.values_mut() {
            // ifは単独式なので，引用符内のテキストと区別してinput参照を束縛する．
            if let Some(Value::String(condition)) = inner.get_mut("if") {
                if !condition.is_empty() && !condition.contains("${{") {
                    *condition = format!("${{{{ {condition} }}}}");
                }
            }
            // 借用時に存在しないstepsをnullとして追加すると，入れ子の呼出しを通常jobと誤認する．
            if let Some(steps) = inner.get_mut("steps").and_then(Value::as_array_mut) {
                for step in steps {
                    if let Some(Value::String(condition)) = step.get_mut("if") {
                        if !condition.is_empty() && !condition.contains("${{") {
                            *condition = format!("${{{{ {condition} }}}}");
                        }
                    }
                }
            }
            if let Some(matrix) = inner.get_mut("strategy").and_then(|v| v.get_mut("matrix")) {
                super::matrix::bind_inputs(matrix, &bindings)?;
            }
        }
    }
    called = expansion::value(&called, &bindings);
    alias_inputs(&mut called, &input_expressions);
    let called_jobs = called["jobs"]
        .as_object()
        .ok_or("呼出し先にjobsがありません")?
        .clone();
    let names: BTreeMap<_, _> = called_jobs
        .keys()
        .map(|name| (name.clone(), format!("{id}__{name}")))
        .collect();
    let caller_permissions = job.get("permissions").unwrap_or(&workflow["permissions"]);
    let mut ceiling = context.ceilings.clone();
    ceiling.push(permissions(caller_permissions)?);
    let mut enter = json!({"runs-on":"ubuntu-latest","steps":[],"needs":job["needs"],"if":job["if"],"outputs":captured_inputs});
    if enter["needs"].is_null() {
        enter["needs"] = json!([]);
    }
    let mut gate_context = context.clone();
    if !reference.starts_with("./")
        && !reference.rsplit_once('@').is_some_and(|(_, version)| {
            version.len() == 40 && version.bytes().all(|b| b.is_ascii_hexdigit())
        })
    {
        gate_context.notes.push((
            "reusable-external-resolution".into(),
            "branch・tag参照の保存済み原本を使用．元実行時の参照SHAは未確認".into(),
        ));
    }
    gate_context.source = format!("{}:jobs.{id}:call", source.display());
    insert(jobs, contexts, &gate, enter, gate_context)?;
    stack.push(target.clone());
    for (name, mut inner) in called_jobs {
        let needs = strings(&inner["needs"])
            .iter()
            .map(|name| {
                names
                    .get(name)
                    .cloned()
                    .ok_or(format!("呼出し先のneedsが未定義です: {name}"))
            })
            .collect::<Result<Vec<_>, _>>()?;
        rename(&mut inner, &names);
        let mut needs = needs;
        needs.push(gate.clone());
        inner["needs"] = json!(needs);
        if inner["permissions"].is_null() {
            inner["permissions"] = if called["permissions"].is_null() {
                caller_permissions.clone()
            } else {
                called["permissions"].clone()
            };
        }
        if let Some(requested) = permissions(&inner["permissions"])? {
            for maximum in ceiling.iter().flatten() {
                for (scope, level) in &requested {
                    let allowed = maximum
                        .get(scope)
                        .or(maximum.get("*"))
                        .map(String::as_str)
                        .unwrap_or("none");
                    let rank = |s: &str| match s {
                        "write" => 2,
                        "read" => 1,
                        _ => 0,
                    };
                    if rank(level) > rank(allowed) {
                        return Err(format!(
                            "{id}: 呼出し先permissionsが呼出し元の制限を超えます: {scope}"
                        ));
                    }
                }
            }
        }
        let limit = job.get("cache-mode").or(workflow.get("cache-mode"));
        if inner["cache-mode"].is_null() {
            inner["cache-mode"] = called
                .get("cache-mode")
                .cloned()
                .or_else(|| limit.cloned())
                .unwrap_or(Value::Null);
        }
        if let (Some(limit), Some(requested)) =
            (limit.and_then(Value::as_str), inner["cache-mode"].as_str())
        {
            let rights = |mode: &str| match mode {
                "none" => 0,
                "read" => 1,
                "write-only" => 2,
                "write" => 3,
                _ => 255,
            };
            if rights(limit) == 255
                || rights(requested) == 255
                || rights(requested) & !rights(limit) != 0
            {
                return Err(format!(
                    "{id}: 呼出し先cache-modeが呼出し元の制限を超えます"
                ));
            }
        }
        let mut gates = context.gates.clone();
        gates.push(gate.clone());
        let inner_context = Context {
            control_only: context.control_only,
            unresolved_call: None,
            source: format!("{}:jobs.{name}（caller {id}）", target.display()),
            gates,
            completion: None,
            ceilings: ceiling.clone(),
            job_limit: context.job_limit,
            env: Some(called["env"].clone()),
            defaults: Some(if called["defaults"].is_null() {
                json!({})
            } else {
                json!({"defaults":called["defaults"]})
            }),
            notes: {
                let mut notes = context.notes.clone();
                if !captured_inputs.is_empty() {
                    notes.push(("reusable-input-context".into(),
                        "動的inputを呼出し待機点のoutput経由で保持．複合式内のinputs参照は一部未対応".into()));
                }
                if !called["concurrency"].is_null() {
                    notes.push((
                        "reusable-concurrency".into(),
                        "呼出し先workflow固有の取消・待機は未モデル化".into(),
                    ));
                }
                if !job["secrets"].is_null() {
                    notes.push((
                        "reusable-secrets".into(),
                        "呼出し先へのsecret値の受渡しは未モデル化".into(),
                    ));
                }
                notes
            },
        };
        visit(
            &target,
            &names[&name],
            inner,
            &called,
            inner_context,
            sources,
            stack,
            jobs,
            contexts,
        )?;
    }
    stack.pop();
    let children: Vec<_> = names.values().cloned().collect();
    let mut outputs = Map::new();
    if let Some(definitions) = spec["outputs"].as_object() {
        for (name, output) in definitions {
            let mut value = output["value"].clone();
            if let Value::String(text) = &mut value {
                *text = expansion::rewrite_expressions(text, |expr| {
                    rewrite(expr, "jobs", "needs", &names)
                });
            }
            outputs.insert(name.clone(), value);
        }
    }
    let mut completion_needs = children.clone();
    completion_needs.push(gate.clone());
    job = json!({"runs-on":"ubuntu-latest","steps":[],"needs":completion_needs,
        "outputs":outputs,"if":"always()","permissions":{}});
    let mut completion = context;
    completion.source = format!("{}:jobs.{id}:return", source.display());
    completion.completion = Some(CallCompletion { gate, children });
    insert(jobs, contexts, id, job, completion)
}
