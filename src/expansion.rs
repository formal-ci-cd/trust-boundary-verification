//! YAMLの静的matrixと文字列templateを展開し，jobインスタンスを作る．
//! 入力はYAMLの値，出力は有限のmatrix候補であり，実行時の式はここで確定しない．
//! parserがこの候補ごとにJobを作り，compilerが各Jobの実行をSMVへ変換する．
use serde_json::{Map, Value};
use std::collections::BTreeMap;

/// scalarの描画テキストと真偽の出自．文字列化するとYAML Booleanのfalseと
/// クォート付き'false'が同一テキストになるため，偽定性をバインド時点で保持し，
/// 真偽判定はテキストではなくこの旗で行う（runnerのEvaluationResult.IsFalsyに対応）．
#[derive(Debug, Clone)]
pub struct Binding {
    pub text: String,
    /// GitHub式評価で偽になるか．空文字・Boolean false・数値0のみ．
    /// クォートされた'false'や'0'は文字列なので真（ドキュメントのfalsy列挙と同じ）．
    pub falsy: bool,
}

impl Binding {
    pub(crate) fn string(text: impl Into<String>) -> Self {
        let text = text.into();
        let falsy = text.is_empty();
        Self { text, falsy }
    }
}

/// null描画とmatrix欠損scalarが共有する静的な空binding（空文字は偽）．
static EMPTY_BINDING: Binding = Binding {
    text: String::new(),
    falsy: true,
};

/// 束縛値のJSON表現は従来どおり素の文字列とし，step envの後段を変えない．
impl serde::Serialize for Binding {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.serialize_str(&self.text)
    }
}

impl PartialEq<str> for Binding {
    fn eq(&self, other: &str) -> bool {
        self.text == other
    }
}
impl PartialEq<&str> for Binding {
    fn eq(&self, other: &&str) -> bool {
        self.text == *other
    }
}

pub type Bindings = BTreeMap<String, Binding>;

/// YAML scalarをテキストと偽定性へ描画する．配列やmappingを空文字へ潰すと
/// 条件を失うため拒否する．nullはGitHubのConvertToStringと同じく空文字．
fn binding(value: &Value) -> Result<Binding, String> {
    Ok(match value {
        Value::String(s) => Binding::string(s.clone()),
        Value::Bool(b) => Binding {
            text: b.to_string(),
            falsy: !*b,
        },
        Value::Number(n) => {
            let text = n.to_string();
            let falsy = n.as_f64().is_some_and(|v| v == 0.0);
            Binding { text, falsy }
        }
        Value::Null => Binding::string(String::new()),
        _ => {
            return Err(
                "matrix/envには文字列・数値・Boolean・nullのscalarを指定してください".into(),
            );
        }
    })
}

/// matrixの直積，exclude，includeを適用する．上限を超えた候補は切り捨てない．
pub fn matrix(value: &Value) -> Result<Vec<Bindings>, String> {
    matrix_with_limit(value, Some(crate::ir::DEFAULT_JOB_LIMIT))
}

/// job数の制限を解除した場合は，静的matrixも全候補を保持して展開する．
pub fn matrix_with_limit(value: &Value, limit: Option<usize>) -> Result<Vec<Bindings>, String> {
    matrix_rows(value, limit)?
        .iter()
        .map(matrix_bindings)
        .collect()
}

