//! Cacheの検索順位とmodeを，SMV生成から独立した規則として保持する．
//! object存在・scope・version・保存時刻はcompilerがSMVの状態式として組み合わせる．

/// 主key完全一致→主key prefix→restore-keysの記述順で，小さい順位を優先する．
pub fn key_rank(saved: &str, requested: &str, restore_keys: &[String]) -> Option<usize> {
    // 主keyの完全一致を順位0とし，ほかの候補より先に採用する．
    if saved == requested {
        return Some(0);
    }
    // 主key自体のprefix一致は，restore-keysより先の順位1とする．
    if saved.starts_with(requested) {
        return Some(1);
    }
    // restore-keyごとに2つの順位を割り当て，そのkeyの完全一致とprefix一致を区別する．
    for (index, prefix) in restore_keys.iter().enumerate() {
        // 同じrestore-key内でも完全一致をprefix一致より優先する．
        if saved == prefix {
            return Some(2 + index * 2);
        }
        if saved.starts_with(prefix) {
            return Some(3 + index * 2);
        }
    }
    // 一致しない保存物は，検索候補へ含めない．
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rank_preserves_primary_key_and_restore_order() {
        let keys = vec!["first".into(), "second".into()];
        assert_eq!(key_rank("main", "main", &keys), Some(0));
        assert_eq!(key_rank("main-x", "main", &keys), Some(1));
        assert!(key_rank("first-x", "main", &keys) < key_rank("second", "main", &keys));
        assert_eq!(key_rank("unrelated", "main", &keys), None);
    }
}
