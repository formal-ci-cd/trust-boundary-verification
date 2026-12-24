//! 生成済みモデルの主検査式または外部PRの4段階を，有限接頭辞について調べる．
use super::{PropertyResult, Scratch, queries_match};
use serde_json::{Value, json};
use std::{
    fs::{self, OpenOptions},
    io::Write,
    path::Path,
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant},
};

const PROBE: &str = "tbv_initial_probe";
const TARGET: &str = "tbv_primary_target";
const SINGLE: &[(&str, &str)] = &[("INITIAL", PROBE), ("TARGET", TARGET)];
const STAGES: &[(&str, &str)] = &[
    ("INITIAL", PROBE),
    ("CONTEXT", "pr_placement_context"),
    ("SAVED", "pr_member_available"),
    ("TARGET", "pr_placement"),
    ("WRITE", "pr_placement_contents_write"),
];
const OBJECT_STAGES: &[(&str, &str)] = &[
    ("INITIAL", PROBE),
    ("CONTEXT", "pr_placement_context"),
    ("SAVED", "pr_object_available"),
    ("TARGET", "pr_object_restored"),
    ("WRITE", "pr_object_restored_contents_write"),
];
const BOUNDARY_STAGES: &[(&str, &str)] = &[
    ("INITIAL", PROBE),
    ("CONTEXT", "pr_placement_context"),
    ("SAVED", "pr_object_available"),
    ("RESTORED", "pr_object_restored"),
    ("WRITE", "pr_object_restored_contents_write"),
    ("TARGET", "pr_artifact_boundary"),
];
const DENIED_ROUTE_STAGES: &[(&str, &str)] = &[
    ("INITIAL", PROBE),
    ("CONTEXT", "pr_placement_context"),
    ("SAVED", "denied_artifact_available"),
    ("TARGET", "denied_artifact_restored"),
    ("WRITE", "denied_artifact_restored_contents_write"),
];
pub const DEFAULT_BOUND: u32 = 32;

fn requested<'a>(text: &str, map: &'a Value) -> Result<(&'a str, &'a str), String> {
    let invalid = || "safety-only: SMVと対応表の検査式が一致しません".to_string();
    let name = map["primary_property"].as_str().ok_or_else(invalid)?;
    let expr = map["properties"][name].as_str().ok_or_else(invalid)?;
    let planned = map["properties"]
        .as_object()
        .ok_or_else(invalid)?
        .values()
        .map(|v| {
            Ok(PropertyResult {
                expression: v.as_str().ok_or_else(invalid)?.into(),
                value: false,
            })
        })
        .collect::<Result<Vec<_>, String>>()?;
    if !queries_match(text, map, &planned) {
        return Err(invalid());
    }
    let state = expr
        .strip_prefix("AG !")
        .filter(|s| {
            s.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
                && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
        })
        .ok_or("safety-only: 主検査式は AG !状態名 に限定しています")?;
    if text.contains(PROBE) || text.contains(TARGET) {
        return Err("safety-only: 検査用の記号と重複します".into());
    }
    Ok((name, state))
}

fn windows(output: &str, queries: &[(&str, &str)]) -> Result<Vec<Option<bool>>, ()> {
    // 最初の検査は !TRUE．false のときだけ非空と判断し，次の検査結果を採用する．
    let mut results = vec![None; queries.len()];
    let mut stage = 0;
    for line in output.lines() {
        let line = line.trim().trim_start_matches("NuSMV > ").trim();
        let lower = line.to_ascii_lowercase();
        if lower
            .split(|c: char| !c.is_ascii_alphabetic())
            .any(|word| matches!(word, "error" | "aborting" | "undefined" | "fatal"))
        {
            return Err(());
        }
        if let Some(marker) = line.strip_prefix("TBV_WINDOW_") {
            if stage > queries.len() || queries.get(stage).map_or("DONE", |p| p.0) != marker {
                return Err(());
            }
            stage += 1;
        } else if let Some(result) = line.strip_prefix("-- invariant ") {
            let index = stage.checked_sub(1).ok_or(())?;
            let state = queries.get(index).ok_or(())?.1;
            let tokens: Vec<_> = result.split_whitespace().collect();
            if tokens.len() != 3
                || tokens[0] != format!("!{state}")
                || tokens[1] != "is"
                || results[index].is_some()
            {
                return Err(());
            }
            results[index] = Some(match tokens[2] {
                "true" => true,
                "false" => false,
                _ => return Err(()),
            });
        }
    }
    if stage != queries.len() + 1 {
        return Err(());
    }
    Ok(results)
}

