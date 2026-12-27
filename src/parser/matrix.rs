//! JSONで指定したmatrixを有限候補へ展開し，先行jobの出力との等値条件を保持する．
use crate::{
    expression::{self, Expr},
    shell::{self, Instruction, Value as ShellValue},
};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

pub(super) type Variant = (Value, Vec<(String, String)>);

pub(super) fn variants(
    value: &Value,
    workflow: &Value,
    workflow_defaults: &BTreeMap<String, Option<&Value>>,
    domain: &mut Option<super::matrix_domain::Domain>,
    needs: &Value,
) -> Result<Vec<Variant>, String> {
    match value {
        Value::String(raw) if raw.trim().starts_with("${{") => {
            let expr = raw
                .trim()
                .strip_prefix("${{")
                .and_then(|s| s.strip_suffix("}}"))
                .ok_or("matrix式の括弧が不正です")?
                .trim();
            let argument = expr
                .strip_suffix(')')
                .filter(|_| expr.to_ascii_lowercase().starts_with("fromjson("))
                .map(|s| s[9..].trim())
                .ok_or("matrix式はfromJSONのみ対応します")?;
            let parsed = expression::parse(argument);
            if let Expr::Text(json) = &parsed {
                return Ok(vec![(
                    serde_json::from_str(json).map_err(|e| format!("matrix JSON: {e}"))?,
                    vec![],
                )]);
            }
            // 直接参照だけに外部指定の候補を許す．混合式では全分岐の候補を
            // 静的に確定し，行の選択には元の式と実行中の出力を使う．
            let direct = argument
                .strip_prefix("needs.")
                .filter(|_| matches!(&parsed, Expr::Reference(_)));
            let mixed = direct.is_none() && reads_output(&parsed);
            let values = if let Some(rest) = direct {
                output_values(
                    rest,
                    workflow,
                    workflow_defaults,
                    domain.as_mut(),
                    needs,
                    false,
                )?
            } else {
                // 共通の字句検査に加え，strategyで許す参照はselector_valuesで限定する．
                if mixed
                    && expression::has_unverifiable_expression(
                        argument,
                        expression::Scope::StepsWith,
                    )
                {
                    return Err("matrix選択式の構文を確認できません".into());
                }
                selector_values(&parsed, workflow, &|rest| {
                    output_values(rest, workflow, workflow_defaults, None, needs, true)
                })?
                .into_iter()
                .map(|(json, _)| json)
                .collect()
            };
            values
                .into_iter()
                .map(|json| {
                    let value: Value =
                        serde_json::from_str(&json).map_err(|e| format!("matrix JSON: {e}"))?;
                    if mixed && (json.contains("${{") || !(value.is_array() || value.is_object())) {
                        return Err("matrix選択式には固定のJSON配列かobjectが必要です".into());
                    }
                    Ok((value, vec![(argument.into(), json)]))
                })
                .collect()
        }
        Value::Object(items) => {
            let mut result = vec![(serde_json::json!({}), vec![])];
            for (name, item) in items {
                let alternatives = variants(item, workflow, workflow_defaults, domain, needs)?;
                let mut next = Vec::new();
                for (current, guards) in result {
                    for (value, extra) in &alternatives {
                        let mut current = current.clone();
                        current[name] = value.clone();
                        let mut guards = guards.clone();
                        guards.extend(extra.clone());
                        if domain.is_some() && next.len() >= 4096 {
                            return Err("matrix候補の組合せ上限を超えました".into());
                        }
                        next.push((current, guards));
                    }
                }
                result = next;
            }
            Ok(result)
        }
        _ => Ok(vec![(value.clone(), vec![])]),
    }
}

