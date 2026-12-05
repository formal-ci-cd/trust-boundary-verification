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
pub fn parse(script: &str) -> Result<Program, String> {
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
    ) -> Result<Vec<Instruction>, String> {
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
                return Err("未対応の複合commandです".into());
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
                let yes = sequence(lines, index, depth + 1)?;
                let no = if lines.get(*index) == Some(&"else") {
                    *index += 1;
                    sequence(lines, index, depth + 1)?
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
            return Err(format!("未対応Shell行: {line}"));
        }
        Ok(result)
    }
    let mut index = 0;
    let instructions = sequence(&lines, &mut index, 0)?;
    if index != lines.len() {
        return Err("対応するifのないelse/fiがあります".into());
    }
    fn fallible(items: &[Instruction]) -> bool {
        items.iter().enumerate().any(|(i, op)| match op {
            Instruction::Branch { yes, no, .. } => fallible(yes) || fallible(no),
            Instruction::Read { .. }
            | Instruction::Write { .. }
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
    if !lines
        .iter()
        .any(|l| ["set -e", "set -eu", "set -eux", "set -euo pipefail"].contains(l))
        && fallible(&instructions)
    {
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
                    Instruction::Write { value, .. } => match value {
                        Value::Literal(text) => {
                            set.insert(text.clone());
                        }
                        Value::Template(text) if !text.contains('$') => {
                            set.insert(text.clone());
                        }
                        Value::Template(_) => {}
                    },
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
                    | Instruction::Write { value, .. } => val(value, set),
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