/// 型の区別が必要なjob式は，文字列描画の前に同じ展開行を読む．
pub(crate) fn matrix_rows(
    value: &Value,
    limit: Option<usize>,
) -> Result<Vec<Map<String, Value>>, String> {
    // matrixがないjobも，空の割当てを持つ1つのjobとして後段へ渡す．
    if value.is_null() {
        return Ok(vec![Map::new()]);
    }
    let map = value
        .as_object()
        .ok_or("matrixは静的mappingのみ対応します")?;
    let mut originals = vec![Map::new()];
    let mut axes = Vec::new();
    for (key, values) in map {
        if key == "include" || key == "exclude" {
            continue;
        }
        axes.push(key.clone());
        let values = values.as_array().ok_or("matrixの各軸には配列が必要です")?;
        // 例：osが2候補，versionが3候補なら，このループを経て6つの割当てになる．
        let mut expanded = Vec::new();
        for current in &originals {
            for value in values {
                let mut candidate = current.clone();
                candidate.insert(key.clone(), value.clone());
                expanded.push(candidate);
                if let Some(limit) = limit.filter(|limit| expanded.len() > *limit) {
                    return Err(format!("matrix候補数{limit}の上限を超えました"));
                }
            }
        }
        originals = expanded;
    }
    // includeだけのmatrixでは，空のjobを勝手に1つ追加しない．
    if axes.is_empty() && map.contains_key("include") {
        originals.clear();
    }
    let entries = |key: &str| -> Result<Vec<Map<String, Value>>, String> {
        match map.get(key) {
            None => Ok(vec![]),
            Some(v) => v
                .as_array()
                .ok_or(format!("matrix.{key}には配列が必要です"))?
                .iter()
                .map(|entry| {
                    entry
                        .as_object()
                        .cloned()
                        .ok_or("include/excludeの要素はmappingが必要です".into())
                })
                .collect(),
        }
    };
    let excluded = entries("exclude")?;
    // excludeは指定された全キーが一致する候補だけを取り除く．
    originals.retain(|candidate| {
        !excluded
            .iter()
            .any(|e| e.iter().all(|(k, v)| candidate.get(k) == Some(v)))
    });
    let mut result = originals.clone();
    for extra in entries("include")? {
        let mut matched = false;
        // 追加された候補へ次のincludeを再適用せず，元の直積から残った候補だけを調べる．
        for (index, original) in originals.iter().enumerate() {
            let compatible = extra
                .iter()
                .all(|(k, v)| !axes.contains(k) || original.get(k) == Some(v));
            if compatible {
                result[index].extend(extra.clone());
                matched = true;
            }
        }
        // 元の軸を上書きするincludeは，新しい独立したjobとして追加する．
        if !matched {
            result.push(extra);
        }
        if let Some(limit) = limit.filter(|limit| result.len() > *limit) {
            return Err(format!("matrix候補数{limit}の上限を超えました"));
        }
    }
    if result.is_empty() {
        return Err("matrix展開後の候補が空です".into());
    }
    Ok(result)
}

pub(crate) fn matrix_bindings(row: &Map<String, Value>) -> Result<Bindings, String> {
    let mut bindings = Bindings::new();
    flatten_matrix(row, "", &mut bindings)?;
    Ok(bindings)
}

fn flatten_matrix(
    values: &Map<String, Value>,
    prefix: &str,
    bindings: &mut Bindings,
) -> Result<(), String> {
    // include/excludeの照合を済ませた後で，参照先のscalarをドット区切りのキーへ展開する．
    for (key, value) in values {
        if key.contains(['[', ']']) {
            return Err(format!("matrixの添字と衝突するキーは未対応: {prefix}{key}"));
        }
        if key.contains('.') {
            return Err(format!(
                "matrixのキーにドットを含む場合は未対応: {prefix}{key}"
            ));
        }
        let name = format!("{prefix}{key}");
        if let Some(object) = value.as_object() {
            if object.is_empty() {
                return Err(format!("空のmatrixオブジェクトは未対応: {name}"));
            }
            flatten_matrix(object, &format!("{name}."), bindings)?;
        } else if let Some(items) = value.as_array() {
            // 軸の各候補がタプルのとき，組を崩さず定数添字の参照だけを束縛する．
            if items.is_empty() {
                return Err(format!("空のmatrix配列候補は未対応: {name}"));
            }
            for (i, item) in items.iter().enumerate() {
                bindings.insert(format!("{name}[{i}]"), binding(item)?);
            }
        } else {
            bindings.insert(name, binding(value)?);
        }
    }
    Ok(())
}

/// 解決・描画が済んだ束縛を，素の文字列map（IR後段が期待する形）へ落とす．
pub fn texts(bindings: Bindings) -> BTreeMap<String, String> {
    bindings.into_iter().map(|(k, b)| (k, b.text)).collect()
}

/// 確定済みのmatrix/envだけをtemplateへ埋め込む．未知の式はそのまま残す．
pub fn template(raw: &str, bindings: &Bindings) -> String {
    render_template(raw, |key| bindings.get(key).map(|b| b.text.as_str()))
}

pub(crate) fn cache_key_template(
    raw: &str,
    bindings: &Bindings,
    matrix: Option<&Bindings>,
) -> String {
    render_template(raw, |key| {
        if let Some(value) = bindings.get(key) {
            return Some(value.text.as_str());
        }
        let matrix = matrix?;
        let (context, field) = key.split_once('.')?;
        if !context.eq_ignore_ascii_case("matrix")
            || !field.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
            || !field
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
        {
            return None;
        }
        if let Some((_, value)) = matrix
            .iter()
            .find(|(name, _)| name.eq_ignore_ascii_case(field))
        {
            return Some(value.text.as_str());
        }
        // オブジェクト自体への参照は空にせず，静的matrixに存在しない単純な属性だけ空へ展開する．
        (!matrix.keys().any(|name| {
            name.split_once(['.', '['])
                .is_some_and(|(root, _)| root.eq_ignore_ascii_case(field))
        }))
        .then_some("")
    })
}