fn output_values(
    rest: &str,
    workflow: &Value,
    workflow_defaults: &BTreeMap<String, Option<&Value>>,
    domain: Option<&mut super::matrix_domain::Domain>,
    needs: &Value,
    mixed: bool,
) -> Result<BTreeSet<String>, String> {
    let (owner, key) = rest
        .split_once(".outputs.")
        .ok_or("matrixのjob output参照が不正です")?;
    let owner_job = &workflow["jobs"][owner];
    let direct = needs == owner
        || needs
            .as_array()
            .is_some_and(|a| a.iter().any(|n| n == owner));
    if mixed
        && (!direct
            || owner_job["strategy"].get("matrix").is_some()
            || !expression::is_legal_keyword(owner)
            || !expression::is_legal_keyword(key)
            || owner_job["outputs"]
                .as_object()
                .is_some_and(|map| map.keys().filter(|k| k.eq_ignore_ascii_case(key)).count() != 1))
    {
        return Err("matrix選択式には直接needsの単一jobの一意な出力が必要です".into());
    }
    let output = owner_job["outputs"][key]
        .as_str()
        .ok_or("matrixを生成するjob outputがありません")?;
    if let Some(json) = expression::literal_template(output) {
        return Ok(BTreeSet::from([json]));
    }
    let (step, slot) = expression::step_output_template(output)
        .ok_or("matrix生成outputは直接のstep output参照のみ対応します")?;
    if let Some(d) = domain
        && let Some(values) = d.values(owner, step, slot, needs)?
    {
        return Ok(values);
    }
    let steps = owner_job["steps"]
        .as_array()
        .ok_or("matrixを生成するrun stepがありません")?;
    let producer_step = steps
        .iter()
        .find(|item| item["id"] == step)
        .ok_or("matrixを生成するrun stepがありません")?;
    let producer = producer_step["run"]
        .as_str()
        .ok_or("matrixを生成するrun stepがありません")?;
    // Actions式はShellの引用符より先に展開されるため，単一引用でも定数とは限らない．
    if mixed && producer.contains("${{") {
        return Err("matrix選択式の生成Shellに未解決の式があります".into());
    }
    // 生成Shellの候補確定も，そのstepの実効fail-fastを使う（RC2-A: 暗黙にEnabledを渡さない）。
    // 優先順は producer step の shell → producer job の defaults → producer が属する
    // workflow の defaults（再利用 inline job は呼出し先 defaults）で、通常 job と揃える（RCI-2）。
    // runs-onが解決できないjobはUnknownとし，従来どおり閉じた形だけを受理する。
    let os = super::runner_os(owner_job["runs-on"].as_str().unwrap_or("")).unwrap_or("Unknown");
    let defaults = workflow_defaults.get(owner).copied().flatten();
    let fail_fast = super::run_fail_fast(producer_step, Some(owner_job), defaults, os);
    let program = shell::parse_with(producer, fail_fast)
        .map_err(|_| "matrix生成Shellの有限候補を確定できません")?;
    let mut values = BTreeSet::new();
    let mut local = BTreeSet::new();
    collect(
        &program.instructions,
        slot,
        &mut values,
        &mut BTreeMap::new(),
        &mut local,
    )?;
    if mixed || !local.is_empty() {
        // 末尾の出力や本文の set -e だけでは，局所変数の構文を保証できない．
        let shell = super::explicit_run_shell(producer_step, Some(owner_job), defaults);
        if !local.is_empty() && !super::uses_sh_syntax(shell, os) {
            return Err("matrix生成Shellでの局所変数はbash/shのみ対応します".into());
        }
        let matches = steps
            .iter()
            .filter_map(|s| s["id"].as_str())
            .filter(|id| id.eq_ignore_ascii_case(step))
            .count();
        if owner_job["strategy"].get("matrix").is_some() || !direct || matches != 1 {
            return Err(
                "局所変数または選択式のmatrixは直接needsにある単一jobの一意な出力stepが必要です"
                    .into(),
            );
        }
        validate_local_source(producer, slot, &local)?;
    }
    if values.is_empty() {
        return Err("matrixを生成するoutput候補がありません".into());
    }
    Ok(values)
}

pub(super) fn reads_output(expr: &Expr) -> bool {
    match expr {
        Expr::Reference(name) => name.starts_with("needs."),
        Expr::And(a, b) | Expr::Or(a, b) => reads_output(a) || reads_output(b),
        Expr::Not(a) => reads_output(a),
        _ => false,
    }
}

