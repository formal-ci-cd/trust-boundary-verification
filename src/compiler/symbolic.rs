//! 名前照合の有限値を実行全体で共有する．実ファイル名や秘密値の推定はしない．
use crate::{
    ir::{ModelInput, PathSource},
    smv::{TransitionSystem, and, or},
};
use std::{
    cell::RefCell,
    collections::{BTreeMap, BTreeSet},
};

/// None は固定部分の矛盾，TRUE は恒等，それ以外は実行時の一致条件．
pub(super) struct Names {
    tokens: BTreeMap<String, usize>,
    bounded: bool,
    // 候補生成時にはまだ現れない比較もあるので，参照した定数を集めてから宣言する．
    literals: RefCell<BTreeMap<String, usize>>,
    used: RefCell<BTreeSet<usize>>,
    limited: std::cell::Cell<bool>,
}
fn component(v: &str) -> bool {
    !matches!(v, "" | "." | "..")
        && !v.contains(['/', '\\', '\0', '\n', '\r'])
        && !v.contains("__tbv_")
}

impl Names {
    pub fn new(m: &ModelInput, values: &BTreeSet<String>) -> Result<Self, String> {
        if values.iter().any(|s| !component(s) || s.len() > 256) || values.len() > 64 {
            return Err("path-value: 1〜256 byteの単一成分を最大64種類指定できます".into());
        }
        let mut tokens = BTreeMap::new();
        for arg in m
            .jobs
            .iter()
            .flat_map(|j| &j.steps)
            .flat_map(|s| &s.path_inputs)
        {
            if matches!(arg.source, PathSource::Symbolic { .. }) {
                let next = tokens.len();
                tokens.entry(arg.value.clone()).or_insert(next);
            }
        }
        Ok(Self {
            tokens,
            bounded: !values.is_empty(),
            literals: RefCell::new(
                values
                    .iter()
                    .cloned()
                    .enumerate()
                    .map(|(i, v)| (v, i))
                    .collect(),
            ),
            used: Default::default(),
            limited: Default::default(),
        })
    }
    fn var(&self, id: usize) -> String {
        self.used.borrow_mut().insert(id);
        format!("path_class_{id}")
    }
    fn constant(&self, val: &str) -> Option<usize> {
        if !component(val) {
            return None;
        }
        let mut map = self.literals.borrow_mut();
        let n = map.len();
        if self.bounded {
            return map.get(val).copied();
        }
        Some(*map.entry(val.into()).or_insert(n))
    }
    pub fn declare(&self, ts: &mut TransitionSystem, input: &mut ModelInput) {
        let map = self.literals.borrow();
        // 各記号が異なる新しい値を取る場合と，互いに同じ値を取る場合の両方を含む．
        let size = map.len() + if self.bounded { 0 } else { self.tokens.len() };
        let used = self.used.borrow();
        for (key, id) in &self.tokens {
            if used.contains(id) {
                ts.frozen(
                    &format!("path_class_{id}"),
                    &format!("0..{}", size - 1),
                    key,
                );
            }
        }
        if !used.is_empty() {
            let kind = if self.bounded {
                "指定した有限値のみ"
            } else {
                "比較した定数と記号数分のその他の値"
            };
            input.diagnostic("path-equality-domain","model",&format!("{kind}．番号は0始まり，定数対応 {map:?}．名前の等値とCache版のパス列を照合．任意のファイル別名やglob一致は未確定"));
        }
        if self.limited.get() {
            input.diagnostic(
                "path-comparison-unexpressed",
                "model",
                "複合テンプレートの全一致候補は未表現．不達から安全性を推論しない",
            );
        }
    }
    fn pieces<'a>(&self, s: &'a str) -> (Vec<&'a str>, Vec<usize>) {
        let mut fixed = vec![];
        let mut refs = vec![];
        let mut rest = s;
        while let Some(start) = rest.find("__tbv_") {
            const LEN: usize = "__tbv_".len() + 64 + 2;
            let Some(token) = rest.get(start..start + LEN) else {
                break;
            };
            let Some(&id) = self.tokens.get(token) else {
                break;
            };
            fixed.push(&rest[..start]);
            refs.push(id);
            rest = &rest[start + LEN..];
        }
        fixed.push(rest);
        (fixed, refs)
    }
    fn literal_match(
        &self,
        parts: &[&str],
        ids: &[usize],
        literal: &str,
        budget: &mut usize,
    ) -> Option<String> {
        let rest = literal.strip_prefix(parts[0])?;
        let (&first, tail) = ids.split_first()?;
        if tail.is_empty() {
            let val = rest.strip_suffix(parts[1])?;
            let id = self.constant(val)?;
            return Some(format!("{} = {id}", self.var(first)));
        }
        let mut choices = vec![];
        for (offset, _) in rest.char_indices().skip(1) {
            if *budget == 0 {
                self.limited.set(true);
                break;
            }
            *budget -= 1;
            let (value, suffix) = rest.split_at(offset);
            if !component(value) {
                continue;
            }
            if let Some(next) = self.literal_match(&parts[1..], tail, suffix, budget)
                && let Some(id) = self.constant(value)
            {
                choices.push(and([format!("{} = {id}", self.var(first)), next]));
            }
        }
        (!choices.is_empty()).then(|| or(choices))
    }
    /// 有限値域なら異なる区切りの連結も，実際の文字列が一致する割当てだけを残す．
    fn finite_match(
        &self,
        left: (&[&str], &[usize]),
        right: (&[&str], &[usize]),
    ) -> Option<String> {
        let vars: Vec<usize> = left
            .1
            .iter()
            .chain(right.1)
            .copied()
            .collect::<BTreeSet<_>>()
            .into_iter()
            .collect();
        let map = self.literals.borrow();
        let count = map.len().saturating_pow(vars.len() as u32);
        if count > 4096 {
            self.limited.set(true);
            return None;
        }
        let values: Vec<_> = map.keys().collect();
        let mut choices = vec![];
        for mut n in 0..count {
            let mut assignment = BTreeMap::new();
            for &id in &vars {
                assignment.insert(id, n % values.len());
                n /= values.len();
            }
            let render = |(text, ids): (&[&str], &[usize])| {
                let mut result = text[0].to_owned();
                for (i, id) in ids.iter().enumerate() {
                    result.push_str(values[assignment[id]]);
                    result.push_str(text[i + 1]);
                }
                result
            };
            if render(left) == render(right) {
                choices.push(and(assignment
                    .into_iter()
                    .map(|(id, index)| format!("{} = {index}", self.var(id)))))
            }
        }
        (!choices.is_empty()).then(|| or(choices))
    }
    pub fn equal(&self, a: &str, b: &str) -> Option<String> {
        if a == b {
            return Some("TRUE".into());
        }
        if self.tokens.is_empty() || (!a.contains("__tbv_") && !b.contains("__tbv_")) {
            return None;
        }
        let (x, ix) = self.pieces(a);
        let (y, iy) = self.pieces(b);
        if ix.len().max(iy.len()) > 16 {
            self.limited.set(true);
            return None;
        }
        if ix.is_empty() && iy.is_empty() {
            return None;
        }
        if self.bounded
            && (ix.len().max(iy.len()) > 1 || (!ix.is_empty() && !iy.is_empty() && x != y))
        {
            return self.finite_match((&x, &ix), (&y, &iy));
        }
        if ix.is_empty() {
            return self.literal_match(&y, &iy, a, &mut 4096);
        }
        if iy.is_empty() {
            return self.literal_match(&x, &ix, b, &mut 4096);
        }
        if x == y {
            // 同形の複合式では各位置の一致が十分．境界をまたぐ等値は未表現．
            if ix.len() > 1 {
                self.limited.set(true)
            }
            return Some(and(ix
                .iter()
                .zip(iy)
                .filter(|(i, j)| **i != *j)
                .map(|(i, j)| format!("{} = {}", self.var(*i), self.var(j)))));
        }
        if (x[0].starts_with(y[0]) || y[0].starts_with(x[0]))
            && (x.last()?.ends_with(y.last()?) || y.last()?.ends_with(x.last()?))
        {
            self.limited.set(true)
        }
        None
    }
    pub fn paths(&self, a: &[String], b: &[String]) -> Option<String> {
        if a.is_empty() || b.is_empty() || a == b {
            return Some("TRUE".into());
        }
        if a.len() != b.len() {
            return None;
        }
        let mut guards = vec![];
        for (x, y) in a.iter().zip(b) {
            if x == y {
                continue;
            }
            if x.matches('/').count() != y.matches('/').count() {
                return None;
            }
            for (l, r) in x.split('/').zip(y.split('/')) {
                if l != r {
                    guards.push(self.equal(l, r)?)
                }
            }
        }
        Some(and(guards))
    }
}

/// 恒等条件では以前の式をそのまま残す．
pub(super) fn guard(expr: String, test: String) -> String {
    if test == "TRUE" {
        expr
    } else {
        and([expr, test])
    }
}
