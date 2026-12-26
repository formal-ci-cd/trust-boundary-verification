//! NuSMVの禁止式の極性を戻す．起点が不成立なら，そこからの結果を分類しない．
use super::PropertyResult;
use crate::smv::{RECEIPT_ENDINGS, delivery_queries, exact_delivery_queries, initial_outcome};
use serde::Serialize;
use serde_json::Value;
use std::collections::BTreeMap;

#[derive(Debug, Serialize)]
pub struct DeliveryPoints {
    pub saved: DeliveryPoint,
    pub sent: DeliveryPoint,
}

#[derive(Debug, Serialize)]
pub struct DeliveryPoint {
    pub reachable: bool,
    /// null はこの起点に到達する実行がないことを表す．
    pub from_entry: Option<ReceiptAlternatives>,
    /// 同じ初期状態から両方の復元に進めるか．未照会時・起点不成立時は省く．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub both_from_same_initial: Option<bool>,
}

#[derive(Debug, Serialize)]
pub struct ReceiptAlternatives {
    pub gain: bool,
    pub plain: bool,
    pub missing: bool,
    pub both_received: bool,
    pub gain_missing: bool,
    pub plain_missing: bool,
    pub three: bool,
    pub stuck: bool,
    /// 内側が一つの進入点で可能な全終了，外側が実現した組合せの一覧．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub exact_endings: Option<Vec<Vec<&'static str>>>,
}

fn checked_endings(exact: [bool; 8], r: &ReceiptAlternatives) -> Option<Vec<Vec<&'static str>>> {
    // 既存の肯定条件だけの照会は，その条件を含む全組合せの論理和と一致する．
    let observed = [
        r.stuck,
        r.gain,
        r.plain,
        r.both_received,
        r.missing,
        r.gain_missing,
        r.plain_missing,
        r.three,
    ];
    if r.stuck != exact[0] {
        return None;
    }
    for (subset, answer) in observed.iter().enumerate().skip(1) {
        if *answer != (1..8).any(|n| n & subset == subset && exact[n]) {
            return None;
        }
    }
    Some(
        (0..8)
            .filter(|&n| exact[n])
            .map(|n| {
                RECEIPT_ENDINGS
                    .into_iter()
                    .enumerate()
                    .filter_map(|(i, label)| (n & (1 << i) != 0).then_some(label))
                    .collect()
            })
            .collect(),
    )
}

fn point(
    prefix: &str,
    phase: &str,
    props: &Value,
    values: &BTreeMap<&str, Option<bool>>,
    initial: bool,
    exact: bool,
) -> Option<DeliveryPoint> {
    let at = format!("{prefix}_{phase}");
    let answer = |name: &str, expr: &str| {
        if props.get(name)?.as_str()? != expr {
            return None;
        }
        *values.get(expr)?
    };
    let mut reached = BTreeMap::new();
    for (name, expr) in delivery_queries(prefix, &at) {
        let value = answer(&name, &expr)?;
        reached.insert(name, value);
    }
    let name = format!("no_{at}_same_initial");
    let same = if initial {
        Some(answer(&name, &initial_outcome(&name)?)?)
    } else {
        None
    };
    let reachable = reached[&format!("no_{at}")];
    let hit = |s: &str| reached[&format!("no_{at}_entry_{s}")];
    let mut r = ReceiptAlternatives {
        gain: hit("gain"),
        plain: hit("plain"),
        missing: hit("missing"),
        both_received: hit("both_received"),
        gain_missing: hit("gain_missing"),
        plain_missing: hit("plain_missing"),
        three: hit("three"),
        stuck: hit("stuck"),
        exact_endings: None,
    };
    // 同じ起点からの到達があれば，各終了へ単独でも到達する．逆向きには推定しない．
    if reachable != (r.gain || r.plain || r.missing || r.stuck)
        || (r.both_received || same == Some(true)) && !(r.gain && r.plain)
        || r.both_received && same == Some(false)
        || r.gain_missing && !(r.gain && r.missing)
        || r.plain_missing && !(r.plain && r.missing)
        || r.three && !(r.both_received && r.gain_missing && r.plain_missing)
    {
        return None;
    }
    if exact {
        let mut sets = [false; 8];
        sets[0] = r.stuck;
        sets[7] = r.three;
        for (i, (name, expr)) in exact_delivery_queries(prefix, &at).enumerate() {
            sets[i + 1] = answer(&name, &expr)?;
        }
        r.exact_endings = Some(checked_endings(sets, &r)?);
    }
    Some(DeliveryPoint {
        reachable,
        from_entry: reachable.then_some(r),
        both_from_same_initial: same.filter(|_| reachable),
    })
}

