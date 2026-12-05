//! 研究で観測する閉じたShell契約を構文木へ変換する．Shell本体は実行しない．
//! 代入・読取り・digest比較・literal output/env・ifだけを受理し，未知行があれば全体をOpaqueへ戻す．
use regex::Regex;
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{LazyLock, Mutex};

#[derive(Debug, Clone, Serialize)]
pub enum Value {
    Literal(String),
    Template(String),
}

/// GitHub Actions が built-in shell に適用する fail-fast（`set -e`）の実行前の確定状況。
/// 根拠は公式 docs（`outputs/official-feature-scope-2026-12-03/originals-2026-12-04-round4/workflow-syntax.md:978-986`）。
/// `Enabled` だけが閉じた契約の受理根拠になる。`Disabled`/`Unknown` は受理に使わず、
/// 既存の「失敗後も継続する複数command」検査をそのまま通す（レビュー RC2-A）。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FailFast {
    /// 既定の `bash`/`sh` のように、runner が `set -e` を適用することが規則から決まっている。
    Enabled,
    /// fail-fast が適用されないことが決まっている（`cmd` など）。
    Disabled,
    /// 解釈できない Shell 指定、custom template、docs が可能性しか示さない `pwsh`、未知 runner OS。
    Unknown,
}

/// 閉じた契約の拒否理由。`fail_fast` は「形は閉じた fallback だが fail-fast を確定できないため
/// 受理しない」ことを表し、診断 code を既存の `shell-contract` と分けるために使う。
#[derive(Debug, Clone)]
pub struct Reject {
    pub message: String,
    pub fail_fast: bool,
}

impl Reject {
    fn by_fail_fast(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
            fail_fast: true,
        }
    }
}

impl From<&str> for Reject {
    fn from(message: &str) -> Self {
        Self {
            message: message.into(),
            fail_fast: false,
        }
    }
}

impl From<String> for Reject {
    fn from(message: String) -> Self {
        Self {
            message,
            fail_fast: false,
        }
    }
}

impl std::fmt::Display for Reject {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        self.message.fmt(f)
    }
}

impl std::error::Error for Reject {}
#[derive(Debug, Clone, Serialize)]
// enumの各variantは，変換器が意味を確認できた1種類の命令だけを表す．
pub enum Instruction {
    Assign {
        variable: String,
        value: Value,
    },
    Read {
        variable: String,
        path: Value,
        trim: bool,
    },
    Digest {
        variable: String,
        path: Value,
    },
    Write {
        path: Value,
        value: Value,
    },
    /// `test -f P || echo <引用 literal> > P`（同じ path だけの閉じた fallback）。
    /// P が存在するときは何もせず、存在しないときだけ literal を書く。
    WriteIfAbsent {
        path: Value,
        value: Value,
    },
    Copy {
        from: Value,
        to: Value,
    },
    Remove {
        path: Value,
    },
    Observe {
        path: Value,
    },
    AssertFile {
        path: Value,
    },
    AssertRegex {
        path: Value,
        pattern: String,
    },
    AssertLength {
        variable: String,
        length: usize,
    },
    AssertCharacters {
        variable: String,
        allowed: String,
    },
    Branch {
        left: Value,
        right: Value,
        equal: bool,
        yes: Vec<Instruction>,
        no: Vec<Instruction>,
    },
    Output {
        key: String,
        value: Value,
    },
    Environment {
        key: String,
        value: Value,
    },
    /// 表示が参照する変数を残し，他jobの共有物由来outputの利用も観測する．
    Display {
        variables: Vec<String>,
        contexts: Vec<String>,
    },
    Exit {
        success: bool,
    },
}
#[derive(Debug, Clone, Serialize)]
pub struct Program {
    pub instructions: Vec<Instruction>,
}
fn re(pattern: &'static str) -> Regex {
    // 同じ契約をmatrixの全jobで使うため，固定の正規表現は一度だけコンパイルする．
    static PATTERNS: LazyLock<Mutex<BTreeMap<&'static str, Regex>>> =
        LazyLock::new(|| Mutex::new(BTreeMap::new()));
    PATTERNS
        .lock()
        .expect("正規表現cacheのlock失敗")
        .entry(pattern)
        .or_insert_with(|| Regex::new(pattern).expect("契約の正規表現が不正です"))
        .clone()
}
fn value(raw: &str) -> Value {
    let s = raw.trim();
    if s.starts_with('\'') && s.ends_with('\'') && s.len() >= 2 {
        Value::Literal(s[1..s.len() - 1].into())
    } else if s.starts_with('"') && s.ends_with('"') && s.len() >= 2 {
        Value::Template(s[1..s.len() - 1].into())
    } else if s.contains('$') {
        Value::Template(s.into())
    } else {
        Value::Literal(s.into())
    }
}

