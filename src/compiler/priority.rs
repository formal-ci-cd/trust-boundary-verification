//! scope・keyの順位と作成時刻の比較を，順位内の平衡木と順位間の累積和で共有する．
use super::{and, not, or};
use std::collections::BTreeMap;

pub(super) struct Candidate<'a> {
    pub id: &'a str,
    pub available: &'a str,
    pub rank: (usize, usize),
}

/// 旧式の「自分より上位，または同順位かつ新しい候補が存在しない」と同値．
/// 同じIDは同じepochを参照する．同率なら全員を残し，選択IVARの自由度を保つ．
pub(super) fn winners(
    rows: &[Candidate<'_>],
    mut define: impl FnMut(String) -> String,
) -> Vec<String> {
    let mut groups: BTreeMap<_, Vec<usize>> = BTreeMap::new();
    for (i, row) in rows.iter().enumerate() {
        groups.entry(row.rank).or_default().push(i);
    }
    let mut result = vec![String::new(); rows.len()];
    let mut higher = "FALSE".to_string();
    for ids in groups.values() {
        // epochの下限は0．不在候補の代理値0だけでは選択を許さない．
        let mut layer: Vec<_> = ids
            .iter()
            .map(|&i| {
                let r = &rows[i];
                define(format!(
                    "case {} : {}_epoch; TRUE : 0; esac",
                    r.available, r.id
                ))
            })
            .collect();
        while layer.len() > 1 {
            layer = layer
                .chunks(2)
                .map(|pair| match pair {
                    [a, b] => define(format!("case {a} > {b} : {a}; TRUE : {b}; esac")),
                    [a] => a.clone(),
                    _ => unreachable!(),
                })
                .collect();
        }
        for &i in ids {
            let r = &rows[i];
            result[i] = define(and([
                r.available.to_owned(),
                not(&higher),
                format!("{}_epoch = {}", r.id, layer[0]),
            ]));
        }
        higher = define(or(
            std::iter::once(higher).chain(ids.iter().map(|&i| rows[i].available.to_owned()))
        ));
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::smv::TransitionSystem;

    #[test]
    fn empty_and_tied_epochs_keep_the_pairwise_winners() {
        assert!(winners(&[], |_| panic!("unexpected definition")).is_empty());
        let mut ts = TransitionSystem::default();
        let names = ["a", "b", "c", "d", "a", "e"];
        let ranks = [(1, 1), (0, 2), (0, 2), (0, 2), (0, 3), (1, 1)];
        for id in names {
            ts.frozen(&format!("{id}_epoch"), "0..3", "free timestamp");
        }
        let flags: Vec<_> = (0..names.len()).map(|i| format!("enabled_{i}")).collect();
        for f in &flags {
            ts.frozen(f, "boolean", "free availability");
        }
        for reverse in [false, true] {
            let mut rows: Vec<_> = (0..names.len())
                .map(|i| Candidate {
                    id: names[i],
                    rank: ranks[i],
                    available: &flags[i],
                })
                .collect();
            if reverse {
                rows.reverse();
            }
            let shared = winners(&rows, |expr| {
                let label = format!("tmp_{}", ts.defines.len());
                ts.defines.insert(label.clone(), expr);
                label
            });
            for (i, r) in rows.iter().enumerate() {
                let beats = or(rows.iter().filter_map(|s| {
                    if s.rank < r.rank {
                        Some(s.available.to_owned())
                    } else if s.rank == r.rank && r.id != s.id {
                        Some(and([
                            s.available.to_owned(),
                            format!("{}_epoch > {}_epoch", s.id, r.id),
                        ]))
                    } else {
                        None
                    }
                }));
                let old = and([r.available.to_owned(), not(&beats)]);
                ts.properties.insert(
                    format!("same_{}_{i}", u8::from(reverse)),
                    format!("AG ({old} <-> {})", shared[i]),
                );
            }
        }
        // All 2^6 × 4^5 initial valuations. No reachable-state restriction.
        ts.boolean("dummy", false, "nonempty model");
        let dir = std::env::temp_dir().join(format!("tbv-priority-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("check.smv"), ts.render()).unwrap();
        let answer =
            crate::verification::verify(&dir.join("check.smv"), &dir.join("result.log"), 30)
                .unwrap();
        assert_eq!(answer.initial_states_nonempty, Some(true));
        assert_eq!(answer.exit_code, Some(0));
        assert_eq!(answer.properties.len(), 12);
        assert!(answer.properties.iter().all(|p| p.value));
    }
}
