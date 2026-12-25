//! SHA固定のComposite Actionのうち，呼出し境界に状態を持たない直列部分を展開．
use super::{expansion, unverifiable_action_expression};
use crate::{expression, ir::ModelInput};
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::{Path, PathBuf},
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Spec {
    path: PathBuf,
    sha256: String,
    #[serde(default)]
    assume_workspace_snapshot: bool,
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
    workspace_snapshot: bool,
    defaults: BTreeMap<String, Option<String>>,
    steps: Vec<Value>,
    refs: BTreeMap<usize, PrivateRefs>,
    hash: String,
    notes: BTreeMap<usize, String>,
    bytes: usize,
}
#[derive(Default)]
struct PrivateRefs {
    guard: Option<PrivateGuard>,
    inputs: Vec<PrivateInput>,
}
struct PrivateGuard {
    owner: usize,
    comparison: String,
}
struct PrivateInput {
    field: &'static str,
    owner: usize,
    prefix: String,
    output: String,
    suffix: String,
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

fn workspace_reference(name: &str) -> bool {
    name.strip_prefix("./").is_some_and(|path| {
        path.split('/').all(|part| {
            !matches!(part, "" | "." | "..")
                && part
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || b"-._".contains(&c))
        })
    })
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
        if name.starts_with('.') || spec.assume_workspace_snapshot {
            if !(spec.assume_workspace_snapshot && workspace_reference(&name)) {
                return Err(format!(
                    "{name}: ローカルの固定相対参照に限り assume_workspace_snapshot: true と原本が必要です"
                ));
            }
        } else if !matches!(name.split_once('@'),Some((n,v)) if n.contains('/') && !v.is_empty() && !v.contains('@'))
            || name.contains("${{")
        {
            return Err(format!("{name}: 固定参照が必要です"));
        }
        let data = read(&spec.path)?;
        let hash = format!("{:x}", Sha256::digest(data.as_bytes()));
        if hash != spec.sha256 {
            return Err(format!("{name}: Composite原本のSHA-256が不一致"));
        }
        let raw: Value = super::action_yaml(&data)?;
        if raw["runs"]["using"] != "composite"
            || raw["runs"]
                .as_object()
                .is_none_or(|m| m.keys().any(|k| !matches!(k.as_str(), "using" | "steps")))
        {
            return Err(format!("{name}: 直列Compositeのみ対応"));
        }
        let mut steps = raw["runs"]["steps"]
            .as_array()
            .filter(|v| !v.is_empty() && v.len() <= 128)
            .ok_or("Compositeは1〜128 stepのみ対応")?
            .clone();
        let defaults = inputs(&raw)?;
        let refs = private_ids(&raw, &mut steps)?;
        let mut notes = BTreeMap::new();
        for a in spec.cache_assumptions {
            let step = steps.get_mut(a.step).ok_or("Compositeのstepが範囲外")?;
            if notes.insert(a.step, bind(step, &a)?).is_some() {
                return Err("Composite仮定の重複".into());
            }
        }
        for step in &steps {
            if step.as_object().is_none_or(|m| {
                m.keys().any(|k| match k.as_str() {
                    "name" | "uses" | "with" | "run" | "shell" | "env" | "if" => false,
                    "working-directory" => !m.contains_key("run"),
                    // 葉の許容だけは通常stepと同じ．呼出し全体の許容は展開時に拒否する．
                    "continue-on-error" => !step[k].is_boolean(),
                    _ => true,
                })
            }) || step.get("run").is_some() == step.get("uses").is_some()
                || (step.get("run").is_some() && step["shell"].as_str().is_none())
                || [
                    "steps.",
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
                workspace_snapshot: spec.assume_workspace_snapshot,
                defaults,
                steps,
                refs,
                hash,
                notes,
                bytes: data.len(),
            },
        );
    }
    Ok(out)
}

