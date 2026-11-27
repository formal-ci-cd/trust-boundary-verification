//! YAMLの静的matrixと文字列templateを展開し，jobインスタンスを作る．
//! 入力はYAMLの値，出力は有限のmatrix候補であり，実行時の式はここで確定しない．
//! parserがこの候補ごとにJobを作り，compilerが各Jobの実行をSMVへ変換する．
use serde_json::{Map, Value};
use std::collections::BTreeMap;

pub type Bindings = BTreeMap<String, String>;

/// scalarだけを文字列化する．配列やmappingを空文字へ潰すと条件を失うため拒否する．
pub fn scalar(value: &Value) -> Result<String, String> {
    match value {
        Value::String(s) => Ok(s.clone()),
        Value::Bool(b) => Ok(b.to_string()),
        Value::Number(n) => Ok(n.to_string()),
        _ => Err("matrix/envには文字列・数値・Booleanのscalarを指定してください".into()),
    }
}

/// matrixの直積，exclude，includeを適用する．上限を超えた候補は切り捨てない．
pub fn matrix(value: &Value) -> Result<Vec<Bindings>, String> {
    // matrixがないjobも，空の割当てを持つ1つのjobとして後段へ渡す．
    if value.is_null() {
        return Ok(vec![Bindings::new()]);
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
                if expanded.len() > 32 {
                    return Err("matrix候補数32の上限を超えました".into());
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
        if result.len() > 32 {
            return Err("matrix候補数32の上限を超えました".into());
        }
    }
    if result.is_empty() {
        return Err("matrix展開後の候補が空です".into());
    }
    result
        .iter()
        .map(|candidate| {
            let mut bindings = Bindings::new();
            matrix_bindings(candidate, "", &mut bindings)?;
            Ok(bindings)
        })
        .collect()
}

fn matrix_bindings(
    values: &Map<String, Value>,
    prefix: &str,
    bindings: &mut Bindings,
) -> Result<(), String> {
    // include/excludeの照合を済ませた後で，参照先のscalarをドット区切りのキーへ展開する．
    for (key, value) in values {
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
            matrix_bindings(object, &format!("{name}."), bindings)?;
        } else {
            bindings.insert(name, scalar(value)?);
        }
    }
    Ok(())
}

/// 確定済みのmatrix/envだけをtemplateへ埋め込む．未知の式はそのまま残す．
pub fn template(raw: &str, bindings: &Bindings) -> String {
    render_template(raw, |key| bindings.get(key).map(String::as_str))
}