/// 有限なliteral選択だけを認める．任意文字列inputや関数の戻り値は補完しない．
fn selector_values(
    expr: &Expr,
    workflow: &Value,
    outputs: &impl Fn(&str) -> Result<BTreeSet<String>, String>,
) -> Result<BTreeSet<(String, bool)>, String> {
    let boolean = |value: bool| (value.to_string(), !value);
    Ok(match expr {
        Expr::Text(value) => BTreeSet::from([(value.clone(), value.is_empty())]),
        Expr::Bool(value) => BTreeSet::from([boolean(*value)]),
        Expr::Reference(name) if name.starts_with("needs.") => {
            // stepのスキップや出力未設定では空文字となり，|| の右辺に進む．
            let mut values = outputs(&name[6..])?;
            values.insert(String::new());
            values
                .into_iter()
                .map(|v| {
                    let empty = v.is_empty();
                    (v, empty)
                })
                .collect()
        }
        Expr::Reference(name)
            if name.strip_prefix("inputs.").is_some_and(|key| {
                ["workflow_dispatch", "workflow_call"]
                    .into_iter()
                    .any(|event| workflow["on"][event]["inputs"][key]["type"] == "boolean")
            }) =>
        {
            BTreeSet::from([boolean(false), boolean(true)])
        }
        // strategy で使える github.event_name と既知の文字列の比較に限る．
        // 真偽をここで固定しない．job ごとの候補列を用意し，matrix_conditions で
        // 同じ run の event と結び付けるため，複数軸で独立した抽選にならない．
        Expr::Equal(a, b, _)
            if [(&**a, &**b), (&**b, &**a)].iter().any(|(name, value)| {
                matches!(name,Expr::Reference(key) if key=="github.event_name")
                    && matches!(value,Expr::Text(lit) if lit.is_ascii())
            }) =>
        {
            BTreeSet::from([boolean(false), boolean(true)])
        }
        Expr::Not(inner) => selector_values(inner, workflow, outputs)?
            .into_iter()
            .map(|(_, falsy)| boolean(falsy))
            .collect(),
        Expr::And(left, right) | Expr::Or(left, right) => {
            let left = selector_values(left, workflow, outputs)?;
            let right = selector_values(right, workflow, outputs)?;
            let mut result = BTreeSet::new();
            for value in left {
                let take_right = if matches!(expr, Expr::And(..)) {
                    !value.1
                } else {
                    value.1
                };
                if take_right {
                    result.extend(right.clone());
                } else {
                    result.insert(value);
                }
            }
            result
        }
        _ => {
            return Err(
                "matrix JSONの選択式はliteral・固定候補のneeds出力・宣言済みBoolean input・github.event_nameとASCII文字列の比較・!・&&・||のみ対応します"
                    .into(),
            );
        }
    })
}

// ShellのASTでは単一引用のJSONと無引用の式が同じLiteralになり得る．
fn validate_local_source(script: &str, slot: &str, used: &BTreeSet<&str>) -> Result<(), String> {
    for line in script.lines().map(str::trim) {
        let Some((lhs, rhs)) = line.split_once('=') else {
            continue;
        };
        if lhs == "GITHUB_OUTPUT" {
            return Err("matrix生成中のGITHUB_OUTPUT再代入は未対応です".into());
        }
        if used.contains(lhs)
            && !rhs
                .strip_prefix('\'')
                .and_then(|s| s.strip_suffix('\''))
                .is_some_and(|s| !s.contains('\'') && !s.contains("${{"))
        {
            return Err("matrix生成変数は単一引用の固定値のみ対応します".into());
        }
        if let Some(key) = lhs
            .strip_prefix("echo \"")
            .or_else(|| lhs.strip_prefix("echo '"))
            .or_else(|| lhs.strip_prefix("printf '"))
            && key.eq_ignore_ascii_case(slot)
            && (key != slot
                || (lhs.starts_with("printf ")
                    && !rhs
                        .strip_prefix("%s\\n' ")
                        .is_some_and(|v| v.starts_with(['\'', '"']))))
        {
            return Err("matrix生成outputの表記または引数の引用が不正です".into());
        }
    }
    Ok(())
}

