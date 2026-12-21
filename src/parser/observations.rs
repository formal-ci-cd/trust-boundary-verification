//! 未解釈コード内の有限な名前だけを観測する．本文は実行せず，Opaqueの効果を残す．
use super::{ModelInput, Operation, Value, workspace_path};
use regex::Regex;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;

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

/// 未知スクリプトでも，最初のコマンドが明示した通常ファイルだけを候補にする．
/// 2行目以降にはstep開始時の状態を当てはめない（途中でcdや上書きがあり得る）．
/// クォート内の空白・変数・glob・行の継続や任意のオプションは未対応のまま．
fn first_operand(script: &str, dir: &str) -> Option<String> {
    fn word(token: &str) -> Option<&str> {
        let raw = token
            .strip_prefix('"')
            .and_then(|s| s.strip_suffix('"'))
            .or_else(|| token.strip_prefix('\'').and_then(|s| s.strip_suffix('\'')))
            .unwrap_or(token);
        if raw.is_empty()
            || raw.starts_with('-')
            || raw.ends_with('/')
            || !raw
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b"._-/".contains(&c))
            || raw.split('/').any(|part| part == "..")
            || matches!(raw.rsplit('/').next(), Some("." | ".."))
        {
            return None;
        }
        Some(raw)
    }
    let first = script
        .lines()
        .map(str::trim)
        .find(|line| !line.is_empty() && !line.starts_with('#'))?;
    let resolve = |path: &str| {
        if path.starts_with('/') {
            workspace_path(path)
        } else {
            workspace_path(&format!("{dir}/{path}"))
        }
    };
    let tokens = first.split_ascii_whitespace().collect::<Vec<_>>();
    let src = match tokens.as_slice() {
        ["cat" | "sha256sum", p] | ["cat" | "sha256sum", "--", p] => word(p)?,
        ["cat", p, ">", dest] | ["cp", p, dest] | ["cp", "-f" | "--", p, dest] => {
            let from = word(p)?;
            let to = word(dest)?;
            if resolve(to)? == resolve(from)? {
                return None;
            }
            from
        }
        ["tar", "-xf" | "-xzf" | "-xJf" | "-xjf", p] => word(p)?,
        ["tar", "-xf" | "-xzf" | "-xJf" | "-xjf", p, "-C", target] => {
            word(target)?;
            word(p)?
        }
        _ => return None,
    };
    let path = resolve(src)?;
    (!matches!(path.as_str(), "/workspace" | "/runner-home" | "/tmp/runner")).then_some(path)
}

