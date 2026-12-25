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

/// runner の字句解析（`Tokens/LexicalAnalyzer.cs`）を再現し、語れない式なら `true` を返す
/// （＝呼出しを未対応へ寄せる）。
///
/// 対象は **简约前の原文**（`${{ ... }}` の中身）。`expansion::selector_text` は `||` を短絡評価するので、
/// 値に使われない側の不正な並びは简约後の文字列から消える。runner は評価に先立って式全体を字句解析し、
/// 最初に `TokenKind.Unexpected` を読んだ所で `ParseException(UnexpectedSymbol)` を投げる
/// （`ExpressionParser.cs` L16-49、とくに L41-44）。
///
/// 再現の単位は「1トークンを読む → そのトークンが直前トークンとの並びとして合法か」で、runner も
/// `CreateToken`（L325-466）で同じことをしており、illegal と判定した時点で `TokenKind.Unexpected` を返す
/// （L406-410）。よって以下は `Unexpected` になる:
///
/// - 境界: L295-313 `TestTokenBoundary`（`(` `[` `)` `]` `,` `.` `!` `>` `<` `=` `&` `|`）＋ .NET の
///   `Char.IsWhiteSpace`。Rust の `char::is_whitespace` は Unicode の White_Space 属性なので、**この集合では
///   U+001C〜U+001F をめぐる差は出ない**（どちらも空白ではない）
/// - 語: L141-209 `ReadKeywordToken`。`IsLegalKeyword`（`Sdk/ExpressionUtility.cs` L136-172）を通らない語
///   （非 ASCII・`\`・`"` など）は `TokenKind.Unexpected`（L206-208）。通る語は、直前が `Dereference` なら
///   `PropertyName`、`null`・`true`・`false`・`NaN`・`Infinity` はそれぞれのリテラル、次の語（空白可）が `(`
///   なら `Function`、それ以外は `NamedValue`
/// - 数値: L120-139 `ReadNumberToken` は「境界でないか `.`」まで読んで `ParseNumber`
///   （`Sdk/ExpressionUtility.cs` L193-259）に渡し、NaN なら `Unexpected`（L133-136）。`-`・`+`・数字はここで
///   読まれる（L106-107）。`.` は直前が none / `,` / `(` / `[` / 論理演算子のときだけ数値の先頭になる
///   （L86-100）。よって **`.` の後に空白・`[…]`・数値が来る並び**（`matrix. 0`・`matrix .0`・
///   `matrix['x'].0`）は、`.` が `Dereference` になったうえで `Number` がリテラルの合法条件（直前が none・`,`・
///   `(`・`[`・論理演算子。L396-404）を満たさないので `Unexpected` になる。`1-steps`・`steps.put0.outputs.-foo`
///   も同じ数値readerで弾ける（`-` は `TestTokenBoundary` に含まれないので `1-steps` が1トークンになり、
///   `ParseNumber` が NaN）
/// - 文字列: L210-246 `ReadStringToken`。`''` は literal 内の引用符で、閉じていない引用符は `Unexpected`
/// - 演算子: L248-293 `ReadOperator`。2文字は `!=` `>=` `<=` `==` `&&` `||`、1文字は `!` `>` `<` だけで、
///   単独の `=` `&` `|` は `Unexpected`（L290-292）
/// - 並びの合法表: `CreateToken` L327-404。`PropertyName` の直前は `Dereference` だけ、`[` は `)` `]` `*`
///   プロパティ名 named value の後だけ、`,` は関数引数の内側だけ（括弧の対応も L412-460 で同時に検査する）、
///   `*` は `[` と `.` の後だけ
///
/// 検証できない式を受理しないための検査なので、厳しめに寄せてよい（＝過小評価側）。ただし受理側を狭めない
/// ことも同じくらい重要で、corpus と派生入力の全式をこの検査で走査して誤検出が無いことを確認している
/// （`outputs/stage3-artifact-ids-*/corpus-expression-scan.json`）。
/// 式が検証できなかった理由（診断文に載せる。指摘3「理由付き未対応」）。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Unverifiable {
    /// runner が `TokenKind.Unexpected` にするトークンの並び（`.` と語の間の空白・角括弧、
    /// `IsLegalKeyword` に反する語、単独の `=`・`&`・`|` など）
    Token,
    /// `ParseNumber` が NaN を返す数値表記（大文字接頭辞・範囲超過）
    Number,
    /// 既知でない関数名、または引数数が min/max に反する呼び出し
    Function,
    /// 括弧が閉じない、末尾が `.` や論理演算子で止まるなど式として完結しない
    Incomplete,
    /// その位置に登録されていない named value（context 名）。`ExpressionParser.CreateTree`
    /// （`ExpressionParser.cs` L136-147）が構文木を作る時点で `ParseException(UnrecognizedNamedValue)` にする。
    /// 短絡（`||`）で値に使わない位置に現れても式全体が失敗するので、未対応へ寄せる。
    NamedValue,
}

