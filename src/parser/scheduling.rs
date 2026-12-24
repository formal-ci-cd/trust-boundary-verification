//! ジョブ内で保存を並べる場合は，元のstep位置と同期待ちの範囲を別々に保持する．
use super::{BTreeMap, ParallelUploads, UploadJoin, Value};
use std::collections::BTreeSet;

type Ranges = BTreeMap<String, BTreeMap<usize, ParallelUploads>>;

// 呼出し側のbackgroundを内部展開で落とさない．明示falseは逐次と同じ．
pub(super) fn screen(raw: &mut Value, source: &str) -> Result<(), String> {
    let Some(jobs) = raw["jobs"].as_object_mut() else {
        return Ok(());
    };
    for (id, job) in jobs {
        let Some(steps) = job.get_mut("steps").and_then(Value::as_array_mut) else {
            continue;
        };
        for (index, step) in steps.iter_mut().enumerate() {
            let Some(fields) = step.as_object_mut() else {
                continue;
            };
            if fields.get("background").and_then(Value::as_bool) == Some(false) {
                fields.remove("background");
            }
            if let Some(key) = fields.keys().find(|key| {
                !matches!(
                    key.as_str(),
                    "parallel" | "background" | "wait" | "wait-all"
                ) && ["background", "parallel", "wait", "wait-all", "cancel"]
                    .iter()
                    .any(|name| key.eq_ignore_ascii_case(name))
            }) {
                return Err(format!(
                    "{source}:jobs.{id}.steps[{index}].{key}: unsupported-step-scheduling: 同一job内の非同期実行・同期・取消しを逐次化できません"
                ));
            }
            // 同期待ちをComposite呼出しに偽装した形も展開前に検査する．
            for kind in ["wait", "wait-all"] {
                if fields.contains_key(kind) && fields.keys().any(|k| k != "name" && k != kind) {
                    return Err(format!(
                        "{source}:jobs.{id}.steps[{index}].{kind}: unsupported-step-scheduling: 待ち合わせにはnameだけを併記できます"
                    ));
                }
            }
            if fields.contains_key("parallel")
                && fields
                    .keys()
                    .any(|k| !matches!(k.as_str(), "name" | "parallel"))
            {
                return Err(format!(
                    "{source}:jobs.{id}.steps[{index}].parallel: unsupported-step-scheduling: 群の追加条件には未対応です"
                ));
            }
            if let Some(bg) = fields.get("background")
                && (bg.as_bool() != Some(true) || !literal_upload(step, true))
            {
                return Err(format!(
                    "{source}:jobs.{id}.steps[{index}].background: unsupported-step-scheduling: 固定の公式Uploadだけをバックグラウンドで実行できます"
                ));
            }
        }
    }
    Ok(())
}

fn literal_upload(child: &Value, background: bool) -> bool {
    let Some(fields) = child.as_object() else {
        return false;
    };
    let Some(args) = child["with"].as_object() else {
        return false;
    };
    fields.keys().all(|k| {
        matches!(
            k.as_str(),
            "name" | "uses" | "with" | "continue-on-error" | "id"
        ) || (background && k == "background")
    }) && child["uses"]
        .as_str()
        .is_some_and(|r| r.starts_with("actions/upload-artifact@") && !r.contains("${{"))
        && fields
            .get("continue-on-error")
            .is_none_or(Value::is_boolean)
        && fields.get("id").is_none_or(|id| {
            id.as_str()
                .is_some_and(|v| !v.is_empty() && !v.contains("${{"))
        })
        && args.keys().all(|k| {
            matches!(
                k.as_str(),
                "name" | "path" | "if-no-files-found" | "include-hidden-files" | "overwrite"
            )
        })
        && args
            .values()
            .all(|v| v.is_boolean() || v.as_str().is_some_and(|s| !s.contains("${{")))
        && args.get("name").is_none_or(Value::is_string)
        && args.get("path").is_some_and(Value::is_string)
        && super::artifact_boolean(&child["with"]["overwrite"], false) == Some(false)
}

// waitの順番を実行順にしない．全件を一度ずつ静的に名指しできる場合だけ畳む．
fn waits_for_all(wait: &Value, members: &[Value]) -> bool {
    let entries = match wait {
        Value::Array(items) => items.as_slice(),
        Value::String(_) => std::slice::from_ref(wait),
        _ => return false,
    };
    let children = members.iter().filter(|s| s["background"] == true);
    let mut names: BTreeSet<_> = children.clone().filter_map(|s| s["id"].as_str()).collect();
    names.len() == children.count()
        && entries.len() == names.len()
        && entries
            .iter()
            .all(|id| id.as_str().is_some_and(|s| names.remove(s)))
}

