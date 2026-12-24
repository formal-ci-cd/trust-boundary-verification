//! NuSMVの回答に極性を戻す．この処理は到達性の計算や欠落した回答の推定をしない．
use super::PropertyResult;
use crate::smv::outcome_queries;
use serde::Serialize;
use serde_json::Value;
use std::collections::BTreeMap;

#[derive(Debug, Serialize, PartialEq)]
pub struct CompletionClasses {
    /// 各フィールドは，この種類の状態が一つ以上到達可能かを表す．
    pub only_yes: bool,
    pub only_no: bool,
    pub branch: bool,
    pub stuck: bool,
}

#[derive(Debug, Serialize)]
pub struct Checkpoint {
    pub reachable: bool,
    pub on_entry: CompletionClasses,
    pub anywhere: CompletionClasses,
    /// 全ての到達可能な当該状態から終端へ進める場合のみ判定する．
    pub yes_required_on_completion: Option<bool>,
    pub no_required_on_completion: Option<bool>,
    pub may_lose_completion: bool,
    pub may_run_forever: bool,
}

fn decode(
    at: &str,
    prefix: &str,
    properties: &Value,
    rows: &[PropertyResult],
) -> Option<Checkpoint> {
    let mut reached = BTreeMap::new();
    for (suffix, body) in outcome_queries(prefix, at, true) {
        if properties[format!("no_{at}{suffix}")].as_str() != Some(&body) {
            return None;
        }
        let mut matches = rows.iter().filter(|x| x.expression == body);
        reached.insert(suffix, !matches.next()?.value);
        if matches.next().is_some() {
            return None;
        }
    }
    let reachable = reached[""];
    let anywhere = CompletionClasses {
        only_yes: reached["_only_yes"],
        only_no: reached["_only_no"],
        branch: reached["_branch"],
        stuck: reached["_stuck"],
    };
    let on_entry = CompletionClasses {
        only_yes: reached["_entry_only_yes"],
        only_no: reached["_entry_only_no"],
        branch: reached["_entry_branch"],
        stuck: reached["_entry_stuck"],
    };
    let yes = reached["_yes"];
    let no = reached["_no"];
    // 生成されたMは初期状態で偽．Mへ入った後，可能な終端集合は増えない．
    if reachable != (yes || no || anywhere.stuck)
        || reachable != (on_entry.only_yes || on_entry.only_no || on_entry.branch || on_entry.stuck)
        || yes != (anywhere.only_yes || anywhere.branch)
        || no != (anywhere.only_no || anywhere.branch)
        || yes != (on_entry.only_yes || on_entry.branch)
        || no != (on_entry.only_no || on_entry.branch)
        || on_entry.branch != anywhere.branch
        || (on_entry.stuck && !anywhere.stuck)
        || (on_entry.only_yes && !anywhere.only_yes)
        || (on_entry.only_no && !anywhere.only_no)
        || (anywhere.stuck && !reached["_may_block"])
        || (reached["_may_block"] && !reached["_may_diverge"])
        || (reached["_may_diverge"] && !reachable)
    {
        return None;
    }
    let eligible = reachable && !anywhere.stuck;
    Some(Checkpoint {
        reachable,
        on_entry,
        anywhere,
        yes_required_on_completion: eligible.then_some(!no),
        no_required_on_completion: eligible.then_some(!yes),
        may_lose_completion: reached["_may_block"],
        may_run_forever: reached["_may_diverge"],
    })
}

pub(super) fn summarize(
    status: &str,
    map: &Value,
    rows: &[PropertyResult],
) -> Option<BTreeMap<String, Checkpoint>> {
    if !matches!(
        status,
        "completed-within-finite-model" | "completed-with-unknown-coverage"
    ) {
        return None;
    }
    let props = &map["properties"];
    let mut out = BTreeMap::new();
    for prefix in ["pr_outcome", "denied_outcome", "boundary_outcome"] {
        if props.get(format!("no_{prefix}_saved")).is_none() {
            continue;
        }
        for phase in ["saved", "sent"] {
            let at = format!("{prefix}_{phase}");
            let record = decode(&at, prefix, props, rows)?;
            out.insert(at, record);
        }
    }
    (!out.is_empty()).then_some(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn panel(hits: &[&str]) -> (Value, Vec<PropertyResult>) {
        let mut map = json!({"properties":{}});
        let mut answers = Vec::new();
        for phase in ["saved", "sent"] {
            let key = format!("pr_outcome_{phase}");
            for (suffix, expression) in outcome_queries("pr_outcome", &key, true) {
                map["properties"][format!("no_{key}{suffix}")] = json!(expression);
                answers.push(PropertyResult {
                    expression,
                    value: !hits.contains(&suffix),
                });
            }
        }
        (map, answers)
    }

    #[test]
    fn reject_incomplete_or_inconsistent_summaries() {
        let (mut m, mut a) = panel(&["", "_yes", "_only_yes", "_entry_only_yes", "_may_diverge"]);
        let ok = "completed-within-finite-model";
        assert!(summarize(ok, &m, &a).is_some());
        for s in [
            "timeout",
            "empty-initial-domain",
            "non-total-model",
            "verification-failed",
        ] {
            assert!(summarize(s, &m, &a).is_none());
        }
        a[0].value = true;
        assert!(summarize(ok, &m, &a).is_none());
        a[0].value = false;
        let last = a.pop().unwrap();
        assert!(summarize(ok, &m, &a).is_none());
        a.push(last);
        a.push(PropertyResult {
            expression: a[0].expression.clone(),
            value: false,
        });
        assert!(summarize(ok, &m, &a).is_none());
        a.pop();
        m["properties"]["no_pr_outcome_sent_entry_only_no"] = json!("AG !wrong");
        assert!(summarize(ok, &m, &a).is_none());
    }

    #[test]
    fn no_vacuity_or_aggregation_across_states() {
        let stuck = ["", "_stuck", "_entry_stuck", "_may_block", "_may_diverge"];
        let mixed = [
            "",
            "_yes",
            "_no",
            "_only_yes",
            "_only_no",
            "_entry_only_yes",
            "_entry_only_no",
            "_may_diverge",
        ];
        for (hits, expected) in [
            (&[][..], None),
            (&stuck[..], None),
            (&mixed[..], Some(false)),
        ] {
            let (m, a) = panel(hits);
            let all = summarize("completed-with-unknown-coverage", &m, &a).unwrap();
            let q = &all["pr_outcome_saved"];
            assert_eq!(q.yes_required_on_completion, expected);
            assert_eq!(q.no_required_on_completion, expected);
            assert_eq!(q.reachable, !hits.is_empty());
            assert!(!q.anywhere.branch);
        }
    }
}
