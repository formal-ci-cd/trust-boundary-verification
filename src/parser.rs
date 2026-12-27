//! YAMLを読み，IRへ変換する．run本文や外部Actionを実行することはない．
//! 対応する操作だけを抽出し，その他はOpaqueまたは診断として後段へ渡す．
//! 入力はYAMLのpath列，出力はModelInputと診断であり，CLIから呼び出される．
//! workflow→matrix展開→step操作抽出→needs参照解決の順で，compilerが使うIRを組み立てる．
mod cache_directory;
mod composite;
mod job_policy;
mod matrix;
mod matrix_domain;
mod observations;
mod path_inputs;
mod reusable;
mod scheduling;
mod symbolic_paths;
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum PathModel {
    Producer,
    External,
}
#[derive(Default)]
pub struct PathOptions {
    pub abstract_cache_dirs: bool,
    pub path_model: Option<PathModel>,
}
impl From<bool> for PathOptions {
    fn from(abstract_cache_dirs: bool) -> Self {
        Self {
            abstract_cache_dirs,
            path_model: None,
        }
    }
}
use crate::{artifact_name, artifact_path, expansion, expression, ir::*, shell as structured};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, fs, path::Path};

/// `actions/upload-artifact` v7.0.2 が成功時に設定する出力名（固定 SHA `cf430e0` の
/// dist/upload/index.js L130597-130602）。`artifact-ids` の token がこのうちの artifact-id 以外を
/// 指すとき、展開値は参照先 upload の artifact id とは無関係な文字列になる。公式はそれを parseInt
/// （先頭まで読める数値を返し、読めなければ NaN）へ渡すので、artifact-url は NaN で throw、
/// artifact-digest は十進数字始まりならその先頭部分（例 `12ab34cd-2` → 12）を返す。
/// どちらにせよ ID としては使えないので呼出し全体を未対応にする。
const UPLOAD_OUTPUTS: [&str; 3] = ["artifact-id", "artifact-digest", "artifact-url"];

/// `core.getInput` の既定 `val.trim()` が落とす前後の文字を、ECMAScript の定義どおりに落とす。
///
/// JavaScript の trim が落とすのは WhiteSpace と LineTerminator の指定文字だけである
/// （TAB・VT・FF・SP・NBSP・ZWNBSP・U+1680・U+2000..U+200A・U+202F・U+205F・U+3000 と
/// LF・CR・LS・PS）。Rust の `str::trim` は Unicode の White_Space 全体を使うため、次の2文字で
/// 公式と反対に振る舞う:
/// - U+0085 は Rust では落ちるが公式では残る。`pattern: "\u0085part-a"` を公式は一致させないのに
///   一致させてしまう（`artifact-ids` の token でも同じで、公式は NaN 変換に失敗する入力を
///   全件取得へ落としてしまう）
/// - U+FEFF は公式では落ちるが Rust では残る。空白のみの入力が全件取得にならない
///
/// なので action 入力を読む場所では必ずこれを使う（`artifact-ids`・`name`・`pattern`・`path` など）。
pub fn official_trim(text: &str) -> &str {
    text.trim_matches(official_whitespace)
}

/// ECMAScript の WhiteSpace と LineTerminator（`String.prototype.trim` および正規表現 `\s` が使う
/// 同じ集合）。公式の trim を再現する箇所は必ずこの述語を通す。Rust の `char::is_whitespace` は
/// U+0085 を落とさない・U+FEFF を落とす方向で集合が違うため使わない。
pub fn official_whitespace(c: char) -> bool {
    // 公式の集合を1対1で読めるよう、範囲2つと1対1の列挙に分けて書く。
    ('\u{0009}'..='\u{000D}').contains(&c)
        || ('\u{2000}'..='\u{200A}').contains(&c)
        || matches!(
            c,
            '\u{0020}'
                | '\u{00A0}'
                | '\u{1680}'
                | '\u{2028}'
                | '\u{2029}'
                | '\u{202F}'
                | '\u{205F}'
                | '\u{3000}'
                | '\u{FEFF}'
        )
}

/// `artifact-ids` の token が、公式がそのまま数値に変換する閉じた参照かを確かめて解く。
///
/// [`expression::step_output_template`] は公式の trim 集合を使うが、ここでは token 全体が
/// `${{` で始まり `}}` で終わることを先に確かめる。公式は L107 の trim（JavaScript の集合）後、
/// token をそのまま `parseInt(…, 10)` にかけるので、先頭に U+0085 のように公式が落とさない文字が
/// 残った token は閉じた参照ではなく NaN 変換で失敗する（`"\u0085${{ … }}"` を解かないため）。
fn closed_step_reference(token: &str) -> Option<(&str, &str)> {
    let trimmed = official_trim(token);
    if !(trimmed.starts_with("${{") && trimmed.ends_with("}}")) {
        return None;
    }
    expression::step_output_template(trimmed)
}

/// workflow・再利用workflow・Action定義のplain scalarを同じ規則で読む．
/// YAML 1.1互換の推論では path: y や name: off が true/false に変わってしまう．
fn action_yaml(source: &str) -> Result<Value, String> {
    serde_saphyr::from_str_with_options(source, serde_saphyr::options! {strict_booleans:true})
        .map_err(|e| e.to_string())
}

pub fn text(value: &Value) -> String {
    // YAMLのscalarだけを文字列へそろえる．配列やmappingはこの関数の対象にしない．
    match value {
        Value::String(s) => s.clone(),
        Value::Bool(b) => b.to_string(),
        Value::Number(n) => n.to_string(),
        _ => String::new(),
    }
}
pub fn strings(value: &Value) -> Vec<String> {
    match value {
        // iter()で配列を借りて順に読み，mapで各値を文字列へ変換し，collectで新しいVecにまとめる．
        Value::Array(a) => a.iter().map(text).collect(),
        Value::String(s) => vec![s.clone()],
        _ => vec![],
    }
}
// core.getBooleanInputが受理する表記だけを認め，未解決の式をfalseへ丸めない．
fn artifact_boolean(value: &Value, default: bool) -> Option<bool> {
    match value {
        Value::Null => Some(default),
        Value::Bool(value) => Some(*value),
        Value::String(value) => match official_trim(value) {
            "true" | "True" | "TRUE" => Some(true),
            "false" | "False" | "FALSE" => Some(false),
            _ => None,
        },
        _ => None,
    }
}
fn permissions(value: &Value) -> Result<Option<BTreeMap<String, String>>, String> {
    match value {
        // permissionsの宣言自体がない場合はNoneを返し，後段で上位設定を継承する．
        Value::Null => Ok(None),
        // read-all/write-allは，全scopeへ適用する内部キー「*」に正規化する．
        Value::String(s) if s == "read-all" || s == "write-all" => Ok(Some(BTreeMap::from([(
            "*".into(),
            if s == "write-all" { "write" } else { "read" }.into(),
        )]))),
        // mappingの各scopeを検査する．一部でも不正ならcollectしたResult全体をErrにする．
        Value::Object(m) => m
            .iter()
            .map(|(k, v)| {
                let v = text(v);
                if !["none", "read", "write"].contains(&v.as_str()) {
                    Err(format!("不正なpermission: {k}={v}"))
                } else {
                    Ok((k.clone(), v))
                }
            })
            .collect::<Result<_, _>>()
            .map(Some),
        _ => Err("permissionsはread-all，write-allまたはmappingで指定してください".into()),
    }
}

/// 公式Actionの本体ソースと入出力を照合済みの参照だけを同じ規則に結び付ける．
/// 名前，subaction，版のいずれも部分一致や範囲指定では照合しない．
pub(crate) fn contract_ref(reference: &str) -> &str {
    static ALIASES: std::sync::LazyLock<BTreeMap<String, String>> =
        std::sync::LazyLock::new(|| {
            #[derive(serde::Deserialize)]
            struct Entry {
                add_revision: bool,
                reference: String,
                revision: String,
                basis: String,
            }
            let rows: Vec<Entry> =
                serde_json::from_str(include_str!("../assets/official-compatibility.json"))
                    .unwrap();
            let mut aliases = BTreeMap::new();
            for row in rows {
                let (name, _) = row.reference.split_once('@').unwrap();
                assert_eq!(Some(name), row.basis.split_once('@').map(|(n, _)| n));
                // 既存のSHA契約を上書きしない．
                if row.add_revision {
                    aliases.insert(format!("{name}@{}", row.revision), row.basis.clone());
                }
                aliases.insert(row.reference, row.basis);
            }
            aliases
        });
    ALIASES.get(reference).map_or(reference, String::as_str)
}

/// YAMLの既知contextだけをモデル上のルートへ置換．未束縛の式は後段で拒否する．
fn root_pattern() -> &'static regex::Regex {
    static ROOT: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(
            r"(?i-u)\$\{\{[ \t]*(runner\.temp|runner\.tool_cache|github\.workspace)[ \t]*\}\}",
        )
        .unwrap()
    });
    &ROOT
}

pub(crate) fn path_context(path: &str) -> std::borrow::Cow<'_, str> {
    root_pattern().replace_all(official_trim(path), |m: &regex::Captures<'_>| {
        if m[1].eq_ignore_ascii_case("runner.temp") {
            "/tmp/runner"
        } else if m[1].eq_ignore_ascii_case("runner.tool_cache") {
            "/runner-tool-cache"
        } else {
            "/workspace"
        }
    })
}

// Cache versionはfilesystem正規化前の入力を区別する．既知contextの式内の
// 空白や大文字小文字だけは同じ値に評価されるので，標準表記にそろえる．
fn cache_context(entry: String) -> String {
    root_pattern()
        .replace_all(&entry, |m: &regex::Captures<'_>| {
            if m[1].eq_ignore_ascii_case("runner.temp") {
                "${{ runner.temp }}"
            } else if m[1].eq_ignore_ascii_case("runner.tool_cache") {
                "${{ runner.tool_cache }}"
            } else {
                "${{ github.workspace }}"
            }
        })
        .into_owned()
}

fn resolve_glob_entry(entry: &str) -> Option<String> {
    if let Some(rest) = artifact_path::body(entry).strip_prefix("~/") {
        let sign = if artifact_path::is_excluded(entry) {
            "!"
        } else {
            ""
        };
        artifact_path::resolve(&format!("{sign}/runner-home/{rest}"))
    } else {
        artifact_path::resolve(entry)
    }
}

// 未知のマシンのHOME，workspaceやツール置場との同一性は推測しない．
// /opt 直下などの領域全体を wildcard で追跡せず，静的な名前の下だけを許可する．
fn external_literal(s: &str) -> bool {
    let concrete = |part: &str| {
        !matches!(part, "" | "." | "..") && !part.contains(['*', '?', '[', ']', ':', '\\'])
    };
    if let Some(rest) = s
        .strip_prefix("/home/")
        .or_else(|| s.strip_prefix("/Users/"))
    {
        return rest.split_once('/').is_some_and(|(account, tail)| {
            concrete(account) && concrete(tail.split('/').next().unwrap_or_default())
        });
    }
    ["/opt/", "/var/cache/"].iter().any(|prefix| {
        s.strip_prefix(prefix)
            .is_some_and(|tail| concrete(tail.split('/').next().unwrap_or_default()))
    })
}

/// 正規化済みの絶対パスに限定．/tmp 直下の名前が未確定の場合は全域とみなさない．
pub(crate) fn tracked_path(s: &str) -> bool {
    s == "/workspace"
        || s.starts_with("/workspace/")
        || s == "/runner-home"
        || s.starts_with("/runner-home/")
        || s == "/runner-tool-cache"
        || s.starts_with("/runner-tool-cache/")
        || external_literal(s)
        || s.strip_prefix("/tmp/").is_some_and(|rest| {
            let first = rest.split('/').next().unwrap_or_default();
            !first.is_empty() && !first.contains(['*', '?', '[', ']'])
        })
}

/// 相対workspaceと既知contextを正規化し，親directoryへの脱出・動的pathを拒否する．
pub fn workspace_path(path: &str) -> Option<String> {
    // 実hostを調べず，既知contextだけをモデル内の固定rootへ変換する．
    let s = path_context(path);
    // Shellの構文記号を静的file名として誤認せず，対応外のpathはNoneで診断へ渡す．
    if s.is_empty()
        || s.contains([
            '$', '*', '?', '[', ']', '~', ';', '|', '&', '<', '>', '`', '"', '\'', '\n', '\r',
        ])
    {
        return None;
    }
    let mut parts = Vec::new();
    for part in s.split('/') {
        match part {
            // 空成分と.は正規化するが，root外への脱出を防ぐため..は拒否する．
            "" | "." => {}
            ".." => return None,
            _ => parts.push(part),
        }
    }
    // 相対pathはworkspaceに属し，runner.tempとは独立した領域として扱う．
    let s = if s.starts_with('/') {
        format!("/{}", parts.join("/"))
    } else {
        format!("/workspace/{}", parts.join("/"))
    };
    if tracked_path(&s) {
        Some(s.trim_end_matches('/').into())
    } else {
        None
    }
}

// runs-on labelから既知OSを導出する．不明はNoneとし，診断は呼出し側でcontextを決めて出す．
pub(crate) fn runner_os(label: &str) -> Option<&'static str> {
    if label.starts_with("ubuntu-") {
        Some("Linux")
    } else if label.starts_with("windows-") {
        Some("Windows")
    } else if label.starts_with("macos-") {
        Some("macOS")
    } else {
        None
    }
}

/// `defaults.run.shell` を job 定義・workflow 定義・再利用 context の包みのいずれから読む。
/// 再利用 inline job は `{"defaults": <呼出し先 workflow の defaults>}` の形で保持する
/// （`reusable.rs:524`）。呼出し元の workflow 設定は渡さない（レビュー RCI-2）。
pub(crate) fn declared_run_shell(definition: &Value) -> Option<&Value> {
    [definition.get("defaults"), Some(definition)]
        .into_iter()
        .flatten()
        .filter_map(|value| value.get("run"))
        .filter_map(|run| run.get("shell"))
        .find(|shell| !shell.is_null())
}

// 診断と構文・fail-fastの判定で，呼出し先を含む同じ優先順を使う．
fn explicit_run_shell<'a>(
    step: &'a Value,
    job_defaults: Option<&'a Value>,
    workflow_defaults: Option<&'a Value>,
) -> Option<(&'static str, &'a Value)> {
    if let Some(raw) = step.get("shell").filter(|value| !value.is_null()) {
        return Some(("step指定 shell", raw));
    }
    if let Some(raw) = job_defaults.and_then(declared_run_shell) {
        return Some(("job defaults.run.shell", raw));
    }
    workflow_defaults
        .and_then(declared_run_shell)
        .map(|raw| ("workflow defaults.run.shell", raw))
}

