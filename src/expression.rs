//! 対応するGitHub Actions式を小さな構文木にする．未知の式は文字列として残す．
//! 演算子を引用符や括弧の内側で分割しないため，深さと引用状態を走査する．
//! parserで保持したif文字列を入力とし，compilerが評価するExprの木を出力する．
#[derive(Debug, Clone, PartialEq)]
pub enum Expr {
    Bool(bool),
    Text(String),
    Reference(String),
    Equal(Box<Expr>, Box<Expr>, bool),
    And(Box<Expr>, Box<Expr>),
    Or(Box<Expr>, Box<Expr>),
    Not(Box<Expr>),
    Function(String),
    Unsupported(String),
}

/// YAMLの文字列値は，式wrapperがなければcontext参照ではなくliteralとして扱う．
pub(crate) fn literal_template(raw: &str) -> Option<String> {
    if !raw.contains("${{") {
        return Some(raw.into());
    }
    let trimmed = raw.trim();
    // 複数のtemplateや不正な引用符を，一つのliteral式としてまとめない．
    if trimmed.starts_with("${{")
        && crate::expansion::expression_end(trimmed, 3) == Some(trimmed.len() - 2)
    {
        let body = trimmed[3..trimmed.len() - 2].trim();
        let quoted = body.strip_prefix('\'')?.strip_suffix('\'')?;
        if quoted.replace("''", "").contains('\'') {
            return None;
        }
        if let Expr::Text(value) = parse(raw) {
            // template外側の空白も出力値の一部であり，if式のように捨てない．
            return Some(format!(
                "{}{}{}",
                &raw[..raw.len() - raw.trim_start().len()],
                value,
                &raw[raw.trim_end().len()..]
            ));
        }
    }
    None
}

/// runner が識別子（named value・`.` 後のプロパティ名）として受け付ける表記か。
///
/// runner 2.330.0 `Sdk/ExpressionUtility.cs` L136-172 の `IsLegalKeyword` と同じ規則: 先頭は ASCII の
/// 英字か `_`、続く文字は ASCII の英数字・`_`・`-`。`Tokens/LexicalAnalyzer.cs` L154-209 はこの検査を
/// 通らなかった語を `TokenKind.Unexpected` にし，式全体が失敗する。よって
/// `${{ steps.0.outputs.artifact-id }}`（先頭が数字），`${{ steps.put0.outputs.0 }}`，
/// `${{ steps.put0.outputs.-foo }}`（先頭が `-`）は公式では参照にならない。
/// これらを参照として解くと「常に空文字へ展開される token」として扱われ，単一 token なら IDs 経路が
/// 空になって全件取得（`collection: All`）になり得る。取得後の file が存在する状態へ到達するので
/// 過大評価側になる（Codex 8回目レビューの指摘1）。
pub fn is_legal_keyword(s: &str) -> bool {
    let mut chars = s.chars();
    match chars.next() {
        Some(first) if first.is_ascii_alphabetic() || first == '_' => {}
        _ => return false,
    }
    chars.all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

/// 式に、runner の字句規則（[`is_legal_keyword`]）に反する識別子を含む `.` 連結の語があるか。
///
/// runner は式を評価する前に全体を字句解析し、`IsLegalKeyword` を通らない語を `TokenKind.Unexpected` にして
/// 式全体を失敗させる（`Tokens/LexicalAnalyzer.cs` L154-209）。[`step_output_template`] の legality 検査は
/// 閉じた形を解くときだけに効く一方、`expansion::selector_text` は `||` を短絡評価するので、値に使われない
/// 右辺の不正識別子は简约後の文字列から消える。よって **简约前の原文**で検査する必要がある
/// （Codex 9 ラウンド目の指摘1）。
///
/// 対象は先頭の語が合法な識別子の dot-path に限る。`1.5` は runner も Number として受理するので触らず、
/// `-1` は dot-path でないので対象にしない（広げすぎると受理すべき式を弾くため、必要な範囲に絞る）。
/// 単一引用符の中は literal なので走査しない。
pub fn has_illegal_dotted_identifier(expr: &str) -> bool {
    let chars: Vec<char> = expr.chars().collect();
    // 語の本体とみなす文字。`-` は runner の識別子が続きに許むので語に含める。
    let is_word = |c: char| c.is_alphanumeric() || c == '_' || c == '-';
    let mut quoted = false;
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c == '\'' {
            // 単一引用符を2つ並べた表記は literal 内の引用符なので透過に飛ばす．
            if quoted && chars.get(i + 1) == Some(&'\'') {
                i += 2;
                continue;
            }
            quoted = !quoted;
            i += 1;
            continue;
        }
        if quoted || !is_word(c) {
            i += 1;
            continue;
        }
        // `word(.word)*` の連なりを取り出す。`.` の直後が語でなければ打ち切る（`steps.` のような形は
        // runner も式として失敗するが、そちらは `steps` 参照の検出側で未対応へ寄せる）。
        let mut segments: Vec<String> = Vec::new();
        let mut current = String::new();
        let mut j = i;
        let mut dotted = false;
        while j < chars.len() {
            let d = chars[j];
            if is_word(d) {
                current.push(d);
                j += 1;
                continue;
            }
            if d == '.'
                && !current.is_empty()
                && matches!(chars.get(j + 1), Some(&next) if is_word(next))
            {
                segments.push(std::mem::take(&mut current));
                dotted = true;
                j += 1;
                continue;
            }
            break;
        }
        if !current.is_empty() {
            segments.push(current);
        }
        i = j.max(i + 1);
        if !dotted {
            continue;
        }
        if is_legal_keyword(&segments[0])
            && segments[1..]
                .iter()
                .any(|segment| !is_legal_keyword(segment))
        {
            return true;
        }
    }
    false
}

