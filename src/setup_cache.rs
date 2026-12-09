//! setup Actionの内部Cacheを，原本確認済みの契約と明示した外部観測値で接続する．
use crate::{
    ir::*,
    parser::{text, workspace_path},
};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeSet;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Binding {
    pub run: String,
    pub job: String,
    pub source: String,
    pub workflow_sha256: String,
    pub action_revision: String,
    pub path: String,
    pub primary_key: String,
    pub version: Option<String>,
    pub evidence: String,
}

fn catalog() -> Value {
    serde_json::from_str(include_str!("../assets/setup-node-references.json"))
        .expect("setup catalog")
}

pub(crate) fn parse(
    raw: &Value,
    source: &str,
    hash: &str,
    input: &mut ModelInput,
) -> Vec<Operation> {
    let reference = text(&raw["uses"]);
    let catalog = catalog();
    let Some(contract) = catalog["references"].get(&reference) else {
        input.diagnostic(
            "action-contract",
            source,
            &format!("未確認のsetup-node参照: {reference}"),
        );
        return vec![
            Operation::Unsupported {
                action: reference.clone(),
            },
            Operation::Opaque {
                script: format!("uses: {reference}"),
            },
        ];
    };
    input.diagnostic("setup-runtime",source,"Node導入・設定・npm等の局所効果は未知操作として保持する．Cache契約だけでAction全体の完全対応とはしない");
    let manager = text(&raw["with"]["cache"]).trim().to_string();
    // 原本はgetBooleanInputでなく文字列の大文字化で判定する．未知式だけは候補を残す．
    let automatic_input = text(&raw["with"]["package-manager-cache"]);
    let automatic_input = automatic_input.trim();
    let automatic = contract["automatic_cache"] == true
        && (automatic_input.is_empty()
            || automatic_input.eq_ignore_ascii_case("true")
            || automatic_input.contains("${{"));
    let mut operations = Vec::new();
    if !manager.is_empty() || automatic {
        operations.push(Operation::SetupNodeCache {
            reference: reference.clone(),
            manager,
            workflow_sha256: hash.into(),
        });
    }
    operations.push(Operation::Opaque {
        script: format!("uses: {reference}"),
    });
    operations
}

pub(crate) fn lower(input: &mut ModelInput, restrictions: &Restrictions) -> Result<(), String> {
    let catalog = catalog();
    let mut addresses = BTreeSet::new();
    for binding in &restrictions.setup_cache_bindings {
        if !addresses.insert((&binding.run, &binding.job, &binding.source)) {
            return Err("setup Cache観測値の指定先が重複しています".into());
        }
    }
    let mut used = BTreeSet::new();
    for j in 0..input.jobs.len() {
        let run = input.workflows[input.jobs[j].run].id.clone();
        let job = input.jobs[j].id.clone();
        for s in 0..input.jobs[j].steps.len() {
            let source = input.jobs[j].steps[s].source.clone();
            let original = std::mem::take(&mut input.jobs[j].steps[s].operations);
            let mut lowered = Vec::new();
            for operation in original {
                let Operation::SetupNodeCache {
                    reference,
                    manager,
                    workflow_sha256,
                } = operation
                else {
                    lowered.push(operation);
                    continue;
                };
                let binding = restrictions
                    .setup_cache_bindings
                    .iter()
                    .enumerate()
                    .find(|(_, b)| b.run == run && b.job == job && b.source == source);
                let Some((index, binding)) = binding else {
                    input.diagnostic("setup-cache-unresolved",&source,"内部Cacheのpath・lockfile hash由来のキー・versionをYAMLだけから確定できない．観測値なしでは保存・取得効果を捏造しない");
                    lowered.push(Operation::Unsupported { action: reference });
                    continue;
                };
                if !used.insert(index) {
                    return Err("setup Cache観測値が複数の展開stepに一致しています".into());
                }
                let contract = &catalog["references"][&reference];
                if binding.workflow_sha256 != workflow_sha256
                    || binding.action_revision != contract["revision"].as_str().unwrap_or("")
                {
                    return Err(format!(
                        "{source}: setup Cache観測値のYAMLまたはAction revisionが一致しません"
                    ));
                }
                if !(manager == "npm" || manager.is_empty() && contract["automatic_cache"] == true)
                {
                    return Err(format!("{source}: 現在の観測値契約はnpmのみ対応します"));
                }
                if input.jobs[j].steps[s].continue_on_error {
                    return Err(format!("{source}: setup Cacheの失敗後継続は契約外です"));
                }
                let os = &input.jobs[j].runner_os;
                let prefix = if contract["major"] == 3 {
                    format!("node-cache-{os}-npm-")
                } else {
                    let parts: Vec<_> = binding.primary_key.split('-').collect();
                    let arch = parts.get(3).copied().unwrap_or("");
                    if !["x64", "arm64", "ia32"].contains(&arch) {
                        return Err(format!("{source}: setup Cacheのarchitectureが契約外です"));
                    }
                    format!("node-cache-{os}-{arch}-npm-")
                };
                let suffix = binding.primary_key.strip_prefix(&prefix).unwrap_or("");
                if !["Linux", "Windows", "macOS"].contains(&os.as_str())
                    || suffix.len() != 64
                    || !suffix
                        .bytes()
                        .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
                {
                    return Err(format!(
                        "{source}: setup Cache主キーのOS・形式・hashが不正です"
                    ));
                }
                if restrictions.runs.iter().any(|r| {
                    (r.run == run || r.run == input.workflows[input.jobs[j].run].name)
                        && r.runner_os.as_ref().is_some_and(|value| value != os)
                }) {
                    return Err(format!(
                        "{source}: setup Cache主キーとrunner OS制約が矛盾しています"
                    ));
                }
                let path = workspace_path(&binding.path)
                    .ok_or(format!("{source}: setup Cache pathが契約外です"))?;
                if binding
                    .version
                    .as_ref()
                    .is_some_and(|value| value.trim().is_empty())
                    || binding.evidence.trim().is_empty()
                {
                    return Err(format!(
                        "{source}: setup Cacheのversion同値性と根拠が必要です"
                    ));
                }
                input.diagnostic(
                    "setup-cache-binding",
                    &source,
                    &format!(
                        "npm Cache有効・サービス利用可能・明示観測値への条件付き接続．versionは実hashではなく同値性ラベル．根拠: {}",
                        binding.evidence
                    ),
                );
                lowered.push(Operation::Cache {
                    key: binding.primary_key.clone(),
                    path,
                    // setup-node の既存単一 path 契約は変えない（pattern 列は使わない）。
                    cache_paths: Vec::new(),
                    // setup-node の version は binding の同値性ラベルで決めるので、公式 path 列比較は行わない
                    // （空 = 未把握として比較対象にしない）。
                    cache_version_paths: Vec::new(),
                    restore_keys: vec![],
                    save: true,
                    restore: true,
                    lookup: false,
                    fail_on_miss: false,
                    version: binding.version.clone(),
                    hit_on_any: true,
                });
            }
            input.jobs[j].steps[s].operations = lowered;
        }
    }
    if used.len() != restrictions.setup_cache_bindings.len() {
        return Err("setup Cache観測値に，対応する有効なstepがありません".into());
    }
    Ok(())
}
