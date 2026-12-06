//! Artifact upload の path 指定を，順序付き include / exclude pattern と，
//! member を配置する検索 root へ正規化する共通処理。
//!
//! 実 host の filesystem は検索しない。モデル内の有限な追跡 file だけを候補として
//! 照合し，候補に揃った一致の有無は呼び出し側の診断に委ねる。
//!
//! 根拠は actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9（v7.0.2）の原本。
//! - README「Upload using Multiple Paths and Exclusions」: 複数 path は 1 つの artifact。
//!   "If multiple paths are provided as input, the least common ancestor of all the search
//!   paths will be used as the root directory of the artifact. Exclude paths do not affect
//!   the directory structure." wildcard は @actions/glob へ委譲し，例 `path/**/[abc]rtifac?/*`
//!   は * ** ? [] を使う。
//! - src/shared/search.ts: root は globber.getSearchPaths() から決める。searchPaths が 1 件で
//!   検索結果がその path と同じときは単一 file 特例として root を親 directory にする。複数件は
//!   成分単位の LCA（getMultiPathLCA）。検索結果の directory 自体は member にならない。
//! - glob 選択規則は upload-artifact の package-lock が固定する @actions/glob 0.6.1 の原本で確認する。
//!   internal-globber.js L75-83 は末尾が `**` でない pattern と trailingSeparator の pattern へ，
//!   同じ除外設定のまま `/**` を足した implicit pattern を追加する（implicitDescendants: true）。
//!   internal-pattern.js L34-46 は行頭 `!` を反転回数として数え，trailingSeparator を別情報として
//!   保存してから trim する。その trim は JavaScript の trim（ECMAScript の WhiteSpace と
//!   LineTerminator。pinned dist の internal-pattern.js に相当する箇所 L129827-129855 は
//!   `patternOrNegate.trim()` と `pattern.substr(1).trim()`）なので、ここでは parser::official_trim
//!   を使う。Rust の str::trim は U+0085 を落として U+FEFF を残すため、`path: "\u0085src/a.js"` を
//!   公式（一致0件）と逆に一致させ、`path: "\ufeffsrc/a.js"` を公式（一致）と逆に一致0件へ落とす。trailingSeparator の pattern は MatchKind.Directory しか返さないので，
//!   regular file を file として選べない（internal-pattern.js L90-91 と internal-globber.js L142）。
use crate::parser::official_trim;
use serde_json::Value;
use std::collections::BTreeMap;

/// @actions/glob の規則を原本で確認できていない syntax。対応を外して診断へ渡す。
const UNSUPPORTED: [char; 4] = ['{', '}', '+', '\\'];

/// with.path を指定順の pattern 列へ分ける。YAML の list と改行区切り文字列の両方を受け取る。
pub fn entries(raw: &Value) -> Vec<String> {
    let lines: Vec<String> = match raw {
        Value::Array(items) => items
            .iter()
            .filter_map(|item| item.as_str().map(str::to_string))
            .collect(),
        // scalar は 1 行 1 指定として読む。空行は後の filter で落とす。
        other => crate::parser::text(other)
            .lines()
            .map(str::to_string)
            .collect(),
    };
    lines
        .into_iter()
        // getMultilineInput は各行を core.getInput と同じ ECMAScript の文字集合で除く。
        .map(|line| official_trim(&line).to_string())
        .filter(|line| !line.is_empty())
        .collect()
}

/// 行頭の `!` を公式と同じ規則で数え、(除外か, 本体) に分ける。
/// internal-pattern.js L34-37 は先頭に `!` が残る限り `negate` を反転し，`!` を除くたびに空白を trim する。
/// よって `!!dist/**` は除外でなく，`dist/**` を選ぶ pattern になる。途中の `!` は通常の文字。
fn negation(pattern: &str) -> (bool, &str) {
    let mut excluded = false;
    let mut rest = official_trim(pattern);
    while let Some(tail) = rest.strip_prefix('!') {
        excluded = !excluded;
        rest = official_trim(tail);
    }
    (excluded, rest)
}

/// true なら除外。`!` が複数あっても公式の反転回数で決める。
pub fn is_excluded(pattern: &str) -> bool {
    negation(pattern).0
}

/// 除外記号を除いた pattern 本体。末尾 `/` は「directory 限定」の情報として保つ。
pub fn body(pattern: &str) -> &str {
    negation(pattern).1
}