/// Action入力が単独のstep output参照なら，step IDとoutput名を取り出す．
///
/// 外側の前后除去は公式の `core.getInput` と同じ文字集合（[`crate::parser::official_trim`]）でやる．
/// runner は `${{ … }}` を展開した結果の文字列をそのまま action に渡し，action 側が getInput で
/// JavaScript の trim をかけるので，`"\u0085${{ steps.emit.outputs.name }}"` は単独参照にならず
/// 展開値にも U+0085 が残る（Rust の `str::trim` は U+0085 を落とすので単独参照にしてしまっていた）。
/// `${{ … }}` の内側の空白は runner の式パーサの規則なので，ここでは触らない．
pub fn step_output_template(raw: &str) -> Option<(&str, &str)> {
    let raw = crate::parser::official_trim(raw)
        .strip_prefix("${{")?
        .strip_suffix("}}")?
        .trim();
    let (step, output) = raw.strip_prefix("steps.")?.split_once(".outputs.")?;
    // 識別子は runner の `IsLegalKeyword` を満たす形だけ解く（数字始まりと `-` 始まりは公式の式エラー）．
    (is_legal_keyword(step) && is_legal_keyword(output)).then_some((step, output))
}
/// 式のなかに `steps` context への参照が含まれるか（文字列ではなく式として）。
///
/// [`step_output_template`] は閉じた単独参照だけを解くが、名前の指定では runner が式をすべて展開して
/// 前后の文字列と結ぶため、`steps` に触れる表記は解けない形で原文を登録しない方が安全側になる。
/// 判定は runner の字句規則に沿うが、境界は**広く**取る（`steps` を拾いすぎるのは未対応へ寄るだけなので
/// 過小評価側、逃がすと公式が作る名前を原文で登録して過大評価になる）。runner 2.330.0 の
/// `Tokens/LexicalAnalyzer.cs` `TestTokenBoundary`（L295-313）は `(`・`[`・`)`・`]`・`,`・`.`・`!`・`>`・
/// `<`・`=`・`&&`・`||` と `char.IsWhiteSpace` を境界とし、named value の検索は `OrdinalIgnoreCase`
/// （`ExpressionParser.cs` L414-415・L422-423）。よって `steps && 'part-a'`（裸の `steps`。object は falsy
/// でないので `&&` の右辺が返る: `EvaluationResult.cs` L49-70）、`(steps).emit.outputs.name`、
/// `steps\u{a0}.emit.outputs.name`（U+00A0）を区別しない。
/// ここではさらに (1) 英数字と `_` 以外はすべて境界とし（runner より広く拾う安全側の取りまとめ。`ſteps`・
/// `STEPs` なども拾う）、`OrdinalIgnoreCase` の大小文字無視を
/// Unicode の simple uppercase 畳み込みで追う（`ſteps` = U+017F も `steps` と畳み込む）。
/// (2) 直前が `.` の場合（`needs.steps.x`）は別の context のキーなので数えない。
/// (3) 単一引用符の literal（`format('steps.a')`）と、直前が英数字か `_` の別トークン（`mysteps`）は対象外。
///     直前が `-` など英数字でないものは**区切りとして拾う**（`1-steps`・`needs.build-steps` も検出側。
///     runner は後者を合法な識別子として解決するので、これは意図した過小評価側である）。
pub fn references_steps_context(expr: &str) -> bool {
    let chars: Vec<char> = expr.chars().collect();
    // 英数字と `_` の続きだけが同じトークン。それ以外はすべて区切りとみなす（runner の TestTokenBoundary より
    // 広く、拾いすぎは未対応へ寄るだけなので安全側。`.` は直前に限って別の context のキーとして扱う）。
    let is_boundary = |c: char| !(c.is_alphanumeric() || c == '_');
    let same_letter = |a: char, b: char| a.to_uppercase().eq(b.to_uppercase());
    let mut quoted = false;
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c == '\'' {
            // 単一引用符を2つ並べた表記は literal 内の引用符なので透過に飛ばす．
            if quoted && chars.get(i + 1) == Some(&'\'') {
                i += 2;
                continue;
            }
            quoted = !quoted;
            i += 1;
            continue;
        }
        if quoted {
            i += 1;
            continue;
        }
        if chars.len() >= i + 5
            && chars[i..i + 5]
                .iter()
                .zip(b"steps".iter())
                .all(|(got, want)| same_letter(*got, *want as char))
        {
            // 直前がトークン境界で、かつ `.` 以外なら独立した `steps` トークン（`.` は別 context のキー）．
            let starts_token = i == 0 || (is_boundary(chars[i - 1]) && chars[i - 1] != '.');
            let next = i + 5;
            let ends_token = next >= chars.len() || is_boundary(chars[next]);
            if starts_token && ends_token {
                return true;
            }
        }
        i += 1;
    }
    false
}

