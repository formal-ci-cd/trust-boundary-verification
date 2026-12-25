//! NuSMVが出力したビット列の並べ替えだけを行い，同じモデルで読戻しを確認する．
use super::run_process;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    collections::{HashMap, HashSet},
    fs::{self, File},
    io::Write,
    path::{Path, PathBuf},
    process::Command,
    time::{Duration, Instant},
};

fn io(e: std::io::Error) -> String {
    e.to_string()
}

fn group(bits: &mut [String], manifest: &Value) -> Result<(), String> {
    let err = || "job-order: 対応表から変数の所属を特定できません".to_owned();
    let jobs = manifest["ir"]["jobs"].as_array().ok_or_else(err)?.len();
    let mut owners = HashMap::new();
    for (table, field) in [("objects", "id"), ("object_receipts", "received")] {
        for row in manifest[table].as_array().into_iter().flatten() {
            let name = row[field].as_str().ok_or_else(err)?;
            let job = usize::try_from(row["job"].as_u64().ok_or_else(err)?).map_err(|_| err())?;
            if job >= jobs || owners.insert(name, job).is_some() {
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
                    (2, j, part)
                } else if let Some(hit) = object.find(name) {
                    let owner = owners
                        .get(hit.as_str().trim_end_matches('_'))
                        .ok_or_else(err)?;
                    (2, *owner, 7)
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
) -> Result<PathBuf, String> {
    let map = manifest.ok_or("job-order: 対応表が必要です")?;
    let remaining = || limit.checked_sub(started.elapsed()).ok_or("timeout");
    let mut bits = extract(dir, false, remaining()?)?;
    group(&mut bits, map)?;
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