/// Artifact・Cacheのname selectorを解決する．単独参照はcache_key_templateと同じ規則で，
/// さらにmatrix/envのscalarだけで決まる && ・ || ・ ! の式を短絡評価する．
/// 未解決要素が残る式は空にせずそのまま残し，後段のdynamic-selector診断へ渡す。
pub(crate) fn selector_text(raw: &str, bindings: &Bindings, matrix: Option<&Bindings>) -> String {
    let mut output = String::new();
    let mut rest = raw;
    while let Some(start) = rest.find("${{") {
        output.push_str(&rest[..start]);
        let Some(end) = expression_end(rest, start + 3) else {
            output.push_str(&rest[start..]);
            return output;
        };
        let span = &rest[start..end + 2];
        let key = rest[start + 3..end].trim();
        let resolved = if key.contains(|c: char| ['&', '|', '!', '\'', '=', '(', ')'].contains(&c))
        {
            selector_expression(key, bindings, matrix)
        } else if key.eq_ignore_ascii_case("true") || key.eq_ignore_ascii_case("false") {
            let value = key.eq_ignore_ascii_case("true");
            Some(Binding {
                text: value.to_string(),
                falsy: !value,
            })
        } else if key.eq_ignore_ascii_case("null") {
            Some(EMPTY_BINDING.clone())
        } else {
            selector_reference(key, bindings, matrix).cloned()
        };
        // 解決できない参照は原文ままとし，判定不能を空文字で黙殺しない．
        // 解決値に含まれる ${{ はGitHubはデータとして扱い再展開しないため，原文を残す．
        let piece = match &resolved {
            Some(binding) if !binding.text.contains("${{") => binding.text.as_str(),
            _ => span,
        };
        output.push_str(piece);
        rest = &rest[end + 2..];
    }
    output.push_str(rest);
    output
}

static EMPTY_MATRIX: Bindings = BTreeMap::new();

fn selector_reference<'a>(
    key: &str,
    bindings: &'a Bindings,
    matrix: Option<&'a Bindings>,
) -> Option<&'a Binding> {
    if let Some(value) = bindings.get(key) {
        return Some(value);
    }
    let (context, field) = key.split_once('.')?;
    if !context.eq_ignore_ascii_case("matrix") {
        return None;
    }
    // matrixのないjobでもmatrix.<欠損scalar>はGitHubの描画どおり空文字になる．
    let matrix = matrix.unwrap_or(&EMPTY_MATRIX);
    // 大小文字を区別しない完全一致．object軸のdotted field（build.os）も含む．
    if let Some((_, value)) = matrix
        .iter()
        .find(|(name, _)| name.eq_ignore_ascii_case(field))
    {
        return Some(value);
    }
    // 単純identifierで，かつobject派生を持たない欠損scalarだけ空へ展開する（cache keyと同じ規則）．
    let simple = field.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
        && field
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-');
    let object_descendant = matrix.keys().any(|name| {
        name.split_once(['.', '['])
            .is_some_and(|(root, _)| root.eq_ignore_ascii_case(field))
    });
    (!object_descendant && simple).then_some(&EMPTY_BINDING)
}

/// matrix/envのscalarとliteralだけで決まる式の値を文字列で返す．
/// ==などの未対応要素や解決不能参照はNoneとし，診断を残す．
pub(crate) fn selector_expression(
    key: &str,
    bindings: &Bindings,
    matrix: Option<&Bindings>,
) -> Option<Binding> {
    use crate::expression::{Expr, parse};
    fn eval(expr: &Expr, bindings: &Bindings, matrix: Option<&Bindings>) -> Option<Binding> {
        match expr {
            // リテラル文字列は文字列としての偽定性（空のみ偽）を持つ．'0'や'false'は真．
            Expr::Text(text) => Some(Binding::string(text.clone())),
            Expr::Bool(value) => Some(Binding {
                text: value.to_string(),
                falsy: !*value,
            }),
            Expr::Reference(name) => selector_reference(name, bindings, matrix).cloned(),
            Expr::Not(inner) => {
                let value = eval(inner, bindings, matrix)?;
                Some(Binding {
                    text: (!value.falsy).to_string(),
                    falsy: value.falsy,
                })
            }
            // && と || はbooleanを作らず，最初の偽（または真）のoperandそのものを返す．
            // runnerのAnd/Or実装と同じ．
            Expr::And(left, right) => {
                let value = eval(left, bindings, matrix)?;
                if value.falsy {
                    Some(value)
                } else {
                    eval(right, bindings, matrix)
                }
            }
            Expr::Or(left, right) => {
                let value = eval(left, bindings, matrix)?;
                if value.falsy {
                    eval(right, bindings, matrix)
                } else {
                    Some(value)
                }
            }
            _ => None,
        }
    }
    eval(&parse(key), bindings, matrix)
}