/// 先行IDを内部位置に束縛した後，内部IDの綴りは全て除去する．
/// 内部の参照先を呼出し元の名前空間に移してはいけない．
fn private_ids(raw: &Value, steps: &mut [Value]) -> Result<BTreeMap<usize, PrivateRefs>, String> {
    static ID: std::sync::LazyLock<regex::Regex> =
        std::sync::LazyLock::new(|| regex::Regex::new(r"^[a-zA-Z_][a-zA-Z_0-9-]*$").unwrap());
    static LOCAL_IF: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"(?i-u)^steps\.([a-z_][a-z0-9_-]*)\.(outcome|conclusion|outputs\.cache-hit)\s*(==|!=)\s*'(success|skipped|cancelled|failure|true|false|)'$").unwrap()
    });
    let mut refs = BTreeMap::<usize, PrivateRefs>::new();
    let mut ids = BTreeMap::<String, usize>::new();
    for (i, step) in steps.iter_mut().enumerate() {
        if let Some(c) = step["if"].as_str().and_then(|s| LOCAL_IF.captures(body(s))) {
            let owner = *ids
                .get(&c[1].to_ascii_lowercase())
                .ok_or("Composite内部ifは先行する内部idのみ参照できます")?;
            let field = c[2].to_ascii_lowercase();
            let value = c[4].to_ascii_lowercase();
            let cache = field == "outputs.cache-hit";
            if cache != matches!(value.as_str(), "true" | "false" | "")
                || (cache
                    && !matches!(
                        raw["runs"]["steps"][owner]["uses"]
                            .as_str()
                            .and_then(|s| s.split_once('@')),
                        Some(("actions/cache" | "actions/cache/restore", _))
                    ))
            {
                return Err("Composite内部ifの参照元または比較値に未対応".into());
            }
            let comparison = format!("{field} {} '{value}'", &c[3]);
            refs.entry(i).or_default().guard = Some(PrivateGuard { owner, comparison });
            step.as_object_mut().unwrap().remove("if");
        }
        if matches!(
            step["uses"].as_str().and_then(|s| s.split_once('@')),
            Some(("actions/upload-artifact" | "actions/download-artifact", _))
        ) {
            for field in ["name", "path"] {
                let Some(value) = step["with"][field].as_str() else {
                    continue;
                };
                let Some(t) = expression::ArtifactOutput::parse(value) else {
                    continue;
                };
                let (id, output) = expression::step_output_template(t.slot).unwrap();
                let owner = *ids
                    .get(&id.to_ascii_lowercase())
                    .filter(|&&i| raw["runs"]["steps"][i]["run"].is_string())
                    .ok_or("CompositeのArtifact名とパスは先行する内部runの出力のみ参照できます")?;
                let (prefix, suffix) = value.split_once(t.slot).unwrap();
                refs.entry(i).or_default().inputs.push(PrivateInput {
                    field,
                    owner,
                    prefix: prefix.into(),
                    output: output.into(),
                    suffix: suffix.into(),
                });
                step["with"][field] = Value::Null;
            }
        }
        if let Some(id) = step.as_object_mut().and_then(|s| s.remove("id")) {
            let id = id.as_str().ok_or("Compositeのidが不正です")?;
            if !ID.is_match(id) || ids.insert(id.to_ascii_lowercase(), i).is_some() {
                return Err("Compositeのidが不正です".into());
            }
        }
    }
    if let Some(outputs) = raw.get("outputs") {
        for output in outputs
            .as_object()
            .ok_or("Compositeのoutputsが不正です")?
            .values()
        {
            let (id, _) = output["value"]
                .as_str()
                .and_then(crate::expression::step_output_template)
                .ok_or("Compositeの出力は内部stepの直接参照のみ対応")?;
            if !ids.contains_key(&id.to_ascii_lowercase()) {
                return Err("Compositeの出力元が不正です".into());
            }
        }
    }
    if !ids.is_empty() {
        // 動的な添字，toJSON(steps)，実行中のstep名を観測する参照も保留する．
        static OBSERVER: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
            regex::Regex::new(
                r"(?i)\b(steps|github_action)\b|\bgithub\s*(?:\[|\)|,|\}\}|\.\s*action\b)",
            )
            .unwrap()
        });
        if steps
            .iter()
            .any(|step| OBSERVER.is_match(&step.to_string()))
        {
            return Err("Compositeの内部idやstep文脈を参照する処理は未対応".into());
        }
    }
    Ok(refs)
}

