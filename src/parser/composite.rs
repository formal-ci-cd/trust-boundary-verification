//! SHA固定の外部Composite Actionのうち，呼出し境界に状態を持たない直列部分を展開．
use super::{expansion, unverifiable_action_expression};
use crate::ir::ModelInput;
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs,
    path::{Path, PathBuf},
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Spec {
    path: PathBuf,
    sha256: String,
    #[serde(default)]
    cache_assumptions: Vec<Assumption>,
}

/// 動的なpathとhashFilesの結果に限った仮定．key全体，runner，scopeは置換しない．
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Assumption {
    step: usize,
    path_expression: String,
    representative: String,
    hash_expression: String,
    digest: String,
}

pub(super) struct Definition {
    steps: Vec<Value>,
    hash: String,
    notes: BTreeMap<usize, String>,
    bytes: usize,
}
type Catalog = BTreeMap<String, Definition>;

fn read(path: &Path) -> Result<String, String> {
    let meta = fs::metadata(path).map_err(|e| format!("{}: {e}", path.display()))?;
    if !meta.is_file() || meta.len() > 4 * 1024 * 1024 {
        return Err("Composite定義は4 MiB以下の通常ファイルが必要です".into());
    }
    fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()))
}

fn bind(step: &mut Value, a: &Assumption) -> Result<String, String> {
    let bad = "Composite Cache仮定が原本の式・位置・値域と一致しません";
    let action = step["uses"]
        .as_str()
        .and_then(|s| s.split_once('@'))
        .map(|p| p.0);
    let with = &step["with"];
    let key = with["key"].as_str().ok_or(bad)?;
    if !matches!(
        action,
        Some("actions/cache" | "actions/cache/save" | "actions/cache/restore")
    ) || unverifiable_action_expression(step).is_some()
        || with["path"] != a.path_expression
        || !regex::Regex::new(r"^\$\{\{ env\.[A-Za-z_][A-Za-z0-9_]* \}\}$")
            .unwrap()
            .is_match(&a.path_expression)
        || !regex::Regex::new(r"^hashFiles\('[^']+'\)$")
            .unwrap()
            .is_match(&a.hash_expression)
        || a.digest.len() != 64
        || !a
            .digest
            .bytes()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
        || !a.representative.starts_with("~/")
        || a.representative[2..].split('/').any(|s| {
            s.is_empty()
                || matches!(s, "." | "..")
                || !s
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || b"-._".contains(&c))
        })
    {
        return Err(bad.into());
    }
    let resolved = expansion::render_template(key, |e| {
        (e == a.hash_expression).then_some(a.digest.as_str())
    });
    if resolved == key {
        return Err(bad.into());
    }
    step["with"]["key"] = Value::String(resolved);
    step["with"]["path"] = Value::String(a.representative.clone());
    Ok(format!(
        "外部前提（未観測）: {} の代表要素 {}，{} = {}",
        a.path_expression, a.representative, a.hash_expression, a.digest
    ))
}

pub(super) fn load(manifest: Option<&Path>) -> Result<Catalog, String> {
    let mut out = Catalog::new();
    let Some(path) = manifest else { return Ok(out) };
    let specs: BTreeMap<String, Spec> =
        serde_json::from_str(&read(path)?).map_err(|e| e.to_string())?;
    if specs.is_empty() {
        return Err("Composite定義が空です".into());
    }
    for (name, spec) in specs {
        if !matches!(name.split_once('@'),Some((n,v)) if n.contains('/') && !v.is_empty() && !v.contains('@'))
            || name.contains("${{")
        {
            return Err(format!("{name}: 固定参照が必要です"));
        }
        let data = read(&spec.path)?;
        let hash = format!("{:x}", Sha256::digest(data.as_bytes()));
        if hash != spec.sha256 {
            return Err(format!("{name}: Composite原本のSHA-256が不一致"));
        }
        let raw: Value = serde_saphyr::from_str(&data).map_err(|e| e.to_string())?;
        if raw["runs"]["using"] != "composite"
            || raw.get("inputs").is_some()
            || raw.get("outputs").is_some()
            || raw["runs"]
                .as_object()
                .is_none_or(|m| m.keys().any(|k| !matches!(k.as_str(), "using" | "steps")))
        {
            return Err(format!("{name}: 入出力なしの直列Compositeのみ対応"));
        }
        let mut steps = raw["runs"]["steps"]
            .as_array()
            .filter(|v| !v.is_empty() && v.len() <= 128)
            .ok_or("Compositeは1〜128 stepのみ対応")?
            .clone();
        let mut notes = BTreeMap::new();
        for a in spec.cache_assumptions {
            let step = steps.get_mut(a.step).ok_or("Compositeのstepが範囲外")?;
            if notes.insert(a.step, bind(step, &a)?).is_some() {
                return Err("Composite仮定の重複".into());
            }
        }
        for step in &steps {
            if step.as_object().is_none_or(|m| {
                m.keys().any(|k| {
                    !matches!(
                        k.as_str(),
                        "name" | "uses" | "with" | "run" | "shell" | "env"
                    )
                })
            }) || step.get("run").is_some() == step.get("uses").is_some()
                || (step.get("run").is_some() && step["shell"].as_str().is_none())
                || [
                    "steps.",
                    "inputs.",
                    "github.action_path",
                    "github.action_ref",
                    "github.action_repository",
                    "GITHUB_ACTION_PATH",
                ]
                .iter()
                .any(|key| step.to_string().contains(key))
            {
                return Err(format!("{name}: 内部stepの境界・条件・文脈に未対応"));
            }
        }
        out.insert(
            name,
            Definition {
                steps,
                hash,
                notes,
                bytes: data.len(),
            },
        );
    }
    Ok(out)
}