// 引用符の外の制御演算子を検出し，表示だけと誤認して後続commandを落とさない．
fn compound(line: &str) -> bool {
    let mut quote = None;
    let mut escape = false;
    for c in line.chars() {
        if escape {
            escape = false;
            continue;
        }
        if c == '\\' && quote != Some('\'') {
            escape = true;
            continue;
        }
        if matches!(c, '\'' | '"') {
            if quote == Some(c) {
                quote = None;
            } else if quote.is_none() {
                quote = Some(c);
            }
            continue;
        }
        if quote.is_none() && matches!(c, ';' | '|' | '&') {
            return true;
        }
        if c == '`' && quote != Some('\'') {
            return true;
        }
    }
    quote.is_some()
}
// 複数引数・glob・複合引用を1つのfile名へ丸めない．
fn single_word(s: &str) -> bool {
    let s = s.trim();
    if s.is_empty() {
        return false;
    }
    if (s.starts_with('"') && s.ends_with('"')) || (s.starts_with('\'') && s.ends_with('\'')) {
        let q = s.chars().next().unwrap();
        return !s[1..s.len() - 1].contains(q);
    }
    !s.chars().any(char::is_whitespace) && !s.contains(['\'', '"', '*', '?', '[', ']', '<', '>'])
}

/// 引用符外の `||` を1つだけ持つ行を (左辺, 右辺) へ分ける。
/// `|`・`&&`・`;`・バッククォートなど其它の複合演算子を1つでも含む形は返さない（任意Shell解釈へ広げない）。
fn split_top_level_or(line: &str) -> Option<(&str, &str)> {
    let bytes = line.as_bytes();
    let mut quote = None;
    let mut escape = false;
    let mut hits = Vec::new();
    for (i, byte) in bytes.iter().enumerate() {
        if escape {
            escape = false;
            continue;
        }
        if *byte == b'\\' && quote != Some('\'') {
            escape = true;
            continue;
        }
        if *byte == b'\'' || *byte == b'"' {
            if quote == Some(*byte as char) {
                quote = None;
            } else if quote.is_none() {
                quote = Some(*byte as char);
            }
            continue;
        }
        if quote.is_none() && *byte == b'|' && bytes.get(i + 1) == Some(&b'|') {
            hits.push(i);
        }
    }
    // `a || b || c` は拒否し、引用符外の其它の演算子も含まれていないことを同じ走査で確かめる。
    let others = line.matches(['|', '&', ';']).count();
    if hits.len() != 1 || others != 2 || line.contains('`') {
        return None;
    }
    let at = hits[0];
    Some((&line[..at], &line[at + 2..]))
}

/// `echo` の引数を、意味を確定できる**単一の引用 literal** として解釈する（レビュー RCI-3）。
/// 要求は次の4つ。1語であること／引用符で始まりその引用符で終わること／閉じ引用符より後ろに語が
/// 残らないこと（`"a" b` は複数引数）／内容が backslash と内側の引用符を含まないこと。
/// bash は quote 除去後の語頭が `-` の引数を option として解釈するので（`echo "-n"` は何も出さない）、
/// その形も返さない。`echo` の解釈機能は増やさず、当てはまらない形は None のまま Opaque 近似に戻す。
fn quoted_literal(argument: &str) -> Option<String> {
    let text = argument.trim();
    let quote = text.chars().next()?;
    if quote != '"' && quote != '\'' {
        return None;
    }
    let end = text.rfind(quote)?;
    if end == 0 || !text[end + 1..].trim().is_empty() {
        return None;
    }
    let inner = &text[1..end];
    // 本実装は escape を解釈しない（`value` も同じ）ので、解釈のズレ得る語は受理しない。
    if inner.contains(['\\', quote, '$', '`']) {
        return None;
    }
    if inner.starts_with('-') {
        return None;
    }
    Some(inner.to_owned())
}