// 数値の文字列化は経路に依存させない．丸めや小数の描画が不明な場合は
// 引用符で指定された文字列との比較を確定させない．
fn input_scalar(value: &Value) -> bool {
    value.is_string()
        || value.is_boolean()
        || value.as_i64().is_some_and(|n| n.unsigned_abs() < 1 << 53)
}

fn inputs(raw: &Value) -> Result<BTreeMap<String, Option<String>>, String> {
    let mut defaults = BTreeMap::new();
    if let Some(declared) = raw.get("inputs") {
        for (name, spec) in declared
            .as_object()
            .ok_or("Compositeのinputsはmappingが必要です")?
        {
            if !spec.is_object()
                || !name
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
                || name.is_empty()
            {
                return Err("Compositeのinputが不正です".into());
            }
            let value = match spec.get("default") {
                Some(v) if input_scalar(v) => Some(super::text(v)),
                None if spec["required"] == true => None,
                None => Some(String::new()),
                _ => return Err("Compositeのinput既定値が不正です".into()),
            };
            if defaults.insert(name.to_ascii_lowercase(), value).is_some() {
                return Err("Compositeのinputが重複しています".into());
            }
        }
    }
    Ok(defaults)
}

// 直接参照が一つでも曖昧なら，入力集合を観測し得るものとして扱う．
// 例として toJSON(inputs) や inputs[変数] では引数を省略できない．
fn unobserved(steps: &[Value], key: &str) -> bool {
    static ACCESS: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"(?i-u)inputs(?:\.([a-z_][a-z0-9_-]*))?").unwrap()
    });
    steps.iter().all(|step| {
        ACCESS.captures_iter(&step.to_string()).all(|m| {
            m.get(1)
                .is_some_and(|id| !id.as_str().eq_ignore_ascii_case(key))
        })
    })
}

fn arguments(def: &Definition, step: &Value) -> Result<(expansion::Bindings, bool), String> {
    let mut values = def.defaults.clone();
    let mut omitted = false;
    if let Some(passed) = step.get("with") {
        let mut set = std::collections::BTreeSet::new();
        for (name, value) in passed
            .as_object()
            .ok_or("Compositeのwithはmappingが必要です")?
        {
            let key = name.to_ascii_lowercase();
            if !values.contains_key(&key) || !set.insert(key.clone()) || !input_scalar(value) {
                return Err("Compositeのwithは宣言済みの静的なscalarのみ対応".into());
            }
            // 呼出し側の単独のenv参照だけを許す．関数の評価失敗や
            // 暗黙の既定値への置換を勝手に消さない．
            let text = super::text(value);
            if text
                .trim()
                .strip_prefix("${{")
                .and_then(|v| v.strip_suffix("}}"))
                .and_then(|v| v.trim().strip_prefix("env."))
                .is_some_and(expression::is_legal_keyword)
                && text.len() <= 4096
                && unobserved(&def.steps, &key)
            {
                values.remove(&key);
                omitted = true;
            } else {
                values.insert(key, Some(text));
            }
        }
    }
    let args = values
        .into_iter()
        .map(|(k, v)| {
            let value = v.ok_or_else(|| format!("Compositeの必須input不足: {k}"))?;
            if value.contains("${{") || value.len() > 4096 {
                return Err("Compositeの動的・長大な入力値は未対応".into());
            }
            Ok((format!("inputs.{k}"), expansion::Binding::string(value)))
        })
        .collect::<Result<_, String>>()?;
    Ok((args, omitted))
}