pub(super) fn summarize(
    status: &str,
    map: &Value,
    rows: &[PropertyResult],
) -> Option<BTreeMap<String, DeliveryPoints>> {
    if !matches!(
        status,
        "completed-within-finite-model" | "completed-with-unknown-coverage"
    ) {
        return None;
    }
    let props = &map["properties"];
    let names = props.as_object()?;
    let count = names
        .keys()
        .filter(|n| n.starts_with("no_delivery_"))
        .count();
    if count == 0 {
        return None;
    }
    let mut values = BTreeMap::new();
    for row in rows {
        values
            .entry(row.expression.as_str())
            .and_modify(|v| *v = None)
            .or_insert(Some(!row.value));
    }
    let initial = names
        .keys()
        .any(|n| n.starts_with("no_delivery_") && n.ends_with("_same_initial"));
    let exact = names
        .keys()
        .any(|n| n.starts_with("no_delivery_") && n.contains("_entry_exact_"));
    let mut result = BTreeMap::new();
    for name in names.keys() {
        let Some(id) = name
            .strip_prefix("no_delivery_")
            .and_then(|s| s.strip_suffix("_saved"))
        else {
            continue;
        };
        let prefix = format!("delivery_{id}");
        let saved = point(&prefix, "saved", props, &values, initial, exact)?;
        let sent = point(&prefix, "sent", props, &values, initial, exact)?;
        if sent.reachable && !saved.reachable {
            return None;
        }
        result.insert(id.to_owned(), DeliveryPoints { saved, sent });
    }
    let per_object = 18 + 2 * usize::from(initial) + 12 * usize::from(exact);
    (count == result.len() * per_object).then_some(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    const OK: &str = "completed-with-unknown-coverage";

    fn sample(hits: &[&str], initial: bool) -> (Value, Vec<PropertyResult>) {
        let mut m = json!({"properties":{}});
        let mut rows = Vec::new();
        for phase in ["saved", "sent"] {
            let at = format!("delivery_object_2_{phase}");
            let mut q = delivery_queries("delivery_object_2", &at);
            if initial {
                let name = format!("no_{at}_same_initial");
                q.push((name.clone(), initial_outcome(&name).unwrap()));
            }
            for (n, expr) in q {
                m["properties"][&n] = json!(expr);
                let suffix = n.strip_prefix(&format!("no_{at}")).unwrap();
                rows.push(PropertyResult {
                    expression: expr,
                    value: !hits.contains(&suffix),
                });
            }
        }
        rows.reverse();
        (m, rows)
    }

    #[test]
    fn distinguish_absent_checkpoint_unknown_initial_and_known_missing() {
        let (m, r) = sample(&[], true);
        let d = summarize(OK, &m, &r).unwrap();
        let saved = &d["object_2"].saved;
        assert!(
            !saved.reachable
                && saved.from_entry.is_none()
                && saved.both_from_same_initial.is_none()
        );
        let (m, r) = sample(&["", "_entry_missing"], false);
        let d = summarize(OK, &m, &r).unwrap();
        let sent = &d["object_2"].sent;
        assert!(sent.reachable && sent.from_entry.as_ref().unwrap().missing);
        assert!(sent.both_from_same_initial.is_none());
    }

    #[test]
    fn never_construct_a_branch_by_combining_hits() {
        for same in [true, false] {
            let mut hits = vec!["", "_entry_gain", "_entry_plain"];
            if same {
                hits.push("_same_initial");
            }
            let (m, r) = sample(&hits, true);
            let d = summarize(OK, &m, &r).unwrap();
            let saved = &d["object_2"].saved;
            assert_eq!(saved.both_from_same_initial, Some(same));
            assert!(!saved.from_entry.as_ref().unwrap().both_received);
        }
    }

    #[test]
    fn exact_sets_reconstruct_all_256_families_including_no_entry() {
        for bits in 0u16..256 {
            let sets = std::array::from_fn(|n| bits & (1 << n) != 0);
            let any = |needed: usize| (0..8).any(|n| sets[n] && n & needed == needed);
            let mut r = ReceiptAlternatives {
                gain: any(1),
                plain: any(2),
                missing: any(4),
                both_received: any(3),
                gain_missing: any(5),
                plain_missing: any(6),
                three: any(7),
                stuck: sets[0],
                exact_endings: None,
            };
            let output = checked_endings(sets, &r).unwrap();
            let mut seen = 0u16;
            for item in output {
                let mask = usize::from(item.contains(&"gain"))
                    + 2 * usize::from(item.contains(&"plain"))
                    + 4 * usize::from(item.contains(&"missing"));
                assert_eq!(seen & (1 << mask), 0);
                seen |= 1 << mask;
            }
            assert_eq!(seen, bits);
            r.gain_missing = !r.gain_missing;
            assert!(checked_endings(sets, &r).is_none());
        }
    }

    #[test]
    fn changing_a_single_response_cannot_create_an_inconsistent_exact_summary() {
        let (mut m, mut rows) = sample(&["", "_entry_gain"], false);
        for phase in ["saved", "sent"] {
            let at = format!("delivery_object_2_{phase}");
            for (name, expression) in exact_delivery_queries("delivery_object_2", &at) {
                m["properties"][&name] = json!(&expression);
                rows.push(PropertyResult {
                    expression,
                    value: !name.ends_with("_exact_gain"),
                });
            }
        }
        let d = summarize(OK, &m, &rows).unwrap();
        let point = &d["object_2"].saved;
        assert_eq!(
            point.from_entry.as_ref().unwrap().exact_endings,
            Some(vec![vec!["gain"]])
        );
        let old = rows.last_mut().unwrap();
        old.value = false;
        assert!(summarize(OK, &m, &rows).is_none());
        rows.pop();
        assert!(summarize(OK, &m, &rows).is_none());
    }

    #[test]
    fn reject_invalid_status_inconsistent_answers_and_wrong_formula() {
        for hits in [
            vec![""],
            vec!["_entry_missing"],
            vec!["", "_entry_plain", "_entry_both_received"],
            vec!["", "_entry_gain", "_entry_three"],
            vec!["", "_entry_gain", "_entry_plain", "_entry_both_received"],
        ] {
            let (m, r) = sample(&hits, true);
            assert!(summarize(OK, &m, &r).is_none());
        }
        let (mut m, mut r) = sample(&["", "_entry_gain"], true);
        for status in [
            "timeout",
            "non-total-model",
            "empty-initial-domain",
            "verification-failed",
        ] {
            assert!(summarize(status, &m, &r).is_none());
        }
        assert!(summarize(OK, &m, &r[1..]).is_none());
        r.push(PropertyResult {
            expression: r[0].expression.clone(),
            value: r[0].value,
        });
        assert!(summarize(OK, &m, &r).is_none());
        r.pop();
        m["properties"]["no_delivery_object_2_saved"] = "AG !wrong".into();
        assert!(summarize(OK, &m, &r).is_none());
    }
}
