//! `actions/download-artifact` の `pattern` が artifact **名** を選ぶ規則。
//!
//! 公式 v8 は保存済み artifact 名の一覧に対して Minimatch を使う。ファイル用の
//! [`crate::artifact_path::selects`] は `implicitDescendants`（末尾 `/**` の補完）と
//! MatchKind の file/directory ビットを持つため、名前照合へそのまま流用しない。
//!
//! ここでは Minimatch の既定（`dot: false`・globstar 有効）に沿って、segment 内の `*`・`?`・
//! `[...]` と segment を跨ぐ `**` を実装する。brace 展開・extglob・先頭 `!` の negation・
//! `\` escape は未移植なので [`unsupported`] が理由を返し、呼び出し側は診断を残す
//! （後続増分に残し、対応完了とは書かない）。name の厳密一致は glob の特殊形ではないので、
//! 単一 name 取得では使わない（[`crate::compiler`] 側の `obj.name == name` を維持）。
//! パターン照合と，新規保存時の名前検査は分ける．照合候補を削るだけではstepの
//! 失敗を表現できないため，作成側で名前の成否を処理する．

/// @actions/artifact の validateArtifactName．空名は構文処理側で診断する．
/// 未解決の式に含まれる演算子を展開済みの名前として検査しない．
/// 入力パスやdownloadのpattern，Cacheのkeyには適用しない．
pub(crate) fn forbidden_in_upload(name: &str) -> bool {
    !name.contains("${{")
        && name.contains(['"', ':', '<', '>', '|', '*', '?', '\r', '\n', '\\', '/'])
}

/// pattern を今回実装した意味だけで解釈できるかを確かめる。
/// 解釈しきれない構文は理由を返し、呼び出し側は対応済み診断を消さずに未対応のまま残す。
/// [`matches`] が `None` を返す形は必ずここで理由を返す（未対応を「一致なし」へ化やさない）。
pub fn unsupported(pattern: &str) -> Option<&'static str> {
    if pattern.contains('{') || pattern.contains('}') {
        return Some("brace 展開は未移植");
    }
    if pattern.contains('\\') {
        return Some("escape 指定は未移植");
    }
    // Minimatch の既定は `#` 始まりを comment とみなし、何にも一致させない。
    // 「一致しない」を装うより未対応として残すほうが安全側なので、ここで弾く。
    if pattern.starts_with('#') {
        return Some("# 始まりは Minimatch の comment 扱いで未移植");
    }
    if pattern.starts_with('!') {
        return Some("先頭 ! の negation は未移植");
    }
    if ["?(", "*(", "+(", "@(", "!("]
        .iter()
        .any(|group| pattern.contains(group))
    {
        return Some("extglob は未移植");
    }
    // `**` は segment 全体を占めるときだけ globstar（Minimatch の parseGlob の規則）。
    if pattern
        .split('/')
        .any(|segment| segment.contains("**") && segment != "**")
    {
        return Some("segment 内に混在する ** は未移植");
    }
    let mut rest = pattern;
    while let Some(open) = rest.find('[') {
        // Minimatch は閉じ括弧のない `[` を literal に落とすが、意味の取り違えを避けたいので未移植にする。
        let Some(close) = rest[open + 1..].find(']') else {
            return Some("閉じ括弧のない文字クラスは未移植");
        };
        let body = &rest[open + 1..open + 1 + close];
        let body = body.strip_prefix(['!', '^']).unwrap_or(body);
        // POSIX 文字クラス（`[[:alpha:]]`）は入れ子になるため未移植。
        if body.contains("[:") {
            return Some("POSIX 文字クラスは未移植");
        }
        // 空クラスは解釈が定まらないため未移植（`[]]` は Minimatch の member 解釈なので許す）。
        if body.is_empty() {
            return Some("空の文字クラスは未移植");
        }
        // 逆向き range（`[z-a]`）は未移植。
        let chars: Vec<char> = body.chars().collect();
        let mut i = 0;
        while i + 2 < chars.len() {
            if chars[i + 1] == '-' && chars[i] > chars[i + 2] {
                return Some("逆向きの range は未移植");
            }
            i += 1;
        }
        rest = &rest[open + 1 + close + 1..];
    }
    None
}

/// artifact 名が pattern に一致するか。[`unsupported`] が理由を返す pattern は `None` とし、
/// 推測で一致も不一致も決めない（呼び出し側は parser 側で既に診断している）。
pub fn matches(pattern: &str, name: &str) -> Option<bool> {
    if unsupported(pattern).is_some() {
        return None;
    }
    let pattern: Vec<&str> = pattern.split('/').collect();
    let name: Vec<&str> = name.split('/').collect();
    glob_segments(&pattern, &name)
}

