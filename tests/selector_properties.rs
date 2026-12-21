//! Generated finite checks. No host file or workflow is read.
use workflow_smv::{artifact_name as name, artifact_path as path};

fn words(alphabet: &[&str], max: usize) -> Vec<String> {
    let mut out = vec![String::new()];
    let mut batch = vec![String::new()];
    for _ in 0..max {
        let mut next = Vec::new();
        for head in batch {
            for suffix in alphabet {
                next.push(format!("{head}{suffix}"));
            }
        }
        out.extend(next.clone());
        batch = next;
    }
    out
}

#[test]
fn relative_and_join_preserve_every_child_with_or_without_a_directory_suffix() {
    let parts = words(&["a", "0", "青", "🐧"], 3);
    for root in ["/", "/workspace", "/workspace/dist", "/tmp/runner/あ"] {
        for suffix in ["", "/", "//"] {
            let base = format!("{root}{suffix}");
            assert!(path::is_within(root, &base));
            assert_eq!(path::relative_to(root, &base), "");
            assert_eq!(path::join(&base, ""), root);
            for leaf in parts.iter().skip(1) {
                for child in [leaf.clone(), format!("{leaf}/nested")] {
                    let abs = format!("{}/{child}", root.trim_end_matches('/'));
                    assert!(path::is_within(&abs, &base));
                    assert_eq!(path::join(&base, &child), abs);
                    assert_eq!(path::relative_to(&abs, &base), child);
                }
            }
            if root != "/" {
                assert!(!path::is_within(&format!("{root}extra/file"), &base));
            }
        }
    }
}

// Independent recursive specification over a deliberately small token language.
fn spec(tokens: &[usize], text: &str) -> bool {
    let Some((&head, tail)) = tokens.split_first() else {
        return text.is_empty();
    };
    if head == 2 {
        return spec(tail, text)
            || text
                .chars()
                .next()
                .is_some_and(|c| spec(tokens, &text[c.len_utf8()..]));
    }
    let Some(c) = text.chars().next() else {
        return false;
    };
    let hit = match head {
        0 => c == 'a',
        1 => c == '青',
        3 => true,
        4 => ('a'..='c').contains(&c),
        5 => c != 'a',
        6 => c == 'b' || c == '青',
        _ => unreachable!(),
    };
    hit && spec(tail, &text[c.len_utf8()..])
}

#[test]
fn wildcard_and_class_selection_matches_a_finite_language() {
    let alphabet = ["a", "青", "*", "?", "[a-c]", "[!a]", "[b青]"];
    let samples = words(&["a", "b", "青"], 3);
    for len in 1..=4 {
        for mut number in 0..alphabet.len().pow(len) {
            let tokens: Vec<_> = (0..len)
                .map(|_| {
                    let i = number % alphabet.len();
                    number /= alphabet.len();
                    i
                })
                .collect();
            let pattern = tokens.iter().map(|i| alphabet[*i]).collect::<String>();
            let file = format!("/workspace/{pattern}");
            for data in samples.iter().skip(1) {
                let expected = Some(spec(&tokens, data));
                assert_eq!(
                    path::matches(&file, &format!("/workspace/{data}")),
                    expected,
                    "{pattern} {data}"
                );
                if !pattern.contains("**") {
                    assert_eq!(name::matches(&pattern, data), expected, "{pattern} {data}");
                }
            }
        }
    }
}

#[test]
fn include_exclude_and_directory_bits_have_distinct_meanings() {
    for stem in words(&["x", "A", "青"], 3).iter().skip(1) {
        let root = format!("/workspace/{stem}");
        let sub = format!("{root}/leaf");
        let dir = format!("{root}/");
        let neg = format!("!{sub}");
        assert_eq!(path::matches(&dir, &root), Some(false));
        assert_eq!(path::matches(&dir, &sub), Some(true));
        assert_eq!(
            path::selects(&[dir.clone(), neg.clone()], &sub),
            Some(false)
        );
        assert_eq!(
            path::selects(&[dir.clone(), neg.clone(), sub.clone()], &sub),
            Some(true)
        );
        // Cache can re-include an implicitly archived descendant through the selected parent.
        assert_eq!(path::cache_selects(&[dir, neg], &sub), Some(true));
        for i in 0..=5 {
            let spec = format!("{}{root}", "!".repeat(i));
            assert_eq!(path::is_excluded(&spec), i % 2 == 1);
            assert_eq!(path::body(&spec), root);
        }
    }
}

#[test]
fn step_tokens_and_expression_validity_survive_spelling_changes() {
    use workflow_smv::expression::{Scope, has_unverifiable_expression, references_steps_context};
    for mask in 0..32 {
        let token: String = "steps"
            .chars()
            .enumerate()
            .map(|(i, c)| {
                if mask & (1 << i) == 0 {
                    c
                } else {
                    c.to_ascii_uppercase()
                }
            })
            .collect();
        for space in [" ", "\t", "\n", "\u{3000}", "\u{a0}"] {
            assert!(references_steps_context(&format!(
                "({space}{token}.p.outputs.value)"
            )));
            assert!(!references_steps_context(&format!(
                "'a'' {token}.p.outputs.value'"
            )));
            assert!(!references_steps_context(&format!("env.{token}")));
            for affix in ["X", "1", "_"] {
                assert!(!references_steps_context(&format!("{affix}{token}.p")));
                assert!(!references_steps_context(&format!("{token}{affix}.p")));
            }
        }
        for bad in ["0", "0x", "-a", "2wrong"] {
            let expr = format!("true || {token}.{bad}.outputs.artifact-id");
            assert!(
                has_unverifiable_expression(&expr, Scope::StepsWith),
                "{expr}"
            );
        }
    }
    for digit in 0..8 {
        let small = format!("0o3777777777{digit}");
        assert!(
            !has_unverifiable_expression(&small, Scope::StepsWith),
            "{small}"
        );
        assert!(has_unverifiable_expression(
            &format!("true || 0o4000000000{digit}"),
            Scope::StepsWith
        ));
    }
}

#[test]
fn ordered_cache_primary_and_fallback_keys() {
    use workflow_smv::cache::key_rank;
    let keys = words(&["b", "x", "7"], 2);
    for main in &keys[1..] {
        for first in &keys[1..] {
            for second in &keys[1..] {
                for saved in &keys[1..] {
                    let restore = [first.clone(), second.clone()];
                    let expected = [main, first, second]
                        .into_iter()
                        .enumerate()
                        .filter(|(_, p)| saved.starts_with(p.as_str()))
                        .map(|(i, p)| i * 2 + usize::from(saved != p))
                        .min();
                    assert_eq!(key_rank(saved, main, &restore), expected);
                }
            }
        }
    }
}