/// 式の引用符を保ったまま参照を書き換える．展開後の入力値を新しい式として走査し直さない．
pub(crate) fn rewrite_expressions(raw: &str, rewrite: impl Fn(&str) -> String) -> String {
    let mut output = String::new();
    let mut rest = raw;
    while let Some(start) = rest.find("${{") {
        output.push_str(&rest[..start]);
        let Some(end) = expression_end(rest, start + 3) else {
            output.push_str(&rest[start..]);
            return output;
        };
        output.push_str("${{");
        output.push_str(&rewrite(&rest[start + 3..end]));
        output.push_str("}}");
        rest = &rest[end + 2..];
    }
    output.push_str(rest);
    output
}

/// `${{ ... }}` の中身を出現順に返す。閉じ位置は runner の TemplateReader と同じ規則を使う。
pub(crate) fn expressions(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut rest = text;
    while let Some(start) = rest.find("${{") {
        let Some(end) = expression_end(rest, start + 3) else {
            out.push(rest[start + 3..].trim().to_owned());
            return out;
        };
        out.push(rest[start + 3..end].trim().to_owned());
        rest = &rest[end + 2..];
    }
    out
}

pub(crate) fn render_template<'a>(raw: &str, resolve: impl Fn(&str) -> Option<&'a str>) -> String {
    let mut output = String::new();
    let mut rest = raw;
    while let Some(start) = rest.find("${{") {
        output.push_str(&rest[..start]);
        let Some(end) = expression_end(rest, start + 3) else {
            output.push_str(&rest[start..]);
            return output;
        };
        let key = rest[start + 3..end].trim();
        // 値が分からない場合に空文字へ置換せず，後段の診断へ到達させる．
        // 置換値内の ${{ は展開済みテキストであり再評価しない（二重展開の防止）．
        output.push_str(match resolve(key) {
            Some(value) if !value.contains("${{") => value,
            _ => &rest[start..end + 2],
        });
        rest = &rest[end + 2..];
    }
    output.push_str(rest);
    output
}

/// 開始位置から式を閉じる `}}` の位置を，引用符の中に踏み込まずに探す．
/// runnerのTemplateReaderと同じく `'` でinStringをトグルし（`''` はエスケープ），
/// 文字列内の `}}` は終端と見なさない．閉じなければ None（呼び出し側は原文保持）．
pub(crate) fn expression_end(text: &str, from: usize) -> Option<usize> {
    let mut in_string = false;
    let mut chars = text[from..].char_indices().peekable();
    while let Some((offset, c)) = chars.next() {
        match c {
            '\'' => {
                if in_string && chars.peek().is_some_and(|(_, next)| *next == '\'') {
                    chars.next();
                } else {
                    in_string = !in_string;
                }
            }
            '}' if !in_string && chars.peek().is_some_and(|(_, next)| *next == '}') => {
                return Some(from + offset);
            }
            _ => {}
        }
    }
    None
}

/// 文字列を再帰的に展開する．mappingのキーは識別子なので書き換えない．
pub fn value(raw: &Value, bindings: &Bindings) -> Value {
    match raw {
        Value::String(s) => Value::String(template(s, bindings)),
        Value::Array(a) => Value::Array(a.iter().map(|v| value(v, bindings)).collect()),
        Value::Object(m) => Value::Object(
            m.iter()
                .map(|(k, v)| (k.clone(), value(v, bindings)))
                .collect(),
        ),
        other => other.clone(),
    }
}