/// `/` で分けた segment 列を先頭から照合する。`**` は0個以上の segment に展開される。
fn glob_segments<'a>(pattern: &[&'a str], name: &[&'a str]) -> Option<bool> {
    let Some(head) = pattern.first() else {
        return Some(name.is_empty());
    };
    if *head == "**" {
        // `**` は0個以上の segment に展開されるが、Minimatch の globstar は `.` 始まりの
        // segment を跨がない（dot: false）。`.hidden` を黙って呑ませない。
        for skip in 0..=name.len() {
            if name[..skip].iter().any(|segment| segment.starts_with('.')) {
                break;
            }
            if glob_segments(&pattern[1..], &name[skip..])? {
                return Some(true);
            }
        }
        return Some(false);
    }
    let Some(first) = name.first() else {
        return Some(false);
    };
    if !segment_matches(head, first)? {
        return Some(false);
    }
    glob_segments(&pattern[1..], &name[1..])
}

/// 1つの segment を照合する。`*` は segment 内のみ（`/` は跨がない）。
/// `dot: false` なので、名前が `.` で始まる位置では wildcard を使えない（Minimatch が
/// 先頭に `(?!\.)` を付けるのと同じ規則）。
fn segment_matches(pattern: &str, name: &str) -> Option<bool> {
    let pattern: Vec<char> = pattern.chars().collect();
    let name: Vec<char> = name.chars().collect();
    if name.first() == Some(&'.') && !matches!(pattern.first(), Some('.')) {
        return Some(false);
    }
    let mut p = 0usize;
    let mut s = 0usize;
    // 直近の `*` の位置（不一致時に文字側を1つ進めて戻す）。
    let mut star: Option<(usize, usize)> = None;
    while s < name.len() {
        if p < pattern.len() {
            match pattern[p] {
                '*' => {
                    star = Some((p, s));
                    p += 1;
                    continue;
                }
                '?' => {
                    p += 1;
                    s += 1;
                    continue;
                }
                '[' => {
                    let (close, hit) = class_at(&pattern, p, name[s])?;
                    if hit {
                        p = close + 1;
                        s += 1;
                        continue;
                    }
                }
                literal => {
                    if literal == name[s] {
                        p += 1;
                        s += 1;
                        continue;
                    }
                }
            }
        }
        match star {
            Some((star_pattern, star_name)) => {
                // 不一致のたびに `*` の終端を1つ進める。更新しないと同じ探索位置へ
                // 戻り続けて終わらない（`matches("*-b", "part-b")` の対照）。
                star = Some((star_pattern, star_name + 1));
                s = star_name + 1;
                p = star_pattern + 1;
            }
            None => return Some(false),
        }
    }
    while p < pattern.len() && pattern[p] == '*' {
        p += 1;
    }
    Some(p == pattern.len())
}