pub(super) fn observe(
    step: &Value,
    directory: Option<&str>,
    simple_shell: bool,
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
        static CALL: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(
            r#"(?:^|[ =(])(require|fs\.readFileSync|fs\.writeFileSync)\('([a-zA-Z0-9_./-]+)'[,)]"#,
        )
        .unwrap()
        });
        // 式展開後の workspace 直下の静的な import のみ．URLや計算されたファイル名は対象外．
        static IMPORT: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(
                r#"(?:^|[ =(])import\('\$\{\{\s*github\.workspace\s*\}\}/([a-zA-Z0-9_./-]+)'\)"#,
            )
            .unwrap()
        });
        static JOINED: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(
            r#"^const (\w+) = path\.join\(process\.env\.RUNNER_TEMP, '([\w.-]+)', '([\w.-]+)'\);$"#,
        )
        .unwrap()
        });
        static INDIRECT: LazyLock<Regex> =
            LazyLock::new(|| Regex::new(r"fs\.readFileSync\((\w+),").unwrap());
        let mut paths = BTreeMap::new();
        for line in js.lines().map(str::trim).filter(|l| !l.starts_with("//")) {
            if let Some(c) = JOINED.captures(line)
                && ![&c[2], &c[3]].iter().any(|s| matches!(*s, "." | ".."))
            {
                paths.insert(c[1].to_owned(), format!("/tmp/runner/{}/{}", &c[2], &c[3]));
            }
            for c in IMPORT.captures_iter(line) {
                if !c[1].split('/').any(|part| matches!(part, "" | "." | ".."))
                    && let Some(p) = workspace_path(&c[1])
                {
                    add("module", p);
                }
            }
            for c in CALL.captures_iter(line) {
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
            for c in INDIRECT.captures_iter(line) {
                if let Some(p) = paths.get(&c[1]) {
                    add("data", p.clone());
                }
            }
        }
    } else if let (Some(script), Some(dir)) = (step["run"].as_str(), directory) {
        if simple_shell && let Some(p) = first_operand(script, dir) {
            add("operand", p);
        } else if !script.contains("zstd") && !script.contains("head -n1") {
            return;
        }
        static BINDING: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(r#"^([a-zA-Z_]\w*)="\$\{\{ runner\.temp \}\}/([\w./-]+)"$"#).unwrap()
        });
        static HEAD: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(r#"^\w+="\$\(head -n1 "\$(\w+)/([\w./-]+)"(?: \||\))"#).unwrap()
        });
        static READ: LazyLock<Regex> =
            LazyLock::new(|| Regex::new(r"^zstd -d --stdout ([\w.-]+) \| ").unwrap());
        static WRITE: LazyLock<Regex> =
            LazyLock::new(|| Regex::new(r" \| zstd(?:mt)? -o ([\w.-]+)$").unwrap());
        let mut vars = BTreeMap::new();
        for line in script
            .lines()
            .map(str::trim)
            .filter(|l| !l.starts_with('#'))
        {
            if let Some(c) = BINDING.captures(line) {
                vars.insert(c[1].to_owned(), c[2].to_owned());
            }
            if let Some(c) = HEAD.captures(line)
                && let Some(root) = vars.get(&c[1])
                && let Some(p) = workspace_path(&format!("/tmp/runner/{root}/{}", &c[2]))
            {
                add("metadata", p);
            }
            for (re, role) in [(&READ, "archive"), (&WRITE, "writer")] {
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

// ディレクトリが作られたことは仮定せず，型の仮説が明示的な入力と衝突するのを避ける．
// 閉じた単純語だけを扱い，展開やコマンドの実行はしない．
pub(super) fn directory_hints(step: &Value, dir: Option<&str>) -> Vec<String> {
    let Some(script) = step["run"].as_str() else {
        return vec![];
    };
    let mut paths = BTreeSet::new();
    for line in script.lines() {
        let expanded = super::path_context(line);
        for words in simple_commands(&expanded) {
            if words.first().map(String::as_str) != Some("mkdir") {
                continue;
            }
            for token in words
                .iter()
                .skip(1)
                .filter(|s| !s.starts_with('-') && !s.is_empty())
            {
                let expanded = [
                    ("GITHUB_WORKSPACE", "/workspace"),
                    ("RUNNER_TEMP", "/tmp/runner"),
                    ("RUNNER_TOOL_CACHE", "/runner-tool-cache"),
                ]
                .iter()
                .find_map(|(var, base)| {
                    let rest = token
                        .strip_prefix(&format!("${var}"))
                        .or_else(|| token.strip_prefix(&format!("${{{var}}}")))?;
                    (rest.is_empty() || rest.starts_with('/')).then(|| format!("{base}{rest}"))
                });
                let path = expanded.as_deref().unwrap_or(token);
                // Actionの ~/ と同じ抽象ルートをディレクトリの手掛かりとしてのみ使う．
                let value = if let Some(rest) = path.strip_prefix("~/") {
                    workspace_path(&format!("/runner-home/{rest}"))
                } else if path.starts_with('/') {
                    workspace_path(path)
                } else {
                    dir.and_then(|d| workspace_path(&format!("{d}/{path}")))
                };
                if let Some(value) = value {
                    paths.insert(value);
                }
            }
        }
    }
    paths.into_iter().collect()
}

// 保存名の推測には使わない．引用された空白，コマンド境界，コメントだけを見分ける．
fn simple_commands(line: &str) -> Vec<Vec<String>> {
    let mut commands = Vec::new();
    let mut words = Vec::new();
    let mut word = String::new();
    let mut quote = None;
    let mut escaped = false;
    for c in line.chars() {
        if escaped {
            if c == '$' {
                word.push('\\');
            }
            word.push(c);
            escaped = false;
            continue;
        }
        if c == '\\' && quote != Some('\'') {
            escaped = true;
            continue;
        }
        if let Some(q) = quote {
            if c == q {
                quote = None;
            } else {
                if q == '\'' && c == '$' {
                    word.push('\\');
                }
                word.push(c);
            }
        } else if matches!(c, '\'' | '"') {
            quote = Some(c);
        } else if c == '#' && word.is_empty() {
            break;
        } else if c.is_ascii_whitespace() || matches!(c, ';' | '|' | '&') {
            if !word.is_empty() {
                words.push(std::mem::take(&mut word));
            }
            if !c.is_ascii_whitespace() && !words.is_empty() {
                commands.push(std::mem::take(&mut words));
            }
        } else {
            word.push(c);
        }
    }
    if quote.is_none() && !escaped {
        if !word.is_empty() {
            words.push(word);
        }
        if !words.is_empty() {
            commands.push(words);
        }
    }
    commands
}

#[cfg(test)]
mod operand_tests {
    use super::first_operand;

    #[test]
    fn candidate_is_an_input_at_the_start_of_an_unparsed_step() {
        for line in [
            "cat a > ./a",
            "cp a /workspace/out/a",
            "cat -",
            "cp -r dir x",
            "ls a",
            "cd other\ncat a",
            "cat <<EOF\ncat item\nEOF",
            "tar -xf $DYNAMIC",
            "cat ../x",
            "cat .",
            "cat -- --",
        ] {
            assert_eq!(first_operand(line, "/workspace/out"), None, "{line}");
        }
        for line in [
            "# comment\ncat ./a\nmake all",
            "cp a dest",
            "tar -xf a -C dir",
            "sha256sum -- a",
        ] {
            assert_eq!(
                first_operand(line, "/workspace/out").as_deref(),
                Some("/workspace/out/a"),
                "{line}"
            );
        }
    }
}
