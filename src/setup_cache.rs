//! setup Actionの内部Cacheを，原本確認済みの契約と明示した外部観測値で接続する．
//!
//! `assets/setup-node-references.json` の固定版を v3-v6 の npm，pnpm，Yarn に用い，
//! `assets/setup-cache-references.json` が v7 と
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

/// setup-node v3-v6 の原本ハッシュと既定動作．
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

/// post **Cache API** 失敗の公式の帰属（固定SHA原本の file:line は `SetupSaveError` の doc）。
/// TD-1 訂正: node / dotnet だけが外側 catch で setFailed。python は内側 catch、java は
/// `ignoreError`、go は外側 catch が `core.warning` なので job を失敗させない。
fn save_error_attribution(action: &str) -> Option<SetupSaveError> {
    match action {
        "actions/setup-node" | "actions/setup-dotnet" => Some(SetupSaveError::ApiSetFailed),
        "actions/setup-python" | "actions/setup-go" | "actions/setup-java" => {
            Some(SetupSaveError::ApiWarnContinue)
        }
        _ => None,
    }
}

/// Cache API **以外** の post 例外を立てる Action（TD-1: API 例外と混ぜない）。
/// node / dotnet / go は Cache API 例外と同じ catch に入るため、別の事象を立てない
/// （`--setup-post-save-failure` の `ApiSetFailed` / `ApiWarnContinue` が帰属を表す）。
fn post_other_error_attribution(action: &str) -> Option<SetupPostOtherError> {
    match action {
        "actions/setup-python" => Some(SetupPostOtherError::SetFailedBeforeSave),
        "actions/setup-java" => Some(SetupPostOtherError::SetFailedIndependent),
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
    /// 公式の `repoHasYarnBerryManagedDependencies`（cache-restore.ts:50-52）の観測値。
    /// restore_keys_condition を持つ manager（現状 yarn）でのみ意味を持つ。
    /// 未観測（None）なら公式に存在しない接頭辞経路を作らないので restore-keys は空になる。
    /// 未観測のときは map.json へ出さない（既存 binding の bytes を変えない）。
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub berry_managed: Option<bool>,
    pub evidence: String,
    /// setup-java の wrapper / JDK cache の観測値（追加 Cache 用最小拡張）。
    /// 公式のキーは runtime 値（wrapper properties hash・解決済み JDK digest）を含むため
    /// 静的に導出不可能。値・出典・適用時点をここで明示し、未観測なら操作を作らない
    /// （架空の既定値にしない）。id は契約 additional_caches / jdk_cache と照合する。
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub additional: Vec<AdditionalBinding>,
}

/// 追加 Cache（wrapper / JDK）の binding 観測値。
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AdditionalBinding {
    /// "maven-wrapper" / "gradle-wrapper" / "jdk"（契約表と照合）。
    pub id: String,
    pub primary_key: String,
    /// version 同値性ラベル（実 hash ではない）。
    pub version: String,
    /// 値の出典（実測 source の説明。runtime 導出不可の理由を含む）。
    pub value_origin: String,
    /// 適用時点（公式の呼び出し位置。restore/save のどちらで使われる値か）。
    pub applies_at: String,
    /// JDK cache は配置が runtime 決定のため観測値必須。wrapper は契約の静的 path を使う。
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub path: Option<String>,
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

/// v3 はキーに architecture が無い．Yarn で Berry 管理を観測した場合に限り
/// restore に追加の接頭辞を渡す．ディレクトリの実測が無ければ復元を仮定しない．
fn legacy_contract(entry: &Value) -> Value {
    let v3 = entry["major"] == 3;
    let manager = |name: &str| {
        let mut spec = serde_json::json!({
            "key_prefix": "node-cache-{os}-",
            "arch_component": if v3 { None } else { Some(3) },
            "key_contains": [if v3 { name.to_owned() } else { format!("-{name}-") }],
            "components_after_prefix": if v3 { 2 } else { 3 },
            "hash_hex64": true,
            "restore_keys_allowed": name=="yarn",
            "hit_on_any": true,
            "paths_mode":"binding",
            "legacy_single_path": name!="yarn",
            "additional_caches":[]
        });
        if name == "yarn" {
            spec["restore_keys_condition"] = "yarn-berry-managed".into();
        }
        spec
    };
    serde_json::json!({
        "action": "actions/setup-node",
        "revision": entry["revision"],
        "major": entry["major"],
        "single_manager_input": "cache",
        "automatic_manager": if entry["automatic_cache"] == true { Value::from("npm") } else { Value::Null },
        "read_only_input": Value::Null,
        "managers": {"npm":manager("npm"),"pnpm":manager("pnpm"),"yarn":manager("yarn")}
    })
}

/// reference に対する契約．新規 catalog を先に見，無ければ v3-v6 を上の形へ写して使う．
fn contract(reference: &str) -> Option<Value> {
    let reference = crate::parser::contract_ref(reference);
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
    let read_only = contract["read_only_input"]
        .as_str()
        .is_some_and(|key| boolean_input(&text(&with[key]), false) == Some(true));
    let manager = match resolve_manager(&contract, with) {
        Use::Disabled => {
            // Cache無効は観測値不足でも miss でもない．setup-cache-unresolved は出さない．
            // ただし setup-java で `cache-jdk: true` の明示指定があれば JDK 単独の Cache
            // 操作を作る（TD-2）。原本 util.ts:44-47 は入力が非空ならその boolean を使い、
            // cleanup-java.ts:35 の早期 return は `!cache && !cacheJdk` のときだけ。
            let jdk_input = jdk_input_state(&contract, with, false);
            if jdk_input == Some(SetupJdkInput::ExplicitTrue) {
                input.diagnostic(
                    "setup-cache-jdk-only",
                    source,
                    &format!(
                        "{name} の cache 入力は無効だが cache-jdk: true を明示したため JDK 単独の Cache 操作を作る（主 Cache 操作は作らない）。原本 util.ts:44-47 と cleanup-java.ts:35 の契約。binding.additional に jdk の観測値が必要"
                    ),
                );
                return vec![
                    Operation::SetupCache {
                        action: name.into(),
                        reference: reference.clone(),
                        manager: JDK_ONLY_MANAGER.into(),
                        workflow_sha256: hash.into(),
                        read_only,
                        jdk_input,
                    },
                    Operation::Opaque {
                        script: format!("uses: {reference}"),
                    },
                ];
            }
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
    // setup-java の wrapper / JDK 追加Cache: binding.additional で観測値を供給した系統だけを
    // 個別の Cache 操作として接続する（同一 step の主 Cache とは key・path・version 記号・
    // 選択入力を共有しない）。供給しない系統は操作を作らず、この診断だけを残す。
    let jdk_input = jdk_input_state(&contract, with, true);
    let additional = contract["managers"][&manager]["additional_caches"]
        .as_array()
        .map(|items| items.len())
        .unwrap_or(0)
        + usize::from(jdk_enabled(jdk_input.as_ref()));
    if additional > 0 {
        input.diagnostic(
            "setup-cache-additional-unsupported",
            source,
            &format!(
                "{name} {manager} の追加Cache（wrapper・JDK 等 {additional} 系統）に binding.additional の観測値が無い．キーの runtime 値を捏造しないため操作を作らない（供給する場合は id・primary_key・version・value_origin・applies_at を明示）"
            ),
        );
    }
    vec![
        Operation::SetupCache {
            action: name.into(),
            reference: reference.clone(),
            manager,
            workflow_sha256: hash.into(),
            read_only,
            jdk_input,
        },
        Operation::Opaque {
            script: format!("uses: {reference}"),
        },
    ]
}

/// `cache-jdk` 入力状態（TD-2）。原本 `util.ts:44-47` `isJdkCacheEnabled`:
/// 入力が非空ならその boolean（`getBooleanInput` は `true`/`false` 以外で throw）、
/// 未指定なら `Boolean(cache)`。
fn jdk_input_state(contract: &Value, with: &Value, cache_enabled: bool) -> Option<SetupJdkInput> {
    let key = contract["jdk_cache_input"].as_str()?;
    let declared = text(&with[key]);
    let raw = official_trim(&declared);
    if raw.is_empty() {
        return Some(SetupJdkInput::DefaultedFromCache(cache_enabled));
    }
    match boolean_input(raw, false) {
        Some(true) => Some(SetupJdkInput::ExplicitTrue),
        Some(false) => Some(SetupJdkInput::ExplicitFalse),
        // 公式は `getBooleanInput` が throw。cleanup-java.ts:34 は saveCaches の内側なので
        // ignoreError（:64-73）で警告になり、JDK 側の保存は走らない＝無効扱い。
        None => Some(SetupJdkInput::Invalid(raw.to_string())),
    }
}

/// `cache-jdk` の解決値で JDK Cache 経路が有効か（`Invalid` は無効）。
fn jdk_enabled(state: Option<&SetupJdkInput>) -> bool {
    match state {
        Some(SetupJdkInput::ExplicitTrue) => true,
        Some(SetupJdkInput::ExplicitFalse) | Some(SetupJdkInput::Invalid(_)) => false,
        Some(SetupJdkInput::DefaultedFromCache(value)) => *value,
        None => false,
    }
}

/// `cache` 入力なし＋`cache-jdk: true` の JDK 単独形を表す仮の manager 名（TD-2）。
/// 契約表の manager 列には無く、`lower()` でだけ扱う。
const JDK_ONLY_MANAGER: &str = "__jdk-only__";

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
                    jdk_input,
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
                let jdk_only = manager == JDK_ONLY_MANAGER;
                let spec = if jdk_only {
                    &Value::Null
                } else {
                    contract["managers"].get(&manager).ok_or(format!(
                        "{source}: {action} の manager {manager} は固定版契約にありません"
                    ))?
                };
                if input.jobs[j].steps[s].continue_on_error {
                    return Err(format!("{source}: setup Cacheの失敗後継続は契約外です"));
                }
                let os = input.jobs[j].runner_os.clone();
                let (path, cache_paths, restore_keys) = if jdk_only {
                    // JDK 単独形は主 Cache 操作を作らないので、binding の primary_key・
                    // 保存 path・restore-keys は使わない（追加操作側が観測値を持つ）。
                    (String::new(), Vec::new(), Vec::new())
                } else {
                    validate_key(
                        &contract,
                        spec,
                        &manager,
                        &os,
                        &binding.primary_key,
                        &source,
                    )?;
                    if action == "actions/setup-node"
                        && manager == "yarn"
                        && binding.berry_managed.is_none()
                    {
                        input.diagnostic("setup-yarn-berry-unobserved",&source,"Yarn Berry管理の観測がないため追加の接頭辞復元は保留．主キーでの検索だけを検査する");
                    }
                    let restore_keys = derive_restore_keys(&contract, spec, binding, &source)?;
                    if restrictions.runs.iter().any(|r| {
                        (r.run == run || r.run == input.workflows[input.jobs[j].run].name)
                            && r.runner_os.as_ref().is_some_and(|value| value != &os)
                    }) {
                        return Err(format!(
                            "{source}: setup Cache主キーとrunner OS制約が矛盾しています"
                        ));
                    }
                    let (path, cache_paths) = resolve_paths(spec, binding, &source)?;
                    (path, cache_paths, restore_keys)
                };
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
                if jdk_only {
                    input.diagnostic(
                        "setup-cache-binding",
                        &source,
                        &format!(
                            "{action} JDK 単独 Cache（cache 入力なし＋cache-jdk: true）．主 Cache 操作は作らず、binding.additional の jdk 観測値だけを操作にする．versionは実hashではなく同値性ラベル．保存は{}．原本 util.ts:44-47 / cleanup-java.ts:35．根拠: {}",
                            if read_only { "cache-read-only のため行わない（cleanup-java.ts:39-42）" } else { "post の saveJdkCaches で行う（entry 別 catch: jdk-cache.ts:184-202）" },
                            binding.evidence
                        ),
                    );
                } else {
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
                }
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
                let save_api_failure = restrictions
                    .setup_post_save_failure
                    .then(|| save_error_attribution(&action))
                    .flatten();
                if let Some(mode) = save_api_failure {
                    input.diagnostic(
                        "setup-post-save-failure",
                        &source,
                        &format!(
                            "{action} の post **Cache API** 失敗事象を自由入力として立てる（--setup-post-save-failure）。意味: 保存試行は残り object（Cache entry）は作らない。公式の帰属（例外の最初の catch）: {}。既定 off では事象を立てない。このフラグは post 保存を行う系統（cache-read-only 以外）でのみ効果を持つ",
                            match mode {
                                SetupSaveError::ApiWarnContinue =>
                                    "warning 継続・job 非失敗（python cache-save.ts:65-71 の内側 catch / java cleanup-java.ts:77 ignoreError / go :29-38 core.warning）",
                                SetupSaveError::ApiSetFailed =>
                                    "post run() の catch が setFailed（job 失敗: node :30-32 / dotnet :20-22）",
                            }
                        ),
                    );
                }
                // Cache API **以外** の post 例外（TD-1: API 例外と混ぜない）。
                let post_other_error = restrictions
                    .setup_post_save_failure
                    .then(|| post_other_error_attribution(&action))
                    .flatten();
                if let Some(mode) = post_other_error {
                    input.diagnostic(
                        "setup-post-other-failure",
                        &source,
                        &format!(
                            "{action} の Cache API **以外** の post 例外を自由入力 setup_post_other_failure_j…s… で立てる（--setup-post-save-failure）。Cache 保存 API 例外とは別の入力なので同時に立たせられる。公式の帰属: {}",
                            match mode {
                                SetupPostOtherError::SetFailedBeforeSave =>
                                    "state の JSON 解析等の例外 → 外側 catch が setFailed し保存試行に至らない（cache-save.ts:36 → run():20-23）",
                                SetupPostOtherError::SetFailedIndependent =>
                                    "GPG home 削除の例外 → setFailed は立つが保存は best-effort で続く（cleanup-java.ts:13-25 と :75-78）",
                            }
                        ),
                    );
                }
                if !jdk_only {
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
                        save_api_failure,
                        post_other_error,
                        internal: false,
                        setup_binding: true,
                    });
                }
                let jdk_id = contract["jdk_cache"]["id"]
                    .as_str()
                    .unwrap_or("jdk")
                    .to_string();
                for ab in &binding.additional {
                    // TD-2: binding の供給だけでは YAML の無効化を覆わない。
                    // `cache-jdk: false`（または未指定で cache 無効）なのに jdk の観測値が
                    // 来た場合は操作を作らず、矛盾を診断に残す。
                    if ab.id == jdk_id && !jdk_enabled(jdk_input.as_ref()) {
                        input.diagnostic(
                            "setup-cache-additional-contradiction",
                            &source,
                            &format!(
                                "binding.additional に JDK Cache の観測値があるが、YAML の cache-jdk 指定は {:?} で無効。binding の供給で YAML の無効化は覆わないため JDK 操作を作らない（原本 util.ts:44-47）",
                                jdk_input
                            ),
                        );
                        continue;
                    }
                    lowered.push(additional_operation(
                        &contract,
                        &manager,
                        ab,
                        &os,
                        &source,
                        read_only,
                        FailureModes {
                            main_restore: restore_error,
                            additional_save: restrictions
                                .setup_post_save_failure
                                .then_some(SetupSaveError::ApiWarnContinue),
                            other: post_other_error,
                        },
                    )?);
                }
                if jdk_only
                    && !lowered
                        .iter()
                        .any(|op| matches!(op, Operation::Cache { internal: true, .. }))
                {
                    return Err(format!(
                        "{source}: cache-jdk: true の JDK 単独形では binding.additional の jdk 観測値が必要です（観測値なしでは架空の JDK key・path を作りません）"
                    ));
                }
            }
            input.jobs[j].steps[s].operations = lowered;
        }
    }
    if used.len() != restrictions.setup_cache_bindings.len() {
        return Err("setup Cache観測値に，対応する有効なstepがありません".into());
    }
    Ok(())
}