/// 内部stepは条件も状態関数も持たない．呼出し時と全内部stepで値の変わらない
/// Booleanだけを伝播する．出力やenvのように条件が途中で変わる呼出しは拒否する．
fn stable_condition(value: &Value) -> bool {
    let raw = super::text(value);
    let raw = raw.trim();
    let body = raw
        .strip_prefix("${{")
        .and_then(|s| s.strip_suffix("}}"))
        .unwrap_or(raw)
        .trim();
    // parse() は空のifを恒真にする．ここでは省略と明示された空式を区別する．
    if body.is_empty() || body.len() > 256 {
        return false;
    }
    static FIXED: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"^(?:true|false|!?\s*github\.event\.pull_request\.draft|github\.event\.pull_request\.draft\s*(?:==|!=)\s*(?:true|false)|(?:true|false)\s*(?:==|!=)\s*github\.event\.pull_request\.draft)$").unwrap()
    });
    FIXED.is_match(body)
}

/// jobの順序と，呼出し元・内部step双方の位置を保持．未登録参照は通常のparserに渡す．
pub(super) fn expand(
    raw: &mut Value,
    catalog: &Catalog,
    source: &str,
    input: &mut ModelInput,
) -> Result<BTreeMap<String, Vec<String>>, String> {
    let mut origins = BTreeMap::new();
    if catalog.is_empty() {
        return Ok(origins);
    }
    let mut budget = 4096usize;
    let mut byte_budget = 16 * 1024 * 1024usize;
    for (id, job) in raw["jobs"]
        .as_object_mut()
        .ok_or("jobs mappingが必要です")?
    {
        let Some(steps) = job.get_mut("steps").and_then(Value::as_array_mut) else {
            continue;
        };
        let mut expanded = vec![];
        let mut names = vec![];
        for (i, step) in std::mem::take(steps).into_iter().enumerate() {
            let name = step["uses"].as_str().unwrap_or_default();
            let Some(def) = catalog.get(name) else {
                names.push(format!("[{i}]"));
                expanded.push(step);
                continue;
            };
            if step
                .as_object()
                .unwrap()
                .keys()
                .any(|k| !matches!(k.as_str(), "name" | "uses" | "if"))
                || step.get("if").is_some_and(|v| !stable_condition(v))
            {
                return Err(format!(
                    "{name}: 呼出し条件は固定Boolean・PR draftのみ．入出力・env等は未対応"
                ));
            }
            budget = budget
                .checked_sub(def.steps.len())
                .ok_or("Composite展開数の上限超過")?;
            byte_budget = byte_budget
                .checked_sub(def.bytes)
                .ok_or("Composite展開量の上限超過")?;
            for (k, inner) in def.steps.iter().enumerate() {
                if inner["uses"]
                    .as_str()
                    .is_some_and(|r| catalog.contains_key(r))
                {
                    return Err(format!("{name}: Compositeの入れ子・再帰は未対応"));
                }
                let suffix = format!("[{i}] -> {name}#{}.runs.steps[{k}]", def.hash);
                if let Some(note) = def.notes.get(&k) {
                    input.diagnostic(
                        "composite-cache-assumption",
                        &format!("{source}:jobs.{id}.steps{suffix}"),
                        note,
                    );
                }
                let mut expanded_step = inner.clone();
                if let Some(condition) = step.get("if") {
                    expanded_step["if"] = condition.clone();
                }
                expanded.push(expanded_step);
                names.push(suffix);
            }
        }
        *steps = expanded;
        origins.insert(id.clone(), names);
    }
    Ok(origins)
}

pub(super) fn merge_checkout(step: &Value) -> bool {
    step["uses"]
        .as_str()
        .is_some_and(|s| s.starts_with("actions/checkout@") && s.len() > "actions/checkout@".len())
        && step["with"].get("repository").is_none()
        && step["with"]["ref"] == "refs/pull/${{ github.event.pull_request.number }}/merge"
}