/// 受理する fallback は `test -f <単一語> || echo <単一の引用 literal> > <同じ単一語>` の1形だけ（RC2-A・RC-3・RCI-3）。
/// path は静的（`$` を含まない）で左右同一、payload は意味の確定した1語だけを要求する。
/// 当てはまらない形は None とし、呼び出し側は従来どおり拒否して Opaque 近似に戻す。
fn or_fallback(line: &str) -> Option<Instruction> {
    let (left, right) = split_top_level_or(line)?;
    let path = left.trim().strip_prefix("test -f ")?.trim();
    if !single_word(path) || path.contains(['$', '`']) {
        return None;
    }
    let written = re(r#"^echo (.+) > ([^<>]+)$"#).captures(right.trim())?;
    if written[2].trim() != path {
        return None;
    }
    let inner = quoted_literal(&written[1])?;
    // `echo` は末尾に改行を付ける（既存 `Write` と同じ正規化）。
    let payload = if written[1].trim().starts_with('"') {
        Value::Template(format!("{inner}\n"))
    } else {
        Value::Literal(format!("{inner}\n"))
    };
    Some(Instruction::WriteIfAbsent {
        path: value(path),
        value: payload,
    })
}
// 単一引用符内とescapeされた$はShell変数参照ではない．GitHub式はShellの引用より前に評価される．
fn display(line: &str) -> Result<Instruction, String> {
    if !(line == "echo" || line.starts_with("echo ") || line.starts_with("printf ")) {
        return Err("表示契約以外のcommandです".into());
    }
    if line.starts_with("printf -v ") {
        return Err("printf -vは表示契約ではありません".into());
    }
    let regex = re(r"\$\{\{([^}]+)\}\}");
    let contexts = regex
        .captures_iter(line)
        .map(|c| c[1].trim().to_string())
        .collect();
    let text = regex.replace_all(line, "");
    let mut chars = text.chars().peekable();
    let mut quote = None;
    let mut variables = BTreeSet::new();
    while let Some(c) = chars.next() {
        if c == '\\' && quote != Some('\'') {
            chars.next();
            continue;
        }
        if c == '\'' && quote != Some('"') {
            quote = if quote == Some('\'') {
                None
            } else {
                Some('\'')
            };
            continue;
        }
        if c == '"' && quote != Some('\'') {
            quote = if quote == Some('"') { None } else { Some('"') };
            continue;
        }
        if c == '$' && quote != Some('\'') {
            let braces = chars.peek() == Some(&'{');
            if braces {
                chars.next();
            }
            let mut key = String::new();
            while chars
                .peek()
                .is_some_and(|c| c.is_ascii_alphanumeric() || *c == '_')
            {
                key.push(chars.next().unwrap());
            }
            if !key.is_empty() {
                variables.insert(key);
            }
        }
    }
    Ok(Instruction::Display {
        variables: variables.into_iter().collect(),
        contexts,
    })
}
/// 文法全体を受理できた場合だけProgramを返し，既知行だけの部分適用を避ける．
/// 文脈を持たない呼び出しは fail-fast を確定できない（`FailFast::Unknown`）ので，`||` fallback は
/// 受理せず，失敗後継続の検査も従来どおり保守側に働く（レビュー RC2-A: 暗黙に Enabled を渡さない）．
pub fn parse(script: &str) -> Result<Program, Reject> {
    parse_with(script, FailFast::Unknown)
}
/// step指定・workflow defaults・runner OS から確定した fail-fast を受け取る契約．
/// `parser` 側で確定した値だけを渡す（ここで `Enabled` を assumption にしない）．
pub fn parse_with(script: &str, fail_fast: FailFast) -> Result<Program, Reject> {
    if script.len() > 65536 {
        return Err("Shell契約の本文上限65536 byteを超えました".into());
    }
    let lines: Vec<_> = script
        .lines()
        .map(str::trim)
        .filter(|l| !l.is_empty() && !l.starts_with('#'))
        .collect();
    fn sequence(
        lines: &[&str],
        index: &mut usize,
        depth: usize,
        fail_fast: FailFast,
    ) -> Result<Vec<Instruction>, Reject> {
        if depth > 16 {
            return Err("Shell分岐の深さ上限16を超えました".into());
        }
        let mut result = Vec::new();
        while *index < lines.len() {
            let line = lines[*index];
            if line == "else" || line == "fi" {
                break;
            }
            *index += 1;
            let control =
                line.starts_with("if [ ") && line.ends_with("; then") || line.starts_with("case ");
            let substitution = line.contains("=$(sha256sum ")
                || line.contains("=$(tr -d ")
                || line.contains("=$(cat ");
            if !control && !substitution && compound(line) {
                // `||` を含む行は，閉じた literal fallback に完全一致するときだけ受理する．
                // 形が合っていても fail-fast を確定できない場合は受理せず，診断 code を分けて
                // Opaque 近似へ戻す（レビュー RC-3: 未知の fallback を受理しない）．
                match or_fallback(line) {
                    Some(instruction) if fail_fast == FailFast::Enabled => {
                        result.push(instruction);
                        continue;
                    }
                    Some(_) => {
                        return Err(Reject::by_fail_fast(
                            "閉じた `test -f P || echo LIT > P` の形ですがfail-fastを確定できないため受理しません",
                        ));
                    }
                    None => return Err("未対応の複合commandです".into()),
                }
            }
            if !substitution && line.contains("$(") {
                return Err("未対応command substitutionです".into());
            }
            if ["set -e", "set -eu", "set -eux", "set -euo pipefail", ":"].contains(&line)
                || line.starts_with("mkdir -p ")
            {
                continue;
            }
            if line == "{" {
                // summaryへの表示だけのgroupでも，参照した値の由来は追跡する．
                while *index < lines.len() && !lines[*index].starts_with('}') {
                    if !lines[*index].starts_with("echo") && !lines[*index].starts_with("printf ") {
                        return Err("summary groupに未対応命令があります".into());
                    }
                    if compound(lines[*index])
                        || lines[*index].contains("$(")
                        || lines[*index].contains(['>', '<'])
                    {
                        return Err("summary内のcommand substitutionは未対応です".into());
                    }
                    result.push(display(lines[*index])?);
                    *index += 1;
                }
                let ending = *lines.get(*index).ok_or("summary groupが閉じていません")?;
                if ![
                    "} >> \"$GITHUB_STEP_SUMMARY\"",
                    "} | tee -a \"$GITHUB_STEP_SUMMARY\"",
                ]
                .contains(&ending)
                {
                    return Err("summary以外へのgroup出力は未対応です".into());
                }
                *index += 1;
                continue;
            }
            // ifの条件を計算するだけで片側へ固定せず，両側の命令列をIRへ残す．
            if let Some(c) = re(r#"^if \[ (.+?) (!?=) (.+?) \]; then$"#).captures(line) {
                let yes = sequence(lines, index, depth + 1, fail_fast)?;
                let no = if lines.get(*index) == Some(&"else") {
                    *index += 1;
                    sequence(lines, index, depth + 1, fail_fast)?
                } else {
                    vec![]
                };
                if lines.get(*index) != Some(&"fi") {
                    return Err("ifに対応するfiがありません".into());
                }
                *index += 1;
                result.push(Instruction::Branch {
                    left: value(&c[1]),
                    right: value(&c[3]),
                    equal: &c[2] == "=",
                    yes,
                    no,
                });
                continue;
            }
            if let Some(c) = re(r#"^case "\$([A-Za-z_][A-Za-z0-9_]*)" in$"#).captures(line) {
                let variable = c[1].to_string();
                let pattern = *lines.get(*index).ok_or("case patternがありません")?;
                let allowed = if pattern == "*[!A-Za-z0-9._/-]*|'')" {
                    "branch"
                } else if pattern == "*[!0-9a-f]*|'')" {
                    "sha"
                } else {
                    return Err("未対応case patternです".into());
                };
                *index += 1;
                // 文字種不一致時に必ずexit 1する閉じた形だけを受理する．
                let mut exits = false;
                while *index < lines.len() && lines[*index] != "esac" {
                    let item = lines[*index];
                    if item == "exit 1" {
                        exits = true;
                    } else if item != ";;"
                        && (!item.starts_with("echo ")
                            || compound(item.strip_suffix(" >&2").unwrap_or(item))
                            || item.contains("$("))
                    {
                        return Err("case本体が契約外です".into());
                    }
                    *index += 1;
                }
                if !exits || lines.get(*index) != Some(&"esac") {
                    return Err("caseの拒否条件が不完全です".into());
                }
                *index += 1;
                result.push(Instruction::AssertCharacters {
                    variable,
                    allowed: allowed.into(),
                });
                continue;
            }
            if let Some(c) =
                re(r#"^([A-Za-z_][A-Za-z0-9_]*)=\$\(sha256sum (.+?) \| cut -d ' ' -f 1\)$"#)
                    .captures(line)
            {
                result.push(Instruction::Digest {
                    variable: c[1].into(),
                    path: value(&c[2]),
                });
                continue;
            }
            if let Some(c) =
                re(r#"^([A-Za-z_][A-Za-z0-9_]*)=\$\(tr -d '\\r\\n' < (.+)\)$"#).captures(line)
            {
                result.push(Instruction::Read {
                    variable: c[1].into(),
                    path: value(&c[2]),
                    trim: true,
                });
                continue;
            }
            if let Some(c) = re(r#"^([A-Za-z_][A-Za-z0-9_]*)=\$\(cat (.+)\)$"#).captures(line) {
                result.push(Instruction::Read {
                    variable: c[1].into(),
                    path: value(&c[2]),
                    trim: false,
                });
                continue;
            }
            if let Some(c)=re(r#"^printf '([A-Za-z_][A-Za-z0-9_-]*)=%s\\n' (.+) >> "\$(GITHUB_OUTPUT|GITHUB_ENV)"$"#).captures(line){let key=c[1].into();let v=value(&c[2]);result.push(if &c[3]=="GITHUB_OUTPUT"{Instruction::Output{key,value:v}}else{Instruction::Environment{key,value:v}});continue;}
            // 単一引用符内のJSONに含まれる二重引用符を，Shellの引用終了と誤認しない．
            let output = if line.starts_with("echo '") {
                re(
                    r#"^echo '([A-Za-z_][A-Za-z0-9_-]*)=([^']*)' >> "\$(GITHUB_OUTPUT|GITHUB_ENV)"$"#,
                )
            } else {
                re(
                    r#"^echo "([A-Za-z_][A-Za-z0-9_-]*)=([^"]*)" >> "\$(GITHUB_OUTPUT|GITHUB_ENV)"$"#,
                )
            };
            if let Some(c) = output.captures(line) {
                let key = c[1].into();
                let value = if line.starts_with("echo '") {
                    Value::Literal(c[2].into())
                } else {
                    Value::Template(c[2].into())
                };
                result.push(if &c[3] == "GITHUB_OUTPUT" {
                    Instruction::Output { key, value }
                } else {
                    Instruction::Environment { key, value }
                });
                continue;
            }
            if let Some(c) = re(r#"^grep -Eq '([^']*)' (.+)$"#).captures(line) {
                Regex::new(&c[1]).map_err(|e| e.to_string())?;
                result.push(Instruction::AssertRegex {
                    pattern: c[1].into(),
                    path: value(&c[2]),
                });
                continue;
            }
            if let Some(c) =
                re(r#"^test "\$\{#([A-Za-z_][A-Za-z0-9_]*)\}" -eq ([0-9]+)$"#).captures(line)
            {
                result.push(Instruction::AssertLength {
                    variable: c[1].into(),
                    length: c[2].parse().map_err(|_| "lengthが不正です")?,
                });
                continue;
            }
            if let Some(path) = line.strip_prefix("test -f ") {
                result.push(Instruction::AssertFile { path: value(path) });
                continue;
            }
            if let Some(c) = re(r#"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$"#).captures(line) {
                if c[2].contains([';', '|', '`']) || c[2].contains("$(") {
                    return Err("未対応の代入式です".into());
                }
                result.push(Instruction::Assign {
                    variable: c[1].into(),
                    value: value(&c[2]),
                });
                continue;
            }
            if let Some(c) = re(r#"^echo (.+) > ([^<>]+)$"#).captures(line) {
                let mut v = value(&c[1]);
                match &mut v {
                    Value::Literal(s) | Value::Template(s) => s.push('\n'),
                };
                result.push(Instruction::Write {
                    path: value(&c[2]),
                    value: v,
                });
                continue;
            }
            if let Some(c) = re(r#"^cp (\S+|"[^"]+") (\S+|"[^"]+")$"#).captures(line) {
                result.push(Instruction::Copy {
                    from: value(&c[1]),
                    to: value(&c[2]),
                });
                continue;
            }
            if let Some(path) = line.strip_prefix("cat ") {
                if !single_word(path) {
                    return Err("catは単一fileだけを読みます".into());
                }
                result.push(Instruction::Observe { path: value(path) });
                continue;
            }
            if let Some(path) = line.strip_prefix("rm ") {
                if !single_word(path) || path.starts_with('-') {
                    return Err("rmはflagなしの単一fileだけを削除します".into());
                }
                result.push(Instruction::Remove { path: value(path) });
                continue;
            }
            if line == "exit 0" || line == "exit 1" {
                result.push(Instruction::Exit {
                    success: line == "exit 0",
                });
                continue;
            }
            // 表示はfileを変更しないが，data/control dependencyを消さない．
            if (line.starts_with("printf ") || line == "echo" || line.starts_with("echo "))
                && !line.contains("$(")
                && !line.contains('`')
                && (!line.contains('>') || line.contains("GITHUB_STEP_SUMMARY"))
            {
                result.push(display(line)?);
                continue;
            }
            return Err(format!("未対応Shell行: {line}").into());
        }
        Ok(result)
    }
    let mut index = 0;
    let instructions = sequence(&lines, &mut index, 0, fail_fast)?;
    if index != lines.len() {
        return Err("対応するifのないelse/fiがあります".into());
    }
    fn fallible(items: &[Instruction]) -> bool {
        items.iter().enumerate().any(|(i, op)| match op {
            Instruction::Branch { yes, no, .. } => fallible(yes) || fallible(no),
            Instruction::Read { .. }
            | Instruction::Write { .. }
            | Instruction::WriteIfAbsent { .. }
            | Instruction::Remove { .. }
            | Instruction::Output { .. }
            | Instruction::Environment { .. }
            | Instruction::Digest { .. }
            | Instruction::Observe { .. }
            | Instruction::Copy { .. }
            | Instruction::AssertFile { .. }
            | Instruction::AssertRegex { .. }
            | Instruction::AssertLength { .. }
            | Instruction::AssertCharacters { .. } => i + 1 < items.len(),
            _ => false,
        })
    }
    // 失敗後も次の行へ進むかどうかは，実行前に確定した fail-fast で決める（レビュー RC2-A）．
    // `Enabled` のときだけ検査を省略する．失敗する命令は per-op の io 成功入力で alive を落とす
    // 経路に分岐するので，「失敗後も継続する」状態は生じない．`Disabled`/`Unknown` は本文内の
    // `set -e` 検出が無い限り従来どおり拒否し，既存命令の保護を変える．
    let strict_in_script = lines
        .iter()
        .any(|l| ["set -e", "set -eu", "set -eux", "set -euo pipefail"].contains(l));
    if fail_fast != FailFast::Enabled && !strict_in_script && fallible(&instructions) {
        return Err("失敗後も継続する複数commandは閉じた契約外です".into());
    }
    Ok(Program { instructions })
}

impl Program {
    /// 未使用のdigest状態を生成しないため，branch内も含めてdigest命令を探す．
    pub fn requires_digest(&self) -> bool {
        fn walk(items: &[Instruction]) -> bool {
            items.iter().any(|i| match i {
                Instruction::Digest { .. } => true,
                Instruction::Branch { yes, no, .. } => walk(yes) || walk(no),
                _ => false,
            })
        }
        walk(&self.instructions)
    }
    /// 値を読む命令と，存在だけを調べる命令を区別する．
    pub fn requires_content(&self) -> bool {
        fn walk(items: &[Instruction]) -> bool {
            items.iter().any(|i| match i {
                Instruction::Read { .. }
                | Instruction::Digest { .. }
                | Instruction::AssertRegex { .. } => true,
                Instruction::Branch { yes, no, .. } => walk(yes) || walk(no),
                _ => false,
            })
        }
        walk(&self.instructions)
    }

    /// `--trace-uses` で読取り site の内容観測を始めるかを判定する．`requires_content()` が
    /// 値を model 内で消費する命令だけを見るのに対し，ここでは `cat`（`Observe`）も含める．
    /// `cat` 単独の入力では content 状態が宣言されず，復元された file の内容を観測できなかった
    /// （レビュー RC-2・probe `S1-static-key.yml` の実測）．
    pub fn reads_content_for_uses(&self) -> bool {
        fn walk(items: &[Instruction]) -> bool {
            items.iter().any(|i| match i {
                Instruction::Read { .. }
                | Instruction::Digest { .. }
                | Instruction::AssertRegex { .. }
                | Instruction::Observe { .. } => true,
                Instruction::Branch { yes, no, .. } => walk(yes) || walk(no),
                _ => false,
            })
        }
        walk(&self.instructions)
    }

    /// file へ書く静的な値（`_content` の domain 必要値）を branch 内も含めて集める。
    /// `literals()` は `Value::Literal` だけ拾うため、`echo "x" > f` のように引用符付きで
    /// lowering される `Value::Template` の payload が domain から落ちる。content 追跡を有効に
    /// した入力では NuSMV が domain 外値の割込みを拒否するので、引用符を除くと静的に決まる
    /// payload（`$` を含まない Template）も这里で列挙する。`$v` のように実行時变量を読む
    /// payload は従来の未知内容 choice のままにし、domain へ増やさない。
    pub fn write_payloads(&self) -> BTreeSet<String> {
        fn walk(items: &[Instruction], set: &mut BTreeSet<String>) {
            for item in items {
                match item {
                    Instruction::Write { value, .. } | Instruction::WriteIfAbsent { value, .. } => {
                        match value {
                            Value::Literal(text) => {
                                set.insert(text.clone());
                            }
                            Value::Template(text) if !text.contains('$') => {
                                set.insert(text.clone());
                            }
                            Value::Template(_) => {}
                        }
                    }
                    Instruction::Branch { yes, no, .. } => {
                        walk(yes, set);
                        walk(no, set);
                    }
                    _ => {}
                }
            }
        }
        let mut set = BTreeSet::new();
        walk(&self.instructions, &mut set);
        set
    }

    /// `test -f P || echo LIT > P` を含むか（branch内も含む）。受理根拠の診断を残すために使う。
    pub fn uses_or_fallback(&self) -> bool {
        fn walk(items: &[Instruction]) -> bool {
            items.iter().any(|i| match i {
                Instruction::WriteIfAbsent { .. } => true,
                Instruction::Branch { yes, no, .. } => walk(yes) || walk(no),
                _ => false,
            })
        }
        walk(&self.instructions)
    }

    /// branch内も含めて宣言先を集め，output/envの同じキーを同じVARへ割り当てる．
    pub fn slots(&self) -> (BTreeSet<String>, BTreeSet<String>) {
        fn walk(items: &[Instruction], outputs: &mut BTreeSet<String>, env: &mut BTreeSet<String>) {
            for item in items {
                match item {
                    Instruction::Output { key, .. } => {
                        outputs.insert(key.clone());
                    }
                    Instruction::Environment { key, .. } => {
                        env.insert(key.clone());
                    }
                    Instruction::Branch { yes, no, .. } => {
                        walk(yes, outputs, env);
                        walk(no, outputs, env);
                    }
                    _ => {}
                }
            }
        }
        let mut outputs = BTreeSet::new();
        let mut env = BTreeSet::new();
        walk(&self.instructions, &mut outputs, &mut env);
        (outputs, env)
    }
    pub fn literals(&self) -> BTreeSet<String> {
        fn val(v: &Value, set: &mut BTreeSet<String>) {
            if let Value::Literal(v) = v {
                set.insert(v.clone());
            }
        }
        fn walk(items: &[Instruction], set: &mut BTreeSet<String>) {
            for item in items {
                match item {
                    Instruction::Assign { value, .. }
                    | Instruction::Output { value, .. }
                    | Instruction::Environment { value, .. }
                    | Instruction::Write { value, .. }
                    | Instruction::WriteIfAbsent { value, .. } => val(value, set),
                    Instruction::Branch {
                        left,
                        right,
                        yes,
                        no,
                        ..
                    } => {
                        val(left, set);
                        val(right, set);
                        walk(yes, set);
                        walk(no, set);
                    }
                    _ => {}
                }
            }
        }
        let mut set = BTreeSet::new();
        walk(&self.instructions, &mut set);
        set
    }
}