fn decode(output: &str) -> Result<(bool, Option<bool>), ()> {
    let results = windows(output, SINGLE)?;
    let live = !results[0].ok_or(())?;
    Ok((live, if live { results[1] } else { None }))
}

// 途中終了した検査列や別の記号の回答を，いずれの段階にも流用しない．
fn decode_stages(output: &str, queries: &[(&str, &str)]) -> Result<(bool, Option<Vec<bool>>), ()> {
    let results = windows(output, queries)?;
    let (Some(empty), stages) = results.split_first().ok_or(())? else {
        return Err(());
    };
    let values = stages
        .iter()
        .copied()
        .collect::<Option<Vec<_>>>()
        .ok_or(())?;
    if *empty {
        return Ok((false, None));
    }
    // AG !p が真（不達）なら，同じ対象について後段だけ到達はしない．
    if !values.is_sorted() {
        return Err(());
    }
    Ok((true, Some(values)))
}

fn reachability(value: Option<bool>) -> &'static str {
    match value {
        Some(false) => "reachable",
        Some(true) => "unreachable",
        None => "unknown",
    }
}

pub fn verify(model: &Path, log: &Path, timeout: u64, mode: &str) -> Result<Value, String> {
    verify_with_bound(model, log, timeout, mode, None)
}

pub fn verify_with_bound(
    model: &Path,
    log: &Path,
    timeout: u64,
    mode: &str,
    bound: Option<u32>,
) -> Result<Value, String> {
    if bound.is_some() && mode != "sat" {
        return Err("--sat-bound は --safety-only sat 専用です".into());
    }
    let bound = bound.unwrap_or(DEFAULT_BOUND);
    if bound == 0 || bound > i32::MAX as u32 {
        return Err("--sat-bound は正の32ビット符号付き整数を指定してください".into());
    }
    let io = |e: std::io::Error| e.to_string();
    let (setup, op) = match mode {
        "bdd" | "bdd-stages" => (
            "go\ndynamic_var_ordering -e sift",
            "check_invar -s backward".to_owned(),
        ),
        "sat" => (
            "go_bmc",
            format!("check_invar_bmc_inc -a zigzag -k {bound}"),
        ),
        _ => {
            return Err("safety-only は bdd, bdd-stages, sat のいずれかです".into());
        }
    };
    let text = fs::read_to_string(model).map_err(io)?;
    let map: Value =
        serde_json::from_slice(&fs::read(format!("{}.map.json", model.display())).map_err(io)?)
            .map_err(|e| e.to_string())?;
    crate::route_binding::check(&text, Some(&map))?;
    let (name, state) = requested(&text, &map)?;
    let staged = mode == "bdd-stages";
    let queries = if !staged {
        SINGLE
    } else {
        let stages = match (name, state) {
            ("no_pr_placement", "pr_placement") => STAGES,
            ("no_pr_object_restored", "pr_object_restored") => OBJECT_STAGES,
            ("no_pr_artifact_boundary", "pr_artifact_boundary") => BOUNDARY_STAGES,
            ("no_denied_artifact_restored", "denied_artifact_restored") => DENIED_ROUTE_STAGES,
            _ => {
                return Err(
                    "bdd-stagesには --trace-pr-placement stages, objects, boundary などの段階式が必要です".into(),
                );
            }
        };
        if stages[1..]
            .iter()
            .any(|(_, s)| map["properties"][format!("no_{s}")] != format!("AG !{s}"))
        {
            return Err(
                "bdd-stagesには --trace-pr-placement stages, objects, boundary などで生成した段階式が必要です"
                    .into(),
            );
        }
        stages
    };
    let dir = Scratch::new()?;
    let mut script = format!("read_model -i input.smv\n{setup}\n");
    for (marker, symbol) in queries {
        script.push_str(&format!(
            "echo TBV_WINDOW_{marker}\n{op} -p \"!{symbol}\"\n"
        ));
    }
    script.push_str("echo TBV_WINDOW_DONE\nquit -x\n");
    fs::write(
        dir.path.join("input.smv"),
        format!("{text}\nDEFINE\n  {PROBE} := TRUE;\n  {TARGET} := {state};\n"),
    )
    .map_err(io)?;
    let commands = dir.path.join("commands");
    fs::write(&commands, &script).map_err(io)?;
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(log)
        .map_err(io)?;
    let input = fs::File::open(commands).map_err(io)?;
    let start = Instant::now();
    let mut child = Command::new("NuSMV")
        .arg("-int")
        .current_dir(&dir.path)
        .stdin(Stdio::from(input))
        .stdout(file.try_clone().map_err(io)?)
        .stderr(file.try_clone().map_err(io)?)
        .spawn()
        .map_err(io)?;
    let mut timed_out = false;
    let exit = loop {
        if let Some(s) = child.try_wait().map_err(io)? {
            break s;
        }
        if start.elapsed() >= Duration::from_secs(timeout) {
            timed_out = true;
            child.kill().map_err(io)?;
            break child.wait().map_err(io)?;
        }
        thread::sleep(Duration::from_millis(10));
    };
    let seconds = start.elapsed().as_secs_f64();
    let raw = fs::read_to_string(log).map_err(io)?;
    let mut facts = None;
    let (status, live, value) = if timed_out {
        ("timeout", None, None)
    } else if !exit.success() {
        ("solver-error", None, None)
    } else {
        let decoded = if staged {
            decode_stages(&raw, queries).map(|(live, answers)| {
                let target = queries[1..].iter().position(|(_, symbol)| *symbol == state);
                let answer = target.and_then(|i| answers.as_ref().map(|a| a[i]));
                facts = answers;
                (live, answer)
            })
        } else {
            decode(&raw)
        };
        match decoded {
            Ok((true, Some(v))) => ("completed-safety-only", Some(true), Some(v)),
            Ok((true, None)) => ("inconclusive", Some(true), None),
            Ok((false, _)) => ("empty-initial-domain", Some(false), None),
            Err(()) => ("invalid-answer", None, None),
        }
    };
    let answer = reachability(value);
    let mut summary = json!({
        "status":status,"mode":mode,"property":name,"expression":map["properties"][name],
        "property_value":value,"reachability":answer,"initial_states_nonempty":live,
        "totality_checked":false,"scope":"finite-prefix-only","seconds":seconds,
        "exit_code":exit.code(),"bound":(mode=="sat").then_some(bound),
        "coverage":map["coverage"],"diagnostic_codes":map["ir"]["diagnostics"].as_array().map(|ds|ds.iter().map(|d| &d["code"]).collect::<Vec<_>>())
    });
    if staged {
        let mut stages = json!({});
        for (i, (_, symbol)) in queries[1..].iter().enumerate() {
            stages[*symbol] = json!(reachability(facts.as_ref().map(|a| a[i])));
        }
        summary["pr_stages"] = stages;
    }
    writeln!(
        file,
        "\n--- safety-only commands ---\n{script}\n--- safety-only result ---\n{summary}"
    )
    .map_err(io)?;
    Ok(summary)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn four_stages_are_checked_as_one_complete_sequence() {
        let mut raw = String::new();
        for (tag, state) in STAGES {
            let value = if *tag == "WRITE" { "true" } else { "false" };
            raw.push_str(&format!(
                "NuSMV > TBV_WINDOW_{tag}\nNuSMV > -- invariant !{state} is {value}\n"
            ));
        }
        raw.push_str("NuSMV > TBV_WINDOW_DONE\n");
        assert_eq!(
            decode_stages(&raw, STAGES),
            Ok((true, Some(vec![false, false, false, true])))
        );
        assert_eq!(
            decode_stages(&raw.replacen("is false", "is true", 1), STAGES),
            Ok((false, None))
        );
        for altered in [
            raw.replace(
                "!pr_member_available is false",
                "!pr_member_available is true",
            ),
            raw.replace("!pr_member_available", "!pr_placement"),
            raw.replace("TBV_WINDOW_WRITE", "TBV_WINDOW_TARGET"),
            raw.replace("-- invariant !pr_placement is false", ""),
            raw.replace("TBV_WINDOW_DONE", ""),
            format!("{raw}TYPE ERROR\n"),
        ] {
            assert!(decode_stages(&altered, STAGES).is_err());
        }
    }
    #[test]
    fn no_negative_from_malformed_window() {
        let initial =
            "TBV_WINDOW_INITIAL\n-- invariant !tbv_initial_probe is false\nTBV_WINDOW_TARGET\n";
        let end = "TBV_WINDOW_DONE\n";
        let answer = "-- invariant !tbv_primary_target  is true\n";
        let ok = format!("{initial}{answer}{end}");
        assert_eq!(decode(&ok), Ok((true, Some(true))));
        assert_eq!(decode(&format!("{initial}{end}")), Ok((true, None)));
        assert_eq!(decode(&ok.replacen("false", "true", 1)), Ok((false, None)));
        for text in [
            ok.replace("TARGET", "DONE"),
            format!("{initial}{answer}{answer}{end}"),
            format!("{ok}TYPE ERROR"),
            ok.replace(TARGET, PROBE),
            ok.replace(end, ""),
        ] {
            assert!(decode(&text).is_err());
        }
    }
}

