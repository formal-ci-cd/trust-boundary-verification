//! Decide one existing CTL formula. Domain checks never use a reduced model.
use super::{PropertyResult, Scratch, queries_match, run_checked};
use serde::Serialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File, OpenOptions},
    io::Write,
    path::Path,
    time::{Duration, Instant},
};

#[derive(Debug, Serialize)]
pub struct Decision {
    pub status: String,
    pub property: String,
    pub expression: String,
    /// 真の場合は選択した式でのみ前向き到達集合の計算を許す．
    pub ctl_forward: bool,
    /// 単独検査の前提確認でのみ，NuSMVの初期変数順を維持する．
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub ctl_static_domain: bool,
    pub formula_value: Option<bool>,
    pub initial_states_nonempty: Option<bool>,
    pub ctl_initial_states_nonempty: Option<bool>,
    pub total: Option<bool>,
    pub domain_seconds: f64,
    pub query_seconds: Option<f64>,
    pub model_sha256: String,
    pub map_sha256: String,
    pub diagnostics: Value,
}

fn select(text: &str, map: &Value, name: &str) -> Result<(String, String), String> {
    Ok((checked_core(text, map)?, expression(map, name)?.to_owned()))
}

fn invalid() -> String {
    "CTL: SMVの名前付きCTL式と対応表が一致しません".to_string()
}

pub(super) fn expression<'a>(map: &'a Value, name: &str) -> Result<&'a str, String> {
    let target = map["properties"][name]
        .as_str()
        .ok_or("CTL: 指定した式名がありません")?;
    let supported = match crate::smv::initial_outcome(name) {
        Some(formula) => target == formula,
        None => target.starts_with("AG !"),
    };
    if !supported || target.contains([';', '\n', '\r']) || target.contains("--") {
        return Err(invalid());
    }
    Ok(target)
}

pub(super) fn checked_core(text: &str, map: &Value) -> Result<String, String> {
    let planned = map["properties"]
        .as_object()
        .ok_or_else(invalid)?
        .values()
        .map(|v| {
            Ok(PropertyResult {
                expression: v.as_str().ok_or_else(invalid)?.to_owned(),
                value: false,
            })
        })
        .collect::<Result<Vec<_>, String>>()?;
    if !queries_match(text, map, &planned) {
        return Err(invalid());
    }
    // Keep constraints anywhere in the file, including TRANS clauses after
    // the generated queries. Accept only one named declaration per line.
    let mut core = String::new();
    for line in text.split_inclusive('\n') {
        let s = line.trim();
        if let Some(decl) = s.strip_prefix("CTLSPEC NAME ") {
            if !decl.ends_with(';') || decl.matches(';').count() != 1 {
                return Err(invalid());
            }
        } else {
            let code = s.split("--").next().unwrap_or_default();
            if code
                .split(|c: char| !c.is_ascii_alphanumeric() && c != '_')
                .any(|s| {
                    matches!(
                        s,
                        "CTLSPEC"
                            | "LTLSPEC"
                            | "SPEC"
                            | "INVARSPEC"
                            | "PSLSPEC"
                            | "COMPUTE"
                            | "FAIRNESS"
                            | "COMPASSION"
                            | "JUSTICE"
                    )
                })
            {
                return Err("CTL: 名前付きCTL以外の検査式・公平性制約には未対応です".into());
            }
            core.push_str(line);
        }
    }
    Ok(core)
}

fn answers(raw: &str, invariant: bool) -> Result<Vec<(&str, bool)>, ()> {
    let mut values = vec![];
    for line in raw.lines() {
        if line.split(|c: char| !c.is_ascii_alphabetic()).any(|s| {
            ["error", "aborting", "undefined", "fatal"]
                .iter()
                .any(|t| s.eq_ignore_ascii_case(t))
        }) {
            return Err(());
        }
        if let Some(body) = line.strip_prefix(if invariant {
            "-- invariant "
        } else {
            "-- specification "
        }) {
            let (expr, value) = body.rsplit_once(" is ").ok_or(())?;
            values.push((
                expr.trim(),
                match value.trim() {
                    "false" => false,
                    "true" => true,
                    _ => return Err(()),
                },
            ));
        }
    }
    Ok(values)
}

