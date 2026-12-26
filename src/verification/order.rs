//! NuSMVが出力したビット列の並べ替えだけを行い，同じモデルで読戻しを確認する．
use super::run_process;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    cmp::Reverse,
    collections::{BTreeSet, HashMap, HashSet},
    fs::{self, File},
    io::Write,
    path::{Path, PathBuf},
    process::Command,
    time::{Duration, Instant},
};

fn io(e: std::io::Error) -> String {
    e.to_string()
}

/// 直接の先行jobが最後に配置された時点で，その子を候補に追加する．
/// run順，最後の親が新しい順，元のjob番号順．配置だけを変え，実行は制限しない．
fn dependency_ranks(jobs: &[Value]) -> Result<Vec<usize>, String> {
    let err = || "dependency-order: 同じrun内でjobとneedsを一意に解決できません".to_owned();
    let mut ids = HashMap::new();
    let mut runs = Vec::with_capacity(jobs.len());
    for (j, job) in jobs.iter().enumerate() {
        let run = job["run"].as_u64().ok_or_else(err)?;
        let id = job["id"]
            .as_str()
            .filter(|s| !s.is_empty())
            .ok_or_else(err)?;
        if ids.insert((run, id), j).is_some() {
            return Err(err());
        }
        runs.push(run);
    }
    let mut ready = BTreeSet::new();
    let mut children = vec![Vec::new(); jobs.len()];
    let mut remaining = vec![0; jobs.len()];
    for (j, job) in jobs.iter().enumerate() {
        let mut seen = HashSet::new();
        for dep in job["needs"].as_array().ok_or_else(err)? {
            let id = dep.as_str().ok_or_else(err)?;
            let parent = *ids.get(&(runs[j], id)).ok_or_else(err)?;
            if seen.insert(parent) {
                children[parent].push(j);
                remaining[j] += 1;
            }
        }
        if remaining[j] == 0 {
            ready.insert((runs[j], Reverse(0), j));
        }
    }
    let mut ranks = vec![0; jobs.len()];
    for pos in 0..jobs.len() {
        let (_, _, j) = ready
            .pop_first()
            .ok_or("dependency-order: needsが循環しています")?;
        ranks[j] = pos;
        for &child in &children[j] {
            remaining[child] -= 1;
            if remaining[child] == 0 {
                ready.insert((runs[child], Reverse(pos + 1), child));
            }
        }
    }
    Ok(ranks)
}

fn group(bits: &mut [String], manifest: &Value, dependencies: bool) -> Result<(), String> {
    let err = || "job-order: 対応表から変数の所属を特定できません".to_owned();
    let entries = manifest["ir"]["jobs"].as_array().ok_or_else(err)?;
    let jobs = entries.len();
    let placement: Vec<usize> = if dependencies {
        dependency_ranks(entries)?
    } else {
        (0..jobs).collect()
    };
    let mut owners = HashMap::new();
    for (table, field) in [("objects", "id"), ("object_receipts", "received")] {
        for row in manifest[table].as_array().into_iter().flatten() {
            let name = row[field].as_str().ok_or_else(err)?;
            // 開始前からある Cache にこの実行の作成者は存在しない．
            // 所属不明の保存物や受信記録は引き続き拒否する．
            let owner = if row["initial"] == true {
                if table != "objects"
                    || row["cache"] != true
                    || row.get("job").is_some()
                    || row.get("step").is_some()
                {
                    return Err(err());
                }
                None
            } else {
                let job =
                    usize::try_from(row["job"].as_u64().ok_or_else(err)?).map_err(|_| err())?;
                if job >= jobs {
                    return Err(err());
                }
                Some(job)
            };
            if owners.insert(name, owner).is_some() {
                return Err(err());
            }
        }
    }
    let job_id = regex::Regex::new(r"_j([0-9]+)(?:_|$)").unwrap();
    let object = regex::Regex::new(r"^object_(?:receipt_)?[0-9]+(?:_|$)").unwrap();
    let mut ranks = HashMap::new();
    for bit in bits.iter() {
        let name = bit.split('.').next().unwrap();
        if ranks.contains_key(name) {
            continue;
        }
        let rank = match manifest["variables"][name]["kind"].as_str() {
            Some("IVAR") => (0, 0, 0),
            Some("FROZENVAR") => (1, 0, 0),
            Some("VAR") => {
                if let Some(hit) = job_id.captures(name) {
                    let j = hit[1].parse::<usize>().map_err(|_| err())?;
                    if j >= jobs {
                        return Err(err());
                    }
                    let part = [
                        "pc_",
                        "had_failure_",
                        "cancelled_",
                        "outcome_",
                        "conclusion_",
                        "file_",
                    ]
                    .iter()
                    .position(|prefix| name.starts_with(prefix))
                    .unwrap_or(6);
                    (2, placement[j], part)
                } else if let Some(hit) = object.find(name) {
                    let owner = owners
                        .get(hit.as_str().trim_end_matches('_'))
                        .ok_or_else(err)?;
                    match owner {
                        Some(job) => (2, placement[*job], 7),
                        None => (3, 0, 0),
                    }
                } else {
                    (3, 0, 0)
                }
            }
            _ => return Err(err()),
        };
        ranks.insert(name.to_owned(), rank);
    }
    bits.sort_by_key(|b| ranks[b.split('.').next().unwrap()]);
    Ok(())
}

