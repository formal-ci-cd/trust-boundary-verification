//! Artifact upload の path 指定を，順序付き include / exclude pattern と，
//! member を配置する検索 root へ正規化する共通処理。
//!
//! 実 host の filesystem は検索しない。追跡 file の照合と，未追跡の名前が
//! 一致し得るかの判定（region）を分ける。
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
pub(crate) mod region;

use crate::parser::official_trim;
use serde_json::Value;
use std::collections::BTreeMap;

const MAX_BYTES: usize = 256;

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

/// actions/cache の path 指定だけを通る列変換。公式 `getInputAsArray(Inputs.Path)` の固定順序を
/// そのまま再現するので、**version 入力列と解決済み pattern 列は必ずこの結果から作る**
/// （src/saveImpl.ts L57・src/restoreImpl.ts L36 が同じ helper を呼び、save 側と restore 側で
/// 同じ列になる）。固定原本 dist/restore/index.js L94885-94890:
///
/// ```js
/// getInput(name, options)
///     .split("\n")
///     .map(s => s.replace(/^!\s+/, "!").trim())
///     .filter(x => x !== "");
/// ```
///
/// 順序が意味を持つ 2 点:
/// - `getInput` は値全体を先に trim する（同 dist L42043-42051。`trimWhitespace: false` は渡っていない）
///   ので、先頭行の leading whitespace は split より前に消える。`"   ! dist/x"` は公式で `!dist/x` に
///   なる（trim 後に `!` 始まりなら `\s+` が効く）ため、値全体 trim を split 前に置く。
/// - `!` 直後の空白除去（行頭 anchored・グローバルフラグ無し）を行 trim より**先**に行う。
///   2 行目以降の leading whitespace は値全体 trim で消えないので、`"a\n  !  dist/x"` は公式で
///   `!  dist/x`（内部の空白は残る）。trim を先に行うと `!dist/x` になり、公式より狭くなる。
///
/// [`entries`]（actions/upload-artifact の規則＝行 trim のみ）とは別規則なので、この `!` 正規化を
/// Artifact 共通処理へ混ぜない。空白集合は公式 trim と同じ [`crate::parser::official_whitespace`]。
pub fn cache_entries(raw: &Value) -> Vec<String> {
    let text = match raw {
        Value::Array(items) => items
            .iter()
            .filter_map(|item| item.as_str())
            .collect::<Vec<&str>>()
            // runner は list input を改行区切りの env 値にする（getInputAsArray は 1 つの文字列を split する）。
            .join("\n"),
        other => crate::parser::text(other),
    };
    official_trim(&text)
        .split('\n')
        .map(|line| official_trim(&negation_space_once(line)).to_string())
        .filter(|line| !line.is_empty())
        .collect()
}

