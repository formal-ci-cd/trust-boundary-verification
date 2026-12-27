//! jobの失敗許容とCompositeの内部条件で，指定された固定値だけを読む式を評価する．
//! 一般のif式と違い，不明な枝や空の式を許容せず，SMV側の結果は先取りしない．
use crate::{expansion::expression_end, expression::is_legal_keyword};
use serde_json::{Map, Value};

type Row = Map<String, Value>;

pub(super) fn resolve(policy: Option<&Value>, row: &Row) -> Option<bool> {
    let raw = match policy {
        None => return Some(false),
        Some(Value::Bool(b)) => return Some(*b),
        Some(Value::String(s)) => s,
        _ => return None,
    };
    let boolean = |s: &str| s.to_ascii_lowercase().parse::<bool>().ok();
    if let Some(value) = boolean(raw) {
        return Some(value);
    }
    let raw = raw.trim();
    if !raw.starts_with("${{") || expression_end(raw, 3)? != raw.len() - 2 {
        return None;
    }
    let body = raw[3..raw.len() - 2].trim();
    let mut parser = Policy {
        rest: body,
        scope: Scope::Matrix(row),
    };
    let value = parser.expr(0, 0)?;
    if !parser.rest.is_empty() {
        return None;
    }
    match value {
        Value::Bool(b) => Some(b),
        // 従来の直接参照 ${{ matrix.soft }} での 'true' / 'false' だけを維持．
        Value::String(s) if body.starts_with("matrix.") && body.chars().all(word_char) => {
            boolean(&s)
        }
        _ => None,
    }
}

fn word_char(c: char) -> bool {
    c.is_ascii_alphanumeric() || "_-.[]".contains(c)
}

// 浮動小数点への丸め，非JSON表記との相違を持ち込まない範囲．
fn integer(s: &str) -> Option<i64> {
    let digits = s.strip_prefix('-').unwrap_or(s);
    if !digits.bytes().all(|b| b.is_ascii_digit()) || (digits.len() > 1 && digits.starts_with('0'))
    {
        return None;
    }
    s.parse::<i64>()
        .ok()
        .filter(|n| n.unsigned_abs() < (1 << 53))
}

fn truthy(v: &Value) -> bool {
    match v {
        Value::String(s) => !s.is_empty(),
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_i64() != Some(0),
        _ => false,
    }
}

fn equal(a: &Value, b: &Value) -> Option<bool> {
    if let (Value::String(s), Value::String(t)) = (a, b) {
        return (s.is_ascii() && t.is_ascii()).then(|| s.eq_ignore_ascii_case(t));
    }
    // 異型どうしは文字列化しない．明らかな非数値語はNaN相当，曖昧な表記は拒否する．
    if let Some(s) = a.as_str().or_else(|| b.as_str())
        && !s.is_empty()
        && s.bytes().all(|c| c.is_ascii_alphabetic())
        && !s.eq_ignore_ascii_case("infinity")
    {
        return Some(false);
    }
    let number = |v: &Value| match v {
        Value::Null => Some(0),
        Value::Bool(b) => Some(i64::from(*b)),
        Value::Number(n) => n.as_i64(),
        Value::String(s) if s.is_empty() => Some(0),
        Value::String(s) => integer(s),
        _ => None,
    };
    Some(number(a)? == number(b)?)
}

fn as_text(v: Value) -> Option<String> {
    match v {
        Value::String(s) if s.is_ascii() => Some(s.to_ascii_lowercase()),
        Value::Null => Some(String::new()),
        Value::Bool(_) | Value::Number(_) => Some(v.to_string()),
        _ => None,
    }
}

// Compositeの入力はすべて文字列．空でない 'false' や '0' も条件単独なら真．
// runnerの暗黙のsuccess()は展開後の通常stepの起動条件が処理する．
pub(super) fn input_guard(raw: &str, inputs: &crate::expansion::Bindings) -> Option<bool> {
    let mut body = raw.trim();
    if body.starts_with("${{") {
        if expression_end(body, 3)? != body.len() - 2 {
            return None;
        }
        body = body[3..body.len() - 2].trim();
    }
    if body.is_empty() || body.len() > 1024 || body.contains("${{") {
        return None;
    }
    let mut parser = Policy {
        rest: body,
        scope: Scope::Inputs(inputs),
    };
    let result = parser.expr(0, 0)?;
    parser.rest.is_empty().then(|| truthy(&result))
}

#[derive(Clone, Copy)]
enum Scope<'a> {
    Matrix(&'a Row),
    Inputs(&'a crate::expansion::Bindings),
}

struct Policy<'a> {
    rest: &'a str,
    scope: Scope<'a>,
}