impl Unverifiable {
    pub fn reason(self) -> &'static str {
        match self {
            Unverifiable::Token => {
                "`.` の直後が ASCII 英字か `_` で始まらない／`IsLegalKeyword` に反する語／単独の `=`・`&`・`|` など"
            }
            Unverifiable::Number => {
                "`ParseNumber` が NaN を返す数値表記（接頭辞は大文字 `0X`・`0O` を含まない小文字だけ。16進・8進は 32ビットの符号ビットまで読むので `0xFFFFFFFF` と `0o37777777777` は受理、`0x100000000` と `0o40000000000` は NaN）"
            }
            Unverifiable::Function => {
                "既知でない関数名（`UnrecognizedFunction`）、または引数数が min/max に反する（`contains` は2個など。`TooFewParameters`／`TooManyParameters`）"
            }
            Unverifiable::Incomplete => {
                "開いた括弧が閉じない、または末尾が `.`・論理演算子・`,` で止まって式として完結しない"
            }
            Unverifiable::NamedValue => {
                "その位置に登録されていない named value（`CreateTree` が `UnrecognizedNamedValue` を投げる。公式docs の Context availability 表と、runner が `ExpressionValues` へ登録する語で判定）"
            }
        }
    }
}

/// 式を検査する**位置**。named value の語彙は位置ごとに違うので、共通の一覧で作らない
/// （公式docs の Context availability 表が行ごとに語彙を規定している）。
/// 現状この検査を接続しているのは Action 入力（`jobs.<job_id>.steps.with`）だけ。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Scope {
    /// `jobs.<job_id>.steps.with`。公式docs の表は
    /// `github, needs, strategy, matrix, job, runner, env, vars, secrets, steps, inputs`
    /// （特殊関数は `hashFiles` のみ）。実行時は `ExecutionContext.cs` L860-910 が
    /// `secrets`・`runner`・`job`・`env` を登録し、`StepsRunner.cs` L84・L90 が step スコープの
    /// `steps`・`env` を登録、残りは `message.ContextData`（server 由来）で入る。
    StepsWith,
}

impl Scope {
    /// この位置で引ける named value。表に無い語は `NamedValue` の理由で未対応にする。
    fn named_values(self) -> &'static [&'static str] {
        match self {
            // 公式docs（Contexts reference の Context availability 表）の `jobs.<job_id>.steps.with` 行どおり。
            // `services` を含まない: runner は `job` の中の `services` としてしか持たない
            // （`JobContext.cs` の `Services` accessor は `this["services"]` を読む）ため、トップレベルの
            // `services` はこの位置で引けない。表に無い語を落とすのは過小評価側（安全側）の方針。
            Scope::StepsWith => &[
                "github", "needs", "strategy", "matrix", "job", "runner", "env", "vars", "secrets",
                "steps", "inputs",
            ],
        }
    }

    /// 名前の突合は runner の索引と同じく大小文字を区別しない（`ExpressionParser.cs` L423・L445 の
    /// `StringComparer.OrdinalIgnoreCase`。simple uppercase のみ。非 ASCII は `IsLegalKeyword` で先に落ちる）。
    fn knows_named_value(self, name: &str) -> bool {
        self.named_values()
            .iter()
            .any(|known| known.eq_ignore_ascii_case(name))
    }
}