#[test]
fn single_ctl_requires_matching_initial_outcome_name_and_body() {
    let name = "no_pr_outcome_saved_same_initial";
    let formula = crate::smv::initial_outcome(name).unwrap();
    let allowed = |n: &str, q: &str| {
        let input = format!("MODULE main\nCTLSPEC NAME {n} := {q};\n");
        let map = serde_json::json!({"properties":{(n):q}});
        select(&input, &map, n).is_ok()
    };
    assert!(allowed(name, &formula));
    assert!(!allowed("unknown", &formula));
    assert!(!allowed("no_pr_outcome_sent_same_initial", &formula));
    assert!(!allowed(name, "AG !p"));
    assert!(!allowed(name, &formula.replace("_no)", "_yes)")));
}

pub(super) fn totality_report(raw: &str) -> Option<bool> {
    let mut flags = raw.lines().filter_map(|line| match line.trim() {
        "The transition relation is total: No deadlock state exists" => Some(true),
        "The transition relation is not total. A state without" => Some(false),
        _ => None,
    });
    let flag = flags.next()?;
    flags.next().is_none().then_some(flag)
}

fn domain(raw: &str, d: &mut Decision) -> Result<(), &'static str> {
    let [("FALSE", empty)] = answers(raw, true).map_err(|()| "verification-failed")?[..] else {
        return Err("verification-failed");
    };
    let [("FALSE", no_paths)] = answers(raw, false).map_err(|()| "verification-failed")?[..] else {
        return Err("verification-failed");
    };
    d.initial_states_nonempty = Some(!empty);
    d.ctl_initial_states_nonempty = Some(!no_paths);
    d.total = totality_report(raw);
    if empty {
        return Err("empty-initial-domain");
    }
    if !d.total.ok_or("verification-failed")? {
        return Err("non-total-model");
    }
    if no_paths {
        return Err("empty-ctl-initial-domain");
    }
    Ok(())
}

fn answer(raw: &str, target: &str) -> Result<bool, &'static str> {
    let failed = "verification-failed";
    if !answers(raw, true).map_err(|()| failed)?.is_empty() {
        return Err(failed);
    }
    let mut found = answers(raw, false).map_err(|()| failed)?;
    if found.len() != 2 {
        return Err(failed);
    }
    let initial = found
        .iter()
        .position(|x| *x == ("FALSE", false))
        .ok_or(failed)?;
    found.swap_remove(initial);
    if found[0].0 != target {
        return Err(failed);
    }
    Ok(found[0].1)
}

fn io(e: std::io::Error) -> String {
    e.to_string()
}

fn measure(
    dir: &Scratch,
    log: &mut File,
    label: &str,
    text: &str,
    flags: &[&str],
    remaining: Duration,
) -> Result<(String, f64, bool, bool), String> {
    let p = dir.path.join(format!("{label}.smv"));
    fs::write(&p, text).map_err(io)?;
    let capture = dir.path.join(format!("{label}.log"));
    let sink = File::create(&capture).map_err(io)?;
    let (exit, timed_out, secs) = run_checked(&sink, &p, flags, remaining)?;
    let body = fs::read_to_string(capture).map_err(io)?;
    writeln!(
        log,
        "--- {label} ---\nNuSMV {} {label}.smv\nsha256={:x}\n{body}",
        flags.join(" "),
        Sha256::digest(text)
    )
    .map_err(io)?;
    Ok((body, secs, exit.success(), timed_out))
}

pub fn verify(model: &Path, log: &Path, timeout: u64, name: &str) -> Result<Decision, String> {
    verify_with_forward(model, log, timeout, name, false)
}

pub fn verify_with_forward(
    model: &Path,
    log: &Path,
    timeout: u64,
    name: &str,
    ctl_forward: bool,
) -> Result<Decision, String> {
    verify_with_options(
        model,
        log,
        timeout,
        name,
        Options {
            ctl_forward,
            ..Options::default()
        },
    )
}

#[derive(Default)]
pub struct Options {
    pub ctl_forward: bool,
    pub ctl_static_domain: bool,
}

