//! 正規化された絶対パスを対象に，順序付き Artifact glob の差集合を調べる．
//! 全パターンを並べた ε-NFA の状態集合が各パターンの同時進行を表す．
use super::{MAX_BYTES, UNSUPPORTED, in_class, negation};
use std::collections::{BTreeSet, HashMap, VecDeque};

#[derive(Debug, PartialEq)]
pub(crate) enum Decision {
    Witness(String),
    Empty,
    Unknown,
}

enum Token {
    Literal(char),
    Any,
    Class(Vec<char>, bool),
    Star,
    Deep,
    End(bool),
}

#[derive(Default)]
struct Machine {
    tokens: Vec<Token>,
    starts: Vec<usize>,
    roots: Vec<String>,
}

impl Machine {
    // 成分の末尾に / を置く．最終成分の / だけは仮想的に読み，パス長に含めない．
    fn compile(patterns: &[String]) -> Option<Self> {
        use Token::*;
        let mut m = Self::default();
        'pattern: for pattern in patterns {
            let (excluded, text) = negation(pattern);
            let base = text.trim_end_matches('/');
            let implicit = text.ends_with('/') || !base.ends_with("/**");
            if !text.starts_with('/')
                || text.contains(UNSUPPORTED)
                || text.len() > MAX_BYTES
                || (implicit && base.len() + 3 > MAX_BYTES)
            {
                return None;
            }
            if !excluded {
                m.roots
                    .push(super::search_path(pattern).unwrap_or_else(|| "/".to_owned()));
            }
            let start = m.tokens.len();
            for part in base.split('/') {
                if part == "**" {
                    m.tokens.push(Deep);
                    continue;
                }
                let mut chars = part.chars().peekable();
                while let Some(c) = chars.next() {
                    m.tokens.push(match c {
                        '*' => Star,
                        '?' => Any,
                        '[' => {
                            let negative = chars.next_if_eq(&'!').is_some();
                            let mut class = Vec::new();
                            while let Some(c) = chars.next_if(|c| *c != ']') {
                                class.push(c);
                            }
                            // segment_matches は不正なクラスに常に false を返す．
                            if class.is_empty() || chars.next().is_none() {
                                m.tokens.truncate(start);
                                continue 'pattern;
                            }
                            Class(class, negative)
                        }
                        _ => Literal(c),
                    });
                }
                m.tokens.push(Literal('/'));
            }
            // 末尾 / のみ「少なくとも一つ子がある」を要求する．
            if text.ends_with('/') {
                m.tokens.extend([Any, Star, Literal('/')]);
            }
            if implicit {
                m.tokens.push(Deep);
            }
            m.tokens.push(End(!excluded));
            m.starts.push(start);
        }
        Some(m)
    }

    // 追跡名は完全一致，通常ファイルは子孫も除外．メタ文字もそのまま照合する．
    fn forbid(&mut self, path: &str, descendants: bool) {
        self.starts.push(self.tokens.len());
        self.tokens.extend(path.chars().map(Token::Literal));
        self.tokens.push(Token::Literal('/'));
        if descendants {
            self.tokens.push(Token::Deep);
        }
        self.tokens.push(Token::End(false));
    }

    fn step(&self, states: &[usize], c: char) -> Vec<usize> {
        use Token::*;
        let mut next = Vec::new();
        for &i in states {
            let mut j = match &self.tokens[i] {
                Literal(x) if c == *x => i + 1,
                Any if c != '/' => i + 1,
                Class(class, neg) if c != '/' && in_class(class, c) != *neg => i + 1,
                Star if c != '/' => i,
                Deep => i,
                _ => continue,
            };
            // 遷移先は i または i+1 で単調．先の ε 閉包で処理済みなら重ねない．
            if next.last().is_some_and(|&last| last >= j) {
                continue;
            }
            next.push(j);
            while matches!(self.tokens[j], Star) || (c == '/' && matches!(self.tokens[j], Deep)) {
                j += 1;
                next.push(j);
            }
        }
        next
    }

    fn accepts(&self, states: &[usize]) -> bool {
        // 通常ファイルについては最後に一致した指定が勝つ．
        states
            .iter()
            .rev()
            .find_map(|&i| match self.tokens[i] {
                Token::End(keep) => Some(keep),
                _ => None,
            })
            .unwrap_or(false)
    }

    // 文字比較の結果が変わり得る区間の先頭だけを探索する．各区間の最小文字は
    // UTF-8 でも最短なので，長さ制限を満たす経路が代表文字への置換で失われない．
    fn alphabet(&self, states: &[usize]) -> BTreeSet<char> {
        let mut letters = BTreeSet::from(['\x01', '\u{e000}']);
        let mut cut = |c: char| {
            if c != '\0' {
                letters.insert(c);
            }
            if let Some(after) = char::from_u32(c as u32 + 1) {
                letters.insert(after);
            }
        };
        cut('.');
        cut('/');
        for &i in states {
            match &self.tokens[i] {
                Token::Literal(c) => cut(*c),
                Token::Class(class, _) => class.iter().copied().for_each(&mut cut),
                _ => {}
            }
        }
        letters
    }

    fn search(&self, hidden: bool, mut budget: usize) -> Decision {
        // 成分の状態は空，"."，".."，通常名，隠し名の5通り．同じ積状態に
        // 短い経路で到着し直した場合だけ再探索し，バイト長の差を保存する．
        let mut queue = VecDeque::from([(self.step(&self.starts, '/'), 0u8, String::from("/"))]);
        let mut shortest = HashMap::new();
        while let Some((states, part, path)) = queue.pop_front() {
            let letters = self.alphabet(&states);
            let Some(left) = budget.checked_sub((letters.len() + 1) * (states.len() + 1)) else {
                return Decision::Unknown;
            };
            budget = left;
            for c in std::iter::once('a').chain(letters) {
                let after = match c {
                    '/' if part < 3 => continue,
                    // 隠し成分も探索起点より上にある場合だけ通過可能．その場合，
                    // 有効な正指定はここまで全てリテラルであり，NFA位置が接頭辞を特定する．
                    '/' if part == 4
                        && !hidden
                        && self.roots.iter().any(|p| super::is_within(&path, p)) =>
                    {
                        continue;
                    }
                    '/' => 0,
                    '.' if part < 2 => part + 1,
                    _ if part == 1 || part == 2 || part == 4 => 4,
                    _ => 3,
                };
                let next = self.step(&states, c);
                if next.is_empty() {
                    continue;
                }
                if c == '/' && self.accepts(&next) {
                    return Decision::Witness(path);
                }
                let len = path.len() + c.len_utf8();
                if len > MAX_BYTES {
                    continue;
                }
                let best = shortest.entry((next.clone(), after)).or_insert(usize::MAX);
                if len < *best {
                    *best = len;
                    let mut name = path.clone();
                    name.push(c);
                    queue.push_back((next, after, name));
                }
            }
        }
        Decision::Empty
    }
}