/// `${{ … }}` の原文を runner の字句・構文規則で検証できるか。検証できない理由を返す。
/// `scope` は検査している位置で、named value の語彙を決める（[`Scope`]）。
pub fn unverifiable_expression(expr: &str, scope: Scope) -> Option<Unverifiable> {
    /// runner の `TokenKind` のうち、`CreateToken` が合法表を持つもの。
    #[derive(Clone, Copy, PartialEq)]
    enum Kind {
        StartGroup,
        StartParameters,
        StartIndex,
        EndGroup,
        EndIndex,
        EndParameters,
        Separator,
        Dereference,
        Wildcard,
        /// 単項の `!`（先頭・`,`・`(`・`[`・論理演算子の後だけを許む）
        Not,
        /// 二項の論理演算子（`!=` `>=` `<=` `==` `&&` `||`）
        Logical,
        /// `Null`・`Boolean`・`Number`・`String`（合法表では同じ条件）
        Literal,
        PropertyName,
        Function,
        NamedValue,
    }
    use Kind::*;

    /// 値として読めたトークンの末尾（`)` `]` `,` `.` `[` 二項演算子の直前になれる）。
    const AFTER_VALUE: &[Kind] = &[
        EndGroup,
        EndParameters,
        EndIndex,
        Wildcard,
        Literal,
        PropertyName,
        NamedValue,
    ];
    /// 索引・`.` の直前になれるもの（値の末尾からリテラルを除く。L358-369）。
    const AFTER_INDEXABLE: &[Kind] = &[
        EndGroup,
        EndParameters,
        EndIndex,
        Wildcard,
        PropertyName,
        NamedValue,
    ];
    /// 式の先頭・`,`・`(`・`[`・論理演算子に相当する直前（L341-349・L396-404）。
    const AFTER_PREFIX: &[Kind] = &[
        Separator,
        StartGroup,
        StartParameters,
        StartIndex,
        Not,
        Logical,
    ];

    /// 開いた括弧の枠。関数呼び出しなら関数名と引数区切り（`,`）の数を数える
    /// （`ExpressionParser.cs` L300-351 は `)` の時点で `parameterCount = 1 + separator数` を検査する）。
    struct Frame {
        kind: Kind,
        function: Option<String>,
        separators: usize,
    }

    /// `ExpressionConstants.cs` L12-18（SDK 既定）と `StepsRunner.cs` L77-81（step ごとに追加）の関数表。
    /// 名前の突合は `StringComparer.OrdinalIgnoreCase`（ASCII の大小のみ）、値は (最短引数, 最大引数)。
    /// `Byte.MaxValue` = 255。
    fn function_arity(name: &str) -> Option<(usize, usize)> {
        match name.to_ascii_lowercase().as_str() {
            "contains" | "endswith" | "startswith" => Some((2, 2)),
            "format" => Some((1, 255)),
            "join" => Some((1, 2)),
            "tojson" | "fromjson" => Some((1, 1)),
            "always" | "cancelled" | "failure" | "success" => Some((0, 0)),
            "hashfiles" => Some((1, 255)),
            _ => None,
        }
    }

    // `CreateToken` L327-404 の合法表（`m_lastToken` との並びだけを見る。括弧対応は別途）。
    let legal = |kind: Kind, last: Option<Kind>| -> bool {
        let follows_value = last.is_some_and(|k| AFTER_VALUE.contains(&k));
        let at_prefix = last.is_none_or(|k| AFTER_PREFIX.contains(&k));
        match kind {
            StartGroup | Not => at_prefix,
            StartParameters => last == Some(Function),
            StartIndex | Dereference => last.is_some_and(|k| AFTER_INDEXABLE.contains(&k)),
            EndGroup | EndIndex | Separator | Logical => follows_value,
            // 関数呼び出しの `)` は引数ゼロ（`f()`）も通る（L359-362 の並びに `StartParameters` が入っている）
            EndParameters => follows_value || last == Some(StartParameters),
            Wildcard => matches!(last, Some(StartIndex) | Some(Dereference)),
            Literal | Function | NamedValue => at_prefix,
            PropertyName => last == Some(Dereference),
        }
    };

    let chars: Vec<char> = expr.chars().collect();
    let boundary = |c: char| {
        matches!(
            c,
            '(' | '[' | ')' | ']' | ',' | '.' | '!' | '>' | '<' | '=' | '&' | '|'
        ) || c.is_whitespace()
    };
    let skip_ws = |from: usize| -> usize {
        let mut j = from;
        while j < chars.len() && chars[j].is_whitespace() {
            j += 1;
        }
        j
    };
    // `ReadNumberToken` L120-139: 先頭から「境界でないか `.`」まで読み、`ParseNumber` が NaN のものを拒否する。
    let read_number = |start: usize| -> Option<usize> {
        let mut j = start + 1;
        while j < chars.len() && (!boundary(chars[j]) || chars[j] == '.') {
            j += 1;
        }
        let text: String = chars[start..j].iter().collect();
        if runner_parses_number(&text) {
            Some(j)
        } else {
            None
        }
    };

    let mut last: Option<Kind> = None;
    // `Function` トークンが直前の `(` に関数名を渡す（runner は Token.Kind だけ見せるが、
    // 引数数検査は `FunctionInfo` の参照が必要なので名前を保持する）。
    let mut last_function: Option<String> = None;
    let mut stack: Vec<Frame> = Vec::new();
    let mut i = 0usize;
    while i < chars.len() {
        i = skip_ws(i);
        if i >= chars.len() {
            break;
        }
        let c = chars[i];
        // トークンreader: (トークン, 次の位置)。runner が `TokenKind.Unexpected` にする並びは `None`。
        let token: Option<(Kind, usize)> = match c {
            '(' => Some((
                if last == Some(Function) {
                    StartParameters
                } else {
                    StartGroup
                },
                i + 1,
            )),
            ')' => Some((
                if stack
                    .last()
                    .is_some_and(|frame| frame.kind == StartParameters)
                {
                    EndParameters
                } else {
                    EndGroup
                },
                i + 1,
            )),
            '[' => Some((StartIndex, i + 1)),
            ']' => Some((EndIndex, i + 1)),
            ',' => Some((Separator, i + 1)),
            '*' => Some((Wildcard, i + 1)),
            '\'' => {
                // `ReadStringToken` L210-246。`''` は literal 内の引用符。閉じていなければ `Unexpected`。
                let mut j = i + 1;
                let mut closed = false;
                while j < chars.len() {
                    if chars[j] == '\'' {
                        if chars.get(j + 1) == Some(&'\'') {
                            j += 2;
                            continue;
                        }
                        j += 1;
                        closed = true;
                        break;
                    }
                    j += 1;
                }
                if closed { Some((Literal, j)) } else { None }
            }
            '!' if chars.get(i + 1) == Some(&'=') => Some((Logical, i + 2)),
            '!' => Some((Not, i + 1)),
            '>' | '<' if chars.get(i + 1) == Some(&'=') => Some((Logical, i + 2)),
            '>' | '<' => Some((Logical, i + 1)),
            // 単独の `=` `&` `|` は `ReadOperator` が `Unexpected`（L290-292）
            '&' | '|' if chars.get(i + 1) != Some(&c) => None,
            '&' | '|' => Some((Logical, i + 2)),
            '=' if chars.get(i + 1) != Some(&'=') => None,
            '=' => Some((Logical, i + 2)),
            // `.` が数値の先頭になる場合（`.` の直前が none・`,`・`(`・`[`・論理演算子。L86-100）
            '.' if last.is_none_or(|k| AFTER_PREFIX.contains(&k)) => {
                read_number(i).map(|next| (Literal, next))
            }
            '.' => Some((Dereference, i + 1)),
            '-' | '+' | '0'..='9' => read_number(i).map(|next| (Literal, next)),
            _ => {
                // `ReadKeywordToken` L141-209
                let mut j = i + 1;
                while j < chars.len() && !boundary(chars[j]) {
                    j += 1;
                }
                let word: String = chars[i..j].iter().collect();
                if !is_legal_keyword(&word) {
                    None
                } else if last == Some(Dereference) {
                    Some((PropertyName, j))
                } else if matches!(word.as_str(), "null" | "true" | "false") {
                    Some((Literal, j))
                } else if matches!(word.as_str(), "NaN" | "Infinity") {
                    // L163-183 で Number トークンになる語（runner は `NaN` を Number として受理する）
                    Some((Literal, j))
                } else if chars.get(skip_ws(j)) == Some(&'(') {
                    last_function = Some(word.clone());
                    Some((Function, j))
                } else if !scope.knows_named_value(&word) {
                    // 語彙外の語（`foo` など）は、runner が構文木生成時点で失敗させる
                    // （`ExpressionParser.cs` L136-147 の `UnrecognizedNamedValue`）。短絡して値に
                    // 使われない位置でも式全体が落ちるので、受理せず理由付き未対応にする。
                    return Some(Unverifiable::NamedValue);
                } else {
                    Some((NamedValue, j))
                }
            }
        };
        let (kind, next) = match token {
            Some(pair) => pair,
            // どの branch で落ちたか（`.` の数値 dispatch と `-`・`+`・数字は `ReadNumberToken`）で理由を分ける。
            None => {
                let number_branch = is_number_start(c)
                    || (c == '.' && last.is_none_or(|k| AFTER_PREFIX.contains(&k)));
                return Some(if number_branch {
                    Unverifiable::Number
                } else {
                    Unverifiable::Token
                });
            }
        };
        if !legal(kind, last) {
            return Some(Unverifiable::Token);
        }
        // 括弧・引数の対応（`CreateToken` L412-460）。
        match kind {
            StartGroup | StartIndex | StartParameters => stack.push(Frame {
                kind,
                function: if kind == StartParameters {
                    last_function.clone()
                } else {
                    None
                },
                separators: 0,
            }),
            EndGroup | EndIndex | EndParameters => {
                let expect = match kind {
                    EndGroup => StartGroup,
                    EndIndex => StartIndex,
                    _ => StartParameters,
                };
                if stack.last().map(|frame| frame.kind) != Some(expect) {
                    return Some(Unverifiable::Incomplete);
                }
                let frame = stack.pop().expect("直前で pop 対象を確認している");
                if kind == EndParameters {
                    // 引数数は `ExpressionParser.cs` L316-351 の式（区切り数+1。`f()` は 0）。
                    // 関数名が引けないのは `UnrecognizedFunction`（L114-127）、個数不足・超過は
                    // `TooFewParameters`／`TooManyParameters`（L344-351）。いずれも評価前の失敗。
                    let count = if last == Some(StartParameters) {
                        0
                    } else {
                        frame.separators + 1
                    };
                    match frame.function.as_deref().and_then(function_arity) {
                        None => return Some(Unverifiable::Function),
                        Some((min, max)) if count < min || count > max => {
                            return Some(Unverifiable::Function);
                        }
                        Some(_) => {}
                    }
                }
            }
            // `,` は関数引数の内側だけ（L451-460）
            Separator if stack.last().map(|frame| frame.kind) != Some(StartParameters) => {
                return Some(Unverifiable::Token);
            }
            Separator => {
                if let Some(frame) = stack.last_mut() {
                    frame.separators += 1;
                }
            }
            _ => {}
        }
        last = Some(kind);
        i = next;
    }
    // 開きっぱなしの括弧は、runner はトークン読み切りの後に式として失敗する（ここでは対応する閉じが
    // 無ければ検証できない式に寄せる）。末尾が `.` や論理演算子で止まっている場合も、読むべき次の語が
    // 無いので式として完結しない（`steps.`・`steps &&` など）。
    if !stack.is_empty()
        || matches!(
            last,
            Some(Dereference) | Some(Not) | Some(Logical) | Some(Separator)
        )
    {
        Some(Unverifiable::Incomplete)
    } else {
        None
    }
}