pub fn verify_with_options(
    model: &Path,
    log: &Path,
    timeout: u64,
    name: &str,
    Options {
        ctl_forward,
        ctl_static_domain,
    }: Options,
) -> Result<Decision, String> {
    if timeout == 0 {
        return Err("timeoutは正の秒数で指定してください".into());
    }
    let text = fs::read_to_string(model).map_err(io)?;
    let bytes = fs::read(format!("{}.map.json", model.display())).map_err(io)?;
    let map: Value = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    crate::route_binding::check(&text, Some(&map))?;
    let (core, expression) = select(&text, &map, name)?;
    let mut d = Decision {
        status: "verification-failed".into(),
        property: name.to_owned(),
        ctl_forward,
        ctl_static_domain,
        expression,
        formula_value: None,
        initial_states_nonempty: None,
        ctl_initial_states_nonempty: None,
        total: None,
        domain_seconds: 0.,
        query_seconds: None,
        model_sha256: format!("{:x}", Sha256::digest(&text)),
        map_sha256: format!("{:x}", Sha256::digest(bytes)),
        diagnostics: map["ir"]["diagnostics"].clone(),
    };
    let mut file = OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(log)
        .map_err(io)?;
    let dir = Scratch::new()?;
    let start = Instant::now();
    let budget = Duration::from_secs(timeout);
    let pre = format!("{core}\nINVARSPEC FALSE;\nCTLSPEC FALSE;\n");
    let (output, seconds, ok, timeout) = measure(
        &dir,
        &mut file,
        "domain",
        &pre,
        if ctl_static_domain {
            &["-df", "-dcx", "-ctt"]
        } else {
            &["-dynamic", "-df", "-dcx", "-ctt"]
        },
        budget,
    )?;
    d.domain_seconds = seconds;
    if timeout || start.elapsed() >= budget {
        d.status = "timeout".into();
    } else if ok {
        match domain(&output, &mut d) {
            Err(status) => d.status = status.into(),
            Ok(()) => {
                let input = format!("{core}\nCTLSPEC FALSE;\nCTLSPEC {};\n", d.expression);
                let (raw, seconds, ok, timeout) = measure(
                    &dir,
                    &mut file,
                    "decision",
                    &input,
                    if ctl_forward {
                        &["-dynamic", "-dcx", "-coi"]
                    } else {
                        &["-dynamic", "-df", "-dcx", "-coi"]
                    },
                    budget.saturating_sub(start.elapsed()),
                )?;
                d.query_seconds = Some(seconds);
                if timeout || start.elapsed() >= budget {
                    d.status = "timeout".into();
                } else if ok {
                    match answer(&raw, &d.expression) {
                        Err(status) => d.status = status.into(),
                        Ok(value) => {
                            d.formula_value = Some(value);
                            d.status = if d.diagnostics.as_array().is_none_or(|a| {
                                a.iter().any(|v| v["code"] != "NoModeledSharedObject")
                            }) {
                                "completed-with-unknown-coverage"
                            } else if map["objects"].as_array().is_some_and(|a| a.is_empty()) {
                                "completed-no-modeled-shared-object"
                            } else {
                                "completed-within-finite-model"
                            }
                            .into();
                        }
                    }
                }
            }
        }
    }
    writeln!(
        file,
        "--- CTL decision ---\n{}",
        serde_json::to_string_pretty(&d).map_err(|e| e.to_string())?
    )
    .map_err(io)?;
    Ok(d)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn incomplete_totality_output_is_not_a_deadlock_report() {
        let ok = "The transition relation is total: No deadlock state exists";
        let bad = "The transition relation is not total. A state without";
        assert_eq!(totality_report(ok), Some(true));
        assert_eq!(totality_report(bad), Some(false));
        for text in [String::new(), format!("{ok}\n{bad}"), format!("{ok}\n{ok}")] {
            assert_eq!(totality_report(&text), None);
        }
    }

    #[test]
    fn query_inventory_and_non_query_lines_are_preserved() {
        let map = json!({"properties":{"a":"AG !x","b":"AG !y"}});
        let text =
            "MODULE main\nCTLSPEC NAME a := AG !x;\nTRANS z\nCTLSPEC NAME b := AG !y;\nTRANS !w";
        let (core, e) = select(text, &map, "a").unwrap();
        assert_eq!(core, "MODULE main\nTRANS z\nTRANS !w");
        assert_eq!(e, "AG !x");
        assert!(select(text, &map, "missing").is_err());
        assert!(select(&text.replace("AG !y", "AG !z"), &map, "a").is_err());
        assert!(select(&format!("{text}\nCTLSPEC TRUE;"), &map, "a").is_err());
        assert!(select(&format!("{text}\nFAIRNESS FALSE"), &map, "a").is_err());
    }

    #[test]
    fn reject_empty_incomplete_or_ambiguous_results() {
        let ok = "-- specification AG !p  is false\n-- specification FALSE  is false\n";
        assert_eq!(answer(ok, "AG !p"), Ok(false));
        assert_eq!(
            answer(&ok.replace("p  is false", "p  is true"), "AG !p"),
            Ok(true)
        );
        for bad in [
            String::new(),
            ok.repeat(2),
            ok.replace("FALSE  is false", "FALSE  is true"),
            ok.replace("AG !p", "AG !q"),
            format!("{ok}TYPE ERROR\n"),
        ] {
            assert!(answer(&bad, "AG !p").is_err());
        }
    }
}