pub(crate) fn decide<'a>(
    patterns: &[String],
    hidden: bool,
    tracked: impl Iterator<Item = &'a str>,
    regular: impl Iterator<Item = &'a str>,
) -> Decision {
    let Some(mut m) = Machine::compile(patterns) else {
        return Decision::Unknown;
    };
    for path in tracked {
        m.forbid(path, false);
    }
    for path in regular {
        m.forbid(path.trim_end_matches('/'), true);
    }
    m.search(hidden, 2_000_000)
}

#[cfg(test)]
mod tests {
    use super::{Decision::*, *};
    use crate::artifact_path::selects;

    fn solve(patterns: &[&str], hidden: bool, tracked: &[&str], regular: &[&str]) -> Decision {
        let patterns = patterns.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        let answer = decide(
            &patterns,
            hidden,
            tracked.iter().copied(),
            regular.iter().copied(),
        );
        if let Witness(path) = &answer {
            assert_eq!(
                selects(&patterns, path),
                Some(true),
                "{patterns:?} {path:?}"
            );
            assert!(!tracked.contains(&path.as_str()));
            assert!(
                !regular
                    .iter()
                    .any(|p| crate::artifact_path::is_within(path, p))
            );
            assert!(hidden || !crate::artifact_path::hidden_on_walk(&patterns, path));
        }
        answer
    }

    #[test]
    fn automaton_agrees_with_file_bit_for_ordered_globs() {
        let parts = ["a", "b", ".h", "é", "abc"];
        let mut paths = vec![String::from("/d")];
        for _ in 0..3 {
            let extra: Vec<_> = paths
                .iter()
                .flat_map(|p| parts.map(|c| format!("{p}/{c}")))
                .collect();
            paths.extend(extra);
        }
        paths.sort();
        paths.dedup();
        let globs = [
            "a", "a/", "*", "**", "**/", "**/**", "**/*a", "?/**/*", "[!a-c]", "[a-é]", "a**c",
            "*?*", "[", "[]", "[!]", "[.a]*",
        ];
        assert_eq!(paths.len(), 156);
        for positive in globs {
            for negative in globs {
                let patterns = [
                    format!("/d/{positive}"),
                    format!("!/d/{negative}"),
                    "/d/b/a".into(),
                ];
                let m = Machine::compile(&patterns).unwrap();
                for path in &paths {
                    let states = path
                        .chars()
                        .chain(['/'])
                        .fold(m.starts.clone(), |s, c| m.step(&s, c));
                    assert_eq!(
                        Some(m.accepts(&states)),
                        selects(&patterns, path),
                        "{patterns:?} {path}"
                    );
                }
            }
        }
    }

