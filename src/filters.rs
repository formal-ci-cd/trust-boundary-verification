//! 有限branch候補に対して，対応済みglobと順序付き否定filterを照合する．
//! 全branch文字列を列挙する処理ではなく，候補生成の代表性はmanifestへ残す．
use std::collections::BTreeMap;

/// 対応する*は/を越えず，**は/を越える．拡張patternは未対応として返す．
pub fn matches(pattern: &str, value: &str) -> Option<bool> {
    // 正規表現や拡張globを便宜的な別規則へ読み替えない．
    if pattern.contains(['[', ']', '+', '?', '{', '}', '\\']) {
        return None;
    }
    let p: Vec<_> = pattern.chars().collect();
    let v: Vec<_> = value.chars().collect();
    // iはpattern側，jはbranch側の読取り位置であり，同じ組の結果をmemoへ保存する．
    fn visit(
        p: &[char],
        v: &[char],
        i: usize,
        j: usize,
        memo: &mut BTreeMap<(usize, usize), bool>,
    ) -> bool {
        if let Some(result) = memo.get(&(i, j)) {
            return *result;
        }
        let result = if i == p.len() {
            j == v.len()
        } else {
            match p[i] {
                '*' => {
                    let recursive = p.get(i + 1) == Some(&'*');
                    let next = if recursive { i + 2 } else { i + 1 };
                    // まず0文字との一致を試し，必要なら1文字消費して同じ*へ戻る．
                    visit(p, v, next, j, memo)
                        || (j < v.len()
                            && (recursive || v[j] != '/')
                            && visit(p, v, i, j + 1, memo))
                }
                '?' => j < v.len() && v[j] != '/' && visit(p, v, i + 1, j + 1, memo),
                c => j < v.len() && v[j] == c && visit(p, v, i + 1, j + 1, memo),
            }
        };
        memo.insert((i, j), result);
        result
    }
    // 入力上限で再帰の深さも制限し，大きなpatternを切り捨てて照合しない．
    if p.len() > 256 || v.len() > 256 {
        return None;
    }
    Some(visit(&p, &v, 0, 0, &mut BTreeMap::new()))
}

/// branchesの順に評価し，後の!patternは除外，後の肯定patternは再度含める．
pub fn branch_filter(patterns: &[String], branch: &str) -> Option<bool> {
    if patterns.is_empty() {
        return Some(true);
    }
    let mut included = false;
    for pattern in patterns {
        let (exclude, pattern) = pattern
            .strip_prefix('!')
            .map(|p| (true, p))
            .unwrap_or((false, pattern));
        if matches(pattern, branch)? {
            included = !exclude;
        }
    }
    Some(included)
}

/// globの一致例を候補へ追加する．これを任意文字列全体の完全な代表とは呼ばない．
pub fn representative(pattern: &str) -> Option<String> {
    let pattern = pattern.strip_prefix('!').unwrap_or(pattern);
    matches(pattern, "")?;
    Some(
        pattern
            .replace("**", "example/nested")
            .replace('*', "example")
            .replace('?', "x"),
    )
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn slashes_and_order_are_preserved() {
        assert_eq!(matches("release/*", "release/a/b"), Some(false));
        assert_eq!(matches("release/**", "release/a/b"), Some(true));
        let p = vec!["release/**".into(), "!release/private/**".into()];
        assert_eq!(branch_filter(&p, "release/private/x"), Some(false));
        assert_eq!(branch_filter(&p, "release/public/x"), Some(true));
    }
}
