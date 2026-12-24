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

impl Value {
    pub(crate) fn constant(&self) -> Option<&str> {
        match self {
            Self::Literal(text) => Some(text),
            Self::Template(text) if !text.contains('$') => Some(text),
            Self::Template(_) => None,
        }
    }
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
        /// -f のときだけ対象の欠落を許す．権限エラー等のI/O失敗は残す．
        #[serde(skip_serializing_if = "std::ops::Not::not")]
        force: bool,
    },
    Observe {
        path: Value,
    },
    /// 静的な `mkdir -p <dir>`。file 状態は作らず（directory は regular file で
    /// ない）、後続要素が走るかだけを per-op の io 成功入力で表現する（レビュー R1-IMP-4）。
    MakeDir {
        path: Value,
    },
    /// `cat <path>… 2>/dev/null || true`。引数ごとに読み、欠損・読取り失敗でも**親 frame の
    /// alive を落とさない**（`|| true` で step status は成功になり、後続 path・後続行は走る）。
    /// 裸の `cat <path>`（`Instruction::Observe`）の停止型 io 処理は変えない（レビュー R1-IMP-1）。
    ObserveExisting {
        paths: Vec<Value>,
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
// NAME=value command はcommand用の環境設定であり，永続するShell代入ではない．
// Actions式の内部の空白・引用符は外側のShell構文から分離する．
fn standalone_assignment(rhs: &str) -> bool {
    let mut rest = rhs;
    let mut quoted = None;
    while !rest.is_empty() {
        if rest.starts_with("${{") {
            let Some(end) = crate::expansion::expression_end(rest, 3) else {
                return false;
            };
            rest = &rest[end + 2..];
            continue;
        }
        let c = rest.chars().next().unwrap();
        rest = &rest[c.len_utf8()..];
        if c == '\\' && quoted != Some('\'') {
            let Some(escaped) = rest.chars().next() else {
                return false;
            };
            rest = &rest[escaped.len_utf8()..];
        } else if quoted == Some(c) {
            quoted = None;
        } else if quoted.is_none() {
            if matches!(c, '\'' | '"') {
                quoted = Some(c);
            } else if c.is_whitespace() || matches!(c, '&' | '<' | '>' | '(' | ')') {
                return false;
            }
        }
    }
    quoted.is_none()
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
        return s.len() >= 2 && !s[1..s.len() - 1].contains(q);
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
// 受理する静的 path（`&&` 連鎖の書込み先と `cat` の引数）。`single_word` は引用符付きの語も通す
// ので、ここでは引用符そのもの・`$`・バッククォート・escape・`~`・flag風語頭をすべて弾く。
// `~` は home 展開の実行時意味になるため解釈せず、呼び出し側の診断だけを残す（レビュー R1-IMP-4）。
fn static_path(token: &str) -> bool {
    let token = token.trim();
    single_word(token)
        && !token.contains(['$', '`', '\\', '\'', '"', '~'])
        && !token.starts_with('-')
}

/// 引用符外の `&&` だけで区切れた行を要素へ分ける。`|`（`||` 含む）・`;`・`&&&`・バッククォートを
/// 1つでも含む形は None とし、`|| true` 付き cat とは別経路で扱う（同じ行の混同を避ける）。
fn split_top_level_and(line: &str) -> Option<Vec<&str>> {
    let bytes = line.as_bytes();
    let mut quote = None;
    let mut escape = false;
    let mut hits = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        let byte = bytes[i];
        i += 1;
        if escape {
            escape = false;
            continue;
        }
        if byte == b'\\' && quote != Some(b'\'') {
            escape = true;
            continue;
        }
        if byte == b'\'' || byte == b'"' {
            if quote == Some(byte) {
                quote = None;
            } else if quote.is_none() {
                quote = Some(byte);
            }
            continue;
        }
        if quote.is_some() {
            continue;
        }
        if byte == b'|' || byte == b';' || byte == b'`' {
            return None;
        }
        if byte == b'&' {
            if bytes.get(i) == Some(&b'&') {
                hits.push(i - 1);
                // `&&` を1つの演算子として読み飛ばす（2つ目の `&` を単独演算子と見ない）。
                i += 1;
            } else {
                return None;
            }
        }
    }
    if hits.is_empty() || hits.len() > 3 || quote.is_some() {
        return None;
    }
    let mut items = Vec::with_capacity(hits.len() + 1);
    let mut start = 0;
    for at in &hits {
        items.push(line[start..*at].trim());
        start = at + 2;
    }
    items.push(line[start..].trim());
    if items.iter().any(|item| item.is_empty()) {
        return None;
    }
    Some(items)
}

/// rm -f と引用なし固定語の書込みには，展開のない相対ファイル一つだけを許す．
fn fixed_relative_file(path: &str) -> bool {
    static_path(path)
        && path.split('/').all(|part| {
            !matches!(part, "" | "." | "..")
                && part
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-.".contains(&b))
        })
}

/// 単独行の短い && 連鎖だけを順次実行として表す．要素を一つでも解釈できなければ
/// 行全体を未知とし，途中の削除や生成だけを切り出さない．
fn and_chain(line: &str) -> Option<Vec<Instruction>> {
    let items = split_top_level_and(line)?;
    let mut result = Vec::with_capacity(items.len());
    for item in items {
        if let Some(dir) = item.strip_prefix("mkdir -p ") {
            if !static_path(dir) {
                return None;
            }
            result.push(Instruction::MakeDir { path: value(dir) });
            continue;
        }
        if let Some(path) = item.strip_prefix("rm -f ") {
            if !fixed_relative_file(path) {
                return None;
            }
            result.push(Instruction::Remove {
                path: value(path),
                force: true,
            });
            continue;
        }
        let c = re(r#"^echo (.+) > ([^<>]+)$"#).captures(item)?;
        if !static_path(&c[2]) {
            return None;
        }
        let word = c[1].trim();
        let inner =
            if !word.is_empty() && word.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
                if !fixed_relative_file(&c[2]) {
                    return None;
                }
                word.to_owned()
            } else {
                quoted_literal(word)?
            };
        let payload = if c[1].trim().starts_with('"') {
            Value::Template(format!("{inner}\n"))
        } else {
            Value::Literal(format!("{inner}\n"))
        };
        result.push(Instruction::Write {
            path: value(&c[2]),
            value: payload,
        });
    }
    Some(result)
}

/// 受理する cat の形は `cat <静的単一語>… 2>/dev/null || true`（R1b）。`||` は引用符外に1個、
/// stderr 抑止は**独立した語**としての `2>/dev/null`（`2> /dev/null` も可）を末尾に1個だけ。
/// flag・glob・`$`・引用符を含む引数、`cat file2>/dev/null` のように語境界のない末尾、
/// `cat a 12>/dev/null` のように fd12 を含んだ語はすべて None（レビュー R1R-1）。
fn suppressed_cat(line: &str) -> Option<Vec<Value>> {
    let (head, tail) = split_top_level_or(line)?;
    if tail.trim() != "true" {
        return None;
    }
    let tokens: Vec<&str> = head.split_whitespace().collect();
    // stderr 抑止が末尾の独立語かどうかで、引数範囲を決める。
    let arg_end = match tokens.last().copied() {
        Some("2>/dev/null") => tokens.len() - 1,
        Some("/dev/null") if tokens.len() >= 2 && tokens[tokens.len() - 2] == "2>" => {
            tokens.len() - 2
        }
        _ => return None,
    };
    if arg_end < 1 || tokens[0] != "cat" {
        return None;
    }
    let mut paths = Vec::new();
    for token in &tokens[1..arg_end] {
        if token.starts_with('-') || token.contains(['>', '<', '|', '&', ';', '(', ')']) {
            return None;
        }
        if !static_path(token) {
            return None;
        }
        paths.push(value(token));
    }
    if paths.is_empty() || paths.len() > 4 {
        return None;
    }
    Some(paths)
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
    let mut lines = Vec::new();
    for line in script
        .lines()
        .map(str::trim)
        .filter(|l| !l.is_empty() && !l.starts_with('#'))
    {
        // 単一行でも両側が固定値のファイル出力だけなら，複数行の同じ分岐規則を使う．
        // セミコロンでの一般分割はしない（引用内，command substitution，後続処理）．
        if fail_fast == FailFast::Enabled
            && line.starts_with("if [ ")
            && let Some(c) = re(concat!(
                r#"^(if \[ "\$[A-Za-z_][A-Za-z_0-9]*" !?= [A-Za-z0-9_]+ \]; then) "#,
                r"(echo [A-Za-z0-9_]+ > (?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_][A-Za-z0-9_.-]*); else ",
                r"(echo [A-Za-z0-9_]+ > (?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_][A-Za-z0-9_.-]*); fi$"
            ))
            .captures(line)
        {
            let [test, yes, no] = c.extract().1;
            lines.extend([test, yes, "else", no, "fi"]);
        } else {
            lines.push(line);
        }
    }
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
            // この行の後ろに同じ本文内の別のcommandが残っているか（ブロック終端だけなら末尾）。
            // `&&` 連鎖を受理する位置を判定する（レビュー R1-IMP-4）。
            // 承認済みの受理条件は「コメント・空行を除き本文がただ1つの `&&` 連鎖」（レビュー R1-IMP-4）。
            // したがってトップレベルで本文全体の command がこの1行だけの場合に限り受理する。
            // `fi`・`else`・`esac`・`}` の直前（= branch/case の終端）であっても、外側本文に後続
            // command があれば受理しない（レビュー R1R-2: `&&` の途中失敗を alive=false へ落とす
            // 実装は、周囲の制御構造を含む一般形へは適用できない）。
            let sole_top_level_chain = depth == 0 && lines.len() == 1;
            let control =
                line.starts_with("if [ ") && line.ends_with("; then") || line.starts_with("case ");
            let substitution = line.contains("=$(sha256sum ")
                || line.contains("=$(tr -d ")
                || line.contains("=$(cat ");
            if !control && !substitution && compound(line) {
                // `||` を含む行は，閉じた literal fallback に完全一致するときだけ受理する．
                // 形が合っていても fail-fast を確定できない場合は受理せず，診断 code を分けて
                // Opaque 近似へ戻す（レビュー RC-3: 未知の fallback を受理しない）．
                let suppressed = suppressed_cat(line);
                let chain = line.contains("&&").then(|| and_chain(line)).flatten();
                // 连锁の受理は「トップレベルの本文ただ1行」に限る（レビュー R1R-2）。当てはまらない
                // 連鎖形はこの後 `or_fallback` を経て拒否し、`shell-contract` 診断と Opaque 近似を
                // 残す（fail-fast が確定できない形より形側の理由を優先する）。
                let chain_form = chain.filter(|_| sole_top_level_chain);
                if fail_fast == FailFast::Enabled {
                    // R1b: `cat <静的path>… 2>/dev/null || true`。`|| true` は step の exit status を
                    // 0 にするだけで存在する file の読取りは保証しないので、命令列には1つの観測命令を
                    // 置き、引数ごとの読取り成否は lowering 側の per-path 入力へ委ねる（R1-IMP-1）。
                    if let Some(paths) = suppressed {
                        result.push(Instruction::ObserveExisting { paths });
                        continue;
                    }
                    // R1a: 受理するのは本文（空行・コメントを除く）が唯一の `&&` 連鎖で、その要素が
                    // `mkdir -p <静的語>` ，固定語の echo による書込み，固定相対ファイルの rm -f に限る．
                    // bash は `A && B` の A が失敗しても errexit せず次の行へ進む（`set -e` は
                    // 连锁の最後のcommandにだけ効く）ため、別の行と組み合わせる形では per-op の
                    // alive gate と意味が一致しない。
                    if let Some(items) = chain_form {
                        result.extend(items);
                        continue;
                    }
                } else if suppressed.is_some() || chain_form.is_some() {
                    return Err(Reject::by_fail_fast(
                        "&&連鎖と cat 2>/dev/null || true は、既定bashのset -eを含む実行環境を確定できないため受理しません",
                    ));
                }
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
            if let Some(dir) = line.strip_prefix("mkdir -p ") {
                if static_path(dir) && !dir.contains(['*', '?', '[', '{', '}', ';', '#']) {
                    result.push(Instruction::MakeDir { path: value(dir) });
                }
                continue;
            }
            if ["set -e", "set -eu", "set -eux", "set -euo pipefail", ":"].contains(&line) {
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
            // 引用外は展開，空白，制御演算子を持たない固定の一語だけ．
            // cmdや未知のShellでこのリダイレクトが同義だとは仮定しない．
            let bare = fail_fast == FailFast::Enabled
                && !line.starts_with("echo '")
                && !line.starts_with("echo \"");
            let output = if bare {
                re(
                    r#"^echo ([A-Za-z_][A-Za-z0-9_-]*)=([A-Za-z0-9_./:+,@%-]+) >> "\$(GITHUB_OUTPUT|GITHUB_ENV)"$"#,
                )
            } else if line.starts_with("echo '") {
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
                let value = if bare || line.starts_with("echo '") {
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
                if !standalone_assignment(&c[2])
                    || c[2].contains([';', '|', '`'])
                    || c[2].contains("$(")
                {
                    return Err("未対応の代入式です".into());
                }
                result.push(Instruction::Assign {
                    variable: c[1].into(),
                    value: value(&c[2]),
                });
                continue;
            }
            // bash/shで固定書式と固定1語だけをファイルに出す場合．
            // 追記・変数展開・複数引数やprintf自体の一般的な書式は評価しない．
            if fail_fast == FailFast::Enabled
                && line.starts_with("printf ")
                && let Some(c) = re(concat!(
                    r#"^printf (?:'%s\\n'|"%s\\n") ([A-Za-z0-9_.-]+) > "#,
                    r"((?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_][A-Za-z0-9_.-]*)$"
                ))
                .captures(line)
            {
                result.push(Instruction::Write {
                    path: Value::Literal(c[2].to_string()),
                    value: Value::Literal(format!("{}\n", &c[1])),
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
                let forced = path.strip_prefix("-f ");
                let path = forced.unwrap_or(path);
                if !single_word(path) || path.starts_with('-') {
                    return Err("rmは単一fileのみ対応します".into());
                }
                if forced.is_some() && !fixed_relative_file(path) {
                    return Err("rm -fの対象は固定の相対fileのみ対応します".into());
                }
                result.push(Instruction::Remove {
                    path: value(path),
                    force: forced.is_some(),
                });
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
            | Instruction::ObserveExisting { .. }
            | Instruction::MakeDir { .. }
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
                | Instruction::Observe { .. }
                | Instruction::ObserveExisting { .. } => true,
                Instruction::Branch { yes, no, .. } => walk(yes) || walk(no),
                _ => false,
            })
        }
        walk(&self.instructions)
    }

    // shell_value は変数展開のない二重引用符内も定数として代入する．
    // 比較式などで再登場しない値も代入先の有限値域に含める．
    fn collect_static_value(value: &Value, set: &mut BTreeSet<String>) {
        if let Some(text) = value.constant() {
            set.insert(text.to_owned());
        }
    }

    /// ファイルへの二重引用符付き書込みは，内容追跡時だけ値域に加える．
    pub fn write_payloads(&self) -> BTreeSet<String> {
        fn walk(items: &[Instruction], set: &mut BTreeSet<String>) {
            for item in items {
                match item {
                    Instruction::Write { value, .. } | Instruction::WriteIfAbsent { value, .. } => {
                        Program::collect_static_value(value, set);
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

    /// `&&` 連鎖と `cat … 2>/dev/null || true` を含むか。両形式は runner が bash へ `set -e` を
    /// 適用することと、`|| true` が step status だけを変えることを受理根拠にするので、受理時に
    /// 実行環境へ依存する形であることを診断へ残す（レビュー R1-IMP-3）。
    pub fn restricted_form(&self) -> bool {
        fn walk(items: &[Instruction]) -> bool {
            items.iter().any(|i| match i {
                Instruction::MakeDir { .. } | Instruction::ObserveExisting { .. } => true,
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
        fn walk(items: &[Instruction], set: &mut BTreeSet<String>) {
            for item in items {
                match item {
                    Instruction::Assign { value, .. }
                    | Instruction::Output { value, .. }
                    | Instruction::Environment { value, .. } => {
                        Program::collect_static_value(value, set)
                    }
                    Instruction::Write { value, .. } | Instruction::WriteIfAbsent { value, .. } => {
                        if let Value::Literal(text) = value {
                            set.insert(text.clone());
                        }
                    }
                    Instruction::Branch {
                        left,
                        right,
                        yes,
                        no,
                        ..
                    } => {
                        Program::collect_static_value(left, set);
                        Program::collect_static_value(right, set);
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

#[cfg(test)]
mod inline_tests {
    use super::*;

    #[test]
    fn inline_file_branch_matches_the_multiline_ir() {
        for op in ["=", "!="] {
            let test = format!(r#"if [ "$v" {op} amber ]; then"#);
            let compact = format!("{test} echo red > out/x.txt; else echo blue > out/x.txt; fi");
            let multiline =
                format!("{test}\n  echo red > out/x.txt\nelse\n  echo blue > out/x.txt\nfi");
            let parse_json =
                |s: &str| serde_json::to_value(parse_with(s, FailFast::Enabled).unwrap()).unwrap();
            assert_eq!(parse_json(&compact), parse_json(&multiline));
            assert!(parse_with(&compact, FailFast::Unknown).is_err());
            for x in [
                compact.replace("red", "'a;b'"),
                compact.replace("red", "$INPUT"),
                compact.replace("out/", "../"),
                compact.replace("red", "-n"),
                compact.clone() + "; echo end",
            ] {
                assert!(parse_with(&x, FailFast::Enabled).is_err(), "{x}");
            }
        }
    }
}

#[cfg(test)]
mod literal_print_tests {
    use super::*;

    #[test]
    fn simple_printf_records_one_newline_and_a_static_destination() {
        for fmt in [r#""%s\n""#, r"'%s\n'"] {
            let script = format!("printf {fmt} release-1.0 > out/version.txt");
            let p = parse_with(&script, FailFast::Enabled).unwrap();
            assert!(matches!(
                p.instructions.as_slice(),
                [Instruction::Write { path: Value::Literal(name), value: Value::Literal(data) }]
                if name == "out/version.txt" && data == "release-1.0\n"
            ));
            for unknown in [FailFast::Unknown, FailFast::Disabled] {
                assert!(parse_with(&script, unknown).is_err());
            }
        }
    }

    #[test]
    fn simple_printf_does_not_accept_unmodeled_redirects_or_expansions() {
        for script in [
            r#"printf "%s\n" "$VALUE" > out.txt"#,
            r"printf '%s\n' a b > out.txt",
            r"printf '%s\n' a >> out.txt",
            r"printf '%s\n' a > ../out.txt",
            r"printf '%s\n' a > $OUT",
            r"printf '%s' a > out.txt",
            r"printf '%s\n' a > out*.txt",
            r"printf '%s\n' a > out.txt 2>&1",
        ] {
            assert!(parse_with(script, FailFast::Enabled).is_err(), "{script}");
        }
    }
}

#[cfg(test)]
mod constant_assignment_tests {
    use super::*;

    #[test]
    fn simple_command_file_words_are_literal_only_in_supported_shells() {
        for target in ["GITHUB_OUTPUT", "GITHUB_ENV"] {
            for v in ["note", "x.y-z", "sub/name", "A_2,+5%:test@tag"] {
                let raw = format!(r#"echo field={v} >> "${target}""#);
                let single = format!(r#"echo 'field={v}' >> "${target}""#);
                let ir = |s: &str| {
                    serde_json::to_value(parse_with(s, FailFast::Enabled).unwrap()).unwrap()
                };
                assert_eq!(ir(&raw), ir(&single));
                for state in [FailFast::Unknown, FailFast::Disabled] {
                    assert!(parse_with(&raw, state).is_err(), "{raw}");
                }
            }
            for v in [
                "$INPUT", "a b", "~", "*", "a?b", "a;b", "a|b", "{a,b}", "a\\b", "a&&b",
            ] {
                let raw = format!(r#"echo field={v} >> "${target}""#);
                assert!(parse_with(&raw, FailFast::Enabled).is_err(), "{raw}");
            }
        }
    }
}
