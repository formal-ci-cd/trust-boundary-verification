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
            let Some(rest) = argument.strip_prefix("needs.") else {
                // JSON候補は値を返す&&/||の規則で集め，実際の式との等値条件を残す．
                // Boolean inputを独立に抽選し直さず，同じrunの後続ifと共有する．
                return selector_values(&parsed, workflow)?
                    .into_iter()
                    .map(|(json, _)| {
                        Ok((
                            serde_json::from_str(&json).map_err(|e| format!("matrix JSON: {e}"))?,
                            vec![(argument.into(), json)],
                        ))
                    })
                    .collect();
            };
            let (owner, key) = rest
                .split_once(".outputs.")
                .ok_or("matrixのjob output参照が不正です")?;
            let output = workflow["jobs"][owner]["outputs"][key]
                .as_str()
                .ok_or("matrixを生成するjob outputがありません")?;
            if let Some(json) = expression::literal_template(output) {
                return Ok(vec![(
                    serde_json::from_str(&json).map_err(|e| format!("matrix JSON: {e}"))?,
                    vec![(argument.into(), json)],
                )]);
            }
            let (step, slot) = crate::expression::step_output_template(output)
                .ok_or("matrix生成outputは直接のstep output参照のみ対応します")?;
            if let Some(d) = domain
                && let Some(values) = d.values(owner, step, slot, needs)?
            {
                return values
                    .into_iter()
                    .map(|json| {
                        let value =
                            serde_json::from_str(&json).map_err(|e| format!("matrix JSON: {e}"))?;
                        Ok((value, vec![(argument.into(), json)]))
                    })
                    .collect();
            }
            let producer_step = workflow["jobs"][owner]["steps"]
                .as_array()
                .and_then(|steps| steps.iter().find(|item| item["id"] == step));
            let producer = producer_step
                .and_then(|item| item["run"].as_str())
                .ok_or("matrixを生成するrun stepがありません")?;
            // 生成Shellの候補確定も，そのstepの実効fail-fastを使う（RC2-A: 暗黙にEnabledを渡さない）。
            // 優先順は producer step の shell → producer job の defaults → producer が属する
            // workflow の defaults（再利用 inline job は呼出し先 defaults）で、通常 job と揃える（RCI-2）。
            // runs-onが解決できないjobはUnknownとし，従来どおり閉じた形だけを受理する。
            let owner_job = &workflow["jobs"][owner];
            let os =
                super::runner_os(owner_job["runs-on"].as_str().unwrap_or("")).unwrap_or("Unknown");
            let fail_fast = super::run_fail_fast(
                producer_step.unwrap_or(&Value::Null),
                Some(owner_job),
                workflow_defaults.get(owner).copied().flatten(),
                os,
            );
            let program = shell::parse_with(producer, fail_fast)
                .map_err(|_| "matrix生成Shellの有限候補を確定できません")?;
            let mut values = BTreeSet::new();
            collect(&program.instructions, slot, &mut values)?;
            if values.is_empty() {
                return Err("matrixを生成するoutput候補がありません".into());
            }
            values
                .into_iter()
                .map(|json| {
                    let value =
                        serde_json::from_str(&json).map_err(|e| format!("matrix JSON: {e}"))?;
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

/// 有限なliteral選択だけを認める．任意文字列inputや関数の戻り値は補完しない．
fn selector_values(expr: &Expr, workflow: &Value) -> Result<BTreeSet<(String, bool)>, String> {
    let boolean = |value: bool| (value.to_string(), !value);
    Ok(match expr {
        Expr::Text(value) => BTreeSet::from([(value.clone(), value.is_empty())]),
        Expr::Bool(value) => BTreeSet::from([boolean(*value)]),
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
        Expr::Not(inner) => selector_values(inner, workflow)?
            .into_iter()
            .map(|(_, falsy)| boolean(falsy))
            .collect(),
        Expr::And(left, right) | Expr::Or(left, right) => {
            let left = selector_values(left, workflow)?;
            let right = selector_values(right, workflow)?;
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
                "matrix JSONの選択式はliteral・宣言済みBoolean input・github.event_nameとASCII文字列の比較・!・&&・||のみ対応します"
                    .into(),
            );
        }
    })
}

fn collect(items: &[Instruction], slot: &str, values: &mut BTreeSet<String>) -> Result<(), String> {
    for item in items {
        match item {
            Instruction::Output { key, value } if key == slot => match value {
                ShellValue::Literal(value) => {
                    values.insert(value.clone());
                }
                ShellValue::Template(value) if !value.contains('$') => {
                    values.insert(value.clone());
                }
                _ => return Err("matrix生成outputの値は有限のliteral候補のみ対応します".into()),
            },
            Instruction::Branch { yes, no, .. } => {
                collect(yes, slot, values)?;
                collect(no, slot, values)?;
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