pub(crate) fn cache_key_template(
    raw: &str,
    bindings: &Bindings,
    matrix: Option<&Bindings>,
) -> String {
    render_template(raw, |key| {
        if let Some(value) = bindings.get(key) {
            return Some(value.as_str());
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
            return Some(value.as_str());
        }
        // オブジェクト自体への参照は空にせず，静的matrixに存在しない単純な属性だけ空へ展開する．
        (!matrix.keys().any(|name| {
            name.split_once('.')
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
        let Some(end) = rest[start + 3..].find("}}") else {
            output.push_str(&rest[start..]);
            return output;
        };
        let end = start + 3 + end;
        let key = rest[start + 3..end].trim();
        let resolved = if key.contains(|c: char| ['&', '|', '!', '\'', '=', '(', ')'].contains(&c))
        {
            selector_expression(key, bindings, matrix)
        } else {
            selector_reference(key, bindings, matrix).map(str::to_owned)
        };
        // 解決できない参照は原文ままとし，判定不能を空文字で黙殺しない．
        output.push_str(resolved.as_deref().unwrap_or(&rest[start..end + 2]));
        rest = &rest[end + 2..];
    }
    output.push_str(rest);
    output
}

/// 解決済み値の真偽をGitHub Actionsの流儀で決める．空文字と"false"と0は偽，他は真．
/// YAMLのscalarは文字列化済みのため，quoted 'false'と区別しない（境界として明記）．
fn truthy(value: &str) -> bool {
    !value.is_empty()
        && !value.eq_ignore_ascii_case("false")
        && !matches!(value.parse::<f64>(), Ok(n) if n == 0.0)
}

fn selector_reference<'a>(
    key: &str,
    bindings: &'a Bindings,
    matrix: Option<&'a Bindings>,
) -> Option<&'a str> {
    if let Some(value) = bindings.get(key) {
        return Some(value.as_str());
    }
    let matrix = matrix?;
    let (context, field) = key.split_once('.')?;
    if !context.eq_ignore_ascii_case("matrix") {
        return None;
    }
    // 大小文字を区別しない完全一致．object軸のdotted field（build.os）も含む．
    if let Some((_, value)) = matrix
        .iter()
        .find(|(name, _)| name.eq_ignore_ascii_case(field))
    {
        return Some(value.as_str());
    }
    // 単純identifierで，かつobject派生を持たない欠損scalarだけ空へ展開する（cache keyと同じ規則）．
    let simple = field.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
        && field
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-');
    let object_descendant = matrix.keys().any(|name| {
        name.split_once('.')
            .is_some_and(|(root, _)| root.eq_ignore_ascii_case(field))
    });
    (!object_descendant && simple).then_some("")
}

/// matrix/envのscalarとliteralだけで決まる式の値を文字列で返す．
/// ==などの未対応要素や解決不能参照はNoneとし，診断を残す．
fn selector_expression(
    key: &str,
    bindings: &Bindings,
    matrix: Option<&Bindings>,
) -> Option<String> {
    use crate::expression::{Expr, parse};
    fn eval(expr: &Expr, bindings: &Bindings, matrix: Option<&Bindings>) -> Option<String> {
        match expr {
            Expr::Text(text) => Some(text.clone()),
            Expr::Bool(value) => Some(value.to_string()),
            Expr::Reference(name) => selector_reference(name, bindings, matrix).map(str::to_owned),
            Expr::Not(inner) => {
                let value = eval(inner, bindings, matrix)?;
                Some((!truthy(&value)).to_string())
            }
            Expr::And(left, right) => {
                let value = eval(left, bindings, matrix)?;
                if truthy(&value) {
                    eval(right, bindings, matrix)
                } else {
                    Some(value)
                }
            }
            Expr::Or(left, right) => {
                let value = eval(left, bindings, matrix)?;
                if truthy(&value) {
                    Some(value)
                } else {
                    eval(right, bindings, matrix)
                }
            }
            _ => None,
        }
    }
    eval(&parse(key), bindings, matrix)
}

fn render_template<'a>(raw: &str, resolve: impl Fn(&str) -> Option<&'a str>) -> String {
    let mut output = String::new();
    let mut rest = raw;
    while let Some(start) = rest.find("${{") {
        output.push_str(&rest[..start]);
        let Some(end) = rest[start + 3..].find("}}") else {
            output.push_str(&rest[start..]);
            return output;
        };
        let end = start + 3 + end;
        let key = rest[start + 3..end].trim();
        // 値が分からない場合に空文字へ置換せず，後段の診断へ到達させる．
        output.push_str(resolve(key).unwrap_or(&rest[start..end + 2]));
        rest = &rest[end + 2..];
    }
    output.push_str(rest);
    output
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
                    if label.is_empty() {
                        return Value::String(fallback);
                    }
                    if ["ubuntu-", "windows-", "macos-"]
                        .iter()
                        .any(|prefix| label.starts_with(prefix))
                    {
                        return Value::String(label.clone());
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
        .map(|(k, v)| Ok((k.clone(), scalar(v)?)))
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

    fn gpu_matrix(enable_gpu: &str) -> Bindings {
        let mut m = Bindings::new();
        m.insert("targetPlatform".into(), "StandaloneWindows64".into());
        m.insert("enableGpu".into(), enable_gpu.into());
        m
    }

    #[test]
    fn selector_text_resolves_matrix_and_conditions_like_github() {
        let m = gpu_matrix("true");
        let raw = "Build ${{ matrix.targetPlatform }}${{ matrix.enableGpu && ' With GPU' || '' }}${{ matrix.buildProfile && '  With Profile' || '' }}";
        assert_eq!(
            selector_text(raw, &Bindings::new(), Some(&m)),
            "Build StandaloneWindows64 With GPU"
        );
        // enableGpu=false（YAML boolがscalar化した値）は偽でGPU文言が消える．
        let m = gpu_matrix("false");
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
        let m = gpu_matrix("true");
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
        obj.insert("build.os".into(), "linux".into());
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
        let m = gpu_matrix("true");
        assert_eq!(
            selector_text("n-${{ matrix.absent }}", &Bindings::new(), Some(&m)),
            "n-"
        );
    }
}