/// wildcard を含む path を，モデル内の絶対 path へ正規化する。
/// parser::workspace_path と違い * ? [ ] を許す。context 式・~ ・対応外 syntax は None にして
/// 推測で補わず診断へ渡す。末尾 `/` は「directory 限定」の意味を持つので落とさない
/// （internal-pattern.js L42-46 は trailingSeparator を別 field に保存してから trim する）。
pub fn pattern_path(path: &str) -> Option<String> {
    let s = official_trim(path)
        .replace("${{ runner.temp }}", "/tmp/runner")
        .replace("${{ github.workspace }}", "/workspace");
    if s.is_empty()
        || s.contains('$')
        || s.contains('~')
        || s.contains(UNSUPPORTED)
        || s.contains([';', '|', '&', '<', '>', '`', '"', '\'', '\n', '\r'])
    {
        return None;
    }
    let directory_only = s.ends_with('/');
    let mut parts = Vec::new();
    for part in s.split('/') {
        match part {
            // 空成分と . は正規化するが，root 外への脱出は防ぐため .. は拒否する。
            "" | "." => {}
            ".." => return None,
            _ => parts.push(part),
        }
    }
    // workspace_path と同じ規則で root を補い，追跡 root だけを許可する。
    let normalized = if s.starts_with('/') {
        format!("/{}", parts.join("/"))
    } else {
        format!("/workspace/{}", parts.join("/"))
    };
    let allowed = normalized == "/workspace"
        || normalized.starts_with("/workspace/")
        || normalized == "/tmp/runner"
        || normalized.starts_with("/tmp/runner/")
        || normalized == "/runner-home"
        || normalized.starts_with("/runner-home/");
    if !allowed {
        return None;
    }
    // 成分を詰め直したので directory 限定の印だけ戻す。`/` 単体は許可 root でないため届かない。
    Some(if directory_only && normalized != "/" {
        normalized + "/"
    } else {
        normalized
    })
}

/// 指定 1 行を，除外設定を保ったままモデル内の pattern へ変換する。
/// 行頭 `!` は反転回数だけで決まるので，`!!dist/**` は除外を打ち消した指定として保存する。
pub fn resolve(entry: &str) -> Option<String> {
    let (excluded, rest) = negation(entry);
    let path = pattern_path(rest)?;
    Some(if excluded { format!("!{path}") } else { path })
}

fn has_glob(component: &str) -> bool {
    component.contains(['*', '?', '['])
}

/// pattern に wildcard があるか。未知領域の診断を出す判断材料にする。
pub fn has_wildcard(pattern: &str) -> bool {
    body(pattern).contains(['*', '?', '['])
}

/// @actions/glob が検索 root に使う，最初の wildcard 成分より手前までの部分。
/// directory 限定の末尾 `/` は検索 path の成分ではないので落としてから作る（公式は segments から作る）。
pub fn search_path(pattern: &str) -> Option<String> {
    let kept: Vec<&str> = body(pattern)
        .trim_end_matches('/')
        .split('/')
        .take_while(|component| !has_glob(component))
        .collect();
    // 先頭成分から wildcard なら検索 root を statically に決められない。
    if kept.len() < 2 {
        return None;
    }
    Some(kept.join("/"))
}

/// 公式 getMultiPathLCA と同じ成分比較で，複数 search path の共通祖先を作る。
pub fn least_common_ancestor(paths: &[String]) -> String {
    let split: Vec<Vec<&str>> = paths.iter().map(|path| path.split('/').collect()).collect();
    let shortest = split.iter().map(|parts| parts.len()).min().unwrap_or(0);
    // Unix の絶対 path では先頭の空成分が "/" そのものを表す。公式もこれを保存する。
    let mut common: Vec<&str> = Vec::new();
    let mut index = 0;
    while index < shortest {
        let head = split[0][index];
        if !split[1..].iter().all(|parts| parts[index] == head) {
            break;
        }
        common.push(head);
        index += 1;
    }
    if common.len() <= 1 {
        // 共通成分が root だけなら，artifact の root は filesystem の root とする。
        return "/".into();
    }
    common.join("/")
}

