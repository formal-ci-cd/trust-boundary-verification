//! 未解釈コード内の有限な名前だけを観測する．本文は実行せず，Opaqueの効果を残す．
use super::{ModelInput, Operation, Value, workspace_path};
use regex::Regex;
use std::collections::{BTreeMap, BTreeSet};

pub(super) fn sibling(s: &str) -> Option<String> {
    let prefix = s
        .strip_prefix("../")?
        .strip_suffix("${{ github.run_id }}")?;
    (!prefix.is_empty()
        && prefix
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_')))
    .then(|| format!("/run-sibling/{prefix}RUN"))
}

// v6 main.js: run_id指定では一覧検索を省き，完全一致のname指定ではpath直下へ展開．
// v2の外部検索，regex，複数取得等にはこの契約を使わない．
pub(super) fn named_download(with: &Value) -> Option<Operation> {
    let fields = with.as_object()?;
    if !fields.keys().all(|k| {
        matches!(
            k.as_str(),
            "name" | "run_id" | "workflow" | "path" | "github_token"
        )
    }) || with["run_id"] != "${{ github.event.workflow_run.id }}"
        || fields
            .get("workflow")
            .is_some_and(|v| v != "${{ github.event.workflow_run.workflow_id }}")
        || fields
            .get("github_token")
            .is_some_and(|v| v != "${{ github.token }}" && v != "${{ secrets.GITHUB_TOKEN }}")
    {
        return None;
    }
    let name = with["name"].as_str()?;
    if name.is_empty()
        || matches!(name, "." | "..")
        || !name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-'))
    {
        return None;
    }
    let dir = match fields.get("path") {
        None => "./",
        Some(v) => v.as_str()?,
    };
    if dir.contains(['\\', ':']) || dir.trim() != dir {
        return None;
    }
    let path = sibling(dir).or_else(|| workspace_path(dir))?;
    Some(Operation::Download {
        name: name.into(),
        path,
        upstream: true,
        source_run: None,
        authenticated: true,
        digest_mismatch: None,
        collection: None,
        merge_multiple: false,
        nested_single: false,
    })
}

pub(super) fn observe(
    step: &Value,
    directory: Option<&str>,
    ops: &mut Vec<Operation>,
    input: &mut ModelInput,
    source: &str,
) {
    if !ops.iter().any(|o| matches!(o, Operation::Opaque { .. })) {
        return;
    }
    let mut hints = BTreeSet::new();
    let mut add = |role: &str, path: String| {
        hints.insert((role.to_owned(), path));
    };
    if let Some(js) = step["with"]["script"].as_str().filter(|_| {
        step["uses"]
            .as_str()
            .is_some_and(|r| r.starts_with("actions/github-script@"))
    }) {
        let call = Regex::new(
            r#"(?:^|[ =(])(require|fs\.readFileSync|fs\.writeFileSync)\('([a-zA-Z0-9_./-]+)'[,)]"#,
        )
        .unwrap();
        // 式展開後の workspace 直下の静的な import のみ．URLや計算されたファイル名は対象外．
        let import = Regex::new(
            r#"(?:^|[ =(])import\('\$\{\{\s*github\.workspace\s*\}\}/([a-zA-Z0-9_./-]+)'\)"#,
        )
        .unwrap();
        let joined = Regex::new(
            r#"^const (\w+) = path\.join\(process\.env\.RUNNER_TEMP, '([\w.-]+)', '([\w.-]+)'\);$"#,
        )
        .unwrap();
        let indirect = Regex::new(r"fs\.readFileSync\((\w+),").unwrap();
        let mut paths = BTreeMap::new();
        for line in js.lines().map(str::trim).filter(|l| !l.starts_with("//")) {
            if let Some(c) = joined.captures(line)
                && ![&c[2], &c[3]].iter().any(|s| matches!(*s, "." | ".."))
            {
                paths.insert(c[1].to_owned(), format!("/tmp/runner/{}/{}", &c[2], &c[3]));
            }
            for c in import.captures_iter(line) {
                if !c[1].split('/').any(|part| matches!(part, "" | "." | ".."))
                    && let Some(p) = workspace_path(&c[1])
                {
                    add("module", p);
                }
            }
            for c in call.captures_iter(line) {
                let name = &c[2];
                if name.starts_with('/') || name.ends_with('/') || name == "." {
                    continue;
                }
                let role = match &c[1] {
                    "require" if name.starts_with("./") => "module",
                    "fs.readFileSync" => "data",
                    "fs.writeFileSync" => "writer",
                    _ => continue,
                };
                if let Some(p) = workspace_path(name) {
                    add(role, p);
                }
            }
            for c in indirect.captures_iter(line) {
                if let Some(p) = paths.get(&c[1]) {
                    add("data", p.clone());
                }
            }
        }
    } else if let (Some(script), Some(dir)) = (step["run"].as_str(), directory) {
        if !script.contains("zstd") && !script.contains("head -n1") {
            return;
        }
        let binding =
            Regex::new(r#"^([a-zA-Z_]\w*)="\$\{\{ runner\.temp \}\}/([\w./-]+)"$"#).unwrap();
        let head = Regex::new(r#"^\w+="\$\(head -n1 "\$(\w+)/([\w./-]+)"(?: \||\))"#).unwrap();
        let read = Regex::new(r"^zstd -d --stdout ([\w.-]+) \| ").unwrap();
        let write = Regex::new(r" \| zstd(?:mt)? -o ([\w.-]+)$").unwrap();
        let mut vars = BTreeMap::new();
        for line in script
            .lines()
            .map(str::trim)
            .filter(|l| !l.starts_with('#'))
        {
            if let Some(c) = binding.captures(line) {
                vars.insert(c[1].to_owned(), c[2].to_owned());
            }
            if let Some(c) = head.captures(line)
                && let Some(root) = vars.get(&c[1])
                && let Some(p) = workspace_path(&format!("/tmp/runner/{root}/{}", &c[2]))
            {
                add("metadata", p);
            }
            for (re, role) in [(&read, "archive"), (&write, "writer")] {
                if let Some(c) = re.captures(line)
                    && !c[1].starts_with('-')
                    && !matches!(&c[1], "." | "..")
                {
                    add(role, format!("{dir}/{}", &c[1]));
                }
            }
        }
    }
    if !hints.is_empty() {
        input.diagnostic(
            "opaque-file-candidates",
            source,
            "静的なファイル名を候補として追跡．実際の読書き・出力への伝播・内容検証は未確定",
        );
        for (role, path) in hints {
            ops.push(Operation::FileCandidate { path, role });
        }
    }
}

/// 外部履歴の必要条件のうち，指定された識別子のみ記録．認証情報や実行時の値は収集しない．
/// 省略されたフィールドから既定値を推定したり，他の保存元へ結び直したりしない．
pub(super) fn external_selector(step: &Value) -> Option<BTreeMap<String, String>> {
    step["uses"]
        .as_str()?
        .strip_prefix("dawidd6/action-download-artifact@")?;
    let fields = step["with"].as_object()?;
    if fields.get("repo")?.is_null() {
        return None;
    }
    let mut summary = BTreeMap::new();
    for key in [
        "repo",
        "workflow",
        "name",
        "branch",
        "event",
        "run_id",
        "search_artifacts",
    ] {
        if let Some(v) = fields.get(key) {
            let value = match v {
                Value::String(s)
                    if !s.is_empty()
                        && s.bytes()
                            .all(|b| b.is_ascii_alphanumeric() || b"_./-".contains(&b)) =>
                {
                    s.clone()
                }
                Value::Bool(b) => b.to_string(),
                Value::Number(n) => n.to_string(),
                _ => "<unresolved>".into(),
            };
            summary.insert(key.into(), value);
        }
    }
    Some(summary)
}