#[cfg(test)]
mod solver_controls {
    use super::*;
    fn example(f: &Scratch, init: &str, last: u32) -> std::path::PathBuf {
        let p = f.path.join("sample.smv");
        fs::write(&p,format!("MODULE main\nVAR c: 0..{last};\nINIT {init}\nASSIGN next(c) := case c < {last} : c+1; TRUE : c; esac;\nDEFINE bad := c = {last};\nCTLSPEC NAME task := AG !bad;\n")).unwrap();
        fs::write(
            f.path.join("sample.smv.map.json"),
            r#"{"properties":{"task":"AG !bad"},"primary_property":"task"}"#,
        )
        .unwrap();
        p
    }
    #[test]
    fn nonempty_empty_and_deadlock_are_separate_from_totality() {
        for mode in ["sat", "bdd"] {
            for (init, expected) in [("c = 0", "reachable"), ("FALSE", "unknown")] {
                let f = Scratch::new().unwrap();
                let p = example(&f, init, 2);
                let r = verify(&p, &f.path.join("log"), 15, mode).unwrap();
                assert_eq!(r["reachability"], expected, "{mode} {r}");
                assert_eq!(r["totality_checked"], false);
                assert_eq!(r["initial_states_nonempty"], init != "FALSE", "{mode} {r}");
            }
            let f = Scratch::new().unwrap();
            let p = example(&f, "c = 0", 2);
            fs::write(
                &p,
                fs::read_to_string(&p)
                    .unwrap()
                    .replace("DEFINE bad", "TRANS c < 1\nDEFINE bad"),
            )
            .unwrap();
            let r = verify(&p, &f.path.join("log"), 15, mode).unwrap();
            assert_eq!(r["reachability"], "unreachable", "{mode} {r}");
            assert_eq!(r["totality_checked"], false);
        }
    }
    #[test]
    fn sat_horizon_is_not_a_negative() {
        let f = Scratch::new().unwrap();
        let p = example(&f, "c = 0", 80);
        let r = verify(&p, &f.path.join("sat"), 15, "sat").unwrap();
        assert_eq!(r["reachability"], "unknown", "{r}");
        assert_eq!(r["status"], "inconclusive", "{r}");
        assert_eq!(r["bound"], 32);
        let r = verify_with_bound(&p, &f.path.join("sat96"), 15, "sat", Some(96)).unwrap();
        assert_eq!(r["bound"], 96);
        assert_eq!(r["reachability"], "reachable", "{r}");
        let r = verify(&p, &f.path.join("bdd"), 15, "bdd").unwrap();
        assert_eq!(r["reachability"], "reachable", "{r}");
    }
    #[test]
    fn invalid_sat_limits_do_not_open_a_log() {
        let f = Scratch::new().unwrap();
        let p = example(&f, "c = 0", 2);
        let log = f.path.join("log");
        for (mode, bound) in [("bdd", 10), ("sat", 0), ("sat", u32::MAX)] {
            assert!(verify_with_bound(&p, &log, 15, mode, Some(bound)).is_err());
            assert!(!log.exists());
        }
    }
    #[test]
    fn cannot_score_a_different_query_or_overwrite_evidence() {
        let f = Scratch::new().unwrap();
        let p = example(&f, "c = 0", 2);
        let log = f.path.join("log");
        fs::write(&log, "old").unwrap();
        assert!(verify(&p, &log, 15, "sat").is_err());
        assert_eq!(fs::read_to_string(log).unwrap(), "old");
        let text = fs::read_to_string(&p).unwrap().replace("AG !bad", "AG bad");
        fs::write(&p, text).unwrap();
        let bad = f.path.join("error");
        assert!(verify(&p, &bad, 15, "bdd").is_err());
        assert!(!bad.exists());
    }
}