impl Policy<'_> {
    fn take(&mut self, prefix: &str) -> bool {
        if let Some(rest) = self.rest.strip_prefix(prefix) {
            self.rest = rest.trim_start();
            return true;
        }
        false
    }

    fn expr(&mut self, min: u8, depth: u8) -> Option<Value> {
        if depth >= 32 {
            return None;
        }
        let mut left = self.primary(depth + 1)?;
        while let Some((op, precedence)) = [("||", 1), ("&&", 2), ("==", 3), ("!=", 3)]
            .into_iter()
            .find(|(op, p)| *p >= min && self.take(op))
        {
            // 未選択の右辺にも同じ文法・対応範囲を課す．&& と || は選んだ値を返す．
            let right = self.expr(precedence + 1, depth + 1)?;
            left = match op {
                "||" if truthy(&left) => left,
                "&&" if !truthy(&left) => left,
                "||" | "&&" => right,
                _ => Value::Bool(equal(&left, &right)? == (op == "==")),
            };
        }
        Some(left)
    }

    fn primary(&mut self, depth: u8) -> Option<Value> {
        if self.take("!") {
            return Some(Value::Bool(!truthy(&self.expr(4, depth)?)));
        }
        if self.take("(") {
            let value = self.expr(0, depth)?;
            return self.take(")").then_some(value);
        }
        if let Some(mut quoted) = self.rest.strip_prefix('\'') {
            let mut s = String::new();
            loop {
                let (part, rest) = quoted.split_once('\'')?;
                s.push_str(part);
                if let Some(next) = rest.strip_prefix('\'') {
                    s.push('\'');
                    quoted = next;
                } else {
                    self.rest = rest.trim_start();
                    return Some(Value::String(s));
                }
            }
        }
        let end = self.rest.find(|c| !word_char(c)).unwrap_or(self.rest.len());
        let word = &self.rest[..end];
        self.rest = self.rest[end..].trim_start();
        match word.to_ascii_lowercase().as_str() {
            "true" => Some(Value::Bool(true)),
            "false" => Some(Value::Bool(false)),
            "null" => Some(Value::Null),
            "contains" if self.take("(") => {
                let haystack = as_text(self.expr(0, depth)?)?;
                self.take(",").then_some(())?;
                let needle = as_text(self.expr(0, depth)?)?;
                self.take(")")
                    .then(|| Value::Bool(haystack.contains(&needle)))
            }
            name if name.starts_with("matrix.") => {
                let Scope::Matrix(row) = self.scope else {
                    return None;
                };
                Self::reference(row, &name[7..])
            }
            name if name.starts_with("inputs.") && is_legal_keyword(&name[7..]) => {
                let Scope::Inputs(values) = self.scope else {
                    return None;
                };
                Some(Value::String(values.get(name)?.text.clone()))
            }
            _ => integer(word).map(Value::from),
        }
    }

    fn reference(row: &Row, path: &str) -> Option<Value> {
        // expansion::flatten_matrix と同じくタプル軸の末尾の定数添字だけを許可する．
        let (path, index) = match path.split_once('[') {
            Some((base, suffix)) => {
                let digits = suffix.strip_suffix(']')?;
                if digits.starts_with('-') {
                    return None;
                }
                (base, Some(usize::try_from(integer(digits)?).ok()?))
            }
            None => (path, None),
        };
        let mut object = row;
        let mut fields = path.split('.').peekable();
        loop {
            let field = fields.next().filter(|s| is_legal_keyword(s))?;
            let mut matches = object.iter().filter(|(k, _)| k.eq_ignore_ascii_case(field));
            let Some((_, value)) = matches.next() else {
                // 固定された行の末端キーだけが欠ける場合は空文字．matrixなしの
                // 空行，未解決の親，配列添字，動的キーにはこの規則を適用しない．
                return (!row.is_empty()
                    && fields.peek().is_none()
                    && index.is_none()
                    && !object.keys().any(|k| k.contains("${{")))
                .then(|| Value::String(String::new()));
            };
            if matches.next().is_some() {
                return None;
            }
            if fields.peek().is_none() {
                let value = match index {
                    Some(i) => value.as_array()?.get(i)?,
                    None => value,
                };
                return match value {
                    Value::Bool(_) | Value::Null => Some(value.clone()),
                    Value::String(s) if !s.contains("${{") => Some(value.clone()),
                    Value::Number(n) => integer(&n.to_string()).map(Value::from),
                    _ => None,
                };
            }
            object = value.as_object()?;
        }
    }
}