/// include pattern だけから artifact の検索 root を決める。除外は root を変えない。
pub fn artifact_root(patterns: &[String]) -> Option<String> {
    let search_paths: Vec<String> = patterns
        .iter()
        .filter(|pattern| !is_excluded(pattern))
        .map(|pattern| search_path(pattern))
        .collect::<Option<Vec<String>>>()?;
    match search_paths.as_slice() {
        // 除外指定だけでは検索 path が無いので root を決めない。
        [] => None,
        [only] => Some(only.clone()),
        many => Some(least_common_ancestor(many)),
    }
}

/// root 配下の絶対 path を作る。root が "/" のときは二重 slash を作らない。
pub fn join(root: &str, relative: &str) -> String {
    if relative.is_empty() {
        return root.into();
    }
    if root == "/" {
        return format!("/{relative}");
    }
    format!("{root}/{relative}")
}

/// 絶対 path が root そのものか root 配下かを判定する。
/// root が "/" のときは prefix も "/" なので，filesystem root を根にした包含を正しく扱える
/// （`/workspace/a.txt` と `/tmp/runner/b.txt` の共通祖先は "/" になる）。
pub fn is_within(path: &str, root: &str) -> bool {
    let root = root.trim_end_matches('/');
    let root = if root.is_empty() { "/" } else { root };
    if path == root {
        return true;
    }
    let prefix = if root == "/" {
        "/".to_string()
    } else {
        format!("{root}/")
    };
    path.starts_with(&prefix)
}

/// 絶対 path を root からの相対 member 名へ直す。
pub fn relative_to(path: &str, root: &str) -> String {
    if root == "/" {
        return path.trim_start_matches('/').to_string();
    }
    path[root.len() + 1..].to_string()
}

/// ordered pattern 列で 1 つの file が選択されるかを評価する。
/// 後に出る pattern が勝つ点は branch filter と同じ約束だが，照合規則自体は actions/glob 側を使う。
/// 公式は MatchKind のビットで足し引きする（internal-pattern-helper.js L51-59）。
/// trailingSeparator の pattern が directory ビットしか立てないため，
/// `dist/` は regular file `dist` を file として選ばない（internal-pattern.js L90-91 と internal-globber.js L142）。
pub fn selects(patterns: &[String], path: &str) -> Option<bool> {
    // internal-match-kind.js のビット。file として選ばれるのは All ビットが立ったときだけ。
    const DIRECTORY: u8 = 1;
    const FILE: u8 = 2;
    let mut result = 0u8;
    for pattern in patterns {
        let (excluded, text) = negation(pattern);
        // 公式 globber は末尾 `**` でない pattern と trailingSeparator の pattern について，
        // 同じ除外設定のまま `/**` を足した implicit pattern を直後へ追加する
        // （internal-globber.js L75-83）。`dist/*` が `dist/sub/a.txt` を選ぶのはこの展開による。
        let directory_only = text.ends_with('/');
        let mut bits = 0u8;
        if selects_segment(text, path)? {
            bits |= if directory_only { DIRECTORY } else { 3 };
        }
        let base = text.trim_end_matches('/');
        let last = base.rsplit('/').next().unwrap_or("");
        if directory_only || last != "**" {
            // implicit pattern は trailingSeparator を持たないので file を選べる。
            if selects_segment(&format!("{base}/**"), path)? {
                bits |= 3;
            }
        }
        if excluded {
            result &= !bits;
        } else {
            result |= bits;
        }
    }
    Some(result & FILE != 0)
}

/// 1 pattern と 1 path を成分単位で照合する。対応外 syntax は None を返し，呼び出し側は候補を絞らない側へ置く。
/// 「この pattern が該当する file を file として選べるか」を返す。
/// 末尾 `**` は 1 成分以上を要求する。公式は explicit pattern に対して末尾 `/` を足して照合し，
/// globstar の直前成分そのものを directory として一致させる（internal-pattern.js L72-86）。
/// その一致は search.ts L103-123 で directory として捨てられるためのものなので，
/// 既知 regular file をここに一致させることはしない。
pub fn matches(pattern: &str, path: &str) -> Option<bool> {
    selects(&[pattern.to_string()], path)
}

/// pattern と path が成分単位で一致するか。末尾 `/` は成分数に影響しない。
fn selects_segment(pattern: &str, path: &str) -> Option<bool> {
    if pattern.contains(UNSUPPORTED) || pattern.len() > 256 || path.len() > 256 {
        return None;
    }
    let pattern_parts: Vec<&str> = pattern.trim_end_matches('/').split('/').collect();
    let path_parts: Vec<&str> = path.split('/').collect();
    Some(visit(
        &pattern_parts,
        &path_parts,
        0,
        0,
        &mut BTreeMap::new(),
    ))
}

