//! setup Actionの内部Cacheを，原本確認済みの契約と明示した外部観測値で接続する．
//!
//! 契約表は2つに分割した．`assets/setup-node-references.json` は v3-v6 の npm 単一 path 契約を
//! そのまま保ち（既存の検査・map を壊さない），`assets/setup-cache-references.json` が v7 と
//! setup-python / setup-go / setup-dotnet / setup-java を持つ．Actionごとに
//! 既定有効化・restore-keys の有無・`cache-hit` の意味（復元成否か主key完全一致か）・
//! 保存 path が静的か実行時発見かが違うため，manager 単位で扱う．
//! 実Action・実workflow・実Cacheサービスは走らせておらず，既定値と分岐は固定SHAの原本ソースで確認した
//! （根拠は `outputs/stage3-overnight-setup-cache-d9e8315/cases/contracts.json`）．
use crate::{
    artifact_path,
    ir::*,
    parser::{official_trim, text, workspace_path},
};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeSet;

/// v3-v6 の npm 契約（据え置き）．
const LEGACY_REFERENCES: &str = include_str!("../assets/setup-node-references.json");
/// v7 と新規4 Action の契約．
const REFERENCES: &str = include_str!("../assets/setup-cache-references.json");

const ARCHITECTURES: [&str; 3] = ["x64", "arm64", "ia32"];
const OPERATING_SYSTEMS: [&str; 3] = ["Linux", "Windows", "macOS"];