/// `ReadNumberToken` に入る文字（`TryGetNextToken` L104-107: `-`・`+`・数字）。
fn is_number_start(c: char) -> bool {
    c == '-' || c == '+' || c.is_ascii_digit()
}

/// 簡略版（理由が必要ない呼び出し側用）。
pub fn has_unverifiable_expression(expr: &str, scope: Scope) -> bool {
    unverifiable_expression(expr, scope).is_some()
}

/// `Sdk/ExpressionUtility.cs` L193-259 の `ParseNumber` が数値トークンを受理するか（NaN は拒否）。
/// 原本の分岐順をそのまま再現する（11回目指摘2。勝手に近似しない）:
/// 1. `Trim` 後が空 → 0d（L196-202）
/// 2. `Double.TryParse(AllowLeadingSign | AllowDecimalPoint | AllowExponent, InvariantCulture)`（L204-207）
/// 3. `0x[0-9a-fA-F]+`（**接頭辞は小文字 `x` のみ**。`Int32.TryParse(…, AllowHexSpecifier)` は 32ビットを符号として
///    読むので `0xFFFFFFFF`（= -1）まで受理し、`0x100000000` は失敗）（L209-219）
/// 4. `0o[0-9]+`（**接頭辞は小文字 `o` のみ**。`Convert.ToInt32(…, 8)` は `ParseNumbers.StringToInt(…, 8, IsTight)`
///    → `GrabInts` が基数10以外で **uint32 まで読み、(int) へそのまま写す**（「Allow all non-decimal numbers to
///    set the sign bit」）。よって `0o20000000000` = -2147483648、`0o37777777777` = -1 まで受理し、
///    `0o40000000000`（= 2^32）は OverflowException → NaN）（L221-243）
///    （dotnet/runtime v8.0.0 `System/Convert.cs` L2147-2156 → `System/ParseNumbers.cs` L104-203・L273-329。
///    符号付き10進の上限チェック（`ParseNumbers.cs` L192 と L197-199）は `r == 10` のときだけ通るので基数8には効かない）
/// 5. `Infinity` / `-Infinity`（Ordinal 一致）（L245-253）
/// 6. それ以外は NaN
fn runner_parses_number(text: &str) -> bool {
    let s = text.trim();
    if s.is_empty() {
        return true;
    }
    if dot_net_double_form(s) {
        return true;
    }
    if s.starts_with("0x") && s.len() > 2 && s[2..].chars().all(|c| c.is_ascii_hexdigit()) {
        return u32::from_str_radix(&s[2..], 16).is_ok();
    }
    if s.starts_with("0o") && s.len() > 2 && s[2..].chars().all(|c| matches!(c, '0'..='7')) {
        // 基数8は u32 まで読んで (int) に写す（上の4.）。構文は上で `[0-7]+` を確認済みなので、ここで見るのは範囲だけ。
        return u32::from_str_radix(&s[2..], 8).is_ok();
    }
    matches!(s, "Infinity" | "-Infinity")
}