fn visit(
    pattern: &[&str],
    path: &[&str],
    pi: usize,
    vi: usize,
    memo: &mut BTreeMap<(usize, usize), bool>,
) -> bool {
    if let Some(seen) = memo.get(&(pi, vi)) {
        return *seen;
    }
    let result = if pi == pattern.len() {
        vi == path.len()
    } else if pattern[pi] == "**" {
        if pi + 1 == pattern.len() {
            // 末尾の ** は 1 成分以上を消費する。
            vi < path.len()
        } else {
            // 中間・先頭の ** は 0 成分以上を消費する。
            visit(pattern, path, pi + 1, vi, memo)
                || (vi < path.len() && visit(pattern, path, pi, vi + 1, memo))
        }
    } else {
        vi < path.len()
            && segment_matches(pattern[pi], path[vi])
            && visit(pattern, path, pi + 1, vi + 1, memo)
    };
    memo.insert((pi, vi), result);
    result
}

/// path の 1 成分を照合する。* は 1 成分内なら何度でも，? は 1 文字，[..] は字符クラス。
fn segment_matches(pattern: &str, value: &str) -> bool {
    let pattern: Vec<char> = pattern.chars().collect();
    let value: Vec<char> = value.chars().collect();
    visit_segment(&pattern, &value, 0, 0)
}

