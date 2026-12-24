//! ジョブ内で保存を並べる場合は，元のstep位置と同期待ちの範囲を別々に保持する．
use super::{BTreeMap, ParallelUploads, Value};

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
                key.as_str() != "parallel"
                    && ["background", "parallel", "wait", "wait-all", "cancel"]
                        .iter()
                        .any(|name| key.eq_ignore_ascii_case(name))
            }) {
                return Err(format!(
                    "{source}:jobs.{id}.steps[{index}].{key}: unsupported-step-scheduling: 同一job内の非同期実行・同期・取消しを逐次化できません"
                ));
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
        }
    }
    Ok(())
}

fn literal_upload(child: &Value) -> bool {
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
        )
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
        if !steps.iter().any(|s| s.get("parallel").is_some()) {
            continue;
        }
        // Compositeは内部の出力スロットに既存の位置を使う．同一jobで番号を動かさない．
        if origins
            .get(job_id)
            .is_some_and(|v| v.iter().enumerate().any(|(i, s)| *s != format!("[{i}]")))
        {
            return Err(format!(
                "{source}:jobs.{job_id}: unsupported-step-scheduling: Composite展開とparallelの併用は未対応です"
            ));
        }
        let mut locations = Vec::new();
        let mut groups = BTreeMap::new();
        for (index, mut step) in std::mem::take(steps).into_iter().enumerate() {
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
            };
            for (child, member) in std::mem::take(members).into_iter().enumerate() {
                if !literal_upload(&member) {
                    return Err(format!(
                        "{frame}[{child}]: unsupported-step-scheduling: 無条件・静的な上書きなしの公式Uploadに限ります"
                    ));
                }
                locations.push(format!("[{index}].parallel[{child}]"));
                groups.insert(steps.len(), range);
                steps.push(member);
            }
        }
        origins.insert(job_id.clone(), locations);
        ranges.insert(job_id.clone(), groups);
    }
    Ok(ranges)
}