/// .NET の `Double.TryParse(s, AllowLeadingSign | AllowDecimalPoint | AllowExponent, InvariantCulture)`
/// が受理する形だけを受理する（16進・`inf` などの語・千位区切りは受理しない。桁あふれは失敗）。
fn dot_net_double_form(s: &str) -> bool {
    let body = s
        .strip_prefix('+')
        .or_else(|| s.strip_prefix('-'))
        .unwrap_or(s);
    let mantissa = match body.split_once(['e', 'E']) {
        Some((mantissa, exponent)) => {
            let digits = exponent
                .strip_prefix('+')
                .or_else(|| exponent.strip_prefix('-'))
                .unwrap_or(exponent);
            if digits.is_empty() || !digits.chars().all(|c| c.is_ascii_digit()) {
                return false;
            }
            mantissa
        }
        None => body,
    };
    // 仮数部は数字1つ以上・小数点高々1つ・他の文字は無い（`.5` と `5.` は受理、`.` は拒否）。
    let mut digits = 0usize;
    let mut dots = 0usize;
    for c in mantissa.chars() {
        match c {
            '.' => dots += 1,
            '0'..='9' => digits += 1,
            _ => return false,
        }
    }
    digits > 0 && dots <= 1 && s.parse::<f64>().is_ok_and(|value| value.is_finite())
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

/// Artifact名のうち単独のstep出力を固定文字列で囲んだ形．Cacheのキー構文とは独立．
#[derive(Clone, Copy)]
pub(crate) struct ArtifactOutput<'a> {
    pub slot: &'a str,
    before: &'a str,
    after: &'a str,
}

