//! NuSMVの禁止式の極性を戻す．起点が不成立なら，そこからの結果を分類しない．
use super::PropertyResult;
use crate::smv::{delivery_queries, initial_outcome};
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
}

fn point(
    prefix: &str,
    phase: &str,
    props: &Value,
    values: &BTreeMap<&str, Option<bool>>,
    initial: bool,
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
    let r = ReceiptAlternatives {
        gain: hit("gain"),
        plain: hit("plain"),
        missing: hit("missing"),
        both_received: hit("both_received"),
        gain_missing: hit("gain_missing"),
        plain_missing: hit("plain_missing"),
        three: hit("three"),
        stuck: hit("stuck"),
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
    let mut result = BTreeMap::new();
    for name in names.keys() {
        let Some(id) = name
            .strip_prefix("no_delivery_")
            .and_then(|s| s.strip_suffix("_saved"))
        else {
            continue;
        };
        let prefix = format!("delivery_{id}");
        let saved = point(&prefix, "saved", props, &values, initial)?;
        let sent = point(&prefix, "sent", props, &values, initial)?;
        if sent.reachable && !saved.reachable {
            return None;
        }
        result.insert(id.to_owned(), DeliveryPoints { saved, sent });
    }
    (count == result.len() * if initial { 20 } else { 18 }).then_some(result)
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