fn background(
    remaining: &[Value],
    index: usize,
    first: usize,
    frame: &str,
) -> Result<ParallelUploads, String> {
    let count = remaining
        .iter()
        .take(11)
        .take_while(|s| literal_upload(s, true))
        .count();
    let (members, rest) = remaining.split_at(count);
    if !(1..=10).contains(&count)
        || members
            .iter()
            .any(|s| s.get("background").is_some_and(|b| b != true))
    {
        return Err(format!(
            "{frame}[{index}].background: unsupported-step-scheduling: 固定の保存1〜10件が必要です"
        ));
    }
    let mut foreground_mask = 0u16;
    for (i, child) in members.iter().enumerate() {
        if child.get("background").is_none() {
            foreground_mask |= 1 << i;
        }
    }
    let step = index + count;
    let join = match rest.first() {
        None => UploadJoin::Implicit,
        Some(next) if next.get("wait-all").is_some_and(Value::is_null) => {
            UploadJoin::WaitAll { step }
        }
        Some(next) if waits_for_all(&next["wait"], members) => UploadJoin::Wait { step },
        Some(_) => {
            return Err(format!(
                "{frame}[{index}].background: unsupported-step-scheduling: 全員の完了を待つ前に別の操作があります（{frame}[{step}]）"
            ));
        }
    };
    Ok(ParallelUploads {
        first,
        count,
        join: Some(join),
        foreground_mask: (foreground_mask != 0).then_some(foreground_mask),
    })
}

pub(super) fn expand(
    raw: &mut Value,
    source: &str,
    origins: &mut BTreeMap<String, Vec<String>>,
) -> Result<Ranges, String> {
    let mut ranges = Ranges::new();
    let Some(jobs) = raw["jobs"].as_object_mut() else {
        return Ok(ranges);
    };
    for (job_id, job) in jobs {
        let Some(steps) = job.get_mut("steps").and_then(Value::as_array_mut) else {
            continue;
        };
        if !steps.iter().any(|s| {
            ["parallel", "background", "wait", "wait-all"]
                .iter()
                .any(|k| s.get(*k).is_some())
        }) {
            continue;
        }
        // Compositeは内部の出力スロットに既存の位置を使う．同一jobで番号を動かさない．
        if origins
            .get(job_id)
            .is_some_and(|v| v.iter().enumerate().any(|(i, s)| *s != format!("[{i}]")))
        {
            return Err(format!(
                "{source}:jobs.{job_id}: unsupported-step-scheduling: Composite展開と並行保存の併用は未対応です"
            ));
        }
        let mut locations = Vec::new();
        let mut groups = BTreeMap::new();
        let frame = format!("{source}:jobs.{job_id}.steps");
        let has_background = steps.iter().any(|s| s.get("background").is_some());
        let total = steps.len();
        let mut remaining = std::mem::take(steps).into_iter();
        while !remaining.as_slice().is_empty() {
            let index = total - remaining.len();
            if remaining.as_slice()[0].get("background").is_some() {
                let group = background(remaining.as_slice(), index, steps.len(), &frame)?;
                for (child, mut member) in remaining.by_ref().take(group.count).enumerate() {
                    member.as_object_mut().unwrap().remove("background");
                    locations.push(format!("[{}]", index + child));
                    groups.insert(steps.len(), group);
                    steps.push(member);
                }
                if group.join != Some(UploadJoin::Implicit) {
                    remaining.next();
                }
                continue;
            }
            let mut step = remaining.next().unwrap();
            for key in ["wait", "wait-all"] {
                if step.get(key).is_some() {
                    return Err(format!(
                        "{frame}[{index}].{key}: unsupported-step-scheduling: 対応する保存群がありません"
                    ));
                }
            }
            let Some(parallel) = step.get_mut("parallel") else {
                locations.push(format!("[{index}]"));
                steps.push(step);
                continue;
            };
            let frame = format!("{source}:jobs.{job_id}.steps[{index}].parallel");
            let members = parallel
                .as_array_mut()
                .filter(|items| (1..=10).contains(&items.len()))
                .ok_or_else(|| {
                    format!("{frame}: unsupported-step-scheduling: 保存1〜10件の並行群が必要です")
                })?;
            let range = ParallelUploads {
                first: steps.len(),
                count: members.len(),
                join: None,
                foreground_mask: None,
            };
            for (child, member) in std::mem::take(members).into_iter().enumerate() {
                if !literal_upload(&member, false) {
                    return Err(format!(
                        "{frame}[{child}]: unsupported-step-scheduling: 無条件・静的な上書きなしの公式Uploadに限ります"
                    ));
                }
                locations.push(format!("[{index}].parallel[{child}]"));
                groups.insert(steps.len(), range);
                steps.push(member);
            }
        }
        if has_background {
            let mut seen = BTreeSet::new();
            for (i, step) in steps.iter().enumerate() {
                if let Some(id) = step.get("id")
                    && !id.as_str().is_some_and(|s| {
                        !s.is_empty()
                            && s.bytes()
                                .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
                            && seen.insert(s.to_ascii_lowercase())
                    })
                {
                    return Err(format!(
                        "{frame}{}.id: unsupported-step-scheduling: 全件待ちのjobでは一意な固定idが必要です",
                        locations[i]
                    ));
                }
            }
        }
        origins.insert(job_id.clone(), locations);
        ranges.insert(job_id.clone(), groups);
    }
    Ok(ranges)
}