/// `/^!\s+/` → `!` を 1 回だけ適用する（グローバルフラグが無いので先頭 1 箇所のみ）。
/// 置換が起きなかった行（`!` が無い・`!!` のように `!` の直後が空白でない）はそのまま返す。
fn negation_space_once(line: &str) -> String {
    let Some(rest) = line.strip_prefix('!') else {
        return line.to_string();
    };
    let stripped = rest.trim_start_matches(crate::parser::official_whitespace);
    if stripped.is_empty() || stripped.len() == rest.len() {
        return line.to_string();
    }
    format!("!{stripped}")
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
    let s = crate::parser::path_context(path);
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
    // /tmp直下でも固定接頭辞のある単一の末尾 * だけを検索できる．
    // /tmp 全体や子階層への展開は許可しない．
    let temp_prefix = normalized
        .strip_prefix("/tmp/")
        .and_then(|s| s.strip_suffix('*'))
        .is_some_and(|prefix| {
            !prefix.is_empty()
                && prefix
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
        });
    if !crate::parser::tracked_path(&normalized) && !temp_prefix {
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

/// 配布版の globber は探索起点そのものと，そこから列挙した各 basename だけを
/// 検査する．より上の正指定がある場合は，子の探索起点がその親に吸収される．
pub(crate) fn hidden_on_walk(patterns: &[String], path: &str) -> bool {
    if !path.contains("/.") {
        return false;
    }
    let root = patterns
        .iter()
        .filter(|p| !is_excluded(p))
        .map(|p| search_path(p).unwrap_or_else(|| "/".to_owned()))
        .filter(|p| is_within(path, p))
        .min_by_key(String::len);
    let start = root.as_deref().and_then(|p| p.rfind('/')).unwrap_or(0);
    path[start..].split('/').any(|s| s.starts_with('.'))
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

/// 結合・包含・相対化で同じ境界を使う．ルート "/" は空の接頭辞として扱う．
pub fn join(root: &str, relative: &str) -> String {
    let prefix = root.trim_end_matches('/');
    if relative.is_empty() {
        return if prefix.is_empty() {
            "/".into()
        } else {
            prefix.into()
        };
    }
    format!("{prefix}/{relative}")
}

fn below<'a>(path: &'a str, root: &str) -> Option<&'a str> {
    let prefix = root.trim_end_matches('/');
    if !path.is_empty() && (path == prefix || path == root) {
        return Some("");
    }
    path.strip_prefix(prefix)?.strip_prefix('/')
}

pub fn is_within(path: &str, root: &str) -> bool {
    below(path, root).is_some()
}

/// 呼出し側は is_within を確認する．配下でない絶対パスを相対名に読み替えない．
pub fn relative_to(path: &str, root: &str) -> String {
    below(path, root).unwrap_or(path).to_owned()
}

/// ordered pattern 列で 1 つの file が選択されるかを評価する。
/// 後に出る pattern が勝つ点は branch filter と同じ約束だが，照合規則自体は actions/glob 側を使う。
/// 公式は MatchKind のビットで足し引きする（internal-pattern-helper.js L51-59）。
/// trailingSeparator の pattern が directory ビットしか立てないため，
/// `dist/` は regular file `dist` を file として選ばない（internal-pattern.js L90-91 と internal-globber.js L142）。
pub fn selects(patterns: &[String], path: &str) -> Option<bool> {
    // internal-match-kind.js のビット。file として選ばれるのは FILE ビットが立ったときだけ。
    Some(match_bits(patterns, path, true)? & FILE != 0)
}

const DIRECTORY: u8 = 1;
const FILE: u8 = 2;

/// pattern 列を 1 path に照合して MatchKind ビットを合成する（internal-pattern-helper.js
/// `match()` L42531-42542 と同じ順・同じビット合成。negative はクリア，positive はセット）。
/// `implicit_descendants` は internal-globber.js L75-83 の「末尾 `**` でない pattern に `/**` を
/// 直後へ足す」展開を行うかどうか。Artifact の検索（既定 true）と Cache（`implicitDescendants:
/// false`，dist L43315）で違うため，展開の有無だけを引数に取る。
fn match_bits(patterns: &[String], path: &str, implicit_descendants: bool) -> Option<u8> {
    let mut result = 0u8;
    for pattern in patterns {
        let (excluded, text) = negation(pattern);
        let directory_only = text.ends_with('/');
        let mut bits = 0u8;
        if selects_segment(text, path, true)? {
            bits |= if directory_only { DIRECTORY } else { 3 };
        }
        let base = text.trim_end_matches('/');
        let last = base.rsplit('/').next().unwrap_or("");
        if implicit_descendants && (directory_only || last != "**") {
            // implicit pattern は trailingSeparator を持たないので file を選べる。
            if selects_segment(&format!("{base}/**"), path, false)? {
                bits |= 3;
            }
        }
        if excluded {
            result &= !bits;
        } else {
            result |= bits;
        }
    }
    Some(result)
}

/// Cache の保存・復元対象になる file か（actions/cache v6.1.0）。
/// 公式は 2 段構えで，
///
/// 1.  `resolvePaths`（dist L43308-43335）が glob 一致した entry だけを workspace 相対で並べる
///     （`implicitDescendants: false` なので `!dir` は dir 自身にだけ効き，子孫は
///     `partialMatch` L42547 が正 pattern で降ろす限り残る），
/// 2.  `tar --posix -cf ... -C <workspace> --files-from manifest.txt`（dist L94060-94077・L94241）が
///     その entry を**再帰的に**保存する。
///
/// よって file は「自分自身か，いずれかの祖先が pattern 列に選ばれる」なら保存対象になる。
/// 逆に `dist` を指定した配下の `!dist/x.txt` は，manifest へ `dist` だけが入るため**除かれない**
/// （公式の 2 段構えそのまま）。Artifact の implicit descendants 展開とは規則が違う。
pub fn cache_selects(patterns: &[String], path: &str) -> Option<bool> {
    cache_entry(patterns, path, FILE)
}

/// mkdir -p は祖先も作成する。ディレクトリ自体が選択されたときだけ
/// 空でも保存候補になる。配下の通常ファイルを仮定しない。
pub(crate) fn cache_directory(patterns: &[String], path: &str) -> Option<bool> {
    cache_entry(patterns, path, DIRECTORY)
}

fn cache_entry(patterns: &[String], path: &str, kind: u8) -> Option<bool> {
    if patterns.is_empty() {
        return None;
    }
    let mut unknown = false;
    let mut candidate = path;
    loop {
        match match_bits(patterns, candidate, false) {
            Some(bits) => {
                let wanted = if candidate == path { kind } else { DIRECTORY };
                if bits & wanted != 0 {
                    return Some(true);
                }
            }
            None => unknown = true,
        }
        let Some((parent, _)) = candidate.rsplit_once('/') else {
            break;
        };
        // 許可 root は /workspace・/tmp/runner・/runner-home なので，成分が無くなれば打ち切り。
        if parent.is_empty() {
            break;
        }
        candidate = parent;
    }
    if unknown { None } else { Some(false) }
}

/// 1 pattern と 1 path を成分単位で照合する。対応外 syntax は None を返し，呼び出し側は候補を絞らない側へ置く。
/// 「この pattern が該当する file を file として選べるか」を返す。
/// 明示された末尾 `**` は直前のパス自体にも一致する。search.ts が捨てるのは
/// 実際にディレクトリだった場合だけ。暗黙の子孫検索とは区別する（実測は v124）。
pub fn matches(pattern: &str, path: &str) -> Option<bool> {
    selects(&[pattern.to_string()], path)
}

/// pattern と path が成分単位で一致するか。末尾 `/` は成分数に影響しない。
fn selects_segment(pattern: &str, path: &str, explicit: bool) -> Option<bool> {
    if pattern.contains(UNSUPPORTED) || pattern.len() > MAX_BYTES || path.len() > MAX_BYTES {
        return None;
    }
    // ** が途中にないときは，成分の対応は一意で探索表を作る必要がない．
    // 暗黙の /** は少なくとも1成分の子孫を要求する．
    let pattern = pattern.trim_end_matches('/');
    let prefix = if explicit {
        pattern
    } else {
        pattern.strip_suffix("/**")?
    };
    if !prefix.contains("**") {
        let mut parts = path.split('/');
        for component in prefix.split('/') {
            if !parts.next().is_some_and(|v| segment_matches(component, v)) {
                return Some(false);
            }
        }
        return Some(parts.next().is_none() == explicit);
    }
    let pattern_parts: Vec<&str> = pattern.split('/').collect();
    let path_parts: Vec<&str> = path.split('/').collect();
    Some(visit(
        &pattern_parts,
        &path_parts,
        explicit,
        0,
        0,
        &mut BTreeMap::new(),
    ))
}

fn visit(
    pattern: &[&str],
    path: &[&str],
    explicit: bool,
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
            // 暗黙の ** は子孫だけ。明示した ** は 0 成分でも一致する。
            explicit || vi < path.len()
        } else {
            // 中間・先頭の ** は 0 成分以上を消費する。
            visit(pattern, path, explicit, pi + 1, vi, memo)
                || (vi < path.len() && visit(pattern, path, explicit, pi, vi + 1, memo))
        }
    } else {
        vi < path.len()
            && segment_matches(pattern[pi], path[vi])
            && visit(pattern, path, explicit, pi + 1, vi + 1, memo)
    };
    memo.insert((pi, vi), result);
    result
}