// 引用符を含む式の境界は通常の展開と共通．入力をシェル本文やifへ埋め戻さない．
fn bind_scalar(value: &mut Value, args: &expansion::Bindings) -> Result<(), String> {
    let Some(raw) = value.as_str() else {
        return Ok(());
    };
    if !raw.contains("${{") || !raw.to_ascii_lowercase().contains("inputs") {
        return Ok(());
    }
    static DIRECT: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"(?i-u)^inputs(?:\.([a-z_][a-z0-9_-]*)|\[\s*'([a-z0-9_-]+)'\s*\])$")
            .unwrap()
    });
    let unsupported = "Compositeに未解決のinputs/steps参照があります";
    let mut rendered = String::new();
    let mut rest = raw;
    while let Some(start) = rest.find("${{") {
        let end = expansion::expression_end(rest, start + 3).ok_or(unsupported)?;
        let key = DIRECT
            .captures(rest[start + 3..end].trim())
            .ok_or(unsupported)?;
        let name = key.get(1).or_else(|| key.get(2)).unwrap().as_str();
        let binding = args
            .get(&format!("inputs.{}", name.to_ascii_lowercase()))
            .ok_or(unsupported)?;
        rendered.push_str(&rest[..start]);
        rendered.push_str(&binding.text);
        if rendered.len() > 4096 {
            return Err("Composite引数の結合結果が長すぎます".into());
        }
        rest = &rest[end + 2..];
    }
    rendered.push_str(rest);
    // 値の末尾と後続するリテラルが結合し，新たな式に化ける場合も拒否．
    if rendered.len() > 4096 || rendered.contains("${{") {
        return Err(unsupported.into());
    }
    *value = Value::String(rendered);
    Ok(())
}

fn bind_inputs(inner: &mut Value, args: &expansion::Bindings) -> Result<(), String> {
    for field in ["with", "env"] {
        if let Some(map) = inner.get_mut(field).and_then(Value::as_object_mut) {
            for value in map.values_mut() {
                bind_scalar(value, args)?;
            }
        }
    }
    if let Some(dir) = inner.get_mut("working-directory") {
        bind_scalar(dir, args)?;
        if !dir.as_str().is_some_and(|s| {
            s == s.trim()
                && !s.is_empty()
                && !s.starts_with('/')
                && !s.contains(['\\', ':', '$', '\0'])
                && super::workspace_path(s).is_some()
        }) {
            return Err(
                "Composite内部runのworking-directoryは作業領域内の静的な相対パスに限ります".into(),
            );
        }
    }
    static LOCAL: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"(?i)\b(inputs|steps)\s*(?:\.|\[|\}\}|\)|,)").unwrap()
    });
    if LOCAL.is_match(&inner.to_string()) {
        return Err("Compositeに未解決のinputs/steps参照があります".into());
    }
    Ok(())
}

fn body(raw: &str) -> &str {
    let raw = raw.trim();
    raw.strip_prefix("${{")
        .and_then(|s| s.strip_suffix("}}"))
        .unwrap_or(raw)
        .trim()
}

fn os_condition(value: &Value) -> Result<&str, String> {
    static OS: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"^runner\.os\s*==\s*'(Linux|macOS|Windows)'$").unwrap()
    });
    OS.captures(body(value.as_str().unwrap_or_default()))
        .and_then(|c| c.get(1))
        .map(|m| m.as_str())
        .ok_or("Composite内部ifはrunner.osの固定比較のみ対応".into())
}

/// 呼出し時と全内部stepで値の変わらない
/// Booleanだけを伝播する．出力やenvのように条件が途中で変わる呼出しは拒否する．
fn stable_condition(value: &Value) -> bool {
    let raw = super::text(value);
    let body = body(&raw);
    // parse() は空のifを恒真にする．ここでは省略と明示された空式を区別する．
    if body.is_empty() || body.len() > 256 {
        return false;
    }
    static FIXED: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"^(?:true|false|!?\s*github\.event\.pull_request\.draft|github\.event\.pull_request\.draft\s*(?:==|!=)\s*(?:true|false)|(?:true|false)\s*(?:==|!=)\s*github\.event\.pull_request\.draft)$").unwrap()
    });
    if FIXED.is_match(body) {
        return true;
    }
    // 呼出しを展開しても参照するrunは変わらない．評価は通常stepの式と共有する．
    static BRANCH: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(
            r"^(?:github\.ref\s*(?:==|!=)\s*'([^']+)'|'([^']+)'\s*(?:==|!=)\s*github\.ref)$",
        )
        .unwrap()
    });
    BRANCH
        .captures(body)
        .and_then(|m| m.get(1).or_else(|| m.get(2)))
        .and_then(|m| expression::branch_ref(m.as_str()))
        .is_some()
}