fn extract(dir: &Path, second: bool, remaining: Duration) -> Result<Vec<String>, String> {
    let name = if second { "check.ord" } else { "start.ord" };
    let script = dir.join("order.cmd");
    fs::write(&script,format!("read_model -i model.smv\nflatten_hierarchy\nencode_variables\nwrite_order -o {name}\nquit -x\n")).map_err(io)?;
    let log = dir.join("order.log");
    let mut cmd = Command::new("NuSMV");
    cmd.current_dir(dir)
        .arg("-int")
        .stdin(File::open(script).map_err(io)?);
    if second {
        cmd.args(["-i", "grouped.ord"]);
    }
    let (exit, timed_out, _) = run_process(&File::create(&log).map_err(io)?, &mut cmd, remaining)?;
    if timed_out {
        return Err("timeout".into());
    }
    let text = fs::read_to_string(log).map_err(io)?;
    if !exit.success()
        || regex::Regex::new(r"(?i)\b(error|aborting|fatal|undefined)\b")
            .unwrap()
            .is_match(&text)
    {
        return Err("job-order: NuSMVで変数順を取得できません".into());
    }
    let raw = fs::read_to_string(dir.join(name)).map_err(io)?;
    let bits: Vec<_> = raw.lines().map(str::to_owned).collect();
    if bits.is_empty()
        || bits.iter().collect::<HashSet<_>>().len() != bits.len()
        || bits.iter().any(|b| {
            b.is_empty()
                || !b
                    .bytes()
                    .all(|x| x.is_ascii_alphanumeric() || b"_.".contains(&x))
        })
    {
        return Err("job-order: ビット列が空，重複または不正です".into());
    }
    Ok(bits)
}