/// restore API 失敗の公式の帰属（`cases/contracts.json` の `restore_error` と同じ対応）。
/// manager ではなく Action の性質なので契約表には持たせず、ここで固定する。
/// 根拠（固定SHA原本の file:line）は次:
/// - setup-node: `restoreCache` の例外が main の try に届く（main.ts。v3–v7 共通）→ main 失敗
/// - setup-python: catch して警告＋`cache-hit=false`、state 書込みは restore の後（cache-distributor.ts:74-81）
/// - setup-go: catch して警告継続、`cache-hit` は未設定（main.ts:95-103）
/// - setup-dotnet: catch しない（setup-dotnet.ts:197-200 → run() の catch）→ main 失敗
/// - setup-java: catch しない（setup-java.ts:332 → run() の catch:145-157）→ main 失敗
fn restore_error_attribution(action: &str) -> Option<SetupRestoreError> {
    match action {
        "actions/setup-node" | "actions/setup-dotnet" | "actions/setup-java" => {
            Some(SetupRestoreError::MainFail)
        }
        "actions/setup-python" => Some(SetupRestoreError::WarnHitFalse),
        "actions/setup-go" => Some(SetupRestoreError::WarnUnset),
        _ => None,
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Binding {
    pub run: String,
    pub job: String,
    pub source: String,
    pub workflow_sha256: String,
    pub action_revision: String,
    /// 公式の保存対象．改行で複数 path を書ける（`getInputAsArray` と同じ正規化を通す）．
    /// 実行時発見の cache dir は観測値として書き，公式から静的に決まる manager では契約表が持つ値を使う．
    pub path: String,
    pub primary_key: String,
    pub version: Option<String>,
    pub evidence: String,
}

/// `uses:` が本次のsetup Action群か．workflow hash を callee 原本へ束縛する判定も同じ表で揃える．
pub(crate) fn uses_setup_action(uses: &str) -> bool {
    let (name, _) = uses.rsplit_once('@').unwrap_or((uses, ""));
    matches!(
        name,
        "actions/setup-node"
            | "actions/setup-python"
            | "actions/setup-go"
            | "actions/setup-dotnet"
            | "actions/setup-java"
    )
}

fn legacy_catalog() -> Value {
    serde_json::from_str(LEGACY_REFERENCES).expect("setup-node catalog")
}

fn catalog() -> Value {
    serde_json::from_str(REFERENCES).expect("setup cache catalog")
}

/// v3-v6 の npm 単一 path 契約を，新しい manager 契約の形へ写す．
/// v3 は architecture を含まないため，prefix直後に `npm` が来る（構成要素の個数まで固定する）．
fn legacy_contract(entry: &Value) -> Value {
    let (arch, middle, components) = if entry["major"] == 3 {
        (Value::Null, serde_json::json!(["npm"]), 2)
    } else {
        (serde_json::json!(3), serde_json::json!(["-npm-"]), 3)
    };
    serde_json::json!({
        "action": "actions/setup-node",
        "revision": entry["revision"],
        "major": entry["major"],
        "single_manager_input": "cache",
        "automatic_manager": if entry["automatic_cache"] == true {
            Value::from("npm")
        } else {
            Value::Null
        },
        "read_only_input": Value::Null,
        "legacy_single_path": true,
        "restore_keys_allowed": false,
        "managers": {
            "npm": {
                "key_prefix": "node-cache-{os}-",
                "arch_component": arch,
                "key_contains": middle,
                "components_after_prefix": components,
                "hash_hex64": true,
                "restore_keys_allowed": false,
                "hit_on_any": true,
                "paths_mode": "binding",
                "additional_caches": []
            }
        }
    })
}

/// reference に対する契約．新規 catalog を先に見，無ければ v3-v6 を上の形へ写して使う．
fn contract(reference: &str) -> Option<Value> {
    let catalog = catalog();
    if let Some(entry) = catalog["references"].get(reference) {
        return Some(entry.clone());
    }
    legacy_catalog()["references"]
        .get(reference)
        .map(legacy_contract)
}

/// `with:` の指定からCacheを使う manager を決める結果．
enum Use {
    /// Cacheを使わない（明示 false・既定無効・入力なし）．観測値不足とは区別する．
    Disabled,
    /// 公式が supported としていない package manager 指定．他の manager で代用しない．
    Unsupported(String),
    /// `${{ }}` 等で静的に成否が決まらない．manager を決めたことにせず候補だけ残す．
    Unknown(String),
    /// 明示指定が無いが，公式に自動有効化の経路がある（setup-node の package-manager-cache 既定 true）．
    Automatic,
    Enabled(String),
}

/// 公式の boolean input 判定（大小文字無視・`true` 以外は無効）を，既定値つきで再現する．
fn boolean_input(raw: &str, default: bool) -> Option<bool> {
    let raw = official_trim(raw);
    if raw.is_empty() {
        return Some(default);
    }
    if raw.eq_ignore_ascii_case("true") {
        Some(true)
    } else if raw.eq_ignore_ascii_case("false") {
        Some(false)
    } else {
        None
    }
}

fn resolve_manager(contract: &Value, with: &Value) -> Use {
    let managers = &contract["managers"];
    let cache_input = text(&with["cache"]);
    let raw = official_trim(&cache_input);
    let names: Vec<String> = managers
        .as_object()
        .map(|items| items.keys().cloned().collect())
        .unwrap_or_default();
    if contract["single_manager_input"] == "cache" {
        // setup-node / setup-python / setup-java は manager 名を文字列で受ける（既定なし）．
        if raw.is_empty() {
            // 明示指定なし: 公式に自動有効化の経路がある Action だけ候補を立てる（其它は無効）．
            return match contract["automatic_manager"].as_str() {
                Some(manager) if names.iter().any(|name| name == manager) => Use::Automatic,
                _ => Use::Disabled,
            };
        }
        if raw.contains("${{") {
            return Use::Unknown(raw.to_string());
        }
        let lower = raw.to_lowercase();
        return if names.contains(&lower) {
            Use::Enabled(lower)
        } else {
            Use::Unsupported(raw.to_string())
        };
    }
    // setup-go / setup-dotnet は boolean input で，既定値は契約表が持つ（go=true, dotnet=false）．
    let default = contract["cache_default"] == true;
    let mut names = names.into_iter();
    let only = match names.next() {
        Some(name) => name,
        None => return Use::Disabled,
    };
    if raw.is_empty() {
        return if default {
            Use::Enabled(only)
        } else {
            Use::Disabled
        };
    }
    if raw.contains("${{") {
        return Use::Unknown(raw.to_string());
    }
    match boolean_input(raw, default) {
        Some(true) => Use::Enabled(only),
        Some(false) => Use::Disabled,
        None => Use::Unsupported(raw.to_string()),
    }
}

/// setup-node の自動有効化だけ，`package-manager-cache` の大文字化判定を使う（原本どおり）．
fn automatic_enabled(contract: &Value, with: &Value) -> bool {
    if contract["automatic_manager"].is_null() {
        return false;
    }
    let declared = text(&with["package-manager-cache"]);
    let value = official_trim(&declared);
    value.is_empty() || value.eq_ignore_ascii_case("true") || value.contains("${{")
}

pub(crate) fn parse(
    raw: &Value,
    source: &str,
    hash: &str,
    input: &mut ModelInput,
) -> Vec<Operation> {
    let reference = text(&raw["uses"]);
    let (name, _) = reference.rsplit_once('@').unwrap_or((&reference, ""));
    let Some(contract) = contract(&reference) else {
        input.diagnostic(
            "action-contract",
            source,
            &format!("未確認の{reference}参照: 固定版契約と原本hashを突き合わせていない"),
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
    // 言語導入・PATH設定・package manager 実行などは本次も未知操作のまま残す．
    input.diagnostic(
        "setup-runtime",
        source,
        &format!(
            "{name}の言語導入・環境設定・コマンド実行は未知操作として保持する．Cache契約だけでAction全体の完全対応とはしない"
        ),
    );
    let with = &raw["with"];
    let manager = match resolve_manager(&contract, with) {
        Use::Disabled => {
            // Cache無効は観測値不足でも miss でもない．setup-cache-unresolved は出さない．
            return vec![Operation::Opaque {
                script: format!("uses: {reference}"),
            }];
        }
        Use::Unsupported(value) => {
            input.diagnostic(
                "setup-cache-manager-unsupported",
                source,
                &format!(
                    "{name}の cache 指定 \"{value}\" は固定版契約の manager 列に無い．別の package manager で代用しない"
                ),
            );
            return vec![
                Operation::Unsupported {
                    action: format!("{reference} cache={value}"),
                },
                Operation::Opaque {
                    script: format!("uses: {reference}"),
                },
            ];
        }
        Use::Unknown(value) => {
            // 静的に決まらない指定は manager を決めたことにしない．観測値が来ても契約外として拒否する．
            input.diagnostic(
                "setup-cache-input-unknown",
                source,
                &format!(
                    "cache 指定 \"{value}\" は静的に成否が決まらない．YAMLだけで manager を確定したことにしない"
                ),
            );
            String::new()
        }
        Use::Automatic => {
            // setup-node の自動有効化だけ，`package-manager-cache` の大文字化判定を使う（原本どおり）．
            match contract["automatic_manager"].as_str() {
                Some(manager) if automatic_enabled(&contract, with) => manager.to_string(),
                _ => {
                    return vec![Operation::Opaque {
                        script: format!("uses: {reference}"),
                    }];
                }
            }
        }
        Use::Enabled(manager) => manager,
    };
    // setup-java の wrapper / JDK 追加Cacheは本次未接続．同一step内の別Cache操作を押し込まない．
    let additional = contract["managers"][&manager]["additional_caches"]
        .as_array()
        .map(|items| items.len())
        .unwrap_or(0)
        + usize::from(
            contract["jdk_cache_input"]
                .as_str()
                .is_some_and(|key| boolean_input(&text(&with[key]), true) == Some(true)),
        );
    if additional > 0 {
        input.diagnostic(
            "setup-cache-additional-unsupported",
            source,
            &format!(
                "{name} {manager} の追加Cache（wrapper・JDK 等 {additional} 系統）は未接続．同一step中に key/path/version/選択/出力/post が別々のCache操作を，現行の step 単位 slot へは押し込まない"
            ),
        );
    }
    let read_only = contract["read_only_input"]
        .as_str()
        .is_some_and(|key| boolean_input(&text(&with[key]), false) == Some(true));
    vec![
        Operation::SetupCache {
            action: name.into(),
            reference: reference.clone(),
            manager,
            workflow_sha256: hash.into(),
            read_only,
        },
        Operation::Opaque {
            script: format!("uses: {reference}"),
        },
    ]
}

pub(crate) fn lower(input: &mut ModelInput, restrictions: &Restrictions) -> Result<(), String> {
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
                let Operation::SetupCache {
                    action,
                    reference,
                    manager,
                    workflow_sha256,
                    read_only,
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
                    input.diagnostic("setup-cache-unresolved",&source,"内部Cacheのpath・依存file hash由来のキー・versionをYAMLだけから確定できない．観測値なしでは保存・取得効果を捏造しない");
                    lowered.push(Operation::Unsupported { action: reference });
                    continue;
                };
                if !used.insert(index) {
                    return Err("setup Cache観測値が複数の展開stepに一致しています".into());
                }
                let contract = contract(&reference).ok_or(format!(
                    "{source}: setup Cache契約 {reference} が見つかりません"
                ))?;
                if binding.workflow_sha256 != workflow_sha256
                    || binding.action_revision != contract["revision"].as_str().unwrap_or("")
                {
                    return Err(format!(
                        "{source}: setup Cache観測値のYAMLまたはAction revisionが一致しません"
                    ));
                }
                let Some(spec) = contract["managers"].get(&manager) else {
                    return Err(format!(
                        "{source}: {action} の manager {manager} は固定版契約にありません"
                    ));
                };
                if input.jobs[j].steps[s].continue_on_error {
                    return Err(format!("{source}: setup Cacheの失敗後継続は契約外です"));
                }
                let os = &input.jobs[j].runner_os;
                validate_key(&contract, spec, os, &binding.primary_key, &source)?;
                let restore_keys = derive_restore_keys(&contract, spec, binding, &source)?;
                if restrictions.runs.iter().any(|r| {
                    (r.run == run || r.run == input.workflows[input.jobs[j].run].name)
                        && r.runner_os.as_ref().is_some_and(|value| value != os)
                }) {
                    return Err(format!(
                        "{source}: setup Cache主キーとrunner OS制約が矛盾しています"
                    ));
                }
                let (path, cache_paths) = resolve_paths(&contract, spec, binding, &source)?;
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
                        "{action} {manager} Cache有効・サービス利用可能・明示観測値への条件付き接続．versionは実hashではなく同値性ラベル．保存path {}件・restore-keys {}本・cache-hitは{}・保存は{}．根拠: {}",
                        if cache_paths.is_empty() { 1 } else { cache_paths.len() },
                        restore_keys.len(),
                        if spec["hit_on_any"] == true { "復元成否（prefix一致でも true）" } else { "主key完全一致のみ" },
                        if read_only { "cache-read-only のため行わない" } else { "post で行う（完全一致時は抑止）" },
                        binding.evidence
                    ),
                );
                let restore_error = restrictions
                    .setup_restore_failure
                    .then(|| restore_error_attribution(&action))
                    .flatten();
                if let Some(mode) = restore_error {
                    input.diagnostic(
                        "setup-restore-failure",
                        &source,
                        &format!(
                            "{action} の restore API 失敗事象を自由入力として立てる（--setup-restore-failure）。公式の帰属: {}。失敗の起こり自体は模型の世界の外の入力なので、既定では立てない",
                            match mode {
                                SetupRestoreError::MainFail => "main step 失敗",
                                SetupRestoreError::WarnHitFalse =>
                                    "警告継続・cache-hit=false・post 保存の前提（state の主キー）も消える",
                                SetupRestoreError::WarnUnset =>
                                    "警告継続・cache-hit 未設定・state の主キーは restore 前に書くため post 保存経路は残る",
                            }
                        ),
                    );
                }
                lowered.push(Operation::Cache {
                    key: binding.primary_key.clone(),
                    path,
                    cache_paths,
                    // setup の version は binding の同値性ラベルで決める．公式の hash 対象列
                    // （contract の hash_patterns）は本次は比較に使わない（空＝未把握）．
                    cache_version_paths: Vec::new(),
                    restore_keys,
                    save: !read_only,
                    restore: true,
                    lookup: false,
                    fail_on_miss: false,
                    version: binding.version.clone(),
                    hit_on_any: spec["hit_on_any"] == true,
                    restore_error,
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

/// 主キーを契約の形（prefix・architecture 位置・出現順の語・末尾64桁hash）で検証する．
fn validate_key(
    contract: &Value,
    spec: &Value,
    os: &str,
    key: &str,
    source: &str,
) -> Result<(), String> {
    if !OPERATING_SYSTEMS.contains(&os) {
        return Err(format!(
            "{source}: setup Cache主キーのOS・形式・hashが不正です"
        ));
    }
    let prefix = spec["key_prefix"]
        .as_str()
        .unwrap_or("")
        .replace("{os}", os);
    let Some(rest) = key.strip_prefix(&prefix) else {
        return Err(format!(
            "{source}: setup Cache主キーのOS・形式・hashが不正です"
        ));
    };
    let parts: Vec<_> = key.split('-').collect();
    if let Some(index) = spec["arch_component"].as_u64()
        && !ARCHITECTURES.contains(&parts.get(index as usize).copied().unwrap_or(""))
    {
        return Err(format!("{source}: setup Cacheのarchitectureが契約外です"));
    }
    // npm のように中間が静的に決まる manager は，構成要素の個数まで契約に固定する．
    if let Some(count) = spec["components_after_prefix"].as_u64()
        && parts.len() - prefix.split('-').count() + 1 != count as usize
    {
        return Err(format!("{source}: setup Cache主キーの構成が契約外です"));
    }
    let mut rest = rest;
    for token in spec["key_contains"].as_array().cloned().unwrap_or_default() {
        let token = token.as_str().unwrap_or("");
        let Some(position) = rest.find(token) else {
            return Err(format!(
                "{source}: setup Cache主キーのOS・形式・hashが不正です"
            ));
        };
        rest = &rest[position + token.len()..];
    }
    let suffix = parts.last().copied().unwrap_or("");
    if spec["hash_hex64"] == true
        && (suffix.len() != 64
            || !suffix
                .bytes()
                .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)))
    {
        return Err(format!(
            "{source}: setup Cache主キーのOS・形式・hashが不正です"
        ));
    }
    let _ = contract;
    Ok(())
}

/// 公式が restoreCache へ渡す restore-keys を，主キーから導く．
/// python は hash を除いた同一 prefix を渡し（pip-cache.ts:71），yarn berry は keyPrefix を渡す
/// （cache-restore.ts:59）．どちらも「末尾の64桁hashを除いた文字列」で一致する．
/// 契約が restore-keys を渡さない manager で受け入れたら，公式に存在しない取得経路を作るため拒否する．
fn derive_restore_keys(
    contract: &Value,
    spec: &Value,
    binding: &Binding,
    source: &str,
) -> Result<Vec<String>, String> {
    let _ = contract;
    if spec["restore_keys_allowed"] != true {
        return Ok(Vec::new());
    }
    let key = &binding.primary_key;
    let hash_len = usize::from(spec["hash_hex64"] == true) * 64;
    if key.len() <= hash_len {
        return Err(format!(
            "{source}: setup Cacheのrestore-keys導元に主キーが足りません"
        ));
    }
    Ok(vec![key[..key.len() - hash_len].to_string()])
}

/// 保存 path 列を作る．公式から静的に決まる manager（setup-java・setup-python の pipenv）は契約表，
/// 実行時発見の manager は binding の観測値を使う．単一指定は従来の単一 path 契約のまま（map を変えない）．
fn resolve_paths(
    contract: &Value,
    spec: &Value,
    binding: &Binding,
    source: &str,
) -> Result<(String, Vec<String>), String> {
    let observed: Vec<String> = if spec["paths_mode"] == "static" {
        spec["paths"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .into_iter()
            .chain(
                spec["path_exclusions"]
                    .as_array()
                    .cloned()
                    .unwrap_or_default(),
            )
            .filter_map(|item| item.as_str().map(str::to_string))
            .collect()
    } else {
        artifact_path::cache_entries(&Value::String(binding.path.clone()))
    };
    if observed.is_empty() {
        return Err(format!("{source}: setup Cache pathの観測値が必要です"));
    }
    if contract["legacy_single_path"] == true {
        // v3-v6 の npm 単一 path 契約は従来の解決規則をそのまま使う（観測値が2件なら契約外）．
        if observed.len() != 1 || artifact_path::is_excluded(&observed[0]) {
            return Err(format!("{source}: setup Cache pathが契約外です"));
        }
        let path = workspace_path(&observed[0])
            .ok_or(format!("{source}: setup Cache pathが契約外です"))?;
        return Ok((path, Vec::new()));
    }
    let patterns: Vec<String> = observed
        .iter()
        .map(|entry| {
            artifact_path::resolve(entry).ok_or(format!("{source}: setup Cache pathが契約外です"))
        })
        .collect::<Result<Vec<String>, String>>()?;
    if patterns.len() == 1 && !artifact_path::is_excluded(&patterns[0]) {
        return Ok((patterns[0].clone(), Vec::new()));
    }
    // 複数 path は公式どおり1本のCacheとして保存対象列を持つ（key は1つ）．
    let root = artifact_path::artifact_root(&patterns).ok_or(format!(
        "{source}: setup Cache path列の root を決められません"
    ))?;
    Ok((root, patterns))
}