#[derive(Default)]
pub(super) struct Expansion {
    /// 行を決めてから展開する呼出しを含むjob．展開量は全行で共有する．
    pub per_row: BTreeSet<String>,
    limits: Limits,
    /// runnerの子スコープで動くため外側のrun既定値を継承しない．
    pub embedded_runs: BTreeMap<String, BTreeSet<usize>>,
    pub positions: BTreeMap<String, Vec<String>>,
    pub guards: BTreeMap<String, BTreeMap<usize, usize>>,
}

/// 呼出し先の内部参照も，展開後の同じjobに位置を割り当てる．
fn uses_private_owners<'a>(steps: &'a [Value], catalog: &'a Catalog) -> bool {
    let mut todo = vec![steps];
    let mut seen = BTreeSet::new();
    while let Some(group) = todo.pop() {
        for name in group.iter().filter_map(|s| s["uses"].as_str()) {
            if let Some(def) = catalog.get(name)
                && seen.insert(name)
            {
                if !def.refs.is_empty() {
                    return true;
                }
                todo.push(&def.steps);
            }
        }
    }
    false
}

struct Limits {
    steps: usize,
    bytes: usize,
}

impl Default for Limits {
    fn default() -> Self {
        Self {
            steps: 4096,
            bytes: 16 * 1024 * 1024,
        }
    }
}

struct JobExpansion<'a> {
    catalog: &'a Catalog,
    source: &'a str,
    input: &'a mut ModelInput,
    id: &'a str,
    os: Option<&'static str>,
    reserved: BTreeSet<usize>,
    origins: &'a mut Expansion,
    stack: Vec<String>,
    flat: Vec<Value>,
    locations: Vec<String>,
}