/// path の 1 成分を照合する。* は 1 成分内なら何度でも，? は 1 文字，[..] は字符クラス。
fn segment_matches(pattern: &str, value: &str) -> bool {
    if !has_glob(pattern) {
        return pattern == value;
    }
    // * だけの場合，両端を固定して各中間部分の最左の出現を取る．
    // より遅い位置を選んでも次の部分に使える文字数は増えない．
    if !pattern.contains(['?', '[']) {
        let mut parts = pattern.split('*');
        let prefix = parts.next().unwrap();
        let suffix = parts.next_back().expect("at least one wildcard");
        let Some(mut rest) = value
            .strip_prefix(prefix)
            .and_then(|v| v.strip_suffix(suffix))
        else {
            return false;
        };
        for part in parts.filter(|p| !p.is_empty()) {
            let Some((_, tail)) = rest.split_once(part) else {
                return false;
            };
            rest = tail;
        }
        return true;
    }
    let pattern: Vec<char> = pattern.chars().collect();
    let mut reachable = vec![false; value.chars().count() + 1];
    reachable[0] = true;
    let mut i = 0;
    // reachable[j] は処理済みのパターンが先頭 j 文字全体に一致すること．
    while i < pattern.len() {
        let token = pattern[i];
        i += 1;
        if token == '*' {
            for j in 1..reachable.len() {
                reachable[j] |= reachable[j - 1];
            }
            continue;
        }
        let negated = token == '[' && pattern.get(i) == Some(&'!');
        let mut class = &pattern[0..0];
        if token == '[' {
            i += usize::from(negated);
            let Some(width) = pattern[i..].iter().position(|&c| c == ']') else {
                return false;
            };
            if width == 0 {
                return false;
            }
            class = &pattern[i..i + width];
            i += width + 1;
        }
        // 右から更新すると直前の行の j-1 を上書きしない．
        for (j, c) in (1..reachable.len()).rev().zip(value.chars().rev()) {
            reachable[j] = reachable[j - 1]
                && match token {
                    '?' => true,
                    '[' => in_class(class, c) != negated,
                    x => x == c,
                };
        }
        reachable[0] = false;
    }
    reachable[reachable.len() - 1]
}