pub(crate) fn run_shell_source(
    step: &Value,
    job_defaults: Option<&Value>,
    workflow_defaults: Option<&Value>,
    os: &str,
) -> String {
    match explicit_run_shell(step, job_defaults, workflow_defaults) {
        Some((label, raw)) => format!("{label}: {}", shell_label(raw)),
        None => format!("{os} の既定Shell"),
    }
}

fn uses_sh_syntax(shell: Option<(&str, &Value)>, os: &str) -> bool {
    match shell {
        Some((_, raw)) => matches!(raw.as_str().map(str::trim), Some("bash" | "sh")),
        None => matches!(os, "Linux" | "macOS"),
    }
}

fn shell_label(value: &Value) -> String {
    value
        .as_str()
        .map(str::trim)
        .map(str::to_owned)
        .unwrap_or_else(|| "文字列でないshell指定".into())
}

/// run stepに適用されるfail-fast（`set -e`）を実行前に決める（レビューRC2-A）。
/// 公式docsは既定の`bash`/`sh`へ`set -e`を適用し（`bash`は`-o pipefail`も），template文字列
/// （`bash {0}`など）を渡した時点でshell引数の制御はユーザーへ移る．`pwsh`/`powershell`は
/// "when possible"，`cmd`はfail-fast不可なので，いずれも本契約では確定できない（`originals-2026-12-04-round4/workflow-syntax.md:978-986`）．
/// 優先順はstepの`shell` → job `defaults.run.shell` → 対象workflow `defaults.run.shell` → runner OSの既定Shell
/// （レビュー RCI-2: job と workflow の defaults を接続し、解決できない値を Enabled にしない）。
/// 解釈できない値とLinux・macOS以外の既定は`Unknown`とし，閉じた契約の受理根拠にしない。
pub(crate) fn run_fail_fast(
    step: &Value,
    job_defaults: Option<&Value>,
    workflow_defaults: Option<&Value>,
    os: &str,
) -> structured::FailFast {
    let shell = explicit_run_shell(step, job_defaults, workflow_defaults);
    if uses_sh_syntax(shell, os) {
        structured::FailFast::Enabled
    } else if shell.and_then(|(_, v)| v.as_str()).map(str::trim) == Some("cmd") {
        structured::FailFast::Disabled
    } else {
        structured::FailFast::Unknown
    }
}

// defaults.run.working-directory以外の設定は対応済みとして扱わない．
fn default_working_directory<'a>(
    definition: &'a Value,
    source: &str,
    input: &mut ModelInput,
) -> Option<&'a Value> {
    let defaults = definition.get("defaults")?;
    let run = defaults.get("run");
    let only_working_directory = defaults.as_object().is_some_and(|m| {
        m.keys().all(|k| k == "run")
            && run
                .and_then(Value::as_object)
                .is_some_and(|r| r.keys().all(|k| k == "working-directory"))
    });
    if !only_working_directory {
        input.diagnostic(
            "run-defaults",
            source,
            "defaultsのworking-directory以外は未対応",
        );
    }
    run.and_then(|r| r.get("working-directory"))
}

/// run step の本文を閉じた契約で解釈するための実行条件．
/// `fail_fast` は step指定・workflow defaults・runner OS から決めた確定値だけを入れる（レビュー RC2-A）．
struct RunContract {
    directory_resolved: bool,
    fail_fast: structured::FailFast,
    /// 診断文に入れる実行Shellの来歴（レビュー R1-IMP-3）。受理可否そのものは `fail_fast` で決める。
    shell: String,
}

/// Action 入力（`with`）の `${{ … }}` を **原文のまま** runner の字句・構文規則で検査し、
/// 検証できない最初の (入力キー, 理由) を返す共通処理。
///
/// 呼び出し側は必ず **context 展開前**の step を渡す。`${{ matrix.0 }}`・`${{ env.0 }}` は展開で
/// 空文字へ化けるため、展開後の文字列だけを見ると診断が立たず IDs 経路が空いてしまう
/// （11回目指摘1）。`artifact-ids` もここを通す（閉じた形の検査とは別段で、どちらも通らなければ未対応）。
fn unverifiable_action_expression(step: &Value) -> Option<(String, &'static str)> {
    let map = step.get("with")?.as_object()?;
    for (key, value) in map {
        for expr in expansion::expressions(&text(value)) {
            if let Some(reason) =
                expression::unverifiable_expression(&expr, expression::Scope::StepsWith)
            {
                return Some((key.clone(), reason.reason()));
            }
        }
    }
    None
}

/// 公式Actionで参照するpathに限り，env値の既知ルートをそのまま引き渡す．
/// 一般の入れ子展開は許さず，元の式の境界を単位として1回だけ置換する．
fn rooted_env_path(
    path: &str,
    bindings: &expansion::Bindings,
    local: &Value,
    mutable: bool,
) -> Option<String> {
    let mut rest = path;
    let mut result = String::new();
    let mut changed = false;
    while let Some(i) = rest.find("${{") {
        let end = expansion::expression_end(rest, i + 3)?;
        result.push_str(&rest[..i]);
        let key = rest[i + 3..end].trim();
        let span = &rest[i..end + 2];
        rest = &rest[end + 2..];
        let Some(var) = key.strip_prefix("env.") else {
            result.push_str(span);
            continue;
        };
        let local_value = local.get(var).is_some();
        if !expression::is_legal_keyword(var) || (!local_value && mutable) {
            return None;
        }
        let text = &bindings.get(key)?.text;
        // runnerの値はstepのenvでだけ使える．ルート以降の別の式は再評価しない．
        let root = root_pattern().captures(text)?;
        let prefix = root.get(0)?;
        let suffix = &text[prefix.end()..];
        if prefix.start() != 0
            || (!root[1].eq_ignore_ascii_case("github.workspace") && !local_value)
            || !(suffix.is_empty() || suffix.starts_with('/'))
            || suffix.contains(['$', '\n', '\r', '{', '}'])
        {
            return None;
        }
        result.push_str(text);
        changed = true;
    }
    result.push_str(rest);
    changed.then_some(result)
}

// 原本を確認した参照だけを許し，版固有の入力も契約表の機能に従って解釈する．
// 既存の固定表と追加検査した契約を分離し，未照合のタグへは広げない．
static CATALOG: std::sync::LazyLock<BTreeMap<String, Value>> = std::sync::LazyLock::new(|| {
    let mut catalog: Value = serde_json::from_str(include_str!("../assets/action-references.json"))
        .expect("同梱catalogのJSONが不正です");
    let mut entries: BTreeMap<String, Value> =
        serde_json::from_value(catalog["references"].take()).unwrap();
    let variants = [
        include_str!("../assets/artifact-variants.json"),
        include_str!("../assets/artifact-variants-reviewed.json"),
        include_str!("../assets/artifact-variants-extended.json"),
        include_str!("../assets/artifact-variants-initial.json"),
    ];
    for entry in variants
        .into_iter()
        .flat_map(|raw| serde_json::from_str::<Vec<Value>>(raw).unwrap())
    {
        let tag = entry["reference"].as_str().unwrap();
        let (action, _) = tag.split_once('@').unwrap();
        let sha = entry["revision"].as_str().unwrap();
        for key in [tag.to_owned(), format!("{action}@{sha}")] {
            assert!(entries.insert(key, entry.clone()).is_none());
        }
    }
    entries
});

fn supports(reference: &str, feature: &str) -> bool {
    CATALOG
        .get(contract_ref(reference))
        .and_then(|entry| entry["features"].as_array())
        .is_some_and(|features| features.iter().any(|item| item == feature))
}

/// 非圧縮で受け取るのは，型を別に宣言した単一の通常ファイルに限定する．
/// 型指定は存在保証を兼ねない．実行時の保存可否は同じファイルの状態から求める．
fn raw_file_name<'a>(raw: &Value, declared: &'a str) -> Option<&'a str> {
    let path = raw["path"].as_str()?;
    if raw["name"].as_str().is_some_and(|s| s.contains("${{"))
        || artifact_boolean(&raw["overwrite"], false) != Some(false)
        || !path.split('/').all(|s| {
            !s.is_empty()
                && !s.starts_with('.')
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        })
        || workspace_path(path).as_deref() != Some(declared)
        || !declared.starts_with("/workspace/")
        || declared.contains("__tbv_")
    {
        return None;
    }
    let file = declared.rsplit('/').next()?;
    (!file.to_ascii_lowercase().ends_with(".zip")).then_some(file)
}