fn visit_segment(pattern: &[char], value: &[char], pi: usize, vi: usize) -> bool {
    if pi == pattern.len() {
        return vi == value.len();
    }
    match pattern[pi] {
        '*' => {
            visit_segment(pattern, value, pi + 1, vi)
                || (vi < value.len() && visit_segment(pattern, value, pi, vi + 1))
        }
        '?' => vi < value.len() && visit_segment(pattern, value, pi + 1, vi + 1),
        '[' => {
            // [abc] [a-z] [!abc] を扱う。閉じていない・空の字符クラスは一致しない。
            let negate = pattern.get(pi + 1) == Some(&'!');
            let start = pi + if negate { 2 } else { 1 };
            let Some(offset) = pattern[start..].iter().position(|c| *c == ']') else {
                return false;
            };
            let end = start + offset;
            if end == start {
                return false;
            }
            // 字符クラスが照合するのは value の現成分 1 文字だけ。範囲指定は両端を含む。
            let Some(current) = value.get(vi) else {
                return false;
            };
            let mut inside = false;
            let mut index = start;
            while index < end {
                if index + 2 < end && pattern[index + 1] == '-' {
                    if pattern[index] <= *current && *current <= pattern[index + 2] {
                        inside = true;
                    }
                    index += 3;
                } else {
                    if pattern[index] == *current {
                        inside = true;
                    }
                    index += 1;
                }
            }
            (inside != negate) && visit_segment(pattern, value, end + 1, vi + 1)
        }
        character => {
            vi < value.len()
                && value[vi] == character
                && visit_segment(pattern, value, pi + 1, vi + 1)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn multiple_paths_keep_one_search_root() {
        // YAML list と改行区切りは同じ順で pattern 列になる（1 回の upload は 1 つの artifact）。
        let list = entries(&json!(["dist/bin/", "dist/results", "!dist/**/*.tmp"]));
        assert_eq!(list, ["dist/bin/", "dist/results", "!dist/**/*.tmp"]);
        let lines = entries(&json!("dist/bin/\ndist/results\n\n!dist/**/*.tmp\n"));
        assert_eq!(lines, list);
        let patterns: Vec<String> = list.iter().map(|entry| resolve(entry).unwrap()).collect();
        assert_eq!(
            patterns,
            // 末尾 `/` は directory 限定の印として保存する（internal-pattern.js L42-46）。
            [
                "/workspace/dist/bin/",
                "/workspace/dist/results",
                "!/workspace/dist/**/*.tmp"
            ]
        );
        // root は include だけの LCA。除外は配置を変えない。
        assert_eq!(artifact_root(&patterns).unwrap(), "/workspace/dist");
        assert!(selects(&patterns, "/workspace/dist/bin/app").unwrap());
        assert!(!selects(&patterns, "/workspace/dist/a.tmp").unwrap());
    }

    #[test]
    fn exclusion_removes_only_the_matched_member() {
        let patterns = vec![
            "/workspace/dist/**".to_string(),
            "!/workspace/dist/generated/**".to_string(),
        ];
        assert_eq!(artifact_root(&patterns).unwrap(), "/workspace/dist");
        assert!(selects(&patterns, "/workspace/dist/app.js").unwrap());
        assert!(selects(&patterns, "/workspace/dist/vendor/nested/deep.js").unwrap());
        assert!(!selects(&patterns, "/workspace/dist/generated/generated.js").unwrap());
    }

    #[test]
    fn wildcards_follow_the_documented_actions_glob_rules() {
        // * は / を越えず，** は越える。? は 1 文字，[abc] は字符クラス。
        assert_eq!(
            matches("/workspace/dist/*", "/workspace/dist/a"),
            Some(true)
        );
        assert_eq!(
            matches("/workspace/dist/*", "/workspace/dist/a/b"),
            // 公式 globber は末尾が `**` でない pattern へ `/**` を implicit に足すので，
            // wildcard で選ばれた directory の子 file も選ばれる（internal-globber.js L75-83）。
            // 以前この case を false と期待していたが，implicit descendant を落とす誤りだった。
            Some(true)
        );
        assert_eq!(
            matches("/workspace/dist/**", "/workspace/dist/a/b"),
            Some(true)
        );
        assert_eq!(
            matches("/workspace/dist/**", "/workspace/dist"),
            // `**` は 1 成分以上を消費する。公式は explicit pattern へ末尾 `/` を足して
            // globstar 直前成分を directory として一致させるが、その結果は search.ts L103-123
            // で directory として捨てられる（internal-pattern.js L72-86）。よって既知
            // regular file をここで選ばない。
            Some(false)
        );
        // ? は 1 文字だけ。成分の長さ違いは一致しない。
        assert_eq!(matches("/workspace/ka?/x", "/workspace/kab/x"), Some(true));
        assert_eq!(
            matches("/workspace/ka?/x", "/workspace/kabc/x"),
            Some(false)
        );
        // [abc] は 1 文字の字符クラス，[a-z] は範囲，[!ab] は否定。閉じていない指定は不一致。
        assert_eq!(
            matches("/workspace/[abc]pp/x", "/workspace/app/x"),
            Some(true)
        );
        assert_eq!(
            matches("/workspace/[abc]pp/x", "/workspace/dpp/x"),
            Some(false)
        );
        assert_eq!(matches("/workspace/[a-z]/x", "/workspace/q/x"), Some(true));
        assert_eq!(matches("/workspace/[a-z]/x", "/workspace/Q/x"), Some(false));
        assert_eq!(matches("/workspace/[!ab]/x", "/workspace/q/x"), Some(true));
        assert_eq!(matches("/workspace/[!ab]/x", "/workspace/a/x"), Some(false));
        assert_eq!(matches("/workspace/[abc/x", "/workspace/a/x"), Some(false));
        // README の例 `path/**/[abc]rtifac?/*` と同じ形を，モデル内の有限候補で照合する。
        assert_eq!(
            matches(
                "/workspace/path/**/[abc]rtifac?/*",
                "/workspace/path/to/some/directory/artifact/x"
            ),
            Some(true)
        );
        // 中間 `**` は 0 成分以上を消費するので，深い位置の指定も選べる。
        assert_eq!(
            matches("/workspace/dist/**", "/workspace/dist/x/y"),
            Some(true)
        );
        // 末尾が `**` でない指定は implicit `/**` が足され、directory 指定は子孫も含める。
        assert_eq!(
            matches("/workspace/dist", "/workspace/dist/a/b"),
            Some(true)
        );
        // 別成分・部分一致を拾わない。
        assert_eq!(
            matches("/workspace/dist", "/workspace/distribution/a"),
            Some(false)
        );
    }

    #[test]
    fn matched_directory_implicitly_includes_file_descendants() {
        // internal-globber.js L75-83 の implicit descendant を，除外側でも同じ除外設定で適用する。
        let patterns = vec![
            "/workspace/dist/**".to_string(),
            "!/workspace/dist/generated".to_string(),
        ];
        assert_eq!(
            selects(&patterns, "/workspace/dist/generated/x.js"),
            Some(false),
            "除外された directory の子も implicit descendant で消える"
        );
        // 末尾 `**` の pattern はこれ以上展開しない。
        assert_eq!(
            matches("/workspace/dist/**", "/workspace/dist/a"),
            Some(true)
        );
    }

    #[test]
    fn trailing_separator_selects_only_directories() {
        // internal-pattern.js L42-46 は trailingSeparator を保存し，L90-91 は Directory しか返さない。
        // モデル側の候補は file だけなので，regular file `dist` は member にならない。
        let pattern = resolve("dist/").unwrap();
        assert_eq!(pattern, "/workspace/dist/");
        assert_eq!(
            selects(std::slice::from_ref(&pattern), "/workspace/dist"),
            Some(false)
        );
        // directory の子は implicit descendant で選ばれる。
        assert_eq!(
            selects(std::slice::from_ref(&pattern), "/workspace/dist/a.txt"),
            Some(true)
        );
        // 検索 root 決めの成分からは末尾 `/` を落とす。
        assert_eq!(search_path(&pattern).unwrap(), "/workspace/dist");
        // 除外側でも directory 限定を保存したまま，子 file を落とす。
        let patterns = vec![
            "/workspace/dist/**".to_string(),
            resolve("!dist/generated/").unwrap(),
        ];
        assert_eq!(
            selects(&patterns, "/workspace/dist/generated/x.js"),
            Some(false)
        );
        assert_eq!(selects(&patterns, "/workspace/dist/app.js"), Some(true));
    }

    #[test]
    fn leading_negations_toggle_by_parity() {
        // internal-pattern.js L34-37 の反転回数を，指定順のまま保つ。
        assert_eq!(
            resolve("!!dist/secret/**").unwrap(),
            "/workspace/dist/secret/**"
        );
        assert!(!is_excluded("/workspace/dist/secret/**"));
        assert_eq!(resolve("! !dist/x").unwrap(), "/workspace/dist/x");
        assert_eq!(resolve("!!!dist/x").unwrap(), "!/workspace/dist/x");
        let patterns = ["dist/**", "!dist/secret/**", "!!dist/secret/**"]
            .iter()
            .map(|entry| resolve(entry).unwrap())
            .collect::<Vec<String>>();
        assert_eq!(
            selects(&patterns, "/workspace/dist/secret/a.txt"),
            Some(true),
            "末尾の二重否定は再包含"
        );
        // 行末の `!` は除外記号ではなく通常の文字。
        assert_eq!(resolve("dist/x!").unwrap(), "/workspace/dist/x!");
    }

    #[test]
    fn filesystem_root_contains_both_modeled_roots() {
        // workspace と runner.temp を混ぜると共通祖先が "/" になる。包含と member 名を保つ。
        let patterns = [
            resolve("a.txt").unwrap(),
            resolve("${{ runner.temp }}/b.txt").unwrap(),
        ];
        assert_eq!(artifact_root(&patterns).unwrap(), "/");
        assert!(is_within("/", "/"));
        assert!(is_within("/workspace/a.txt", "/"));
        assert!(is_within("/tmp/runner/b.txt", "/"));
        assert!(!is_within("/workspaceX", "/workspace"));
        assert_eq!(relative_to("/tmp/runner/b.txt", "/"), "tmp/runner/b.txt");
        assert_eq!(selects(&patterns, "/workspace/a.txt"), Some(true));
        assert_eq!(selects(&patterns, "/tmp/runner/b.txt"), Some(true));
        assert_eq!(selects(&patterns, "/workspace/other"), Some(false));
    }

    #[test]
    fn unresolved_and_unsupported_specifications_are_rejected() {
        // context 式・~・対応未確認の syntax は推測で補わず None とする。
        assert_eq!(pattern_path("${{ env.PATH }}/**"), None);
        assert_eq!(pattern_path("~/new/artifact/**"), None);
        assert_eq!(pattern_path("dist/{a,b}/**"), None);
        assert_eq!(pattern_path("dist/a\\b"), None);
        assert_eq!(pattern_path("../outside/**"), None);
        assert_eq!(pattern_path("/etc/**"), None);
        // 先頭成分から wildcard では検索 root を決められない。
        assert_eq!(search_path("/**/nested"), None);
        assert_eq!(artifact_root(&["!dist/**".to_string()]), None);
    }
}