fn in_class(mut class: &[char], c: char) -> bool {
    while let Some(&first) = class.first() {
        if class.len() >= 3 && class[1] == '-' {
            if (first..=class[2]).contains(&c) {
                return true;
            }
            class = &class[3..];
        } else {
            if first == c {
                return true;
            }
            class = &class[1..];
        }
    }
    false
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
        assert_eq!(matches("/workspace/dist/**", "/workspace/dist"), Some(true));
        assert_eq!(matches("/workspace/dist/", "/workspace/dist"), Some(false));
        assert_eq!(
            matches("/workspace/dist/**/", "/workspace/dist"),
            Some(false)
        );
        assert_eq!(matches("dist/*.txt/**", "dist/a.txt"), Some(true));
        assert_eq!(matches("dist/*/**", "dist"), Some(false));
        assert_eq!(matches("dist/**/**", "dist"), Some(true));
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
        // root 自身（単一 file 指定で root == path のとき）は空 name。`path[root.len() + 1..]` を
        // 直呼びすると root=`/` では先頭1文字を過剰に削るので、member 名と復元先の対応がずれる（CPS-1）。
        assert_eq!(relative_to("/workspace/dist", "/workspace/dist"), "");
        assert_eq!(relative_to("/", "/"), "");
        assert_eq!(
            relative_to("/workspace/dist/a.txt", "/workspace"),
            "dist/a.txt"
        );
        assert_eq!(selects(&patterns, "/workspace/a.txt"), Some(true));
        assert_eq!(selects(&patterns, "/tmp/runner/b.txt"), Some(true));
        assert_eq!(selects(&patterns, "/workspace/other"), Some(false));
    }

    #[test]
    fn cache_entries_follows_the_official_get_input_as_array_order() {
        // getInputAsArray の固定順序（dist L94885-94890）: 値全体 trim（L42043-42051）→ 改行分割 →
        // 行頭 `!` 直後の空白除去 → 各行 trim → 空行除去。保存側 `! dist/x.txt` と
        // 復元側 `!dist/x.txt` は公式では同じ列になる（レビュー CPS-2R）。
        let spaced = json!("dist/*\n! dist/x.txt\nvendor");
        let plain = json!("dist/*\n!dist/x.txt\nvendor");
        assert_eq!(cache_entries(&spaced), cache_entries(&plain));
        assert_eq!(cache_entries(&spaced), ["dist/*", "!dist/x.txt", "vendor"]);
        // list 入力も runner では改行区切りの env 値になるので同じ規則（空要素は落ちる）。
        assert_eq!(
            cache_entries(&json!(["dist/*", "! dist/x.txt", "", "vendor"])),
            ["dist/*", "!dist/x.txt", "vendor"]
        );
        // 順序が意味を持つ 2 箇所を切り分ける。まず **値全体 trim が split より前**:
        // 先頭行の leading whitespace は置換前に消えるので、`"  !  dist/x"` は `!` 始まりになり
        // `\s+` が効いて `!dist/x` になる。
        assert_eq!(cache_entries(&json!("  !  dist/x")), ["!dist/x"]);
        // 次に行内顺序: 2 行目は value trim の対象にならないので leading whitespace が残る。
        // 公式は置換（行頭 anchored）→ trim なので `!  dist/x`（内部の空白は残る）。
        // trim を先に行う実装だと `!dist/x` になり、公式より狭い一致になる。
        assert_eq!(
            cache_entries(&json!("dist\n  !  dist/x")),
            ["dist", "!  dist/x"]
        );
        // 値全体の trim は split より前。末尾の改行と先頭空白はまとめて消える。
        assert_eq!(cache_entries(&json!("   ! dist/x.txt\n")), ["!dist/x.txt"]);
        // `!` が複数ある行は先頭 1 箇所のみ（グローバルフラグ無し）: `!!` の次が空白でないと不変。
        assert_eq!(cache_entries(&json!("!!  dist/x")), ["!!  dist/x"]);
        // 空白集合は公式 trim（ECMAScript）と同じ。NBSP も `\s` なので落ちる。
        assert_eq!(cache_entries(&json!("!\u{00a0}dist/x")), ["!dist/x"]);
        // filesystem 正規化は version 入力列へ適用しない（別 version を保つ）。
        assert_ne!(
            cache_entries(&json!("dist")),
            cache_entries(&json!("./dist"))
        );
        assert_ne!(
            cache_entries(&json!("dist/**")),
            cache_entries(&json!("dist"))
        );
        // Artifact 側（entries）は行 trim のみの別規則。Cache 固有の `!` 正規化を混ぜていない。
        assert_eq!(entries(&spaced), ["dist/*", "! dist/x.txt", "vendor"]);
        assert_eq!(entries(&plain), ["dist/*", "!dist/x.txt", "vendor"]);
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