/// runs-onだけで，既知matrix値と文字列の既定ラベルを選ぶ式を扱う．
pub fn matrix_runner(raw: &Value, matrix: &Bindings) -> Value {
    use crate::expression::{Expr, parse};
    let Some(text) = raw.as_str().filter(|s| s.trim_start().starts_with("${{")) else {
        return raw.clone();
    };
    if let Expr::Or(left, right) = parse(text) {
        if let (Expr::Reference(reference), Expr::Text(fallback)) = (*left, *right) {
            if let Some(key) = reference.strip_prefix("matrix.") {
                if let Some(label) = matrix.get(key) {
                    if label.text.is_empty() {
                        return Value::String(fallback);
                    }
                    if ["ubuntu-", "windows-", "macos-"]
                        .iter()
                        .any(|prefix| label.text.starts_with(prefix))
                    {
                        return Value::String(label.text.clone());
                    }
                } else if let Some((parent, _)) = key.rsplit_once('.') {
                    // 親objectを確認してから，存在しない子だけをnullとして扱う．
                    let parent = format!("{parent}.");
                    let descendants = format!("{key}.");
                    if matrix.keys().any(|k| k.starts_with(&parent))
                        && !matrix.keys().any(|k| k.starts_with(&descendants))
                    {
                        return Value::String(fallback);
                    }
                }
            }
        }
    }
    raw.clone()
}