impl JobExpansion<'_> {
    /// 一つの原ステップが葉なら展開後の位置を返す．呼出し全体の成否を
    /// 内部の一つのstepの成否に置き換えないよう，呼出しはNoneとする．
    fn insert(&mut self, step: Value, location: String) -> Result<Option<usize>, String> {
        let name = step["uses"].as_str().unwrap_or_default();
        let Some(def) = self.catalog.get(name) else {
            let index = self.flat.len();
            if !self.stack.is_empty() {
                if self.reserved.contains(&index) {
                    return Err("Composite内部参照の匿名位置名が呼出し側と衝突します".into());
                }
                if step.get("run").is_some() {
                    self.origins
                        .embedded_runs
                        .entry(self.id.to_owned())
                        .or_default()
                        .insert(index);
                }
            }
            self.flat.push(step);
            self.locations.push(location);
            return Ok(Some(index));
        };
        if self.stack.iter().any(|v| v == name) {
            return Err(format!("{name}: Compositeの循環参照です"));
        }
        if self.stack.len() >= 9 {
            return Err("Compositeの展開は9階層までです".into());
        }
        if step
            .as_object()
            .unwrap()
            .keys()
            .any(|k| !matches!(k.as_str(), "name" | "uses" | "if" | "with"))
            || step.get("if").is_some_and(|v| !stable_condition(v))
        {
            return Err(format!(
                "{name}: 呼出し条件は固定Boolean・PR draft・固定branch refとの比較のみ．参照を除外できない呼出しid・env等は未対応"
            ));
        }
        let (args, omitted) = arguments(def, &step)?;
        if omitted {
            self.input.diagnostic(
                "composite-unused-input",
                &format!(
                    "{}:jobs.{}.steps{location} -> {name}#{}",
                    self.source, self.id, def.hash
                ),
                "固定した定義の内部で参照しない引数のenv値を省略",
            );
        }
        if def.workspace_snapshot {
            self.input.diagnostic(
                "composite-workspace-snapshot",
                &format!("{}:jobs.{}.steps{location} -> {name}#{}", self.source, self.id, def.hash),
                "呼出し時の作業領域に指定した原本と同じローカル定義が存在すると仮定．取得元や途中の変更は未確認",
            );
        }
        self.origins.limits.steps = self
            .origins
            .limits
            .steps
            .checked_sub(def.steps.len())
            .ok_or("Composite展開数の上限超過")?;
        self.origins.limits.bytes = self
            .origins
            .limits
            .bytes
            .checked_sub(def.bytes)
            .ok_or("Composite展開量の上限超過")?;
        self.stack.push(name.into());
        // 内部呼出しを複数stepに展開すると，start + owner は正しい位置を指さない．
        let mut owners: Vec<Option<usize>> = Vec::with_capacity(def.steps.len());
        for (k, inner) in def.steps.iter().enumerate() {
            let suffix = format!("{location} -> {name}#{}.runs.steps[{k}]", def.hash);
            if let Some(note) = def.notes.get(&k) {
                self.input.diagnostic(
                    "composite-cache-assumption",
                    &format!("{}:jobs.{}.steps{suffix}", self.source, self.id),
                    note,
                );
            }
            let mut child = inner.clone();
            // 呼出しごとに閉じた入力条件だけを評価する．未知の枝をfalseにしない．
            let fixed_guard = inner["if"]
                .as_str()
                .filter(|s| s.to_ascii_lowercase().contains("inputs."))
                .and_then(|s| super::job_policy::input_guard(s, &args));
            if fixed_guard.is_some() {
                child.as_object_mut().unwrap().remove("if");
            }
            bind_inputs(&mut child, &args)?;
            let refs = def.refs.get(&k);
            for arg in refs.into_iter().flat_map(|v| &v.inputs) {
                let owner = owners[arg.owner].ok_or("Composite呼出しの出力参照は未対応です")?;
                self.flat[owner]["id"] = Value::String(format!("index{owner}"));
                child["with"][arg.field] = Value::String(format!(
                    "{}${{{{ steps.index{owner}.outputs.{} }}}}{}",
                    arg.prefix, arg.output, arg.suffix
                ));
            }
            if let Some(guard) = refs.and_then(|v| v.guard.as_ref()) {
                if inner["uses"]
                    .as_str()
                    .is_some_and(|n| self.catalog.contains_key(n))
                {
                    return Err(
                        "Compositeの内部結果を参照する入れ子の呼出し条件は未対応です".into(),
                    );
                }
                let owner =
                    owners[guard.owner].ok_or("Composite呼出し全体の結果参照は未対応です")?;
                self.origins
                    .guards
                    .entry(self.id.to_owned())
                    .or_default()
                    .insert(self.flat.len(), owner);
                let condition = format!("steps.index{owner}.{}", guard.comparison);
                child["if"] = Value::String(match step.get("if") {
                    Some(caller) => format!("({}) && ({condition})", body(&super::text(caller))),
                    None => condition,
                });
            } else if let Some(test) = inner.get("if") {
                let enabled = match fixed_guard {
                    Some(enabled) => enabled,
                    None => {
                        self.os.ok_or("Composite内部ifのrunner OSが不明")? == os_condition(test)?
                    }
                };
                child["if"] = if enabled {
                    step.get("if").cloned().unwrap_or(Value::Bool(true))
                } else {
                    Value::Bool(false)
                };
            } else if let Some(condition) = step.get("if") {
                child["if"] = condition.clone();
            }
            let growth = child
                .to_string()
                .len()
                .saturating_sub(inner.to_string().len());
            self.origins.limits.bytes = self
                .origins
                .limits
                .bytes
                .checked_sub(growth + suffix.len())
                .ok_or("Composite展開量の上限超過")?;
            owners.push(self.insert(child, suffix)?);
        }
        self.stack.pop();
        Ok(None)
    }
}