    #[test]
    fn search_matches_exhaustive_finite_languages() {
        // 正の形だけで定義域を4名に制限し，最後に全ての子孫を除く．
        let names = ["/d/aa", "/d/ab", "/d/ba", "/d/bb"];
        for exclude in ["!/d/a?", "!/d/?b", "!/d/**/aa", "!/d/b*", "!/d/??"] {
            for restore in ["/d/aa", "/d/b[ab]", "/d/[ab]b", "/d/a[ab]"] {
                let specs = ["/d/[ab][ab]", exclude, restore, "!/d/*/"];
                let patterns = specs.map(String::from);
                for mask in 0..16 {
                    let tracked: Vec<_> = names
                        .iter()
                        .enumerate()
                        .filter(|(i, _)| mask & (1 << i) != 0)
                        .map(|(_, &name)| name)
                        .collect();
                    let expected = names
                        .iter()
                        .any(|p| !tracked.contains(p) && selects(&patterns, p) == Some(true));
                    match (solve(&specs, false, &tracked, &[]), expected) {
                        (Witness(name), true) => assert!(names.contains(&name.as_str())),
                        (Empty, false) => {}
                        other => panic!("{other:?} {specs:?} {tracked:?}"),
                    }
                }
            }
        }
    }

    #[test]
    fn ordered_complements_and_literal_forbidden_paths() {
        let solve_plain = |p: &[&str]| solve(p, false, &[], &[]);
        assert_eq!(solve_plain(&["/d/**/[ab]", "!/d/**/a", "!/d/**/b"]), Empty);
        assert_eq!(
            solve_plain(&["/d/*", "!/d/**", "/d/a", "!/d/a/"]),
            Witness("/d/a".into())
        );
        assert_eq!(solve_plain(&["/d/[.]*"]), Empty);
        assert_eq!(solve(&["/d/.a"], true, &[], &[]), Witness("/d/.a".into()));
        assert_eq!(
            solve(&["/d/[ab]", "!/d/*/"], false, &["/d/a", "/d/b"], &[]),
            Empty
        );
        assert_eq!(solve(&["/d/[ab]"], false, &[], &["/d/a", "/d/b"]), Empty);
        assert!(matches!(
            solve(&["/d/a/"], false, &["/d/a"], &[]),
            Witness(_)
        ));
        assert_eq!(
            solve(&["/d/[ab]"], false, &[], &["/d/*"]),
            Witness("/d/a".into())
        );
        assert_eq!(
            solve_plain(&["/d/[あ-お]", "!/d/[あ-え]"]),
            Witness("/d/ぉ".into())
        );
    }

    #[test]
    fn hidden_parent_is_not_part_of_the_walk_unless_a_broader_root_exists() {
        let specific = "/d/.nested/sub/*";
        assert!(matches!(solve(&[specific], false, &[], &[]), Witness(_)));
        for patterns in [
            vec![specific, "/d/unrelated*"],
            vec!["/d/unrelated*", specific],
        ] {
            let mut patterns = patterns;
            patterns.push("!/d/unrelated*");
            assert_eq!(solve(&patterns, false, &[], &[]), Empty);
        }
        assert_eq!(solve(&["/d/.nested/**"], false, &[], &[]), Empty);
        assert!(matches!(
            solve(&["/d/.nested/sub/*", "!/d/*/file"], false, &[], &[]),
            Witness(_)
        ));
    }

    #[test]
    fn byte_limit_and_inconclusive_search() {
        // 4文字とも ASCII 以外を要求．最短の実パスは 256 / 257 バイト．
        let blocked = "!/*/*[\x01-\x7f]*";
        let fits = format!("/{}/????", "a".repeat(246));
        let over = format!("/{}/????", "a".repeat(247));
        let Witness(path) = solve(&[&fits, blocked], false, &[], &[]) else {
            panic!()
        };
        assert_eq!(path.len(), MAX_BYTES);
        assert_eq!(solve(&[&over, blocked], false, &[], &[]), Empty);
        let long = format!("/{}?", "a".repeat(252));
        assert_eq!(solve(&[&long], false, &[], &[]), Unknown);
        assert_eq!(solve(&["/d/{a,b}"], false, &[], &[]), Unknown);
        assert_eq!(
            Machine::compile(&["/d/*".into()]).unwrap().search(false, 0),
            Unknown
        );
    }
}