/// workflow→job→stepの順でenvを重ねるためのmappingを読む．
pub fn environment(value: &Value) -> Result<Bindings, String> {
    if value.is_null() {
        return Ok(Bindings::new());
    }
    value
        .as_object()
        .ok_or("envにはmappingが必要です")?
        .iter()
        .map(|(k, v)| Ok((k.clone(), binding(v)?)))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn include_does_not_extend_previously_added_combinations() {
        let result=matrix(&json!({"fruit":["apple","pear"],"animal":["cat","dog"],"include":[{"color":"green"},{"color":"pink","animal":"cat"},{"fruit":"apple","shape":"circle"},{"fruit":"banana"},{"fruit":"banana","animal":"cat"}]})).unwrap();
        assert_eq!(result.len(), 6);
        assert_eq!(result[0]["color"], "pink");
        assert_eq!(result[4].len(), 1);
    }
    #[test]
    fn exclusions_and_bound_are_explicit() {
        assert_eq!(
            matrix(&json!({"os":["linux","windows"],"exclude":[{"os":"windows"}]}))
                .unwrap()
                .len(),
            1
        );
        assert!(matrix(&json!({"n":(0..33).collect::<Vec<_>>()})).is_err());
    }

    #[test]
    fn object_axes_preserve_whole_values_during_include_and_exclude() {
        let result = matrix(&json!({
            "build": [{"os":"linux","debug":true},{"os":"windows","debug":false}],
            "exclude": [{"build":{"os":"windows","debug":false}}],
            "include": [
                {"build":{"os":"linux","debug":true},"name":"original"},
                {"build":{"os":"linux","debug":"true"},"name":"additional"}
            ]
        }))
        .unwrap();
        assert_eq!(result.len(), 2);
        assert_eq!(result[0]["build.os"], "linux");
        assert_eq!(result[0]["name"], "original");
        assert_eq!(result[1]["name"], "additional");
    }

    fn gpu_matrix(enable_gpu: bool) -> Bindings {
        let mut m = Bindings::new();
        m.insert(
            "targetPlatform".into(),
            Binding::string("StandaloneWindows64"),
        );
        m.insert(
            "enableGpu".into(),
            Binding {
                text: enable_gpu.to_string(),
                falsy: !enable_gpu,
            },
        );
        m
    }

    #[test]
    fn selector_text_resolves_matrix_and_conditions_like_github() {
        let m = gpu_matrix(true);
        let raw = "Build ${{ matrix.targetPlatform }}${{ matrix.enableGpu && ' With GPU' || '' }}${{ matrix.buildProfile && '  With Profile' || '' }}";
        assert_eq!(
            selector_text(raw, &Bindings::new(), Some(&m)),
            "Build StandaloneWindows64 With GPU"
        );
        // enableGpu=false（YAML bool）は偽でGPU文言が消える．
        let m = gpu_matrix(false);
        assert_eq!(
            selector_text(raw, &Bindings::new(), Some(&m)),
            "Build StandaloneWindows64"
        );
        // 演算の途中にあるobject派生のない欠損scalarは空へ展開し，後段の||を選ぶ．
        assert_eq!(
            selector_text(
                "${{ matrix.absent && 'A' || 'B' }}",
                &Bindings::new(),
                Some(&m)
            ),
            "B"
        );
    }

    #[test]
    fn selector_text_keeps_unresolvable_expressions_verbatim() {
        let m = gpu_matrix(true);
        // step outputとgithub contextは解決せず原文のまま（後段が診断する）．
        for raw in [
            "x${{ steps.a.outputs.b && ' Y' || '' }}",
            "x${{ github.event_name == 'push' && ' Y' || '' }}",
            "x${{ matrix.obj.field && ' Y' || '' }}",
        ] {
            assert_eq!(selector_text(raw, &Bindings::new(), Some(&m)), raw);
        }
        // object配下のfieldが存在する場合はmatrix値で解決する．
        let mut obj = Bindings::new();
        obj.insert("build.os".into(), Binding::string("linux"));
        assert_eq!(
            selector_text(
                "${{ matrix.build.os && ' L' || '' }}",
                &Bindings::new(),
                Some(&obj)
            ),
            " L"
        );
    }

    #[test]
    fn selector_text_resolves_bare_absent_matrix_field_empty() {
        let m = gpu_matrix(true);
        assert_eq!(
            selector_text("n-${{ matrix.absent }}", &Bindings::new(), Some(&m)),
            "n-"
        );
    }

    #[test]
    fn quoted_falsy_looking_strings_stay_truthy_like_github() {
        let mut m = Bindings::new();
        // クォート付きYAML scalarは文字列なので 'false' も '0' も真（runnerのIsFalsy）．
        m.insert("q".into(), Binding::string("false"));
        m.insert("z".into(), Binding::string("0"));
        // YAMLのBoolean falseと数値0だけが偽．
        m.insert(
            "flag".into(),
            Binding {
                text: "false".into(),
                falsy: true,
            },
        );
        m.insert(
            "n".into(),
            Binding {
                text: "0".into(),
                falsy: true,
            },
        );
        let cases = [
            ("a${{ matrix.q && 'Y' || 'N' }}", "aY"),
            ("a${{ matrix.z && 'Y' || 'N' }}", "aY"),
            ("a${{ matrix.flag && 'Y' || 'N' }}", "aN"),
            ("a${{ matrix.n && 'Y' || 'N' }}", "aN"),
            // && はtruthyなoperandそのものを返すので '0' が名前に残る．
            ("${{ matrix.q && '0' || 'z' }}", "0"),
            ("${{ matrix.flag && '0' || 'z' }}", "z"),
        ];
        for (raw, want) in cases {
            assert_eq!(
                selector_text(raw, &Bindings::new(), Some(&m)),
                want,
                "{raw}"
            );
        }
    }

    #[test]
    fn bound_values_are_never_rescanned() {
        // 値の中の ${{ はGitHubではデータであり二段展開しない．
        let mut m = Bindings::new();
        m.insert("x".into(), Binding::string("${{ matrix.y }}"));
        m.insert("y".into(), Binding::string("Z"));
        assert_eq!(
            selector_text("n${{ matrix.x }}", &Bindings::new(), Some(&m)),
            "n${{ matrix.x }}"
        );
        let mut bindings = Bindings::new();
        bindings.insert("x".into(), Binding::string("${{ y }}"));
        assert_eq!(template("n${{ x }}", &bindings), "n${{ x }}");
    }

    #[test]
    fn quote_delimits_the_expression_end() {
        // 文字列内の }} で式を閉じない（runnerのTemplateReader準拠）．
        let mut m = Bindings::new();
        m.insert(
            "off".into(),
            Binding {
                text: "false".into(),
                falsy: true,
            },
        );
        assert_eq!(
            selector_text(
                "a${{ matrix.off && '}}' || 'A' }}",
                &Bindings::new(),
                Some(&m)
            ),
            "aA"
        );
    }

    #[test]
    fn bare_literals_and_matrix_without_binding_render_like_github() {
        assert_eq!(
            selector_text(
                "${{ true }}|${{ false }}|${{ null }}",
                &Bindings::new(),
                None
            ),
            "true|false|"
        );
        // matrixのないjobでも欠損scalar参照は空文字に描画される．
        assert_eq!(
            selector_text("k${{ matrix.absent }}", &Bindings::new(), None),
            "k"
        );
        // 大小のみ異なるキーはGitHubでは同一変数扱い．検証器は先頭を選ぶ（決定性）．
        let mut m = Bindings::new();
        m.insert("Foo".into(), Binding::string("A"));
        m.insert("foo".into(), Binding::string("B"));
        assert_eq!(
            selector_text("${{ matrix.FOO }}", &Bindings::new(), Some(&m)),
            "A"
        );
    }
}