/// jobの順序と，呼出し元・内部step双方の位置を保持．未登録参照は通常のparserに渡す．
pub(super) fn expand(
    raw: &mut Value,
    catalog: &Catalog,
    source: &str,
    input: &mut ModelInput,
) -> Result<Expansion, String> {
    let mut origins = Expansion::default();
    if catalog.is_empty() {
        return Ok(origins);
    }
    for (id, job) in raw["jobs"]
        .as_object_mut()
        .ok_or("jobs mappingが必要です")?
    {
        if job["strategy"]["matrix"].is_object()
            && let Some(steps) = job["steps"].as_array()
            && steps.iter().any(|step| {
                registered(step, catalog)
                    && step["with"]
                        .as_object()
                        .is_some_and(|args| args.values().any(|v| matrix_field(v).is_some()))
            })
        {
            // この経路はscheduling展開後に処理するため，既存の併用制限をここで確認．
            if steps.iter().any(|s| {
                ["parallel", "background", "wait", "wait-all"]
                    .iter()
                    .any(|k| s.get(*k).is_some())
            }) {
                return Err(format!(
                    "{source}:jobs.{id}: unsupported-step-scheduling: Composite展開と並行保存の併用は未対応です"
                ));
            }
            origins.per_row.insert(id.clone());
        } else {
            origins.expand_job(job, id, catalog, source, input, None)?;
        }
    }
    Ok(origins)
}

fn registered(step: &Value, catalog: &Catalog) -> bool {
    step["uses"]
        .as_str()
        .is_some_and(|name| catalog.contains_key(name))
}

// 呼出しのidは内部のいずれのstepにも属さない．同じjobにstepsの観測が
// あれば，動的添字やjob出力を含め，呼出し結果の参照を除外できないとする．
fn labels_unobserved(job: &Value, catalog: &Catalog) -> bool {
    static READ: std::sync::LazyLock<regex::Regex> =
        std::sync::LazyLock::new(|| regex::Regex::new(r"(?i)\bsteps\b").unwrap());
    static ACTION: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"(?i)\bgithub_action\b|\bgithub\s*(?:\[|\)|,|\}\}|\.\s*action\b)")
            .unwrap()
    });
    fn observed(v: &Value, caller: bool) -> bool {
        let sensitive = |text: &str| ACTION.is_match(text) || (caller && READ.is_match(text));
        match v {
            Value::String(text) => sensitive(text),
            Value::Array(xs) => xs.iter().any(|x| observed(x, caller)),
            Value::Object(m) => m.iter().any(|(k, x)| sensitive(k) || observed(x, caller)),
            _ => false,
        }
    }
    let Some(steps) = job["steps"].as_array() else {
        return false;
    };
    if !steps
        .iter()
        .any(|s| registered(s, catalog) && s.get("id").is_some())
    {
        return false;
    }
    if job.as_object().unwrap().values().any(|v| observed(v, true)) {
        return false;
    }
    let mut ids = BTreeSet::new();
    for v in steps.iter().filter_map(|s| s.get("id")) {
        let Some(name) = v.as_str() else { return false };
        let name = name.to_ascii_lowercase();
        if !expression::is_legal_keyword(&name)
            || name
                .strip_prefix("index")
                .is_some_and(|n| n.parse::<usize>().is_ok())
            || !ids.insert(name)
        {
            return false;
        }
    }
    let mut visited = BTreeSet::new();
    let mut todo = vec![steps.as_slice()];
    while let Some(group) = todo.pop() {
        for name in group.iter().filter_map(|s| s["uses"].as_str()) {
            if let Some(def) = catalog.get(name)
                && visited.insert(name)
            {
                if def.steps.iter().any(|s| observed(s, false)) {
                    return false;
                }
                todo.push(&def.steps);
            }
        }
    }
    true
}

fn matrix_field(value: &Value) -> Option<&str> {
    let field = value
        .as_str()?
        .strip_prefix("${{")?
        .strip_suffix("}}")?
        .trim()
        .strip_prefix("matrix.")?;
    expression::is_legal_keyword(field).then_some(field)
}