pub(super) fn prepare(
    dir: &Path,
    manifest: Option<&Value>,
    log: &mut File,
    started: Instant,
    limit: Duration,
    dependencies: bool,
) -> Result<PathBuf, String> {
    let map = manifest.ok_or("job-order: 対応表が必要です")?;
    let remaining = || limit.checked_sub(started.elapsed()).ok_or("timeout");
    let mut bits = extract(dir, false, remaining()?)?;
    group(&mut bits, map, dependencies)?;
    if dependencies {
        writeln!(log, "job_order_mode: dependency").map_err(io)?;
    }
    let data = bits.join("\n") + "\n";
    let path = dir.join("grouped.ord");
    fs::write(&path, &data).map_err(io)?;
    if extract(dir, true, remaining()?)? != bits {
        return Err("job-order: 変数順の読戻しが一致しません".into());
    }
    writeln!(
        log,
        "job_order_bits: {}\njob_order_sha256: {:x}\njob_order_seconds: {:.6}",
        bits.len(),
        Sha256::digest(data.as_bytes()),
        started.elapsed().as_secs_f64()
    )
    .map_err(io)?;
    Ok(path)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn prefer_newly_ready_children_and_resolve_names_within_runs() {
        let job = |run: usize, id: &str, needs: &[&str]| json!({"run":run,"id":id,"needs":needs});
        let jobs = [
            job(0, "a", &[]),
            job(0, "b", &[]),
            job(0, "c", &[]),
            job(0, "d", &["a", "b"]),
            job(0, "e", &["a", "c"]),
            job(1, "a", &["b"]),
            job(1, "b", &[]),
        ];
        assert_eq!(dependency_ranks(&jobs).unwrap(), [0, 1, 3, 2, 4, 6, 5]);
        assert!(dependency_ranks(&[job(0, "a", &[]), job(1, "b", &["a"])]).is_err());
        assert!(dependency_ranks(&[job(0, "a", &[]), job(0, "a", &[])]).is_err());
        assert!(dependency_ranks(&[job(0, "a", &["b"]), job(0, "b", &["a"])]).is_err());
        assert!(dependency_ranks(&[json!({"run":0,"id":"x"})]).is_err());
    }

    #[test]
    fn only_initial_cache_entries_are_ownerless() {
        let mut m = json!({
            "ir":{"jobs":[{"id":"a","run":0,"needs":[]}]},
            "objects":[{"id":"object_0","initial":true,"cache":true},{"id":"object_1","job":0}],
            "variables":{"object_0":{"kind":"VAR"},"object_1":{"kind":"VAR"},"pc_j0":{"kind":"VAR"}}
        });
        for by_needs in [false, true] {
            let mut bits = ["object_0", "object_1", "pc_j0.0"].map(String::from);
            group(&mut bits, &m, by_needs).unwrap();
            assert_eq!(bits, ["pc_j0.0", "object_1", "object_0"]);
        }
        for invalid in [
            json!({"id":"object_0"}),
            json!({"id":"object_0","initial":true,"cache":false}),
            json!({"id":"object_0","initial":true,"cache":true,"job":0}),
            json!({"id":"object_0","initial":true,"cache":true,"step":0}),
            json!({"id":"object_0","cache":true}),
            json!({"id":"object_1","initial":true,"cache":true}),
        ] {
            m["objects"][0] = invalid;
            assert!(group(&mut [], &m, false).is_err());
        }
        m["objects"] = json!([]);
        m["object_receipts"] = json!([{"received":"object_receipt_0","initial":true,"cache":true}]);
        assert!(group(&mut [], &m, true).is_err());
    }

    #[test]
    fn move_objects_and_receipt_bits_with_their_own_job() {
        let mut m = json!({"ir":{"jobs":[
            {"id":"a","run":0,"needs":[]},
            {"id":"b","run":0,"needs":[]},
            {"id":"c","run":0,"needs":["a"]}
        ]},"objects":[{"id":"object_0","job":2}],"object_receipts":[{"received":"object_receipt_0","job":1}]});
        let mut bits: Vec<_> = [
            "object_receipt_0_untrusted",
            "object_0_untrusted",
            "pc_j1.0",
            "pc_j2.0",
            "pc_j0.0",
            "actor.0",
            "event_r0.0",
            "pc_j2.1",
        ]
        .into_iter()
        .map(str::to_owned)
        .collect();
        for token in &bits {
            let name = token.split('.').next().unwrap();
            m["variables"][name] =
                json!({"kind":match name{"actor"=>"IVAR","event_r0"=>"FROZENVAR",_=>"VAR"}});
        }
        group(&mut bits, &m, true).unwrap();
        assert_eq!(
            bits,
            [
                "actor.0",
                "event_r0.0",
                "pc_j0.0",
                "pc_j2.0",
                "pc_j2.1",
                "object_0_untrusted",
                "pc_j1.0",
                "object_receipt_0_untrusted"
            ]
        );
    }
}