impl<'a> ArtifactOutput<'a> {
    pub fn parse(text: &'a str) -> Option<Self> {
        let text = crate::parser::official_trim(text);
        let i = text.find("${{")?;
        let end = text[i..].find("}}")? + i + 2;
        let slot = &text[i..end];
        step_output_template(slot)?;
        let (before, after) = (&text[..i], &text[end..]);
        if after.contains("${{")
            || [before, after]
                .iter()
                .any(|s| s.contains("__tbv_") || s.contains(char::is_control))
        {
            return None;
        }
        Some(Self {
            slot,
            before,
            after,
        })
    }

    pub fn decorated(self) -> bool {
        !self.before.is_empty() || !self.after.is_empty()
    }

    pub fn render(self, value: &str) -> String {
        crate::parser::official_trim(&format!("{}{value}{}", self.before, self.after)).to_owned()
    }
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

/// 比較用の完全なブランチrefから有限領域に加える名前を取り出す．
/// 空の要素やパターンを含む表記など，この部分集合の外では候補を作らない．
pub(crate) fn branch_ref(value: &str) -> Option<&str> {
    let prefix = "refs/heads/";
    if !value.get(..prefix.len())?.eq_ignore_ascii_case(prefix) {
        return None;
    }
    let name = &value[prefix.len()..];
    (!name.ends_with('.')
        && !name.contains("..")
        && name.split('/').all(|s| {
            !s.is_empty()
                && !s.starts_with('.')
                && !s.ends_with(".lock")
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-.".contains(&b))
        }))
    .then_some(name)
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
                        } else if name == "github.ref"
                            && let Some(branch) = branch_ref(value)
                        {
                            values.insert(branch.to_owned());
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

    /// 検証できない理由が、原本の失敗箇所（`TokenKind.Unexpected`・`ParseNumber` の NaN・
    /// `UnrecognizedFunction`／`TooFewParameters`・閉じない括弧）と対応していることを、
    /// 同じ行の正しい形（受理される）と対にして固定する。
    #[test]
    fn unverifiable_reason_matches_the_runner_failure() {
        for (expr, want, accepted) in [
            ("matrix.[0]", Unverifiable::Token, "matrix['0']"),
            ("0X1", Unverifiable::Number, "0x1"),
            ("0o40000000000", Unverifiable::Number, "0o37777777777"),
            (
                "contains('a')",
                Unverifiable::Function,
                "contains('a', 'b')",
            ),
            (
                "notafunc('a')",
                Unverifiable::Function,
                "endsWith('a', 'b')",
            ),
            ("(matrix.a", Unverifiable::Incomplete, "(matrix.a)"),
            ("matrix.a.", Unverifiable::Incomplete, "matrix.a.b"),
        ] {
            assert_eq!(
                unverifiable_expression(expr, Scope::StepsWith),
                Some(want),
                "{expr}: 理由が原本の失敗箇所と対応していない"
            );
            assert_eq!(
                unverifiable_expression(accepted, Scope::StepsWith),
                None,
                "{accepted}: 正しい形まで検証できないとしている"
            );
        }
    }

    /// 基数8・16進の受理範囲（12回目指摘1）。`Convert.ToInt32(…, 8)` は `ParseNumbers.StringToInt(…, 8, IsTight)`
    /// → `GrabInts` で、基数10以外は **uint32 まで読んで (int) へ写す**（符号ビットを使える）。
    /// 16進の `Int32.TryParse(…, AllowHexSpecifier)` も同じ扱いなので、両側とも u32 の範囲で判定する。
    #[test]
    fn number_literal_range_follows_the_dot_net_base_parsers() {
        for (text, want) in [
            // 基数8: 0o20000000000 = 0x80000000（-2147483648）、0o37777777777 = 0xFFFFFFFF（-1）まで受理
            ("0o1", true),
            ("0o17777777777", true),
            ("0o20000000000", true),
            ("0o37777777777", true),
            ("0o40000000000", false), // 0x100000000 → OverflowException → NaN
            ("0o40000000000000", false),
            // 基数16: 0xFFFFFFFF まで受理、0x100000000 は失敗
            ("0x1", true),
            ("0xFFFFFFFF", true),
            ("0x100000000", false),
            // 接頭辞は大文字を含まない
            ("0O37777777777", false),
            ("0XFFFFFFFF", false),
        ] {
            assert_eq!(
                runner_parses_number(text),
                want,
                "{text}: .NET の基数つき解析と範囲が食い違った"
            );
        }
    }

    /// [`has_unverifiable_expression`] が runner の字句解析と同じ所を語れることを表で固定する。
    ///
    /// 受理側は `CreateToken` の合法表（`LexicalAnalyzer.cs` L327-404）で通る形。拒否側は
    /// `TokenKind.Unexpected` になる形だけで、`matrix. 0` 系は `.` が `Dereference` になったうえで
    /// `Number` が「直前が none・`,`・`(`・`[`・論理演算子」という条件を満たさない（L86-100・L396-409）。
    /// `needs.build-steps.outputs.name` と `github.event. steps` は runner が語れる式なのでここで受理する
    /// （`steps` 参照として拾うのは [`references_steps_context`] 側の独自方針で、意図した過小評価）。
    #[test]
    fn lexical_parity_table() {
        for expr in [
            "matrix.target",
            "matrix['target']",
            "matrix.count > 1.5",
            "github.event.workflow_run.id",
            "needs.build-steps.outputs.name",
            "github.event. steps",
            "format('steps.a', 1)",
            "!cancelled()",
            "'part-a' || 1",
            "true || matrix.a",
            "steps && 'part-a'",
            "matrix.*",
            "(matrix.a)",
            "!matrix.done",
            "NaN",
            "Infinity",
            "-1",
            "0x1f",
            // 11回目指摘2の受理側: `ParseNumber` は小文字接頭辞・32ビット範囲・`Infinity` を認める
            "0x1",
            "0o1",
            "0xFFFFFFFF",
            "0o17777777777",
            // 12回目指摘1の受理側: 基数8は uint32 まで読んで (int) に写す（`ParseNumbers.cs` L273-329 の
            // 「Allow all non-decimal numbers to set the sign bit」。L192 と L197-199 の上限チェックは `r == 10` のときだけ）
            // よって 0o20000000000 = -2147483648、0o37777777777 = -1 は公式が受理する表記
            "0o20000000000",
            "0o37777777777",
            "007",
            "1.5e2",
            "-Infinity",
            // 11回目指摘3の受理側: `ExpressionConstants.cs` L12-18 と `StepsRunner.cs` L77-81 の範囲
            "contains('a', 'b')",
            "join(fromJSON('[]'), ',')",
            "format('{0}', 'a')",
            "startsWith('a', 'b')",
            "endsWith('a', 'a')",
            "hashFiles('src/a.js')",
            "success()",
            // 11回目指摘4の受理側: Unicode の White_Space（U+2028 LINE SEPARATOR）は空白として扱う
            "matrix.a\u{2028}|| 'x'",
            // 12回目以降の残件Bの受理側: `jobs.<job_id>.steps.with` の語彙（docs の Context availability 表）。
            // 実行時の登録は `ExecutionContext.cs` L859-906（`message.ContextData` + `secrets`・`runner`・`job`・
            // `github`・`env`）と `StepsRunner.cs` L84・L90（step スコープの `steps`・`env`）。
            // 語彙の突合は `ExpressionParser.cs` L423 の `StringComparer.OrdinalIgnoreCase`。
            "github.sha",
            "needs.build.outputs.name",
            "strategy.matrix.x",
            "matrix.target",
            "job.status",
            "runner.os",
            "env.MY_VAR",
            "vars.MY_VAR",
            "secrets.GITHUB_TOKEN",
            "steps.put0.outputs.artifact-id",
            "inputs.release",
            "Github.Sha",
            "STEPS.put0.outputs.artifact-id",
            // named value でない語は語彙を見ない: `.` の右は PropertyName（L158-161）、
            // `'('` が続くなら Function、single quote 内は literal
            "matrix.foo.bar",
            "steps.a.outputs.foo",
            "format('foo', 1)",
            "fromJson('{\"foo\": 1}').foo",
        ] {
            assert!(
                !has_unverifiable_expression(expr, Scope::StepsWith),
                "runner が語れる式を弾いた: {expr}"
            );
        }
        for expr in [
            "matrix. 0",
            "matrix .0",
            "matrix['x'].0",
            "steps.0.outputs.artifact-id",
            "steps.put0.outputs.-foo",
            "1-steps",
            "steps.",
            "matrix.a matrix.b",
            "matrix.a ==",
            "'a' 'b'",
            ",",
            "matrix)",
            "(matrix.a",
            "steps[",
            "matrix[1]]",
            "matrix = 1",
            "matrix & matrix",
            "0xzz",
            // 11回目指摘2: 大文字接頭辞（L209・L221 は 'x'・'o' だけ試し、`Double.TryParse` も落ちる）と
            // 範囲超過（`Int32.TryParse(…, AllowHexSpecifier)`／`Convert.ToInt32(…, 8)` が失敗）
            "0X1",
            "0O1",
            "0x100000000",
            "0o40000000000",
            // 11回目指摘3: 既知でない関数名（`UnrecognizedFunction`）と引数数の不足・超過
            // （`TooFewParameters`／`TooManyParameters`。いずれも評価前の失敗）
            "contains()",
            "contains('a')",
            "notafunc('a')",
            "format()",
            "startsWith('a', 'b', 'c')",
            "'part-a' || contains()",
            // 11回目指摘4の拒否側: U+001C INFORMATION SEPARATOR FOUR は Unicode の White_Space でない
            // （Rust の `char::is_whitespace` も false）。空白扱いすると `.` の後の数値として素通りするが、
            // 実際は語の続きとして読み `IsLegalKeyword` に反するので runner も式全体を落とす。
            "matrix.\u{1c}0",
            "contains('a'\u{1c}, 'b')",
            // 12回目以降の残件Bの拒否側: `jobs.<job_id>.steps.with` の語彙に無い named value。
            // runner は構文木を作る段階で `ParseException(UnrecognizedNamedValue)`（`ExpressionParser.cs` L132-147）。
            // 短絡演算子で値に使わない位置でも式全体が失敗するので、`||` の左右どちらでも落とす。
            "foo",
            "foo || 'part-a'",
            "'part-a' || foo",
            "foo && matrix.target",
            "!foo",
            "foo.bar",
            "mysteps.emit.outputs.name",
            // `services` は `job` の下位語（`JobContext.cs` の `this["services"]`）で、トップレベルでは引けない
            "services.web.health",
            // `true`・`false`・`null`・`NaN`・`Infinity` は `Ordinal` 比較（L163-185）。大文字混在は NamedValue になり登録外
            "True",
            "NULL",
            "NAN",
            // 語彙外の語が式の一部として混ざても落ちる（`||` の右端）
            "steps.a.foo || bar",
        ] {
            assert!(
                has_unverifiable_expression(expr, Scope::StepsWith),
                "runner が語れない並びを受理した: {expr}"
            );
        }
    }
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