// 呼出しの引数を同じ行から取る．内部に元から存在するmatrix式は通常の行展開に残す．
fn bind_matrix_call(step: &mut Value, row: &serde_json::Map<String, Value>) -> Result<(), String> {
    if let Some(args) = step.get_mut("with").and_then(Value::as_object_mut) {
        for arg in args.values_mut() {
            let Some(name) = matrix_field(arg) else {
                continue;
            };
            let mut choices = row.iter().filter(|(k, _)| k.eq_ignore_ascii_case(name));
            let Some((_, value)) = choices.next() else {
                return Err(format!(
                    "Composite呼出しのmatrix.{name}がこの行にありません"
                ));
            };
            if choices.next().is_some()
                || !input_scalar(value)
                || value.as_str().is_some_and(|v| v.contains("${{"))
            {
                return Err(format!(
                    "Composite呼出しのmatrix.{name}は一意な静的文字列・真偽値・正確な整数に限ります"
                ));
            }
            *arg = value.clone();
        }
    }
    Ok(())
}

impl Expansion {
    pub(super) fn expand_job(
        &mut self,
        job: &mut Value,
        id: &str,
        catalog: &Catalog,
        source: &str,
        input: &mut ModelInput,
        row: Option<&serde_json::Map<String, Value>>,
    ) -> Result<(), String> {
        static INDEX: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
            regex::Regex::new(r"(?i-u)steps\s*(?:\.\s*|\[\s*')index([0-9]+)\b").unwrap()
        });
        let os = job["runs-on"]
            .as_str()
            .filter(|s| !s.contains("${{"))
            .and_then(super::runner_os);
        // 匿名位置名を参照するとき，呼出し元に同名のidや式があれば結び付けない．
        let mut reserved = std::collections::BTreeSet::new();
        if let Some(calls) = job["steps"].as_array()
            && uses_private_owners(calls, catalog)
        {
            for id in calls.iter().filter_map(|s| s["id"].as_str()) {
                if id.contains("${{") {
                    return Err("Composite内部参照と動的なstep idを併用できません".into());
                }
                if let Some(n) = id.to_ascii_lowercase().strip_prefix("index")
                    && let Ok(n) = n.parse::<usize>()
                {
                    reserved.insert(n);
                }
            }
            reserved.extend(
                INDEX
                    .captures_iter(&job.to_string())
                    .filter_map(|c| c[1].parse::<usize>().ok()),
            );
        }
        let unused_labels = labels_unobserved(job, catalog);
        let Some(steps) = job.get_mut("steps").and_then(Value::as_array_mut) else {
            return Ok(());
        };
        let mut call = JobExpansion {
            catalog,
            source,
            input,
            id,
            os,
            reserved,
            origins: self,
            stack: Vec::new(),
            flat: Vec::new(),
            locations: Vec::new(),
        };
        for (i, mut step) in std::mem::take(steps).into_iter().enumerate() {
            if unused_labels
                && registered(&step, catalog)
                && step.as_object_mut().unwrap().remove("id").is_some()
            {
                call.input.diagnostic(
                    "composite-unobserved-id",
                    &format!("{source}:jobs.{id}.steps[{i}]"),
                    "呼出し側にsteps参照を認めないため，呼出しidを内部stepに引き継がずに展開",
                );
            }
            if let Some(values) = row
                && registered(&step, catalog)
            {
                bind_matrix_call(&mut step, values)?;
            }
            call.insert(step, format!("[{i}]"))?;
        }
        let JobExpansion {
            flat, locations, ..
        } = call;
        *steps = flat;
        self.positions.insert(id.to_owned(), locations);
        Ok(())
    }
}

pub(super) fn merge_checkout(step: &Value) -> bool {
    step["uses"]
        .as_str()
        .is_some_and(|s| s.starts_with("actions/checkout@") && s.len() > "actions/checkout@".len())
        && step["with"].get("repository").is_none()
        && step["with"]["ref"] == "refs/pull/${{ github.event.pull_request.number }}/merge"
}