fn split<'a>(s: &'a str, op: &str) -> Option<(&'a str, &'a str)> {
    // 括弧の内側を分割しないため，開いた括弧の数を数える．
    let mut depth = 0i32;
    // 文字列literal内の&&や==を演算子として扱わないため，引用符の内外を保持する．
    let mut quoted = false;
    // 構文記号はASCIIなのでbyte単位で走査し，文字列を切るときはUTF-8の境界も確認する．
    let bytes = s.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        match bytes[i] {
            b'\'' => {
                // 単一引用符を2つ並べた表記は，literal内の引用符であり，文字列の終了ではない．
                if quoted && bytes.get(i + 1) == Some(&b'\'') {
                    i += 2;
                    continue;
                }
                quoted = !quoted
            }
            b'(' if !quoted => depth += 1,
            b')' if !quoted => depth -= 1,
            _ => {}
        }
        if !quoted && depth == 0 && s.is_char_boundary(i) && s[i..].starts_with(op) {
            // 演算子の左辺と右辺を借用したスライスとして返し，後で両辺を再帰的に解析する．
            return Some((&s[..i], &s[i + op.len()..]));
        }
        i += 1;
    }
    None
}
pub fn parse(raw: &str) -> Expr {
    // ifに書かれた式の前後空白を除き，必要ならGitHub Actionsの式wrapperも外す．
    let mut s = raw.trim();
    if s.starts_with("${{") && s.ends_with("}}") {
        s = s[3..s.len() - 2].trim();
    }
    // if未指定は条件なしとしてTRUEにし，明示falseは別に判定する．
    if s.is_empty() || s == "true" {
        return Expr::Bool(true);
    }
    if s == "false" {
        return Expr::Bool(false);
    }
    // 結合の弱い演算子から外側の木を作り，a || b && cをa || (b && c)として保持する．
    for op in ["||", "&&", "==", "!="] {
        if let Some((a, b)) = split(s, op) {
            // 再帰的な構文木をBoxで持ち，Expr自身の大きさが無限に再帰する型になることを避ける．
            let (a, b) = (Box::new(parse(a)), Box::new(parse(b)));
            return match op {
                "||" => Expr::Or(a, b),
                "&&" => Expr::And(a, b),
                _ => Expr::Equal(a, b, op == "=="),
            };
        }
    }
    // 先頭の否定は，残りの式を解析した結果をNotで包む．
    if let Some(s) = s.strip_prefix('!') {
        return Expr::Not(Box::new(parse(s)));
    }
    if s.starts_with('(') && s.ends_with(')') {
        return parse(&s[1..s.len() - 1]);
    }
    // 引用符を外した文字列はcontext参照ではなく，literal値として保持する．
    if s.starts_with('\'') && s.ends_with('\'') && s.len() >= 2 {
        return Expr::Text(s[1..s.len() - 1].replace("''", "'"));
    }
    // 引数なし関数の名前を取り出し，対応するstatus関数かどうかは後段で判定する．
    if let Some(name) = s.strip_suffix("()") {
        return Expr::Function(name.into());
    }
    if s.chars()
        .all(|c| c.is_ascii_alphanumeric() || "._-".contains(c))
    {
        Expr::Reference(s.into())
    } else {
        Expr::Unsupported(s.into())
    }
}
/// status関数を実際に呼ぶ式かを調べ，文字列中のalways()などを誤認しない．
pub fn has_status(expr: &Expr) -> bool {
    match expr {
        Expr::Function(name) => {
            ["always", "success", "failure", "cancelled"].contains(&name.as_str())
        }
        Expr::Equal(a, b, _) | Expr::And(a, b) | Expr::Or(a, b) => has_status(a) || has_status(b),
        Expr::Not(a) => has_status(a),
        _ => false,
    }
}

