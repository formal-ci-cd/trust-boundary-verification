//! JSONで指定したmatrixを有限候補へ展開し，先行jobの出力との等値条件を保持する．
use crate::shell::{self, Instruction, Value as ShellValue};
use serde_json::Value;
use std::collections::BTreeSet;

pub(super) type Variant = (Value, Vec<(String, String)>);

pub(super) fn variants(value: &Value, workflow: &Value) -> Result<Vec<Variant>, String> {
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
            if argument.len() >= 2 && argument.starts_with('\'') && argument.ends_with('\'') {
                let json = argument[1..argument.len() - 1].replace("''", "'");
                return Ok(vec![(
                    serde_json::from_str(&json).map_err(|e| format!("matrix JSON: {e}"))?,
                    vec![],
                )]);
            }
            let rest = argument
                .strip_prefix("needs.")
                .ok_or("matrix JSONの動的入力はneeds outputのみ対応します")?;
            let (owner, key) = rest
                .split_once(".outputs.")
                .ok_or("matrixのjob output参照が不正です")?;
            let output = workflow["jobs"][owner]["outputs"][key]
                .as_str()
                .ok_or("matrixを生成するjob outputがありません")?;
            let (step, slot) = crate::expression::step_output_template(output)
                .ok_or("matrix生成outputは直接のstep output参照のみ対応します")?;
            let producer = workflow["jobs"][owner]["steps"]
                .as_array()
                .and_then(|steps| steps.iter().find(|item| item["id"] == step))
                .and_then(|item| item["run"].as_str())
                .ok_or("matrixを生成するrun stepがありません")?;
            let program =
                shell::parse(producer).map_err(|_| "matrix生成Shellの有限候補を確定できません")?;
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
                let alternatives = variants(item, workflow)?;
                let mut next = Vec::new();
                for (current, guards) in result {
                    for (value, extra) in &alternatives {
                        let mut current = current.clone();
                        current[name] = value.clone();
                        let mut guards = guards.clone();
                        guards.extend(extra.clone());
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
                if let Some(binding) = bindings.get(key) {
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
                &serde_json::json!({})
            )
            .is_err()
        );
    }
}