/// `[` から文字クラスを解釈し、終端 `]` の添字と一致の有無を返す。
/// 先頭 `!` または `^` は否定クラス。直後の `]` は member（Minimatch と同じ解釈）。
fn class_at(pattern: &[char], open: usize, value: char) -> Option<(usize, bool)> {
    let mut i = open + 1;
    let mut negated = false;
    if matches!(pattern.get(i), Some('!') | Some('^')) {
        negated = true;
        i += 1;
    }
    let mut hit = false;
    let mut first = true;
    loop {
        let current = pattern.get(i)?;
        if *current == ']' && !first {
            return Some((i, hit != negated));
        }
        first = false;
        // `a-z` の範囲。終端直前の `-` は member として扱う。
        if pattern.get(i + 1) == Some(&'-') && pattern.get(i + 2).is_some_and(|next| *next != ']') {
            let (low, high) = (pattern[i], pattern[i + 2]);
            if low <= value && value <= high {
                hit = true;
            }
            i += 3;
            continue;
        }
        if *current == value {
            hit = true;
        }
        i += 1;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// 対応構文は理由を返さない。
    const SUPPORTED: &[&str] = &[
        "part-*", "*-b", "a?c", "[abc]-*", "**", "**/part", "part-a", "no-glob",
    ];

    #[test]
    fn only_documented_syntax_is_supported() {
        for pattern in SUPPORTED {
            assert_eq!(unsupported(pattern), None, "{pattern}");
        }
        for (pattern, reason) in [
            ("{part-a,part-b}", "brace 展開は未移植"),
            ("a\\*b", "escape 指定は未移植"),
            ("!part-a", "先頭 ! の negation は未移植"),
            ("@(part-a|part-b)", "extglob は未移植"),
            ("a**b", "segment 内に混在する ** は未移植"),
            ("part-[ab", "閉じ括弧のない文字クラスは未移植"),
        ] {
            assert_eq!(unsupported(pattern), Some(reason), "{pattern}");
        }
    }

    #[test]
    fn star_and_question_are_within_one_segment() {
        assert_eq!(matches("part-*", "part-a"), Some(true));
        assert_eq!(matches("part-*", "part-a/nested"), Some(false));
        assert_eq!(matches("part-*", "part"), Some(false));
        assert_eq!(matches("part/x", "part"), Some(false));
        assert_eq!(matches("**/x", "part"), Some(false));
        assert_eq!(matches("*-b", "part-b"), Some(true));
        assert_eq!(matches("a?c", "abc"), Some(true));
        assert_eq!(matches("a?c", "ac"), Some(false));
    }

    /// star のバックトラックが同じ探索位置へ戻り続けないこと（`*` の終端を進める）。
    /// 固定長より長い名前でも、末尾が一致しても、終わるまで進む。
    #[test]
    fn star_backtracking_advances_and_terminates() {
        assert_eq!(matches("*-b", "part-b"), Some(true));
        assert_eq!(matches("part-*", "part-long"), Some(true));
        assert_eq!(matches("part-*", "part-a-nested-name"), Some(true));
        assert_eq!(matches("*a*a", "abaca"), Some(true));
        assert_eq!(matches("*a*b", "abacb"), Some(true));
        assert_eq!(matches("*-b", "part-c"), Some(false));
        assert_eq!(matches("part-*x", "part-long"), Some(false));
    }

    #[test]
    fn character_class_keeps_ranges_and_negation() {
        assert_eq!(matches("[abc]-*", "b-x"), Some(true));
        assert_eq!(matches("[a-c]-*", "c-1"), Some(true));
        assert_eq!(matches("[a-c]-*", "d-1"), Some(false));
        assert_eq!(matches("[!a-c]-*", "d-1"), Some(true));
        assert_eq!(matches("[!a-c]-*", "b-1"), Some(false));
        assert_eq!(matches("part-]", "part-]"), Some(true));
    }

    #[test]
    fn globstar_spans_segments_and_dot_is_literal() {
        assert_eq!(matches("**", "part-a"), Some(true));
        assert_eq!(matches("**/part", "group/part"), Some(true));
        assert_eq!(matches("**/part", "part"), Some(true));
        assert_eq!(matches("*", ".hidden"), Some(false));
        assert_eq!(matches(".", ".hidden"), Some(false));
        assert_eq!(matches("[.]hidden", ".hidden"), Some(false));
        // globstar も dot:false に従う。`.` 始まりの segment を呑ませず、
        // 名前のほうは literal 指定で再現できる（false へ握り潰さない）。
        assert_eq!(matches("**", ".hidden"), Some(false));
        assert_eq!(matches(".hidden", ".hidden"), Some(true));
        assert_eq!(matches("**/part", "group/.hidden/part"), Some(false));
        assert_eq!(matches("**/part", "group/part"), Some(true));
    }

    /// `unsupported` が通す形は `matches` も必ず true か false を決め、未対応の形は
    /// 一致可否を返さない。両者の判定が食い違って「未対応＝一致なし」に化やさないこと。
    #[test]
    fn supported_and_match_decisions_never_disagree() {
        let shapes = [
            "*",
            "**",
            "part-*",
            "*-b",
            "[abc]",
            "[a-c]-*",
            "[!a-c]",
            "[!]]",
            "[a-]",
            "[]",
            "[z-a]",
            "[[:alpha:]]",
            "#bundle",
            "!part-a",
            "{part-a,part-b}",
            "part\\-a",
            "part**a",
            "part-[ab",
            "@(part-a|part-b)",
        ];
        for pattern in shapes {
            for name in ["part-a", "b", ".hidden", "group/part", "#bundle", "a", ""] {
                let decided = matches(pattern, name);
                if unsupported(pattern).is_none() {
                    assert!(
                        decided.is_some(),
                        "{pattern} / {name}: supported なのに一致可否を決められない"
                    );
                } else {
                    assert!(
                        decided.is_none(),
                        "{pattern} / {name}: 未対応なのに一致可否を返した（{decided:?}）"
                    );
                }
            }
        }
    }

    /// Minimatch の既定で `#` 始まりは comment。一致なしを装わず未対応として残す。
    #[test]
    fn leading_hash_is_unsupported_not_a_match() {
        assert_eq!(
            unsupported("#bundle"),
            Some("# 始まりは Minimatch の comment 扱いで未移植")
        );
        assert_eq!(matches("#bundle", "#bundle"), None);
        assert_eq!(matches("#bundle", "part-a"), None);
    }

    #[test]
    fn pattern_class_is_not_a_literal_bracket() {
        // `name` 欄の厳密一致はここで扱わない（compiler 側が `obj.name == name` を維持する）。
        // pattern として書いた `[...]` は文字クラスであり、角括弧そのものにはならない。
        assert_eq!(matches("a[b]", "a[b]"), Some(false));
        assert_eq!(matches("a[b]", "ab"), Some(true));
        assert_eq!(matches("a[bc]b", "a[b]b"), Some(false));
        assert_eq!(matches("a[bc]b", "abb"), Some(true));
    }
}

#[cfg(test)]
mod upload_validation {
    use super::forbidden_in_upload;

    #[test]
    fn upload_rejects_exactly_the_toolkit_character_set_for_resolved_ascii() {
        for c in 0u8..128 {
            let name = format!("part{}note", char::from(c));
            assert_eq!(
                forbidden_in_upload(&name),
                [10, 13, 34, 42, 47, 58, 60, 62, 63, 92, 124].contains(&c)
            );
        }
        assert!(!forbidden_in_upload("出力（試験）.zip"));
        assert!(!forbidden_in_upload("${{ matrix.a || matrix.b }}"));
    }
}