// Shell内の候補だけを計算する．実際の分岐と出力はSMVのslotで照合する．
fn collect<'a>(
    items: &'a [Instruction],
    slot: &str,
    values: &mut BTreeSet<String>,
    locals: &mut BTreeMap<&'a str, BTreeSet<&'a str>>,
    used: &mut BTreeSet<&'a str>,
) -> Result<(), String> {
    for item in items {
        match item {
            Instruction::Assign { variable, value } => {
                if let Some(text) = value.constant().filter(|s| !s.contains("${{")) {
                    locals.insert(variable, BTreeSet::from([text]));
                } else {
                    locals.remove(variable.as_str());
                }
            }
            Instruction::Read { variable, .. } | Instruction::Digest { variable, .. } => {
                locals.remove(variable.as_str());
            }
            Instruction::Output { key, value } if key == slot => match value {
                ShellValue::Literal(value) => {
                    values.insert(value.clone());
                }
                ShellValue::Template(value) if !value.contains('$') => {
                    values.insert(value.clone());
                }
                ShellValue::Template(text) => {
                    let key = text
                        .strip_prefix("${")
                        .and_then(|s| s.strip_suffix('}'))
                        .or_else(|| text.strip_prefix('$'));
                    let (variable, choices) = key
                        .and_then(|k| locals.get_key_value(k))
                        .ok_or("matrix生成outputの値は有限のliteral候補のみ対応します")?;
                    values.extend(choices.iter().map(|s| (*s).to_owned()));
                    used.insert(variable);
                }
            },
            Instruction::Branch { yes, no, .. } => {
                let mut left = locals.clone();
                collect(yes, slot, values, &mut left, used)?;
                collect(no, slot, values, locals, used)?;
                // 片方で未定義・未解決の値をもう片方のliteralで埋めない．
                locals.retain(|k, v| {
                    if let Some(a) = left.remove(k) {
                        v.extend(a);
                        true
                    } else {
                        false
                    }
                });
            }
            _ => {}
        }
    }
    Ok(())
}

/// 呼出し時に型検査済みのinputだけで決まるJSONは，job展開前に構造値へ戻す．
pub(super) fn bind_inputs(
    value: &mut Value,
    bindings: &crate::expansion::Bindings,
) -> Result<(), String> {
    match value {
        Value::String(raw) if raw.trim().starts_with("${{") => {
            let expr = raw
                .trim()
                .trim_start_matches("${{")
                .trim_end_matches("}}")
                .trim();
            if expr.to_ascii_lowercase().starts_with("fromjson(") && expr.ends_with(')') {
                let key = expr[9..expr.len() - 1].trim();
                // 入力が式のまま残る場合，JSONの構文エラーとは区別する．
                if let Some(binding) = bindings.get(key).cloned().or_else(|| {
                    if key.contains("inputs.") && key.contains("||") && !key.contains("matrix.") {
                        crate::expansion::selector_expression(key, bindings, None)
                    } else {
                        None
                    }
                }) {
                    if binding.text.contains("${{") {
                        return Err("matrixの呼出しinputが実行時の式に依存します".into());
                    }
                    *value = serde_json::from_str(&binding.text)
                        .map_err(|e| format!("matrix input JSON: {e}"))?;
                }
            }
        }
        Value::Object(items) => {
            for item in items.values_mut() {
                bind_inputs(item, bindings)?;
            }
        }
        Value::Array(items) => {
            for item in items {
                bind_inputs(item, bindings)?;
            }
        }
        _ => {}
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn malformed_json_literal_returns_an_error() {
        assert!(
            variants(
                &serde_json::json!("${{ fromJSON(') }}"),
                &serde_json::json!({}),
                &BTreeMap::new(),
                &mut None,
                &Value::Null,
            )
            .is_err()
        );
    }
}