/// branch contextと比較されるliteralを候補生成へ戻し，ifの値を候補から落とさない．
pub fn branch_literals(expr: &Expr) -> std::collections::BTreeSet<String> {
    fn visit(expr: &Expr, values: &mut std::collections::BTreeSet<String>) {
        match expr {
            Expr::Equal(a, b, _) => {
                for (left, right) in [(&**a, &**b), (&**b, &**a)] {
                    if let (Expr::Reference(name), Expr::Text(value)) = (left, right) {
                        if [
                            "github.base_ref",
                            "github.head_ref",
                            "github.event.repository.default_branch",
                            "github.event.workflow_run.head_branch",
                        ]
                        .contains(&name.as_str())
                        {
                            values.insert(value.clone());
                        }
                    }
                }
                visit(a, values);
                visit(b, values);
            }
            Expr::And(a, b) | Expr::Or(a, b) => {
                visit(a, values);
                visit(b, values);
            }
            Expr::Not(a) => visit(a, values),
            _ => {}
        }
    }
    let mut values = std::collections::BTreeSet::new();
    visit(expr, &mut values);
    values
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn literal_templates_are_not_context_references() {
        assert_eq!(
            literal_template("steps.emit.outputs.value"),
            Some("steps.emit.outputs.value".into())
        );
        assert_eq!(
            literal_template("${{ 'it''s data' }}"),
            Some("it's data".into())
        );
        assert_eq!(
            literal_template("  ${{ 'data' }} \n"),
            Some("  data \n".into())
        );
        assert_eq!(literal_template("${{ steps.emit.outputs.value }}"), None);
        assert_eq!(
            literal_template("prefix-${{ steps.emit.outputs.value }}"),
            None
        );
        assert_eq!(literal_template("${{ 'first' }}${{ 'second' }}"), None);
        assert_eq!(literal_template("${{ 'unescaped' quote' }}"), None);
        assert_eq!(literal_template("${{ '}}' }}"), Some("}}".into()));
    }
    #[test]
    fn operators_inside_quotes_are_literal() {
        assert_eq!(
            parse("'a&&b' == 'a&&b'"),
            Expr::Equal(
                Box::new(Expr::Text("a&&b".into())),
                Box::new(Expr::Text("a&&b".into())),
                true
            )
        );
    }
    #[test]
    fn precedence_and_parentheses() {
        assert!(matches!(parse("false || (true && !false)"), Expr::Or(..)));
    }
}