/// 追加 Cache 操作へ接続する失敗事象の役割別規則（TD-2）。`lower()` が YAML と
/// `--setup-*-failure` から解決し、`additional_operation` は役割（jdk / wrapper）で選ぶ。
#[derive(Debug, Clone, Copy)]
struct FailureModes {
    /// 主 Cache の restore 失敗帰属。wrapper は公式に主 Cache と同じ try にあるため流用する。
    main_restore: Option<SetupRestoreError>,
    /// 追加 Cache（wrapper / JDK）の post 保存 API 失敗。
    /// 公式はいずれも警告側（java は `ignoreError`、JDK は entry 別 catch）。
    additional_save: Option<SetupSaveError>,
    /// Cache API 以外の post 例外（python state 解析 / java GPG home 削除）。
    other: Option<SetupPostOtherError>,
}

/// 追加 Cache（wrapper / JDK）を個別の Cache 操作にする。キー書式の根拠（固定SHA原本）:
/// - wrapper: `buildCacheKey` = `setup-java-{RUNNER_OS}-{process.arch}-{name}-{fileHash}`
///   （setup-java cache.ts:179-182。fileHash は glob.hashFiles の結果で、additional が
///   未使用のプロジェクトでは undefined になり操作自体が走らない——供給時は fileHash 由来の
///   値が観測されていることを value_origin で明示する）
/// - JDK: `setup-java-jdk-v1-{runnerOs}-{normalizedArchitecture}-{digest}`
///   （jdk-cache.ts:207-217。digest は解決済み JDK に依存する runtime 値）
///
/// 公式の呼び出しは restore が Promise.all（cache.ts:233-234）、save は
/// `saveCaches()` 経由で `cleanup-java.ts:77` の `ignoreError` の内側にある。
/// TD-2 で操作別の規則を接続した:
/// - 保存可否: `cache-read-only: true` は**全 Cache 保存**を止める（`cleanup-java.ts:39-42`）。
///   主操作だけ `save: !read_only` で、追加操作は常に保存する形にしない。
/// - wrapper: restore は `setup-java.ts:332` の try に届く（主 Cache と同じ main 失敗帰属）、
///   save は `ignoreError` で警告継続。
/// - JDK: restore は `jdk-cache.ts:44-47` で catch して警告（JDK 下载経路は残る）、
///   save は `jdk-cache.ts:184-202` の entry 別 catch で警告。どちらも主 Cache とは
///   **別の自由入力**になる（操作 index 付き IVAR は `compiler::transitions` 側）。
#[allow(clippy::too_many_arguments)] // 契約表・manager・観測値・OS・出典・read-only・失敗規則は役割が別
fn additional_operation(
    contract: &Value,
    manager: &str,
    ab: &AdditionalBinding,
    os: &str,
    source: &str,
    read_only: bool,
    modes: FailureModes,
) -> Result<Operation, String> {
    if ab.value_origin.trim().is_empty() || ab.applies_at.trim().is_empty() {
        return Err(format!(
            "{source}: 追加Cache観測値に value_origin と applies_at が必要です"
        ));
    }
    let jdk_id = contract["jdk_cache"]["id"]
        .as_str()
        .unwrap_or("jdk")
        .to_string();
    let listed: Vec<String> = contract["managers"][manager]["additional_caches"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .into_iter()
        .filter_map(|item| {
            item.as_str()
                .or_else(|| item.get("id").and_then(Value::as_str))
                .map(str::to_string)
        })
        .collect();
    let wrapper_path = contract["managers"][manager]["additional_paths"]
        .get(&ab.id)
        .and_then(Value::as_str)
        .map(str::to_string);
    let (path, key_check) = if ab.id == jdk_id {
        if contract["jdk_cache_input"].is_null() {
            return Err(format!("{source}: {manager} に JDK Cache 契約がありません"));
        }
        let path = ab.path.clone().ok_or(format!(
            "{source}: JDK Cache の配置は runtime 決定のため path 観測値が必要です（架空の既定値にしません）"
        ))?;
        (path, ("setup-java-jdk-v1-".to_string(), format!("-{os}-")))
    } else if let Some(path) = wrapper_path {
        if !listed.iter().any(|id| id == &ab.id) {
            return Err(format!(
                "{source}: 追加Cache id {} は {manager} の契約にありません",
                ab.id
            ));
        }
        (path, (format!("setup-java-{os}-"), format!("-{}-", ab.id)))
    } else {
        return Err(format!(
            "{source}: 追加Cache id {} は契約にありません",
            ab.id
        ));
    };
    let (prefix, middle) = key_check;
    if !ab.primary_key.starts_with(&prefix) || !ab.primary_key.contains(&middle) {
        return Err(format!(
            "{source}: 追加Cacheのキーが公式書式（{prefix}…{middle}…）と違い、runtime 値の導出根拠を確かめられません"
        ));
    }
    if ab.primary_key.rsplit('-').next().unwrap_or("").is_empty() {
        return Err(format!(
            "{source}: 追加Cacheのキーに hash・digest 成分がありません"
        ));
    }
    if ab.version.trim().is_empty() {
        return Err(format!(
            "{source}: 追加Cacheのversion同値性ラベルが必要です"
        ));
    }
    let resolved = crate::artifact_path::resolve(&path)
        .ok_or(format!("{source}: 追加Cache pathが契約外です"))?;
    // JDK の restore 失敗は `jdk-cache.ts:44-47` で catch して警告（下载経路は残る）ので
    // 主 Cache の MainFail とは別規則。wrapper は主 Cache と同じ try（setup-java.ts:332）。
    let restore_error = if ab.id == jdk_id {
        modes.main_restore.map(|_| SetupRestoreError::WarnUnset)
    } else {
        modes.main_restore
    };
    let save_api_failure = modes.additional_save;
    Ok(Operation::Cache {
        hit_on_any: false,
        key: ab.primary_key.clone(),
        path: resolved.clone(),
        cache_paths: Vec::new(),
        cache_version_paths: Vec::new(),
        restore_keys: Vec::new(),
        // TD-2: read-only は追加 Cache にも及ぼす（cleanup-java.ts:39-42）。
        save: !read_only,
        restore: true,
        lookup: false,
        fail_on_miss: false,
        version: Some(ab.version.clone()),
        restore_error,
        save_api_failure,
        post_other_error: modes.other,
        internal: true,
        setup_binding: true,
    })
}

/// 主キーを契約の形（prefix・architecture 位置・出現順の語・末尾64桁hash）で検証する．
fn validate_key(
    contract: &Value,
    spec: &Value,
    manager: &str,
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
    // v3のnpmがpnpmの末尾にも一致するため，部分一致だけでは不十分．
    if contract["action"] == "actions/setup-node" {
        // rest は key_contains の処理後なので，主キーの末尾からmanagerを照合する．
        if key.rsplit('-').nth(1) != Some(manager) {
            return Err(format!(
                "{source}: setup-nodeの主キーとmanagerが一致しません"
            ));
        }
    }
    Ok(())
}

/// 公式が restoreCache へ渡す restore-keys を，主キーから導く．
/// 公式の取得用接頭辞は「主キーから `-{hash}` を除いた文字列」で，python は hash を除いた
/// 同一 prefix を渡し（pip-cache.ts:71），yarn berry は keyPrefix を渡す（cache-restore.ts:43-45,59）．
/// 64桁hashだけで切ると末尾ハイフン残り，公式の接頭辞（`...-pip`，`node-cache-Linux-x64-yarn`）
/// と一致しなくなる（レビュー SC-1: 公式接頭辞のみの在庫が見逃しになる）．
/// pipenv/poetry は公式が restoreKey=undefined（pipenv-cache.ts:38，poetry-cache.ts:52）なので
/// 契約の restore_keys_allowed=false で受け入れない．yarn は berry 管理依存のときだけ接頭辞を
/// 取得する（cache-restore.ts:50-61）ので，restore_keys_condition と binding の観測値で制御する．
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
    if let Some(condition) = spec["restore_keys_condition"].as_str() {
        match condition {
            "yarn-berry-managed" if binding.berry_managed == Some(true) => {}
            "yarn-berry-managed" => return Ok(Vec::new()),
            other => {
                return Err(format!(
                    "{source}: setup Cacheのrestore_keys_condition {other} は未対応です"
                ));
            }
        }
    }
    if spec["hash_hex64"] != true {
        return Err(format!(
            "{source}: setup Cacheのrestore-keys導出は hash_hex64 契約のみ未検証です"
        ));
    }
    let key = &binding.primary_key;
    // `-{64桁hash}` の65文字を除いたのが公式の接頭辞（上記根拠）．
    const STRIP: usize = 65;
    if key.len() <= STRIP {
        return Err(format!(
            "{source}: setup Cacheのrestore-keys導元に主キーが足りません"
        ));
    }
    Ok(vec![key[..key.len() - STRIP].to_string()])
}

/// 保存 path 列を作る．公式から静的に決まる manager（setup-java・setup-python の pipenv）は契約表，
/// 実行時発見の manager は binding の観測値を使う．単一指定は従来の単一 path 契約のまま（map を変えない）．
fn resolve_paths(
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
    if spec["legacy_single_path"] == true {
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