// 実行Shellの契約・selector展開・step解決・閉じた IDs 参照の対照・展開前原文の式検査を
// 呼出し箇所で明示するため、引数は束ねない（`#[allow]` の根拠はこの方針）。
#[allow(clippy::too_many_arguments)]
fn operation(
    raw: &Value,
    workflow_sha256: &str,
    contract: &RunContract,
    selector_bindings: &expansion::Bindings,
    matrix: Option<&expansion::Bindings>,
    source: &str,
    // `artifact-ids` が同じjobの先行 upload step を指すかの判定だけ使う（実行解決は行わない）。
    prior_steps: &[Step],
    // 式検査は展開前の原文で行った結果だけをここで使う（[`unverifiable_action_expression`]）。
    offender: Option<(String, &'static str)>,
    directory_query: Option<&PathInput>,
    declared_file: Option<&str>,
    isolated_roots: bool,
    input: &mut ModelInput,
) -> Vec<Operation> {
    // runとusesでは意味規則が違うため，まずShell本文があるstepを分岐させる．
    if let Some(script) = raw.get("run") {
        let script = text(script);
        if contract.directory_resolved {
            // 閉じた契約の受理は，このstepで確定したfail-fastを渡して決める（RC2-A）．
            match structured::parse_with(&script, contract.fail_fast) {
                Ok(program) => {
                    if program.uses_or_fallback() {
                        // 受理したfallbackは根拠を診断に残す（`||`を含む入力は既存corpusに無い）．
                        input.diagnostic(
                            "shell-fail-fast",
                            source,
                            "test -f P || echo LIT > P を受理: step指定・job/workflow defaults・runner OS のいずれかで set -e が確定している",
                        );
                    }
                    if program.restricted_form() {
                        // `&&` 連鎖と `cat … 2>/dev/null || true` は実行環境の意味に依存して受理するので、
                        // どの Shell 指定から fail-fast を確定したかを診断へ残す（レビュー R1-IMP-3）．
                        input.diagnostic(
                            "shell-restricted-form",
                            source,
                            &format!(
                                "&&連鎖と cat 2>/dev/null || true を受理: {}。runner が既定bashへ適用する set -e と、|| true が step の exit status だけを 0 にすることが受理根拠",
                                contract.shell
                            ),
                        );
                    }
                    return vec![Operation::Program { program }];
                }
                Err(reject) if reject.fail_fast => {
                    input.diagnostic(
                        "shell-fail-fast",
                        source,
                        &format!(
                            "fail-fastを確定できないため閉じた|| fallbackと&&連鎖とcat 2>/dev/null || trueを受理しない（{}）",
                            contract.shell
                        ),
                    );
                }
                Err(_) => {
                    // 追跡fileへの過大近似だけでは，Shellの効果を網羅したと判断できない．
                    input.diagnostic(
                        "shell-contract",
                        source,
                        "未対応のrun本文は追跡fileへの未知操作として近似する",
                    );
                }
            }
        }
        // 閉じた契約で読めない本文は実行せず，保守的な局所効果へ戻す．
        if script.contains("GITHUB_ENV") || script.contains("GITHUB_OUTPUT") {
            input.diagnostic(
                "dynamic-command-file",
                source,
                "未対応Shellがcommand fileを更新し得るため，出力値の完全性は未確定",
            );
        }
        return vec![Operation::Opaque { script }];
    }
    // usesの完全な参照を保持し，Action名と版を@の位置で分ける．
    let reference = text(&raw["uses"]);
    let (name, _version) = reference.rsplit_once('@').unwrap_or((&reference, ""));
    if crate::setup_cache::uses_setup_action(&reference) {
        return crate::setup_cache::parse(raw, source, workflow_sha256, input);
    }
    let with = &raw["with"];
    if reference == "dawidd6/action-download-artifact@v6"
        && let Some(download) = observations::named_download(with)
    {
        input.diagnostic("named-download-v6", source,
            "v6の同一repo・上流run・固定名取得を仮定．可変タグ，重複名，展開失敗時の部分書込みは未確定");
        return vec![download];
    }
    if name == "dawidd6/action-download-artifact" && !with["repo"].is_null() {
        input.diagnostic(
            "external-artifact-history",
            source,
            "外部repoの履歴と取得候補の対応が入力に無い．ローカル保存物には接続しない",
        );
    }
    let contract = contract_ref(&reference);
    let supported = CATALOG.contains_key(contract);
    let has_feature = |feature: &str| supports(&reference, feature);
    // v4.0.0 は一括取得時の空集合や上書きの規則を後続の版から借りない．
    // 原本で確認した固定名の転送だけを受理する．入力を無視して別の転送を作らない．
    if has_feature("initial-v4-named") {
        let allowed: &[&str] = if name == "actions/upload-artifact" {
            &[
                "name",
                "path",
                "if-no-files-found",
                "compression-level",
                "retention-days",
            ]
        } else {
            &["name", "path", "github-token", "repository", "run-id"]
        };
        let literal = with["name"]
            .as_str()
            .is_some_and(|n| !official_trim(n).is_empty() && !n.contains("${{"));
        if !literal
            || !with
                .as_object()
                .is_some_and(|args| args.keys().all(|k| allowed.contains(&k.as_str())))
        {
            input.diagnostic(
                "action-contract",
                source,
                "Artifact v4.0.0 は明示した固定名と確認済みの入力だけに対応",
            );
            return vec![
                Operation::Unsupported {
                    action: reference.clone(),
                },
                Operation::Opaque {
                    script: format!("uses: {reference}"),
                },
            ];
        }
    }
    // 共有物の受渡しを追う公式Actionとcheckoutだけを登録し，第三者Actionを同じ契約で代用しない．
    let recognized = [
        "actions/upload-artifact",
        "actions/upload-artifact/merge",
        "actions/download-artifact",
        "actions/cache",
        "actions/cache/save",
        "actions/cache/restore",
        "actions/checkout",
    ]
    .contains(&name);
    // 未確認の版はUnsupportedとして残し，既知の保存・取得効果を勝手に発生させない．
    if !recognized || !supported {
        input.diagnostic(
            "action-contract",
            source,
            &format!("未対応Action参照: {reference}"),
        );
        // 未対応Actionにも局所的な読取り・書込みはあり得るが，公式の転送効果は生成しない．
        return vec![
            Operation::Unsupported {
                action: reference.clone(),
            },
            Operation::Opaque {
                script: format!("uses: {reference}"),
            },
        ];
    }
    // Actionごとに意味を実装した入力キーを限定する．範囲外の入力は診断に残す．
    let known: &[&str] = match name {
        "actions/upload-artifact" => &[
            "name",
            "path",
            "if-no-files-found",
            "overwrite",
            "retention-days",
            "compression-level",
            "include-hidden-files",
            "archive",
        ],
        "actions/download-artifact" => &[
            "name",
            "path",
            "pattern",
            "artifact-ids",
            "run-id",
            "github-token",
            "repository",
            "skip-decompress",
            "digest-mismatch",
            // 配置先だけを変える旗（`download-artifact.ts` L189-195）。効くのは候補集合取得のとき
            // だけで、単一 name 取得は true/false 共通の path 直下なので、旧版参照でも意味が変わらない。
            "merge-multiple",
        ],
        // merge サブAction の入力は `src/merge/constants.ts` の Inputs と同じ。retention-days と
        // compression-level は公式でも読まれるが追跡状態を変えないので、既知キーとして受け、
        // 明示されたときは `artifact-merge-unmodeled-input` を残す。
        "actions/upload-artifact/merge" => &[
            "name",
            "pattern",
            "separate-directories",
            "retention-days",
            "compression-level",
            "delete-merged",
            "include-hidden-files",
        ],
        "actions/checkout" => &["ref", "persist-credentials", "fetch-depth"],
        "actions/cache" | "actions/cache/restore" => &[
            "key",
            "path",
            "restore-keys",
            "lookup-only",
            "fail-on-cache-miss",
            "version",
        ],
        _ => &["key", "path", "restore-keys", "lookup-only", "version"],
    };
    // v4は結果1件でも名前別．v5以降は1件なら直下．IDsは従来のv8の契約に限定する．
    let collections = has_feature("artifact-collection")
        || has_feature("collection-nested")
        || has_feature("collection-flat-single");
    if let Some(map) = with.as_object() {
        for key in map.keys() {
            let versioned = match (key.as_str(), name) {
                ("archive", _) => Some("archive-input"),
                ("skip-decompress", _) => Some("skip-decompress-input"),
                ("digest-mismatch", _) => Some("digest-mismatch-input"),
                ("pattern", "actions/download-artifact") if collections => None,
                // merge サブAction の pattern は `merge-artifacts.ts` L26-29 の Minimatch で、
                // download-artifact の一覧取得とは別実装なのでこの旗対象にしない。
                ("pattern" | "artifact-ids", "actions/download-artifact") => {
                    Some("artifact-collection")
                }
                _ => None,
            };
            if !known.contains(&key.as_str()) || versioned.is_some_and(|f| !has_feature(f)) {
                input.diagnostic("action-input", source, &format!("未対応入力: {name}.{key}"));
            }
        }
    }
    // runner は式を評価する前に **式全体を字句解析し、続けて構文検査**する。
    // - `ExpressionParser.cs` L16-49 の `CreateTree` は `TryGetNextToken` でトークンを読み切り、
    //   `TokenKind.Unexpected` を即 `ParseException(UnexpectedSymbol)` にする（L41-44）。
    // - `ExpressionParser.cs` L114-127 は既知でない関数名を `UnrecognizedFunction`、L344-351 は
    //   引数数の不足・超過を `TooFewParameters`／`TooManyParameters` にする（どちらも評価前）。
    // よって `||` の短絡で値に使わない枝にあっても、不正な識別子・数値表記・関数呼び出しは
    // 式全体を失敗させ、action は実行されず Artifact も作られない。
    // 一方 `expansion::selector_text` は短絡評価で右辺を落とし、matrix・env 展開は `${{ matrix.0 }}` を
    // 空文字へ化かす。簡約後でも展開後でも見えないので、検査は **展開前の原文**に対して行う
    // （9〜11回目指摘1）。`offender` は呼び出し側が展開前に [`unverifiable_action_expression`] で
    // 求めた結果で、この関数は判定と診断だけを担う。
    if let Some((key, reason)) = offender {
        input.diagnostic(
            "action-expression-unverifiable",
            source,
            &format!(
                "{key} の式が runner の字句・構文規則で検証できない（{reason}）。検査は matrix/env 展開前の原文に対して行う（展開で空文字へ化けると診断を迂回するため）。公式は評価前に式全体の字句解析と構文検査で失敗させるので短絡で値に使わない箇所でも弾かれるが、こちらの式エラー自体の step 失敗表現は未移植",
            ),
        );
        return vec![Operation::Unsupported { action: reference }];
    }
    let raw_name_override = declared_file
        .filter(|_| {
            name == "actions/upload-artifact"
                && has_feature("archive-input")
                && artifact_boolean(&with["archive"], true) == Some(false)
        })
        .and_then(|file| raw_file_name(with, file));
    // 旧版の取得や明示的なskip-decompressまで一般化しない．
    for (action, key, feature, allowed) in [
        ("actions/upload-artifact", "archive", "archive-input", true),
        (
            "actions/download-artifact",
            "skip-decompress",
            "skip-decompress-input",
            false,
        ),
    ] {
        if name == action
            && has_feature(feature)
            && raw_name_override.is_none()
            && artifact_boolean(&with[key], allowed) != Some(allowed)
        {
            input.diagnostic(
                "artifact-format",
                source,
                &format!("{key}の指定はarchive展開の契約外"),
            );
            return vec![Operation::Unsupported { action: reference }];
        }
    }
    let digest_mismatch =
        if name == "actions/download-artifact" && has_feature("digest-mismatch-input") {
            // `digest-mismatch` も action 入力なので getInput の既定 trim（公式の文字集合）を通す。
            // 前後除去後に空になった指定は未指定と同じ既定値で読み、文字が残って読めない値は未対応に
            // する（`" error "` は error、`"\ufeff"` は既定の error、`"\u0085error"` は未対応）。
            let supplied = text(&with["digest-mismatch"]);
            let trimmed = official_trim(&supplied);
            let behavior = if trimmed.is_empty() {
                "error".to_owned()
            } else {
                trimmed.to_owned()
            };
            if !["ignore", "info", "warn", "error"].contains(&behavior.as_str()) {
                input.diagnostic(
                    "artifact-digest-policy",
                    source,
                    "digest-mismatchの未解決・不正な値は未対応",
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            Some(behavior)
        } else {
            None
        };
    let implicit_hidden = has_feature("implicit-hidden-files");
    if implicit_hidden && with.get("include-hidden-files").is_some() {
        input.diagnostic(
            "action-input",
            source,
            "この版の upload は include-hidden-files 入力を読まず，隠しファイルも対象にする",
        );
    }
    if name == "actions/upload-artifact"
        && ["include-hidden-files", "overwrite"].iter().any(|key| {
            !(implicit_hidden && *key == "include-hidden-files")
                && artifact_boolean(&with[*key], false).is_none()
        })
    {
        input.diagnostic(
            "artifact-boolean-input",
            source,
            "未解決・不正なBoolean入力は未対応",
        );
        return vec![Operation::Unsupported { action: reference }];
    }
    // with.pathをモデル内のpathへ変換し，動的pathや対象外rootを検出する．
    // uploadだけは pattern 列（複数 path・glob・除外）として扱い，其它は単一静的 path の規則のまま．
    // matrix参照は job 展開時の expansion::value が with.path まで書き換えているため，
    // ここまでに解決済み（textで十分）。未解決の動的式は workspace_path と artifact_path が弾き診断を出す。
    // upload は with.path を pattern 列として扱い，複数 path・glob・除外を通す．
    // 対応できない指定は空列として root 決定を失敗させ，診断だけを残す（推測で補わない）．
    // Windowsの相対パスでは区切りだけを統一する．限定した絶対パスを別領域として扱い，UNCは
    // workspaceに付け替えない．Cacheのversionに使う元の入力列は保持する．
    let windows = selector_bindings
        .get("runner.os")
        .is_some_and(|v| v.text == "Windows");
    let windows_path = |entry: &str| -> Option<String> {
        let raw = artifact_path::body(entry);
        if raw.starts_with(['\\', '/']) || raw.contains(':') {
            return None;
        }
        Some(entry.replace('\\', "/"))
    };
    let resolve_entry = |entry: &String| {
        if isolated_roots
            && !windows
            && let Some(p) = symbolic_paths::isolated_root(entry)
        {
            return Some(p);
        }
        if windows && entry.contains(':') {
            path_inputs::windows_absolute(entry)
        } else if windows && entry.contains('\\') {
            resolve_glob_entry(&windows_path(entry)?)
        } else {
            resolve_glob_entry(entry)
        }
    };
    if windows
        && (matches!(
            name,
            "actions/upload-artifact" | "actions/download-artifact"
        ) || name.starts_with("actions/cache"))
        && text(&with["path"]).contains('\\')
    {
        input.diagnostic(
            "windows-action-path",
            source,
            "Windows runnerの区切りを統一．UNCは対象外．大文字小文字の同一性は仮定しない",
        );
    }
    let upload_entries = artifact_path::entries(&with["path"]);
    let upload_paths: Vec<String> = if name == "actions/upload-artifact" {
        upload_entries
            .iter()
            .map(resolve_entry)
            .collect::<Option<Vec<String>>>()
            .unwrap_or_default()
    } else {
        Vec::new()
    };
    let mut raw_path = text(&with["path"]);
    let mut drive_destination = None;
    // download-artifactの単一配置先．uploadとCacheは行ごとに処理する．
    if name == "actions/download-artifact" {
        if windows && raw_path.contains(':') {
            let dest = official_trim(&raw_path);
            if dest.starts_with('!') || path_inputs::windows_absolute(dest).is_none() {
                input.diagnostic(
                    "workspace-path",
                    source,
                    "Windowsの絶対配置先を解決できない",
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            drive_destination =
                path_inputs::windows_absolute(dest).map(|p| p.trim_end_matches('/').to_owned());
        } else if windows && raw_path.contains('\\') {
            let Some(resolved) = windows_path(official_trim(&raw_path)) else {
                input.diagnostic(
                    "workspace-path",
                    source,
                    "Windowsのドライブ・絶対ルートをworkspaceへ展開できない",
                );
                return vec![Operation::Unsupported { action: reference }];
            };
            raw_path = resolved;
        }
        if let Some(rest) = official_trim(&raw_path).strip_prefix("~/") {
            raw_path = format!("/runner-home/{rest}");
        }
    }
    // Cache は公式 `getInputAsArray(Inputs.Path)`（値全体 trim → 改行分割 → 行頭 `!` 直後空白を除去 →
    // 各行 trim → 空行除去）の pattern 列そのものが保存単位（save/action.yml の path 説明・
    // dist L42043-42051・L94885-94890）。**version 列も解決済み pattern 列もこの 1 本の結果から作る**
    // （[`artifact_path::cache_entries`]）。Artifact の [`artifact_path::entries`] は行 trim のみの
    // 別規則なので、Cache 固有の `!` 正規化をそこへは入れない。
    // 単一静的 path では従来どおり `path` 1件とし，2件以上・glob では解決した列をそのまま持つ。
    // 解決できない指定は空列にして root 決定を失敗させ，診断だけを残す（推測で補わない）。
    let cache_entries = if name.starts_with("actions/cache") && directory_query.is_none() {
        artifact_path::cache_entries(&with["path"])
            .into_iter()
            .map(cache_context)
            .collect()
    } else {
        Vec::new()
    };
    let cache_paths: Vec<String> = if let Some(arg) = directory_query {
        // versionの実パス列は未知のまま．ファイルを捏造せず，検索領域にだけ名前を付ける．
        input.diagnostic("cache-directory-query",source,"仮定付き．出力が利用できる場合のみ独立のディレクトリを参照．実パス，別名，Cache版の一致は未確定");
        vec![format!("{}/", arg.value)]
    } else if name.starts_with("actions/cache") {
        cache_entries
            .iter()
            .map(resolve_entry)
            .collect::<Option<Vec<String>>>()
            .unwrap_or_default()
    } else {
        Vec::new()
    };
    let default_path = with["path"].is_null()
        || with["path"]
            .as_str()
            .is_some_and(|p| official_trim(p).is_empty());
    let path = if name == "actions/upload-artifact" {
        // 検索 root は include だけから決める．除外は artifact の配置を変えない．
        artifact_path::artifact_root(&upload_paths)
    } else if name.starts_with("actions/cache") {
        // Cache も検索 root を include だけから決めるが，これは member 名と検索のための内部基準で，
        // 公式の保存単位は pattern 列そのもの（cache_paths）である．単一指定ではその path 自身になる．
        artifact_path::artifact_root(&cache_paths)
    } else if name == "actions/download-artifact" && default_path {
        // download-artifactのpath省略・空文字はGITHUB_WORKSPACEへの展開を表す．
        Some("/workspace".into())
    } else if name == "actions/download-artifact"
        && selector_bindings
            .get("runner.os")
            .is_some_and(|os| matches!(os.text.as_str(), "Linux" | "macOS"))
        && official_trim(&raw_path).trim_end_matches('/') == "/tmp"
    {
        // 展開先は受信したメンバーだけを結合する．保存側で /tmp 全体の探索は許さない．
        input.diagnostic(
            "artifact-temp-destination",
            source,
            "POSIXの /tmp に展開．runner.temp や他のマウントとの実機上の別名は未確認",
        );
        Some("/tmp".into())
    } else {
        drive_destination.or_else(|| workspace_path(&raw_path))
    };
    if !matches!(name, "actions/checkout" | "actions/upload-artifact/merge") && path.is_none() {
        if name == "actions/upload-artifact" {
            // どの指定を解決できなかったか を残し，単一 path 規則の診断と混同しない．
            let unresolved = upload_entries
                .iter()
                .find(|entry| resolve_glob_entry(entry).is_none());
            let detail = match unresolved {
                Some(entry) => format!(
                    "解決できない指定 {entry}（動的 path・~・対応未確認の glob syntax・root 外）"
                ),
                None if upload_entries.is_empty() => {
                    "path 指定が無いため検索 root を決められない".to_string()
                }
                None if upload_entries
                    .iter()
                    .all(|entry| artifact_path::is_excluded(entry)) =>
                {
                    "除外指定だけでは検索 root を決められない".to_string()
                }
                None => "解決できる検索 root が作れない".to_string(),
            };
            input.diagnostic(
                "workspace-path",
                source,
                &format!("upload path を解決できない: {detail}"),
            );
        } else if name.starts_with("actions/cache") {
            // 単一指定（1行）は従来のメッセージを保つ（旧入力の map.json を変えない）。
            // 2行以上を渡されたときだけ、どちらの指定で行き詰まったかを行単位で示す。
            let detail = if cache_entries.len() > 1 {
                match cache_entries
                    .iter()
                    .find(|entry| resolve_glob_entry(entry).is_none())
                {
                    Some(entry) => Some(format!(
                        "解決できない指定 {entry}（動的 path・対応未確認の glob syntax・root 外）"
                    )),
                    None if cache_entries
                        .iter()
                        .all(|entry| artifact_path::is_excluded(entry)) =>
                    {
                        Some("除外指定だけでは保存対象を決められない".to_string())
                    }
                    _ => None,
                }
            } else {
                None
            };
            let message = match detail {
                Some(detail) => format!("Cache path 指定を解決できない: {detail}"),
                // 単一指定で行き詰まった場合は旧メッセージをそのまま使い、旧入力の map.json を変えない。
                None => "単一の静的workspace/temp/home pathのみ対応する".to_string(),
            };
            input.diagnostic("workspace-path", source, &message);
        } else {
            input.diagnostic(
                "workspace-path",
                source,
                "単一の静的workspace/temp/home pathのみ対応する",
            );
        }
        return vec![Operation::Unsupported { action: reference }];
    }
    let path = path.unwrap_or_default();
    // パスの別名や実機のマウント，権限はYAMLだけでは決まらない．
    let declared = upload_paths
        .iter()
        .chain(&cache_paths)
        .map(|p| artifact_path::body(p))
        .chain(std::iter::once(path.as_str()));
    if declared.clone().any(|p| p.starts_with("/windows-drive/")) {
        input.diagnostic(
            "windows-drive-path",
            source,
            "Windowsの絶対パスを独立に追跡．HOMEとの別名，実機のマウントは未確認",
        );
    }
    if declared.clone().any(external_literal) {
        if windows
            || raw_path
                .lines()
                .any(|line| artifact_path::body(line).starts_with("//"))
        {
            input.diagnostic(
                "workspace-path",
                source,
                "Windows・二重スラッシュの絶対パスにPOSIXの領域を仮定しない",
            );
            return vec![Operation::Unsupported { action: reference }];
        }
        input.diagnostic("runner-absolute-path", source, "POSIXの指定パスを独立に追跡．HOME，workspace，runnerの既定領域との別名関係，実機の権限・マウントは未確認");
    }
    if declared
        .clone()
        .any(|p| artifact_path::is_within(p, "/runner-tool-cache"))
    {
        input.diagnostic(
            "runner-tool-cache",
            source,
            "runner.tool_cache を独立したルートで表現．実パス，初期内容は推測しない",
        );
    }
    // 末尾 / は directory 限定．検索rootは共通でも通常fileの一致条件が違うため保持する．
    let cache_paths = if name.starts_with("actions/cache")
        && !(cache_paths.len() == 1
            && !artifact_path::has_wildcard(&cache_paths[0])
            && cache_paths[0] == path)
    {
        cache_paths
    } else {
        Vec::new()
    };
    // 同じjob内で確定するcontextだけを展開し，実行ごとに変わり得る式は診断へ渡す．
    // nameはArtifact object名そのものなので，matrixのstatic解決と限定的な式評価まで行う．
    let supplied_name = raw_name_override.map_or_else(
        || expansion::selector_text(&text(&with["name"]), selector_bindings, matrix),
        str::to_owned,
    );
    // 既知の同一jobの出力だけを結合する．不透明な生成元には別の明示的な仮定が必要．
    let decorated = expression::ArtifactOutput::parse(&supplied_name)
        .filter(|t| t.decorated())
        .is_some_and(|t| {
            let Some((id, key)) = expression::step_output_template(t.slot) else {
                return false;
            };
            let mut steps = prior_steps
                .iter()
                .filter(|s| s.explicit_id && s.id.eq_ignore_ascii_case(id));
            let Some(owner) = steps.next() else {
                return false;
            };
            steps.next().is_none()
                && owner.id == id
                && matches!(owner.operations.as_slice(),
                [Operation::Program { program }] if program.slots().0.contains(key))
        });
    let matrix = matrix.filter(|_| name.starts_with("actions/cache"));
    let cache_key = expansion::cache_key_template(&text(&with["key"]), selector_bindings, matrix);
    let cache_prefixes =
        expansion::cache_key_template(&text(&with["restore-keys"]), selector_bindings, matrix);
    for (key, value) in [
        ("name", supplied_name.as_str()),
        ("key", &cache_key),
        ("restore-keys", &cache_prefixes),
    ] {
        if key == "name"
            && decorated
            && matches!(
                name,
                "actions/upload-artifact" | "actions/download-artifact"
            )
        {
            input.diagnostic(
                "artifact-name-composition",
                source,
                "固定部と先行step出力を連結して照合．未発行は空文字．未列挙の出力値は範囲外",
            );
        } else if key == "name"
            && name == "actions/upload-artifact"
            && expression::step_output_template(value).is_some()
        {
            input.diagnostic(
                "artifact-upload-selector-domain",
                source,
                "先行stepのliteralを名前候補とし，実際のoutputを照合する．空値・未列挙値・未対応outputは範囲外",
            );
        } else if key == "name"
            && name == "actions/download-artifact"
            && expression::step_output_template(value).is_some()
        {
            input.diagnostic(
                "artifact-selector-domain",
                source,
                "step outputの列挙済みの名前を照合する．空の名前による全件取得・未列挙値・未対応outputは範囲外",
            );
        } else if key == "key"
            && matches!(name, "actions/cache" | "actions/cache/save")
            && expression::step_output_template(value).is_some()
        {
            input.diagnostic(
                "cache-save-selector-domain",
                source,
                if name == "actions/cache/save"
                    && expression::step_output_template(value)
                        .is_some_and(|(_, output)| output == "cache-primary-key")
                {
                    "先行cache/restoreの静的主キーを照合する．動的キー・サービスの早期正常終了は範囲外"
                } else {
                    "先行stepのliteralをキー候補とし，実際のoutputを照合する．空値・未列挙値・未対応outputは範囲外"
                },
            );
        } else if key == "key"
            && name == "actions/cache/restore"
            && expression::step_output_template(value).is_some()
        {
            input.diagnostic(
                "cache-selector-domain",
                source,
                "step outputの列挙済みのキーを照合する．空値・未列挙値・未対応outputは範囲外",
            );
        } else if value.contains("${{") {
            // hashFiles と runner.os は評価点（run・job・step・input）で1値へ解決を試みる。
            // 他の動的式を1つでも含む指定は、従来どおり未移植診断へ回す（IMP-3）。
            let spans = expansion::expressions(value);
            let cache_key_expr = spans.iter().all(|expr| {
                let expr = expr.trim();
                expr.eq_ignore_ascii_case("runner.os")
                    || expr
                        .to_ascii_lowercase()
                        .replace(' ', "")
                        .starts_with("hashfiles(")
            });
            if cache_key_expr {
                input.diagnostic(
                    "cache-key-evaluation",
                    source,
                    &format!(
                        "{key}のhashFiles/runner.osは評価点で解決を試みる。一致集合や内容の根拠が足りないときは候補0のまま未決定とし，不一致とは区別する"
                    ),
                );
            } else {
                input.diagnostic(
                    "dynamic-selector",
                    source,
                    &format!("{key}の動的式解決は未移植"),
                );
            }
        }
    }
    // name省略時の内部既定値を用意し，指定されていればその値を保存候補と照合する．
    // core.getInput は既定で入力の前後を ECMAScript の WhiteSpace と LineTerminator から除くので、
    // 保存名と照合名は正規化後の値を使う（Rust の str::trim は U+0085 を落とし U+FEFF を残すため
    // `name: "\ufeffpart-a"` を公式と違う別名にしてしまう）。
    let artifact_name = official_trim(if with["name"].is_null() && raw_name_override.is_none() {
        "artifact"
    } else {
        &supplied_name
    })
    .to_owned();
    // 単独参照と，上で所有者を確認した結合以外のsteps式は未対応．
    // 未展開の式の文字列を保存物名とすると取得や上書きの判定が変わってしまう．
    // runner は式全体を字句解析してから評価するので、`||` の短絡で値に使わない右辺の不正識別子でも式全体が
    // 失敗する（`Tokens/LexicalAnalyzer.cs` L154-209）。`expansion::selector_text` は短絡評価で右辺を落とすため、
    // 简约後の文字列だけを見ると `${{ true || steps.0.outputs.artifact-id }}` の `steps` 参照が消えて無診断となり、
    // 公式が構文エラーにする名前で `true` を登録してしまう（Codex 9 ラウンド目の指摘1）。よって **简约前の原文**
    // でも `steps` 参照を走査する。短絡で消えない形（前后に文字列が残る等）は従来の简约後判定で拾う。
    let raw_name = text(&with["name"]);
    let reaches_steps = |value: &str| {
        expansion::expressions(value)
            .iter()
            .any(|expr| expression::references_steps_context(expr))
    };
    if matches!(
        name,
        "actions/upload-artifact" | "actions/download-artifact"
    ) && !with["name"].is_null()
        && !decorated
        && expression::step_output_template(&supplied_name).is_none()
        && (reaches_steps(&raw_name)
            || (supplied_name.contains("${{") && reaches_steps(&supplied_name)))
    {
        input.diagnostic(
            "artifact-name-expression-unresolved",
            source,
            "先行step出力の単独参照または固定部との結合に解決できない名前の式",
        );
        return vec![Operation::Unsupported { action: reference }];
    }
    match name {
        "actions/checkout" => {
            if !with["ref"].is_null() {
                input.diagnostic("checkout-ref", source, "明示refの信頼性判定は未移植");
            }
            vec![Operation::Checkout]
        }
        "actions/upload-artifact/merge" => {
            // v7.0.2 の merge サブAction。入力の読み方は `src/merge/input-helper.ts`（name と
            // pattern は getInput で前后を除く、旗は getBooleanInput）、動作は
            // `src/merge/merge-artifacts.ts`（候補展開 → 再保存 → 削除）どおりに受ける。
            let merged_name = official_trim(if with["name"].is_null() {
                "merged-artifacts"
            } else {
                &supplied_name
            })
            .to_owned();
            if merged_name.is_empty() {
                // getInput(Name, {required: true}) は空で失敗する（公式も artifact を作らない）。
                input.diagnostic(
                    "artifact-name-empty",
                    source,
                    "解決後の合成先 name が空のため合成物を作らない（公式は required 入力で失敗する）",
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            if merged_name.contains("${{") {
                input.diagnostic(
                    "artifact-merge-name-expression",
                    source,
                    "merge の合成先 name の式解決は未移植（静的 name のみ対応）",
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            let raw_pattern = if with["pattern"].is_null() {
                "*".to_owned()
            } else {
                text(&with["pattern"])
            };
            let pattern = official_trim(&raw_pattern).to_owned();
            if pattern.is_empty() {
                input.diagnostic(
                    "artifact-collection-selector",
                    source,
                    "pattern が空のため候補を選べない（公式は getInput(Pattern, {required: true}) で失敗する）",
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            if pattern.contains("${{") {
                input.diagnostic(
                    "artifact-collection-selector",
                    source,
                    "merge の pattern の動的式解決は未移植（静的 pattern のみ対応）",
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            if let Some(reason) = artifact_name::unsupported(&pattern) {
                input.diagnostic(
                    "artifact-collection-selector",
                    source,
                    &format!("merge の pattern として未確認の Minimatch 表記: {reason}"),
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            for key in [
                "separate-directories",
                "delete-merged",
                "include-hidden-files",
            ] {
                // core.getBooleanInput は true/false 以外で TypeError（index.ts が setFailed して step 失敗）。
                if artifact_boolean(&with[key], false).is_none() {
                    input.diagnostic(
                        "artifact-boolean-input",
                        source,
                        &format!(
                            "{key} は true/false のみ受理（公式は getBooleanInput で失敗する）"
                        ),
                    );
                    return vec![Operation::Unsupported { action: reference }];
                }
            }
            for key in ["retention-days", "compression-level"] {
                if !with[key].is_null() {
                    input.diagnostic(
                        "artifact-merge-unmodeled-input",
                        source,
                        &format!("{key} は公式が読むが保持期間・圧縮の話で追跡状態を変えない（未建模として残す）"),
                    );
                }
            }
            vec![Operation::MergeArtifacts {
                name: merged_name,
                pattern,
                separate_directories: artifact_boolean(&with["separate-directories"], false)
                    == Some(true),
                delete_merged: artifact_boolean(&with["delete-merged"], false) == Some(true),
                include_hidden_files: artifact_boolean(&with["include-hidden-files"], false)
                    == Some(true),
            }]
        }
        "actions/upload-artifact" => {
            // 解決後nameが空ならGitHubではupload-artifactがエラーになりartifactは存在しない．
            // 空名を転送語彙に載せず，全件取得downloadとの照合で反例を捏造しない．
            if official_trim(&artifact_name).is_empty() {
                input.diagnostic(
                    "artifact-name-empty",
                    source,
                    "解決後のartifact nameが空のため保存候補に登録しない（GitHubでは実行時エラー）",
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            // `if-no-files-found` も getInput（公式の文字集合で前后を除く）で読む。ただし未指定と
            // 空の明示指定は公式で扱いが違う:
            //   - 未指定: runner が action.yml の既定値 `warn` を補う（runner の ActionRunner.cs）。
            //   - 明示した指定が前后除去後に空（`""`・`"\ufeff"`）: `NoFileOptions['']` が undefined に
            //     なって `core.setFailed('Unrecognized if-no-files-found input. Provided: …')` で
            //     終了コード1。pinned dist を node で実行した実測でも Artifact は保存され
            //     `artifact-id` 出力も設定されるが step は失敗し、公式は失敗で後続 download を省略する。
            // モデルは「保存は成功したが step は失敗」を分離していないので、空の明示指定も呼めない値も
            // 呼出し全体を未対応にする（Codex 6 ラウンド目の指摘2。既定値の捏造はしない）。
            // 未指定（キーそのものがない）だけ runner の既定 warn を補い、明示したキーは
            // `if-no-files-found:`（null）も含めて公式どおり getInput の値として引く。
            let specified = with.get("if-no-files-found").is_some();
            let supplied_mode = with.get("if-no-files-found").map(text).unwrap_or_default();
            let trimmed_mode = official_trim(&supplied_mode);
            let mode = if specified {
                trimmed_mode.to_owned()
            } else {
                "warn".into()
            };
            if !["warn", "ignore", "error"].contains(&mode.as_str()) {
                input.diagnostic(
                    "action-input-value",
                    source,
                    if trimmed_mode.is_empty() {
                        "if-no-files-found の明示指定は前后除去後に空となり、公式は Unrecognized input として setFailed（未指定なら runner の既定 warn）"
                    } else {
                        "if-no-files-foundはwarn/ignore/errorのみ対応する（公式は未知値で setFailed）"
                    },
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            if raw_name_override.is_some() {
                input.diagnostic("raw-artifact-single-file",source,"型指定付き単一ファイル．保存名はbasename．同名の非ZIPファイルとしてサービスが返すと仮定");
            }
            vec![Operation::Upload {
                raw_file: raw_name_override.is_some(),
                name: artifact_name,
                paths: upload_paths,
                absent_artifact_digest: has_feature("absent-artifact-digest"),
                absent_artifact_url: has_feature("absent-artifact-url"),
                include_hidden_files: implicit_hidden
                    || artifact_boolean(&with["include-hidden-files"], false).unwrap(),
                if_no_files_found: mode,
                overwrite: artifact_boolean(&with["overwrite"], false).unwrap(),
            }]
        }
        "actions/download-artifact" => {
            // `merge-multiple` は公式では配置先だけを変える（`download-artifact.ts` L189-195）。
            // true は候補をすべて `path` 直下へ展開するので、候補が同じ相対パスへ届くかどうかが
            // 配置の決定性を分ける。member 名は compiler 側のデータなので、ここでは意図だけ通し、
            // 衝突する候補組がある場合の診断（`artifact-collection-merge-collision`）は
            // `Compiler::merge_collision` で立てる。
            let merge_multiple = match artifact_boolean(&with["merge-multiple"], false) {
                // core.getBooleanInput は trim 後も true/false に読めない値で TypeError を投げる
                // （@actions/core 3.0.1 lib/core.js の getBooleanInput。既定の trim は ECMAScript の
                // 文字集合なので `"\u0085true"` は "true" にならない）。失敗を false へ丸めない。
                None => {
                    input.diagnostic(
                        "artifact-boolean-input",
                        source,
                        "merge-multiple は true/false のみ受理（公式は getBooleanInput で失敗する）",
                    );
                    return vec![Operation::Unsupported { action: reference }];
                }
                Some(value) => value,
            };
            // `artifact-ids` は公式では name と排他であり、取得元 run の一覧（latest: true）を
            // server が採番した数値 ID で絞る。数値を object 番号や架空の文字列へ対応させられない
            // ため、受理するのは各 token が `${{ steps.<ID>.outputs.artifact-id }}` の閉じた形で、
            // その ID が同じ job の先行 upload step を指す場合に限る。
            // core.getInput は既定で入力全体の前後空白を除く（pinned @actions/core 3.0.1
            // lib/core.js の getInput）ので、空白のみの入力は空文字になり L61 の
            // `!!inputs.artifactIds` が falsy になって IDs 経路自体に入らない（= 全件取得）。
            // 分割とその後の trim・空 token 除去は L105-108。残った token が1つでも数値でなければ
            // throw（L117-123）なので、解ける物だけを選んで欠落を隠すことはしない。
            // 前後除去は公式と同じ文字集合で行う。Rust の str::trim は U+0085 を落とすので、`"\u0085"` だけの
            // 入力を空文字（＝全件取得）と読んでしまうが、公式は IDs 経路に入り parseInt が NaN になって throw する。
            // token を閉じた形と数える条件は closed_step_reference の側に置く。
            let ids_input = official_trim(&text(&with["artifact-ids"])).to_owned();
            let id_tokens: Vec<&str> = ids_input
                .split(',')
                .map(official_trim)
                .filter(|token| !token.is_empty())
                .collect();
            // token が0件なのにカンマが残る入力は展開後も空でなく、公式が throw（L109-111）する。
            // 未指定・空文字（全件取得）とは区別するため、throw を step 失敗として厳密に表現する
            // 規則を確認するまで呼出し全体を未対応にする。
            if !ids_input.is_empty() && id_tokens.is_empty() {
                input.diagnostic(
                    "artifact-collection-ids",
                    source,
                    "artifact-ids がカンマのみの入力は公式が失敗する（未指定＝全件取得とは区別するため代用しない）",
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            // 候補集合の selector を決める。原本を確認した v8 だけを機能指定で有効化する。
            // name 指定があれば name 優先で pattern は読み飛ばす（この2入力は相互排他ではない）。
            let mut collection = None;
            // token を3種に分ける。
            //  - YAMLで明示したidを持つ同じjobの先行 upload step への参照 → IDs 経路でその object に絞る
            //  - 常に空文字へ展開される参照 → steps context のキーは YAML で明示した id だけなので、
            //    内部採番 `index0` を書いた参照とこのjobに無い step id への参照は空文字になる。公式は
            //    空 token を落としてから残った物で絞込みを決める（L107）ので、これ自体は絞らない
            //  - 数値 literal・任意式・upload でない step への参照 → 展開値が静的に決まらないので
            //    呼出し全体を未対応にする
            let mut owners: Vec<String> = Vec::new();
            let mut empty_tokens = 0usize;
            let mut unresolved: Option<&str> = None;
            for token in &id_tokens {
                let Some((step_id, output)) = closed_step_reference(token) else {
                    unresolved = Some(
                        "artifact-ids の token は ${{ steps.<ID>.outputs.artifact-id }} の完全な形のみ対応（数値literalと任意式は未移植）",
                    );
                    break;
                };
                // runner の steps context は DictionaryContextData で、索引が StringComparer.OrdinalIgnoreCase
                // （Runner v2.330.0 src/Sdk/DTPipelines/Pipelines/ContextData/DictionaryContextData.cs L77、
                // 参照は TryGetValue L114-119 で「preserve casing」）。よって `${{ steps.PUT0... }}` は
                // id `put0` と同じ step を指すので、大小文字を区別せずに解く。
                let matched: Vec<usize> = prior_steps
                    .iter()
                    .enumerate()
                    .filter(|(_, step)| step.explicit_id && step.id.eq_ignore_ascii_case(step_id))
                    .map(|(pos, _)| pos)
                    .collect();
                if matched.is_empty() {
                    // steps context のキーは YAML で明示した id だけなので、内部採番 index0 を名前に
                    // 書いた参照と、この job に無い step id への参照は空文字に展開される。
                    empty_tokens += 1;
                    continue;
                }
                if matched.len() > 1 {
                    // 大小文字だけ違う id が同じ job にあると、公式は索引を作るときの Add が重複キーで
                    // 例外になる（DictionaryContextData.cs L152-157）。参照が一意に決まらないため代用しない。
                    unresolved = Some(
                        "同じjobに大小文字だけ違う step id があるため artifact-ids の参照が一意に決まらない（公式は steps context の索引で失敗する）",
                    );
                    break;
                }
                let owner = matched[0];
                // 対応済み Upload が作る object とは、作成 job と作成 step の添字で結ばれる。
                // 未登録 Action や Program で同名 output を echo したものは Upload にならない。
                // merge サブAction も同じ `src/shared/upload-artifact.ts`（L21 の setOutput）で
                // artifact-id を設定するので、合成 step への参照も同じ object 対応で結べる。
                // 登録済みの upload 参照11件はすべて major 4 以上（registry 実測）なので、対応済み
                // Upload は artifact-id 出力を持つという既知契約を使える（upload に失敗したときは
                // 出力が空になる = action.yml の outputs 説明「Empty if the artifact upload failed」）。
                if !prior_steps[owner].operations.iter().any(|op| {
                    matches!(
                        op,
                        Operation::Upload { .. } | Operation::MergeArtifacts { .. }
                    )
                }) {
                    unresolved = Some(
                        "artifact-ids の参照先は同じjobの先行する対応済みupload stepでなければならない",
                    );
                    break;
                }
                // その版で設定されない出力に限り空tokenとして扱う．
                if prior_steps[owner].operations.iter().all(|op| {
                    matches!(op,Operation::Upload {absent_artifact_digest,absent_artifact_url,..}
                        if (*absent_artifact_digest && output.eq_ignore_ascii_case("artifact-digest"))
                        || (*absent_artifact_url && output.eq_ignore_ascii_case("artifact-url")))
                }) {
                    empty_tokens+=1;
                    continue;
                }
                // v7.0.2 が設定する出力は artifact-id・artifact-digest・artifact-url の3つだけ
                // （upload-artifact v7.0.2 dist/upload/index.js L130597-130602）。出力名の照合も steps
                // context の索引なので大小文字を区別しない（DictionaryContextData.cs L77）。
                if !output.eq_ignore_ascii_case("artifact-id") {
                    if UPLOAD_OUTPUTS
                        .iter()
                        .any(|name| output.eq_ignore_ascii_case(name))
                    {
                        // artifact-digest と artifact-url は実際に設定されるので展開後は空ではなく、公式の
                        // parseInt は数値として読める先頭部分だけ返す（ECMAScript は WhiteSpace と
                        // LineTerminator を除く）。artifact-url は先頭が `h` なので NaN で throw、digest は
                        // 十進数字始まりならその先頭部分（例 "12ab…-1" → 12）を数値として返す。いずれの値も
                        // 参照先 upload の artifact id とは無関係なので一致集合は静的に決まらず、空文字へ
                        // 代用すると全件取得という別物になる。よって呼出し全体を未対応にする。
                        unresolved = Some(
                            "artifact-ids は artifact-id 出力への参照のみ対応（artifact-digest と artifact-url は設定される出力なので公式の数値変換が参照先のIDにならない）",
                        );
                        break;
                    }
                    // upload が設定しない名前は steps context にキーが無く空文字へ展開される。公式は空 token
                    // を落としてから残った物で絞込むので（L107）、これ自体は絞込みに使わない。
                    empty_tokens += 1;
                } else if !owners
                    .iter()
                    .any(|kept| kept.eq_ignore_ascii_case(&prior_steps[owner].id))
                {
                    // 同じ step の重複参照は公式でも同じ object 1件（一覧側を1回しか通らないので復元対象は増えない）。
                    // 保持する名前は公式が索引で保持する YAML 表記（「preserve casing」L118）へ正規化し、
                    // compiler 側の解決とズレないようにする。
                    owners.push(prior_steps[owner].id.clone());
                }
            }
            if let Some(reason) = unresolved {
                input.diagnostic("artifact-collection-ids", source, reason);
                return vec![Operation::Unsupported { action: reference }];
            }
            if !id_tokens.is_empty() && owners.is_empty() {
                // 全 token が空文字に展開される。カンマが残らなければ展開後の入力は空なので IDs
                // 経路には入らず全件取得（name や pattern があればそちらを使う）。カンマが残る場合は
                // 入力が空でないので L109-111 の throw であり、全件取得へ混ぜずに未対応化する。
                if ids_input.contains(',') {
                    input.diagnostic(
                        "artifact-collection-ids",
                        source,
                        "artifact-ids の全参照が空文字に展開されてもカンマが残る入力は公式が失敗する（その失敗は未表現なので代用しない）",
                    );
                    return vec![Operation::Unsupported { action: reference }];
                }
                input.diagnostic(
                    "artifact-collection-ids",
                    source,
                    "artifact-ids の参照は空文字に展開されるため公式は IDs 経路に入らず全件取得する（未指定と同じ規則を使う）",
                );
            }
            if !owners.is_empty() {
                if !has_feature("artifact-collection") {
                    input.diagnostic(
                        "artifact-collection-ids",
                        source,
                        "artifact-ids による取得は原本を確認したv8のみ（この参照は機能指定を持たない）",
                    );
                    return vec![Operation::Unsupported { action: reference }];
                }
                // 公式は name と IDs の同時指定で失敗する。step 失敗として厳密に表現できる
                // 規則を確認するまで、name 優先や pattern 選択で代用せず呼出し全体を未対応にする。
                // name 未指定時の `artifact_name` には内部既定値 "artifact" が入るので、入力の
                // 有無そのもので判断する（既定値を指定ありと読まない）。
                if !with["name"].is_null() && !official_trim(&artifact_name).is_empty() {
                    input.diagnostic(
                        "artifact-collection-ids",
                        source,
                        "name と artifact-ids の同時指定は公式が失敗する（その失敗は未表現なので代用しない）",
                    );
                    return vec![Operation::Unsupported { action: reference }];
                }
                if empty_tokens > 0 {
                    // 公式は空 token を落としてから残りで絞る（L107）ので、解ける参照だけを使ってよい。
                    input.diagnostic(
                        "artifact-collection-ids",
                        source,
                        "artifact-ids に空文字へ展開される参照があるため、公式はその token を落として残りだけで絞る",
                    );
                }
                // 単一 token の入力は参照が空文字に展開されると全体が空になり、公式は IDs 経路に入らず
                // 一覧経路へ落ちる（L61）。そこで `if (inputs.pattern)` が効くので（L157-164）、併記された
                // pattern はそのときだけ候補を名前で絞る根拠として保持する。カンマが残る入力は展開後も
                // 空にならないので一覧経路に落ちず、pattern は本当に読まれない。
                let single_token = !ids_input.contains(',');
                let pattern = official_trim(&text(&with["pattern"])).to_owned();
                let mut fallback_pattern = None;
                if !pattern.is_empty() {
                    // IDs 入力が空でなければ公式は pattern を読まない（IDs 優先）。
                    input.diagnostic(
                        "artifact-collection-pattern-ignored",
                        source,
                        "artifact-ids 指定があるため公式は pattern を読まない（IDs 優先）",
                    );
                    if !single_token {
                        // カンマが残る入力は全 token が空文字展開でも一覧経路に落ちないので、
                        // pattern が効くことは無い（L109-111 の throw 側）。
                    } else if pattern.contains("${{") {
                        // 参照が空文字に展開したときだけ pattern が効くが、その値は静的に決まらない。
                        input.diagnostic(
                            "artifact-collection-selector",
                            source,
                            "artifact-ids の参照が空文字に展開したとき公式は pattern で絞るため、動的 pattern との併用は静的に決まらない",
                        );
                        return vec![Operation::Unsupported { action: reference }];
                    } else if let Some(reason) = artifact_name::unsupported(&pattern) {
                        input.diagnostic(
                            "artifact-collection-selector",
                            source,
                            &format!("pattern の {reason}。* ? [] と segment 単位の ** まで対応"),
                        );
                        return vec![Operation::Unsupported { action: reference }];
                    } else {
                        fallback_pattern = Some(pattern);
                        input.diagnostic(
                            "artifact-collection-pattern-fallback",
                            source,
                            "artifact-ids の参照が空文字に展開するときだけ公式は pattern で絞り、展開されないときは pattern を読まない（IDs 優先）",
                        );
                    }
                }
                collection = Some(ArtifactCollection::Ids {
                    steps: owners,
                    fallback_pattern,
                    // カンマが残る入力は展開後も空にならないので、全 token が空文字展開でも
                    // カンマが残る入力は展開後も空にならないので、全 token が空文字展開でも
                    // 全件取得には落ちない（L109-111 の throw 側）。
                    single_token: !ids_input.contains(','),
                });
            } else if with["name"].is_null() || official_trim(&artifact_name).is_empty() {
                // core.getInputは既定で前後の空白を除く．
                let pattern = official_trim(&text(&with["pattern"])).to_owned();
                if collections && !pattern.is_empty() {
                    if pattern.contains("${{") {
                        input.diagnostic(
                            "artifact-collection-selector",
                            source,
                            "pattern の動的式解決は未移植（静的 pattern のみ対応）",
                        );
                        return vec![Operation::Unsupported { action: reference }];
                    }
                    if let Some(reason) = artifact_name::unsupported(&pattern) {
                        input.diagnostic(
                            "artifact-collection-selector",
                            source,
                            &format!("pattern の {reason}。* ? [] と segment 単位の ** まで対応"),
                        );
                        return vec![Operation::Unsupported { action: reference }];
                    }
                    collection = Some(ArtifactCollection::Pattern { pattern });
                } else if collections {
                    collection = Some(ArtifactCollection::All);
                } else {
                    input.diagnostic(
                        "artifact-download-all",
                        source,
                        "name省略の全件取得は未対応であり，単一nameの規則を安全性の根拠にしない",
                    );
                    return vec![Operation::Unsupported { action: reference }];
                }
            } else if !with["pattern"].is_null() {
                input.diagnostic(
                    "artifact-collection-pattern-ignored",
                    source,
                    "name 指定があるため公式は pattern を読まない（name 優先・単一 name 規則のまま）",
                );
            }
            let run = text(&with["run-id"]);
            // 取得元がworkflow_run.idなら，上流runへの参照として保持し，単なるArtifact名の一致と区別する．
            let upstream = run == "${{ github.event.workflow_run.id }}";
            let current = run == "${{ github.run_id }}";
            if !run.is_empty() && !upstream && !current && !run.starts_with("run") {
                input.diagnostic("artifact-run-id", source, "静的run IDと任意式は未移植");
            }
            let token = text(&with["github-token"]);
            // 認証時は repository と run-id の組が取得元．この模型には外部の在庫はない．
            // リテラルは現在のリポジトリと同一かどうかを判定できない．
            let repository = text(&with["repository"]);
            let current_repo = official_trim(&repository)
                .strip_prefix("${{")
                .and_then(|s| s.strip_suffix("}}"))
                .is_some_and(|s| s.trim().eq_ignore_ascii_case("github.repository"));
            if !token.is_empty() && !with["repository"].is_null() && !current_repo {
                input.diagnostic(
                    "artifact-repository",
                    source,
                    "認証付き取得のrepositoryが同じリポジトリか確認できないため未判定",
                );
                return vec![Operation::Unsupported { action: reference }];
            }
            // 文字列が存在するだけでは認証成功としない．対応するGITHUB_TOKEN参照かを記録する．
            let authenticated =
                ["${{ github.token }}", "${{ secrets.GITHUB_TOKEN }}"].contains(&token.as_str());
            if !token.is_empty() && !authenticated {
                input.diagnostic(
                    "artifact-authentication",
                    source,
                    "GITHUB_TOKEN以外の認証は外部条件として未対応",
                );
            }
            vec![Operation::Download {
                // 候補集合の取得では name 欄を照合に使わない（公式も name 未指定で動く）。
                name: if collection.is_some() {
                    String::new()
                } else {
                    artifact_name
                },
                path,
                upstream,
                source_run: if run.is_empty() || upstream || current {
                    None
                } else {
                    Some(run)
                },
                authenticated,
                digest_mismatch,
                nested_single: collection.is_some()
                    && !merge_multiple
                    && has_feature("collection-nested"),
                collection,
                merge_multiple,
            }]
        }
        _ => {
            let key = official_trim(&cache_key).to_owned();
            if key.is_empty() {
                input.diagnostic("cache-key", source, "keyが空である");
                return vec![Operation::Unsupported { action: reference }];
            }
            // restore-keysは改行ごとに候補を分け，記述順を保ったままCache検索へ渡す．
            let restore_keys = cache_prefixes
                .lines()
                .map(official_trim)
                .filter(|s| !s.is_empty())
                .map(str::to_string)
                .collect();
            let mut cache_flag = |key: &str| {
                with.get(key).is_some_and(|value| {
                    let flag = expansion::template(&text(value), selector_bindings);
                    if flag.contains("${{")
                        || !(value.is_string() || value.is_boolean() || value.is_number())
                    {
                        input.diagnostic(
                            "action-input",
                            source,
                            &format!("{key}の指定を静的に解決できない"),
                        );
                    }
                    // 公式Actionは大小文字を区別せず，true以外の文字列では有効にしない．
                    official_trim(&flag).eq_ignore_ascii_case("true")
                })
            };
            let lookup = cache_flag("lookup-only");
            let fail_on_miss = name != "actions/cache/save" && cache_flag("fail-on-cache-miss");
            vec![Operation::Cache {
                hit_on_any: false,
                key,
                path,
                cache_paths,
                // version 入力列は filesystem 解決前の生列（getInputAsArray 直後）。
                cache_version_paths: cache_entries,
                restore_keys,
                save: name != "actions/cache/restore",
                restore: name != "actions/cache/save",
                setup_binding: false,
                lookup,
                fail_on_miss,
                version: with.get("version").map(text),
                // actions/cache 本体は restore 失敗を catch せず fail-on-cache-miss だけを見る．
                // restore API 失敗の分類は setup Action 側の契約なのでここでは持たない．
                restore_error: None,
                save_api_failure: None,
                post_other_error: None,
                internal: false,
            }]
        }
    }
}

pub fn parse_workflows(paths: &[impl AsRef<Path>]) -> Result<ModelInput, String> {
    parse_workflows_with_job_limit(paths, Some(crate::ir::DEFAULT_JOB_LIMIT))
}

pub fn parse_workflows_with_job_limit(
    paths: &[impl AsRef<Path>],
    job_limit: Option<usize>,
) -> Result<ModelInput, String> {
    parse_workflows_with_sources(paths, job_limit, &BTreeMap::new())
}

/// 外部workflowは呼出し参照と原本pathを明示対応させ，変換中にネットワークへ接続しない．
pub fn parse_workflows_with_sources(
    paths: &[impl AsRef<Path>],
    job_limit: Option<usize>,
    sources: &BTreeMap<String, std::path::PathBuf>,
) -> Result<ModelInput, String> {
    parse_workflows_with_actions(paths, job_limit, sources, None)
}

/// 呼出し先は明示した原本だけを読む．未登録の参照は従来の未対応診断に残す．
pub fn parse_workflows_with_actions(
    paths: &[impl AsRef<Path>],
    job_limit: Option<usize>,
    sources: &BTreeMap<String, std::path::PathBuf>,
    actions: Option<&Path>,
) -> Result<ModelInput, String> {
    parse_workflows_with_call_policy(paths, job_limit, sources, actions, false)
}

/// 明示指定した場合だけ未登録の外部呼出しに成否を持つ待機点を置く．
pub fn parse_workflows_with_call_policy(
    paths: &[impl AsRef<Path>],
    job_limit: Option<usize>,
    sources: &BTreeMap<String, std::path::PathBuf>,
    actions: Option<&Path>,
    control_only: bool,
) -> Result<ModelInput, String> {
    parse_with_matrix_domain(paths, job_limit, sources, actions, control_only, None)
}

/// 単一workflowの生成元をSHAとjob・step IDで固定して条件付き検査を行う．
pub fn parse_with_matrix_domain(
    paths: &[impl AsRef<Path>],
    job_limit: Option<usize>,
    sources: &BTreeMap<String, std::path::PathBuf>,
    actions: Option<&Path>,
    control_only: bool,
    domain_path: Option<&Path>,
) -> Result<ModelInput, String> {
    parse_with_path_options(
        paths,
        job_limit,
        sources,
        actions,
        control_only,
        domain_path,
        false,
    )
}

/// 動的ディレクトリの仮定は明示指定した分析でのみ有効にする．
pub fn parse_with_path_options(
    paths: &[impl AsRef<Path>],
    job_limit: Option<usize>,
    sources: &BTreeMap<String, std::path::PathBuf>,
    actions: Option<&Path>,
    control_only: bool,
    domain_path: Option<&Path>,
    options: impl Into<PathOptions>,
) -> Result<ModelInput, String> {
    parse_with_upload_roots(
        paths,
        job_limit,
        sources,
        actions,
        control_only,
        domain_path,
        options,
        &[],
    )
}

/// 名前を決める前に，呼出し側が明示した通常ファイルの型を照合する．
#[allow(clippy::too_many_arguments)]
pub fn parse_with_upload_roots(
    paths: &[impl AsRef<Path>],
    job_limit: Option<usize>,
    sources: &BTreeMap<String, std::path::PathBuf>,
    actions: Option<&Path>,
    control_only: bool,
    domain_path: Option<&Path>,
    options: impl Into<PathOptions>,
    file_roots: &[UploadFileRoot],
) -> Result<ModelInput, String> {
    let mut incompatible_receiver = false;
    let mut has_raw = false;
    let PathOptions {
        abstract_cache_dirs,
        path_model,
    } = options.into();
    let mut symbolic = vec![];
    let mut selectors = vec![];
    let catalog = composite::load(actions)?;
    let mut pending_paths = Vec::new();
    if paths.is_empty() {
        return Err("少なくとも1つのworkflow YAMLが必要です".into());
    }
    // すべての入力workflowを共通IRへ集め，run間で保存物を照合できるようにする．
    let mut input = ModelInput {
        workflows: vec![],
        jobs: vec![],
        diagnostics: vec![],
    };
    // ファイルの添字とrunの添字は異なる．呼出し専用の入力はrunを生成しない．
    let mut pending_domain = domain_path
        .map(|p| matrix_domain::Domain::load(p, paths.len()))
        .transpose()?;
    for (index, path) in paths.iter().enumerate() {
        let ri = input.workflows.len();
        let path = path.as_ref();
        let source = path.display().to_string();
        if fs::metadata(path).map_err(|e| e.to_string())?.len() > 4 * 1024 * 1024 {
            return Err(format!("{source}: YAMLは4 MiB以下にしてください"));
        }
        // YAMLを文字列として読むだけであり，run本文やローカルの実行ファイルは起動しない．
        let yaml = fs::read_to_string(path).map_err(|e| format!("{source}: {e}"))?;
        let workflow_sha256 = format!("{:x}", Sha256::digest(yaml.as_bytes()));
        // ライブラリでYAMLの構造を読み，構文エラーは?で呼出し元へ返す．
        let mut raw: Value = action_yaml(&yaml).map_err(|e| format!("{source}: {e}"))?;
        let mut domain = pending_domain
            .take_if(|(target, _)| *target == index)
            .map(|(_, d)| d.bind(&workflow_sha256, &raw))
            .transpose()?;
        let call_only = raw["on"] == "workflow_call"
            || raw["on"]
                .as_array()
                .is_some_and(|items| items.len() == 1 && items[0] == "workflow_call")
            || raw["on"]
                .as_object()
                .is_some_and(|events| events.len() == 1 && events.contains_key("workflow_call"));
        if paths.len() > 1 && call_only {
            if domain.is_some() {
                return Err("matrix候補をworkflow_call専用定義には指定できません".into());
            }
            input.diagnostic(
                "workflow-call-definition",
                &source,
                "workflow_call専用定義は呼出し元から展開する．入力外の呼出しは未モデル化",
            );
            continue;
        }
        let contexts = reusable::expand(path, &mut raw, sources, job_limit, control_only)?;
        // 再利用workflow内も対象．Composite呼出しのキーは内部展開の前に確認する．
        scheduling::screen(&mut raw, &source)?;
        let mut origins = composite::expand(&mut raw, &catalog, &source, &mut input)?;
        let groups = scheduling::expand(&mut raw, &source, &mut origins.positions)?;
        let jobs = raw["jobs"]
            .as_object()
            .ok_or(format!("{source}: jobs mappingが必要です"))?;
        let on = &raw["on"];
        // onの文字列・配列・mappingを，同じ「イベント名と設定」の列へそろえる．
        let events: Vec<(String, Value)> = if let Some(map) = on.as_object() {
            map.iter().map(|(k, v)| (k.clone(), v.clone())).collect()
        } else {
            strings(on).into_iter().map(|s| (s, Value::Null)).collect()
        };
        if events.is_empty() {
            return Err(format!("{source}: onイベントが必要です"));
        }
        let mut triggers = vec![];
        for (event, config) in events {
            if ![
                "push",
                "pull_request",
                "pull_request_target",
                "workflow_run",
                "workflow_dispatch",
            ]
            .contains(&event.as_str())
            {
                input.diagnostic(
                    "event-semantics",
                    &source,
                    &format!("{event}の権限・未信頼入力の完全な意味規則は未対応"),
                );
            }
            if let Some(m) = config.as_object() {
                for key in m.keys() {
                    if ri == 0 && ["paths", "paths-ignore"].contains(&key.as_str()) {
                        continue;
                    }
                    if !["types", "branches", "workflows"].contains(&key.as_str()) {
                        input.diagnostic(
                            "trigger-filter",
                            &source,
                            &format!("{event}.{key}は未移植"),
                        );
                    }
                }
            }
            if event == "workflow_run"
                && (config["types"].is_null()
                    || strings(&config["types"]).iter().any(|a| a != "completed"))
            {
                input.diagnostic("workflow-run-activity",&source,"completed以外の起動timingは未対応．types省略時も全activityを網羅したとは扱わない");
            }
            triggers.push(Trigger {
                event,
                activities: strings(&config["types"]),
                branches: strings(&config["branches"]),
                upstream_names: strings(&config["workflows"]),
            });
        }
        for key in raw.as_object().ok_or("workflowはmappingが必要です")?.keys() {
            if ![
                "name",
                "on",
                "permissions",
                "jobs",
                "env",
                "run-name",
                "cache-mode",
                "concurrency",
                "defaults",
            ]
            .contains(&key.as_str())
            {
                input.diagnostic("workflow-key", &source, &format!("{key}は未移植"));
            }
        }
        let workflow_directory = default_working_directory(&raw, &source, &mut input);
        // 実効Shellの workflow 段を決める材料を job key で引けるようにする（レビュー RCI-2）。
        // 再利用 inline job は呼出し先 workflow の defaults（context の包み）を使い、
        // 呼出し元の workflow 設定を再利用先 job へ持ち込まない。matrix producer も同じ材料を使う。
        let mut workflow_defaults_by_job: BTreeMap<String, Option<&Value>> = BTreeMap::new();
        for (key, _) in jobs {
            workflow_defaults_by_job.insert(
                key.clone(),
                match contexts
                    .get(key.as_str())
                    .and_then(|ctx| ctx.defaults.as_ref())
                {
                    Some(defaults) => Some(defaults),
                    None => raw.get("defaults"),
                },
            );
        }
        let workflow_env = expansion::environment(&raw["env"])?;
        // この入力YAMLに対応するrunを作る．jobsには後で全体job配列の添字を入れる．
        let concurrency = &raw["concurrency"];
        let mut workflow = Workflow {
            boolean_inputs: ["workflow_dispatch", "workflow_call"]
                .into_iter()
                .filter_map(|event| raw["on"][event]["inputs"].as_object())
                .flat_map(|inputs| inputs.iter())
                .filter(|(_, definition)| definition["type"] == "boolean")
                .map(|(name, _)| name.clone())
                .collect(),
            concurrency: if concurrency.is_null() {
                None
            } else if concurrency.is_string() {
                Some(text(concurrency))
            } else if concurrency["group"].is_string() {
                Some(text(&concurrency["group"]))
            } else {
                return Err(format!("{source}: concurrency groupが不正です"));
            },
            cancel_in_progress: if concurrency.is_object()
                && !concurrency["cancel-in-progress"].is_null()
            {
                text(&concurrency["cancel-in-progress"])
            } else {
                "false".into()
            },
            id: format!("run{ri}"),
            name: if raw["name"].is_null() {
                format!("run{ri}")
            } else {
                text(&raw["name"])
            },
            source: source.clone(),
            triggers,
            permissions: permissions(&raw["permissions"])?,
            jobs: vec![],
        };
        // 元jobをmatrixの有限候補へ展開し，候補ごとに独立したPCとworkspaceを作る．
        let mut instances = Vec::new();
        for (original, definition) in jobs {
            let alternatives = matrix::variants(
                &definition["strategy"]["matrix"],
                &raw,
                &workflow_defaults_by_job,
                &mut domain,
                &definition["needs"],
            )?;
            if alternatives.iter().any(|(_, guards)| {
                guards.iter().any(|(reference, _)| {
                    matrix::reads_output(&crate::expression::parse(reference))
                })
            }) {
                input.diagnostic("runtime-matrix", &source,
                    "literal JSON候補を出力と相関させる．出力未設定・不正JSONによる起動失敗は未モデル化");
            }
            let has_matrix = !definition["strategy"]["matrix"].is_null();
            let mut mi = 0;
            for (value, conditions) in alternatives {
                for row in expansion::matrix_rows(&value, job_limit)? {
                    let matrix = expansion::matrix_bindings(&row)?;
                    // 値の型を失う前に，元の式をこの行の定数だけで解く．
                    let tolerance = job_policy::resolve(definition.get("continue-on-error"), &row);
                    let id = if has_matrix {
                        format!("{original}[{mi}]")
                    } else {
                        original.clone()
                    };
                    mi += 1;
                    let bindings = matrix
                        .iter()
                        .map(|(k, v)| (format!("matrix.{k}"), v.clone()))
                        .collect();
                    // 呼出しの引数だけ先に確定する．通常stepの式と原文は従来どおり保持する．
                    let mut resolved;
                    let definition = if origins.per_row.contains(original) {
                        resolved = definition.clone();
                        origins.expand_job(
                            &mut resolved,
                            &id,
                            &catalog,
                            &source,
                            &mut input,
                            Some(&row),
                        )?;
                        &resolved
                    } else {
                        definition
                    };
                    let mut job = expansion::value(definition, &bindings);
                    job["runs-on"] = expansion::value(
                        &expansion::matrix_runner(&definition["runs-on"], &matrix),
                        &bindings,
                    );
                    instances.push((
                        id,
                        original.clone(),
                        matrix,
                        // matrix 展開前の steps（式の妥当性検査はここを見る。11回目指摘1）
                        definition["steps"].clone(),
                        job,
                        has_matrix,
                        conditions.clone(),
                        tolerance,
                    ));
                    if let Some(limit) =
                        job_limit.filter(|limit| input.jobs.len() + instances.len() > *limit)
                    {
                        return Err(format!("job数{limit}の上限を超えました"));
                    }
                }
            }
        }
        for (
            id,
            original_id,
            matrix,
            pre_matrix_steps,
            job,
            has_matrix,
            matrix_conditions,
            tolerance,
        ) in instances
        {
            let origin_id = if origins.per_row.contains(&original_id) {
                &id
            } else {
                &original_id
            };
            // envの上書き順はworkflowよりjobを優先する．
            let context = contexts.get(&original_id).cloned().unwrap_or_default();
            let mut env = match &context.env {
                Some(value) => expansion::environment(value)?,
                None => workflow_env.clone(),
            };
            env.extend(expansion::environment(&job["env"])?);
            let env_bindings = env
                .iter()
                .map(|(k, v)| (format!("env.{k}"), v.clone()))
                .collect();
            // step内まで先に置換するとstep envの上書きを失うため，job自身のrunnerだけを解決する．
            let mut job = job;
            job["runs-on"] = expansion::value(&job["runs-on"], &env_bindings);
            let js = if context.source.is_empty() {
                format!("{source}:jobs.{original_id}")
            } else {
                context.source.clone()
            };
            for (code, message) in &context.notes {
                input.diagnostic(code, &js, message);
            }
            let inherited_directory = match context.defaults.as_ref() {
                Some(defaults) => default_working_directory(defaults, &js, &mut input),
                None => workflow_directory,
            };
            let job_directory =
                default_working_directory(&job, &js, &mut input).or(inherited_directory);
            // 実効Shellの workflow 段（step指定が最も強いのは `run_fail_fast` 側）。
            // 再利用 job は呼出し先 workflow の defaults、通常 job は this workflow の defaults を使う。
            let workflow_defaults = match context.defaults.as_ref() {
                Some(defaults) => Some(defaults),
                None => raw.get("defaults"),
            };
            // runner labelから既知OSを導出し，Action入力とSMVで同じ値を参照する．
            let runner = text(&job["runs-on"]);
            let os = match runner_os(&runner) {
                Some(os) => os,
                None => {
                    input.diagnostic("runner", &js, "runner labelのOS導出は未対応");
                    "Unknown"
                }
            };
            let mut selector_bindings = expansion::Bindings::new();
            if os != "Unknown" {
                selector_bindings.insert("runner.os".into(), expansion::Binding::string(os));
            }
            if let [trigger] = workflow.triggers.as_slice()
                && trigger.event != "workflow_call"
            {
                selector_bindings.insert(
                    "github.event_name".into(),
                    expansion::Binding::string(trigger.event.clone()),
                );
            }
            if let Some(name) = raw["name"].as_str()
                && workflow.triggers.iter().all(|t| t.event != "workflow_call")
            {
                selector_bindings
                    .insert("github.workflow".into(), expansion::Binding::string(name));
            }
            let mut steps = vec![];
            // 展開後jobのstepsを取り出す．reusable workflowを通常jobとして読み飛ばさない．
            let raw_steps = job["steps"].as_array().ok_or(format!(
                "{js}: steps配列が必要です（reusable workflowは未対応）"
            ))?;
            // 環境変数を書き換え得るstepの抽出も，本文と同じfail-fastで解釈する（RC2-A）．
            // 文脈を無視した `parse`（Unknown 相当）だけを使うと，受理するstepのenv更新を落ちる．
            let mutable_env: std::collections::BTreeSet<String> = raw_steps
                .iter()
                .filter_map(|step| {
                    let script = step["run"].as_str()?;
                    let fail_fast = run_fail_fast(step, Some(&job), workflow_defaults, os);
                    structured::parse_with(script, fail_fast).ok()
                })
                .flat_map(|p| p.slots().1)
                .collect();
            for (si, raw_step) in raw_steps.iter().enumerate() {
                // 式の妥当性検査は **context 展開前の原文**で行う（11回目指摘1）。matrix 展開は job 段、
                // env 展開はこの直後なので、ここで拾った原文より後に展開された文字列は使わない。
                let offender =
                    unverifiable_action_expression(pre_matrix_steps.get(si).unwrap_or(raw_step));
                // step envが同名のjob/workflow envより優先する．
                let mut step_env = env.clone();
                step_env.extend(expansion::environment(&raw_step["env"])?);
                let bindings = step_env
                    .iter()
                    .filter(|(key, _)| {
                        !mutable_env.contains(*key) || raw_step["env"].get(*key).is_some()
                    })
                    .map(|(k, v)| (format!("env.{k}"), v.clone()))
                    .collect();
                let mut step = expansion::value(raw_step, &bindings);
                let mut path_inputs = Vec::new();
                let mut defer_path = false;
                // includeで一部の組にだけ存在するscalarの欠損を空文字にする．
                // 展開済み文字列を再走査せず，すべてが直接のmatrix参照の場合に限定．
                if has_matrix
                    && offender.is_none()
                    && matches!(
                        raw_step["uses"]
                            .as_str()
                            .and_then(|s| s.split_once('@'))
                            .map(|p| p.0),
                        Some(
                            "actions/upload-artifact"
                                | "actions/cache"
                                | "actions/cache/save"
                                | "actions/cache/restore"
                        )
                    )
                    && step["with"]["path"]
                        .as_str()
                        .is_some_and(|v| v.contains("${{"))
                    && let Some(original) = pre_matrix_steps
                        .get(si)
                        .and_then(|v| v["with"]["path"].as_str())
                    && expansion::expressions(original).iter().all(|e| {
                        e.strip_prefix("matrix.")
                            .is_some_and(expression::is_legal_keyword)
                    })
                {
                    let rendered =
                        expansion::selector_text(original, &Default::default(), Some(&matrix));
                    if !rendered.contains("${{") && !rendered.trim().is_empty() {
                        step["with"]["path"] = Value::String(rendered);
                    }
                }
                // 後段で別の式が再評価されないようにwith.pathだけを対象にする．
                if let Some((name, _)) = step["uses"].as_str().and_then(|s| s.split_once('@'))
                    && matches!(
                        name,
                        "actions/upload-artifact"
                            | "actions/download-artifact"
                            | "actions/cache"
                            | "actions/cache/save"
                            | "actions/cache/restore"
                    )
                    && let Some(current) = step["with"]["path"].as_str()
                    && current.contains("${{")
                {
                    // combinedでは終了時に入力を読み直しても同じ値になる場合だけ畳む．
                    let updates =
                        |s: &Value| s["run"].as_str().is_some_and(|r| r.contains("GITHUB_ENV"));
                    // 確定したstep outputは後続stepのGITHUB_ENV書込みでは変化しない．
                    // env由来・複合式は再評価時の同一性を引き続き要求する．
                    let later = name == "actions/cache"
                        && closed_step_reference(current).is_none()
                        && raw_steps[si + 1..].iter().any(updates);
                    let changed = later || raw_steps[..si].iter().any(updates);
                    if let Some(path) =
                        rooted_env_path(current, &bindings, &raw_step["env"], changed)
                    {
                        step["with"]["path"] = Value::String(path);
                    } else if !later
                        && step["with"]["path"] == raw_step["with"]["path"]
                        && let Some((path, inputs)) = path_inputs::resolve(raw_step, &steps, None)
                    {
                        step["with"]["path"] = Value::String(path);
                        path_inputs = inputs;
                    } else if !later
                        && offender.is_none()
                        && step["with"]["path"] == raw_step["with"]["path"]
                    {
                        defer_path = true;
                    }
                }
                // ifのenv/outputは実行時の状態を参照するため，静的envで先に置換しない．
                if !raw_step["if"].is_null() {
                    step["if"] = raw_step["if"].clone();
                }
                step["env"] = serde_json::to_value(&step_env).map_err(|e| e.to_string())?;
                let origin = origins.positions.get(origin_id).and_then(|o| o.get(si));
                let ss = match origin {
                    Some(suffix) => format!("{js}.steps{suffix}"),
                    None => format!("{js}.steps[{si}]"),
                };
                let m = step
                    .as_object()
                    .ok_or(format!("{ss}: stepはmappingが必要です"))?;
                if m.contains_key("run") == m.contains_key("uses") {
                    return Err(format!("{ss}: runまたはusesの一方を指定してください"));
                }
                for key in m.keys() {
                    if key == "working-directory" && m.contains_key("run") {
                        continue;
                    }
                    if ![
                        "id",
                        "name",
                        "run",
                        "uses",
                        "with",
                        "if",
                        "continue-on-error",
                        "env",
                    ]
                    .contains(&key.as_str())
                    {
                        input.diagnostic("step-key", &ss, &format!("{key}は未移植"));
                    }
                }
                // YAMLの優先順はstep→job→workflowで，usesのAction入力には適用しない．
                let directory = if m.contains_key("run") {
                    // Composite内部は別の実行スコープ．既定値がなければworkspace直下．
                    let embedded = origins
                        .embedded_runs
                        .get(origin_id)
                        .is_some_and(|v| v.contains(&si));
                    step.get("working-directory")
                        .or(if embedded { None } else { job_directory })
                } else {
                    None
                };
                let working_directory = directory.and_then(Value::as_str).and_then(|directory| {
                    if directory.trim().is_empty() {
                        return Some("/workspace".into());
                    }
                    if directory.contains(['\\', ':']) {
                        return None;
                    }
                    workspace_path(directory)
                });
                let run_directory_resolved = directory.is_none() || working_directory.is_some();
                if !run_directory_resolved {
                    input.diagnostic(
                        "working-directory",
                        &ss,
                        "runの作業directoryを静的に解決できない",
                    );
                }
                // 再利用workflowでは，呼出し元でなくstepの原本へ観測値を結び付ける．
                let step_hash = if crate::setup_cache::uses_setup_action(&text(&step["uses"])) {
                    let original = ss.split(":jobs.").next().unwrap_or(&source);
                    format!(
                        "{:x}",
                        Sha256::digest(fs::read(original).map_err(|e| format!("{original}: {e}"))?)
                    )
                } else {
                    workflow_sha256.clone()
                };
                let fail_fast = run_fail_fast(raw_step, Some(&job), workflow_defaults, os);
                let diag_start = input.diagnostics.len();
                let query = if abstract_cache_dirs
                    && defer_path
                    && path_inputs.is_empty()
                    && pre_matrix_steps
                        .get(si)
                        .is_some_and(|v| v["with"]["path"] == step["with"]["path"])
                {
                    cache_directory::query(&step, &steps, input.jobs.len()).filter(|arg| {
                        let PathSource::DirectoryQuery { step: index, .. } = &arg.source else {
                            return false;
                        };
                        let producer = &raw_steps[*index];
                        matches!(
                            run_fail_fast(producer, Some(&job), workflow_defaults, os),
                            structured::FailFast::Enabled
                        ) && pre_matrix_steps[*index]["run"] == producer["run"]
                            && steps[*index]
                                .env
                                .keys()
                                .all(|k| !matches!(k.as_str(), "GITHUB_ENV" | "GITHUB_OUTPUT"))
                    })
                } else {
                    None
                };
                let allow_symbolic = path_model.is_some() && offender.is_none();
                let mut local = ModelInput {
                    workflows: vec![],
                    jobs: vec![],
                    diagnostics: vec![],
                };
                if let Some(reference) = step["uses"].as_str() {
                    let action = reference.split_once('@').map(|(a, _)| a);
                    incompatible_receiver |= action == Some("actions/upload-artifact/merge")
                        || (action == Some("actions/download-artifact")
                            && (!supports(reference, "skip-decompress-input")
                                || artifact_boolean(&step["with"]["skip-decompress"], false)
                                    != Some(false)));
                }
                let mut operations = operation(
                    &step,
                    &step_hash,
                    &RunContract {
                        directory_resolved: run_directory_resolved,
                        // 本文の受理条件はstep指定・defaults・runner OSから決める（RC2-A）．
                        fail_fast,
                        // 受理・不受理の根拠を実行環境込みで診断へ残す（R1-IMP-3）．
                        shell: run_shell_source(raw_step, Some(&job), workflow_defaults, os),
                    },
                    &selector_bindings,
                    has_matrix.then_some(&matrix),
                    &ss,
                    // step は先頭から順に解決しているので、ここまでの step が先行 step である。
                    &steps,
                    // 展開前の原文で求めた式検査の結果（この先で展開された値は見ない）。
                    offender,
                    query.as_ref(),
                    file_roots
                        .iter()
                        .find(|x| x.job == input.jobs.len() && x.step == si)
                        .map(|x| x.path.as_str()),
                    false,
                    &mut local,
                );
                has_raw |= operations
                    .iter()
                    .any(|o| matches!(o, Operation::Upload { raw_file: true, .. }));
                // 同じYAML位置から作った各matrixインスタンスを独立に再試行する．
                // 表示用の診断重複除去が後続インスタンスの選択に影響しないようにする．
                let path_problem = local.diagnostics.iter().any(|d| d.code == "workspace-path");
                for d in local.diagnostics {
                    if d.code == "workspace-path" {
                        input.diagnostics.push(d)
                    } else {
                        input.diagnostic(&d.code, &d.source, &d.message)
                    }
                }
                path_inputs.extend(query);
                let sibling = directory
                    .and_then(Value::as_str)
                    .and_then(observations::sibling);
                let observed_dir = if directory.is_none() {
                    Some("/workspace")
                } else {
                    working_directory.as_deref().or(sibling.as_deref())
                };
                let simple_shell =
                    run_directory_resolved && matches!(fail_fast, structured::FailFast::Enabled);
                observations::observe(
                    &step,
                    observed_dir,
                    simple_shell,
                    &mut operations,
                    &mut input,
                    &ss,
                );
                // continue-on-errorの省略はfalseとし，未対応の動的指定を成功扱いへ固定しない．
                let coe = match &step["continue-on-error"] {
                    Value::Null => false,
                    Value::Bool(b) => *b,
                    _ => return Err(format!("{ss}: continue-on-errorはBooleanのみ対応")),
                };
                // path側で実際に採用した参照だけを，別のArtifact操作のnameにも伝える．
                if allow_symbolic
                    && !path_problem
                    && path_inputs.is_empty()
                    && matches!(
                        step["uses"]
                            .as_str()
                            .and_then(|s| s.split_once('@'))
                            .map(|x| x.0),
                        Some("actions/upload-artifact" | "actions/download-artifact")
                    )
                    && step["with"]["name"]
                        .as_str()
                        .is_some_and(|v| v.contains("${{"))
                    && !step["with"]["path"]
                        .as_str()
                        .is_some_and(|v| v.contains("${{"))
                {
                    selectors.push(path_inputs::Pending {
                        job: input.jobs.len(),
                        step: si,
                        raw: step.clone(),
                        selectors: selector_bindings.clone(),
                        matrix: has_matrix.then(|| matrix.clone()),
                        diagnostic: diag_start,
                    });
                }
                if !operations.iter().any(path_inputs::transfer) {
                    path_inputs.clear();
                    if allow_symbolic
                        && path_problem
                        && step["with"]["path"].is_string()
                        && !step["with"]["path"].as_str().unwrap().contains("__tbv_")
                    {
                        symbolic.push(path_inputs::Pending {
                            job: input.jobs.len(),
                            step: si,
                            raw: step.clone(),
                            selectors: selector_bindings.clone(),
                            matrix: has_matrix.then(|| matrix.clone()),
                            diagnostic: diag_start,
                        });
                    }
                    if defer_path
                        && input.diagnostics.len() == diag_start + 1
                        && input.diagnostics[diag_start].code == "workspace-path"
                    {
                        pending_paths.push(path_inputs::Pending {
                            job: input.jobs.len(),
                            step: si,
                            raw: step.clone(),
                            selectors: selector_bindings.clone(),
                            matrix: has_matrix.then(|| matrix.clone()),
                            diagnostic: diag_start,
                        });
                    }
                }
                let mut shell_roots = BTreeMap::new();
                if operations
                    .iter()
                    .any(|op| matches!(op, Operation::Program { .. }))
                    && let Some(script) = step["run"].as_str()
                {
                    for (key, root) in [
                        ("RUNNER_OS", os),
                        ("RUNNER_TEMP", "/tmp/runner"),
                        ("RUNNER_TOOL_CACHE", "/runner-tool-cache"),
                        ("GITHUB_WORKSPACE", "/workspace"),
                    ] {
                        if key == "RUNNER_OS" && os == "Unknown" {
                            continue;
                        }
                        if !step_env.contains_key(key)
                            && !mutable_env.contains(key)
                            && (script.contains(&format!("${key}"))
                                || script.contains(&format!("${{{key}}}")))
                        {
                            shell_roots.insert(key.to_owned(), root.to_owned());
                        }
                    }
                }
                let parallel = groups.get(&original_id).and_then(|g| g.get(&si)).copied();
                if parallel.is_some()
                    && (!matches!(
                        operations.as_slice(),
                        [Operation::Upload {
                            overwrite: false,
                            raw_file: false,
                            ..
                        }]
                    ) || !path_inputs.is_empty())
                {
                    return Err(format!(
                        "{ss}: unsupported-step-scheduling: 固定した通常のUploadとして解決できません"
                    ));
                }
                steps.push(Step {
                    parallel,
                    private_guard_owner: origins
                        .guards
                        .get(origin_id)
                        .and_then(|g| g.get(&si))
                        .copied(),
                    matrix_output_rows: vec![],
                    directory_hints: observations::directory_hints(&step, observed_dir),
                    shell_roots,
                    path_inputs,
                    path_cases: Vec::new(),
                    checkout_ref: step["uses"]
                        .as_str()
                        .filter(|r| r.starts_with("actions/checkout@"))
                        .and_then(|_| step["with"]["ref"].as_str())
                        .map(str::to_owned),
                    external_artifact_selector: observations::external_selector(&step),
                    pr_merge_checkout: composite::merge_checkout(raw_step),
                    id: if step["id"].is_null() {
                        format!("index{si}")
                    } else {
                        text(&step["id"])
                    },
                    explicit_id: !step["id"].is_null(),
                    env: expansion::texts(step_env),
                    env_overrides: expansion::texts(expansion::environment(&raw_step["env"])?),
                    working_directory,
                    source: ss,
                    condition: text(&step["if"]),
                    continue_on_error: coe,
                    operations,
                });
            }
            let mut step_ids = std::collections::BTreeSet::new();
            for step in steps.iter().filter(|s| s.explicit_id) {
                if !step_ids.insert(step.id.to_ascii_lowercase()) {
                    input.diagnostic(
                        "duplicate-step-id",
                        &step.source,
                        "同じjobに同じstep idが複数あり，steps参照を一意に解決できない",
                    );
                }
            }
            if context.unresolved_call.is_some() {
                steps.push(Step {
                    parallel: None,
                    private_guard_owner: None,
                    matrix_output_rows: vec![],
                    directory_hints: Vec::new(),
                    shell_roots: BTreeMap::new(),
                    path_inputs: Vec::new(),
                    path_cases: Vec::new(),
                    checkout_ref: None,
                    external_artifact_selector: None,
                    pr_merge_checkout: false,
                    id: "external_call".into(),
                    explicit_id: false,
                    env: BTreeMap::new(),
                    env_overrides: BTreeMap::new(),
                    working_directory: None,
                    source: format!("{js}.uses"),
                    condition: String::new(),
                    continue_on_error: false,
                    operations: vec![Operation::NoEffect],
                });
            }
            for key in job.as_object().ok_or("jobはmappingが必要です")?.keys() {
                if ![
                    "name",
                    "steps",
                    "needs",
                    "if",
                    "permissions",
                    "runs-on",
                    "strategy",
                    "continue-on-error",
                    "env",
                    "cache-mode",
                    "defaults",
                    "outputs",
                ]
                .contains(&key.as_str())
                {
                    input.diagnostic("job-key", &js, &format!("{key}は未移植"));
                }
            }
            // 全体job配列に追加する直前の長さが，新しいjobの添字になる．
            let continue_on_error = tolerance.ok_or_else(|| {
                format!(
                    "{js}.continue-on-error: unsupported-job-failure-policy: 固定Booleanが必要です"
                )
            })?;
            workflow.jobs.push(input.jobs.len());
            input.jobs.push(Job {
                unresolved_call: context.unresolved_call,
                source: js.clone(),
                id: id.clone(),
                original_id,
                continue_on_error,
                fail_fast: !matrix.is_empty() && job["strategy"]["fail-fast"] != false,
                matrix: expansion::texts(matrix),
                matrix_conditions,
                env: expansion::texts(env),
                max_parallel: job["strategy"]["max-parallel"].as_u64().map(|n| n as usize),
                outputs: expansion::texts(expansion::environment(&job["outputs"])?),
                cache_mode: cache_mode(job.get("cache-mode").or(raw.get("cache-mode")))?,
                run: ri,
                needs: strings(&job["needs"]),
                condition: text(&job["if"]),
                permissions: permissions(&job["permissions"])?,
                runner_os: os.into(),
                steps,
                call_gates: context.gates,
                call_completion: context.completion,
                permission_ceilings: context.ceilings,
            });
        }
        if let Some(d) = domain {
            d.attach(&mut input, ri)?;
        }
        input.workflows.push(workflow);
    }
    // 元job名と展開後IDの対応表を先に作り，needs参照からmatrixの全jobを探せるようにする．
    let identities: Vec<_> = input
        .jobs
        .iter()
        .map(|j| (j.run, j.id.clone(), j.original_id.clone()))
        .collect();
    for job in &mut input.jobs {
        let mut expanded = Vec::new();
        for name in &job.needs {
            let matches: Vec<_> = identities
                .iter()
                .filter(|(run, id, original)| *run == job.run && (id == name || original == name))
                .map(|(_, id, _)| id.clone())
                .collect();
            if matches.is_empty() {
                return Err(format!("未定義needs: {name}"));
            }
            expanded.extend(matches);
        }
        job.needs = expanded;
    }
    // 公式のrun単位の規則に加え，needsから許容済み失敗を成功と見る仮定は別に記録する．
    for i in 0..input.jobs.len() {
        let job = &input.jobs[i];
        if job.continue_on_error
            && input
                .jobs
                .iter()
                .any(|consumer| consumer.run == job.run && consumer.needs.contains(&job.id))
        {
            let source = job.source.clone();
            input.diagnostic("assumed-tolerated-job-result",&source,"許容されたjob失敗をneedsと依存先のstatus条件からは成功として扱う仮定．生の失敗終端は保持する");
        }
    }
    for pending in pending_paths.into_iter().rev() {
        pending.finish(&mut input);
    }
    if let Some(mode) = path_model {
        for site in symbolic {
            symbolic_paths::apply(site, &mut input, mode, None);
        }
        let used = input
            .jobs
            .iter()
            .flat_map(|j| &j.steps)
            .flat_map(|s| &s.path_inputs)
            .filter(|p| matches!(p.source, PathSource::Symbolic { .. }))
            .map(|p| p.value.clone())
            .collect();
        for site in selectors {
            symbolic_paths::apply(site, &mut input, mode, Some(&used));
        }
    }
    let mut seen = std::collections::BTreeSet::new();
    input
        .diagnostics
        .retain(|d| seen.insert((d.code.clone(), d.source.clone(), d.message.clone())));
    // 完了済みjobを再訪しない．matrixで多数のneedsを共有するDAGでも同じ部分を繰返し走査しない．
    fn visit(input: &ModelInput, i: usize, colors: &mut [u8]) -> Result<(), String> {
        match colors[i] {
            1 => return Err("needsに循環があります".into()),
            2 => return Ok(()),
            _ => {}
        }
        colors[i] = 1;
        for name in &input.jobs[i].needs {
            let owner = input
                .jobs
                .iter()
                .position(|j| j.run == input.jobs[i].run && j.id == *name)
                .ok_or(format!("未定義needs: {name}"))?;
            visit(input, owner, colors)?;
        }
        colors[i] = 2;
        Ok(())
    }
    let mut colors = vec![0; input.jobs.len()];
    for i in 0..input.jobs.len() {
        visit(&input, i, &mut colors)?;
    }
    if has_raw && incompatible_receiver {
        return Err("raw-artifact-single-file: 非圧縮の取得は対応するv8の通常配置のみ．旧版・合成・skip-decompressの併用は未判定".into());
    }
    Ok(input)
}

/// cache-modeはjob指定を優先し，省略時だけイベント依存の既定値へ委ねる．
fn cache_mode(value: Option<&Value>) -> Result<Option<String>, String> {
    match value {
        None | Some(Value::Null) => Ok(None),
        Some(v) => {
            let mode = text(v);
            if ["none", "read", "write", "write-only"].contains(&mode.as_str()) {
                Ok(Some(mode))
            } else {
                Err(format!("未対応cache-mode: {mode}"))
            }
        }
    }
}
