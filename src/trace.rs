//! NuSMVの反例を読み，SMV記号をmanifestの外部条件名へ戻す．
//! ここで得るのは1つの反例で観測した値であり，到達の必要条件とは区別する．
use crate::smv::atom;
use serde::Serialize;
use serde_json::Value;
use std::collections::BTreeMap;

#[derive(Debug, Serialize)]
pub struct Witness {
    pub property: String,
    pub observed_conditions: BTreeMap<String, String>,
    pub states: Vec<TraceState>,
    pub observed_model_assumptions: BTreeMap<String, String>,
}
#[derive(Debug, Serialize)]
pub struct TraceState {
    pub label: String,
    pub changes: BTreeMap<String, String>,
    pub values: BTreeMap<String, String>,
    pub inputs: BTreeMap<String, String>,
    pub loop_start: bool,
    pub source_locations: Vec<String>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub use_sites: Vec<Value>,
}

/// specificationのfalseから次のspecificationまでを，1つの反例として切り出す．
pub fn decode(output: &str, manifest: Option<&Value>) -> Vec<Witness> {
    decode_inner(output, manifest, false)
}

/// 例示経路は反例と呼ばず，NuSMVが出した同じState/Input形式だけを復号する．
pub fn decode_simulation(output: &str, manifest: Option<&Value>) -> Vec<Witness> {
    decode_inner(output, manifest, true)
}

fn decode_inner(output: &str, manifest: Option<&Value>, simulation: bool) -> Vec<Witness> {
    let mut witnesses = Vec::new();
    let mut current: Option<Witness> = simulation.then(|| Witness {
        property: "model-simulation".into(),
        observed_conditions: BTreeMap::new(),
        states: vec![],
        observed_model_assumptions: BTreeMap::new(),
    });
    let mut in_state = false;
    let mut in_input = false;
    let mut values = BTreeMap::new();
    let mut inputs = BTreeMap::new();
    let mut loop_start = false;
    for line in output.lines() {
        if let Some(spec) = line.strip_prefix("-- specification ") {
            in_state = false;
            in_input = false;
            values.clear();
            inputs.clear();
            loop_start = false;
            // 前のpropertyの反例を確定し，trueなら新しい反例を作らない．
            if let Some(w) = current.take() {
                witnesses.push(w);
            }
            if let Some(property) = spec.strip_suffix(" is false") {
                // 初期状態存在確認用のFALSEは，危険経路の反例として表示しない．
                if property.trim() != "FALSE" {
                    current = Some(Witness {
                        property: property.trim().into(),
                        observed_conditions: BTreeMap::new(),
                        states: vec![],
                        observed_model_assumptions: BTreeMap::new(),
                    });
                }
            }
            continue;
        }
        let Some(witness) = current.as_mut() else {
            continue;
        };
        let trimmed = line.trim();
        if trimmed.contains("Loop starts here") {
            loop_start = true;
            continue;
        }
        if trimmed.starts_with("-> State:") {
            in_state = true;
            in_input = false;
            witness.states.push(TraceState {
                label: trimmed.into(),
                changes: BTreeMap::new(),
                values: values.clone(),
                inputs: BTreeMap::new(),
                loop_start,
                source_locations: vec![],
                use_sites: vec![],
            });
            loop_start = false;
        } else if trimmed.starts_with("-> Input:") {
            in_state = false;
            in_input = true;
            if let Some(state) = witness.states.last_mut() {
                state.inputs = inputs.clone();
            }
            // actorなどのIVARは外部固定条件ではないので，stateの値へ混ぜない．
            continue;
        } else if let Some((symbol, value)) = trimmed.split_once(" = ") {
            if in_input {
                inputs.insert(symbol.into(), value.into());
                if let Some(state) = witness.states.last_mut() {
                    state.inputs = inputs.clone();
                }
                continue;
            }
            if !in_state {
                continue;
            }
            let Some(state) = witness.states.last_mut() else {
                continue;
            };
            state.changes.insert(symbol.into(), value.into());
            values.insert(symbol.into(), value.into());
            state.values = values.clone();
            if let Some(manifest) = manifest {
                if let Some(conditions) = manifest["external_conditions"].as_array() {
                    for condition in conditions {
                        if condition["symbol"].as_str() != Some(symbol) {
                            continue;
                        }
                        let mut decoded = value.to_ascii_lowercase();
                        if let Some(domain) = condition["domain"].as_array() {
                            for original in domain.iter().filter_map(Value::as_str) {
                                if atom(original) == value {
                                    decoded = original.into();
                                }
                            }
                        }
                        let key = format!(
                            "{}.{}",
                            condition["owner"].as_str().unwrap_or("unknown"),
                            condition["name"].as_str().unwrap_or("unknown")
                        );
                        witness.observed_conditions.insert(key, decoded);
                    }
                }
                if let Some(members) = manifest["members"].as_array() {
                    for m in members.iter().filter(|m| m["source_file"].is_null()) {
                        if m["presence"].as_str() == Some(symbol) {
                            let key = format!(
                                "{}.member[{}].present",
                                m["object"].as_str().unwrap_or("?"),
                                m["relative_path"].as_str().unwrap_or("?")
                            );
                            witness
                                .observed_model_assumptions
                                .insert(key, value.to_ascii_lowercase());
                        }
                    }
                }
                if value == "TRUE" {
                    if let Some(sites) = manifest["use_sites"].as_array() {
                        state.use_sites.extend(
                            sites
                                .iter()
                                .filter(|site| {
                                    site["symbol"].as_str() == Some(symbol)
                                        || site["privileged_symbol"].as_str() == Some(symbol)
                                })
                                .cloned(),
                        );
                    }
                }
                // PCがs2なら元YAMLの3番目のstepへ戻す．終端状態にはstepを割り当てない．
                if let (Some(job), Some(step)) = (
                    symbol
                        .strip_prefix("pc_j")
                        .and_then(|s| s.parse::<usize>().ok()),
                    value
                        .strip_prefix('s')
                        .and_then(|s| s.parse::<usize>().ok()),
                ) {
                    if let Some(source) =
                        manifest["ir"]["jobs"][job]["steps"][step]["source"].as_str()
                    {
                        state.source_locations.push(source.into());
                    }
                }
            }
        }
    }
    if let Some(w) = current {
        witnesses.push(w);
    }
    witnesses
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn differences_inputs_and_loop_markers_are_separate() {
        let text = "-- specification AG !bad is false\n-> State: 1.1 <-\n  pc_j0 = s0\n  saved = FALSE\n-> Input: 1.2 <-\n  actor = 1\n  operation_success = TRUE\n-- Loop starts here\n-> State: 1.2 <-\n  saved = TRUE\n-> Input: 1.3 <-\n  actor = 0\n-> State: 1.3 <-\n-- specification AG !safe is true\n-- specification AG !other is false\n-> State: 2.1 <-\n  new = TRUE\n";
        let w = decode(text, None);
        assert_eq!(w.len(), 2);
        assert_eq!(w[0].states[0].inputs["actor"], "1");
        assert!(w[0].states[1].loop_start);
        assert_eq!(w[0].states[2].values["pc_j0"], "s0");
        assert!(!w[0].states[2].changes.contains_key("saved"));
        assert_eq!(w[0].states[1].inputs["operation_success"], "TRUE");
        assert!(!w[1].states[0].values.contains_key("saved"));
    }
}
