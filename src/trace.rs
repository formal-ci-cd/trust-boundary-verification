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
        // INVARSPEC FALSE の反例は直前のCTL反例に属さない．
        if line.starts_with("-- invariant ") {
            if let Some(w) = current.take() {
                witnesses.push(w);
            }
            continue;
        }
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
                // 型はFROZENVAR．領域の存在フラグとは別に，この反例の仮定を残す．
                for (field, category) in [
                    ("cache_kind_conditions", "cache"),
                    ("upload_kind_conditions", "artifact"),
                ] {
                    if let Some(choices) = manifest[field].as_object() {
                        for (id, condition) in choices {
                            if condition.as_str() == Some(symbol) {
                                witness.observed_model_assumptions.insert(
                                    format!("{id}.{category}_regular_file"),
                                    value.to_ascii_lowercase(),
                                );
                            }
                        }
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
                        // 同じ読取りの通常・権限付きのフラグが同時に立つ場合も一度だけ返す．
                        for site in sites {
                            if (site["symbol"].as_str() == Some(symbol)
                                || site["privileged_symbol"].as_str() == Some(symbol))
                                && !state.use_sites.contains(site)
                            {
                                state.use_sites.push(site.clone());
                            }
                        }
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
                    let site = &manifest["ir"]["jobs"][job]["steps"][step];
                    // 並行群の先頭PCだけではどの子を処理したか決まらない．
                    if site["parallel"].is_null()
                        && let Some(source) = site["source"].as_str()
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
    if let Some(m) = manifest {
        for witness in &mut witnesses {
            for i in 1..witness.states.len() {
                let (prefix, rest) = witness.states.split_at_mut(i);
                let prev = &mut prefix[i - 1];
                if let Some(location) = parallel_source(prev, &rest[0], m) {
                    prev.source_locations.push(location.to_owned());
                }
            }
        }
    }
    witnesses
}

// 前状態に付いた入力と次状態のoutcomeを突き合わせる．入力や結果の見えない
// 射影，idle，待ち合わせだけを見て群の先頭の子を実行したとは記録しない．
fn parallel_source<'a>(prev: &TraceState, next: &TraceState, m: &'a Value) -> Option<&'a str> {
    let j = prev
        .inputs
        .get("actor")?
        .parse::<usize>()
        .ok()?
        .checked_sub(1)?;
    let first = prev
        .values
        .get(&format!("pc_j{j}"))?
        .strip_prefix('s')?
        .parse::<usize>()
        .ok()?;
    let steps = m["ir"]["jobs"].get(j)?["steps"].as_array()?;
    let group = steps.get(first)?.get("parallel")?;
    let count = usize::try_from(group.get("count")?.as_u64()?).ok()?;
    if !(1..=10).contains(&count) || group.get("first")?.as_u64()? != first as u64 {
        return None;
    }
    let idx = if count == 1 {
        0
    } else {
        prev.inputs
            .get(&format!("parallel_choice_j{j}_s{first}"))?
            .parse::<usize>()
            .ok()?
    };
    let members = steps.get(first..first.checked_add(count)?)?;
    let child = members.get(idx)?;
    let pending = atom("pending");
    for (i, member) in members.iter().enumerate() {
        if member.get("parallel")? != group {
            return None;
        }
        let outcome = format!("outcome_j{j}_s{}", first + i);
        let (a, b) = (prev.values.get(&outcome)?, next.values.get(&outcome)?);
        if i == idx {
            if a != &pending
                || !["success", "failure", "skipped"]
                    .iter()
                    .any(|s| atom(s) == *b)
            {
                return None;
            }
        } else if a != b {
            return None;
        }
    }
    child.get("source")?.as_str()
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
    #[test]
    fn assumptions_and_distinct_sites_are_per_witness_and_per_state() {
        let manifest = serde_json::json!({
            "cache_kind_conditions":{"object_0":"k","object_1":"k"},
            "upload_kind_conditions":{"object_2":"a"},
            "use_sites":[
                {"symbol":"read0","privileged_symbol":"priv0"},
                {"symbol":"read1","privileged_symbol":"priv1"}
            ]
        });
        let data = "-- specification AG !x is false\n-> State: 1.1 <-\n k = TRUE\n a = FALSE\n read0 = TRUE\n priv0 = TRUE\n priv1 = TRUE\n read1 = TRUE\n-> State: 1.2 <-\n read0 = FALSE\n-> State: 1.3 <-\n read0 = TRUE\n-- specification AG !y is false\n-> State: 2.1 <-\n k = FALSE\n";
        let w = decode(data, Some(&manifest));
        assert_eq!(w[0].states[0].use_sites.len(), 2);
        assert_eq!(w[0].states[0].use_sites[1]["symbol"], "read1");
        assert!(w[0].states[1].use_sites.is_empty());
        assert_eq!(w[0].states[2].use_sites.len(), 1);
        for key in ["object_0", "object_1"] {
            let name = format!("{key}.cache_regular_file");
            assert_eq!(w[0].observed_model_assumptions[&name], "true");
            assert_eq!(w[1].observed_model_assumptions[&name], "false");
        }
        assert_eq!(
            w[0].observed_model_assumptions["object_2.artifact_regular_file"],
            "false"
        );
        assert_eq!(w[1].observed_model_assumptions.len(), 2);
    }
}

#[cfg(test)]
mod parallel_tests {
    use super::*;

    #[test]
    fn group_pc_is_not_a_child_observation() {
        let group = serde_json::json!({"first":0,"count":2});
        let m = serde_json::json!({"ir":{"jobs":[{"steps":[
            {"parallel":group,"source":"first"},
            {"parallel":group,"source":"second"}
        ]}]}});
        let data = format!(
            "-- specification AG !x is false\n-> State: 1.1 <-\n pc_j0 = s0\n outcome_j0_s0 = {0}\n outcome_j0_s1 = {0}\n-> Input: 1.2 <-\n actor = 1\n parallel_choice_j0_s0 = 1\n-> State: 1.2 <-\n outcome_j0_s1 = {1}\n-> Input: 1.3 <-\n parallel_choice_j0_s0 = 0\n-> State: 1.3 <-\n outcome_j0_s0 = {2}\n pc_j0 = failed\n",
            atom("pending"),
            atom("success"),
            atom("failure")
        );
        let w = decode(&data, Some(&m));
        assert_eq!(w[0].states[0].source_locations, ["second"]);
        assert_eq!(w[0].states[1].source_locations, ["first"]);
        assert!(w[0].states[2].source_locations.is_empty());
        for change in [
            "",
            " parallel_choice_j0_s0 = 0\n",
            " parallel_choice_j0_s0 = 2\n",
        ] {
            let other = decode(
                &data.replace(" parallel_choice_j0_s0 = 1\n", change),
                Some(&m),
            );
            assert!(other[0].states[0].source_locations.is_empty());
        }
    }
}
