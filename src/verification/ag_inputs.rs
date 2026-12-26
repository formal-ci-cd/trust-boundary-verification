//! NuSMV 2.7.0のAG専用探索では，出力された入力で次状態へ進めない場合がある．
//! BDDの状態列を固定し，IVARだけをSATで補完する．補完後の全遷移も再検査する．
use super::run_process;
use crate::trace::{self, TraceState, Witness};
use serde_json::Value;
use std::{
    fs,
    io::Write,
    path::Path,
    process::{Command, Stdio},
    time::{Duration, Instant},
};

fn fixed_value<'a>(s: &'a TraceState, n: &str, v: &'a Value) -> Result<&'a str, String> {
    let name = v["kind"].as_str().ok_or("missing variable kind")?;
    let values = match name {
        "VAR" | "FROZENVAR" => &s.values,
        "IVAR" => &s.inputs,
        _ => return Err("unknown variable kind".into()),
    };
    let value = values
        .get(n)
        .map(String::as_str)
        .or_else(|| {
            let domain = v["domain"]
                .as_str()?
                .strip_prefix('{')?
                .strip_suffix('}')?
                .trim();
            (!domain.contains(',')).then_some(domain)
        })
        .ok_or_else(|| format!("missing variable {n}"))?;
    // 生成器のスカラー定数と変数名だけをXMLに渡す．
    if [value, n].iter().any(|s| {
        s.is_empty()
            || !s
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-'))
    }) {
        return Err("unsupported scalar in AG witness".into());
    }
    Ok(value)
}

/// 生成器のジョブ番号，actorの値域，進行位置の対応を先に確認する．
/// この検査だけで手書きのSMVに同じスケジューラの意味があるとは仮定しない．
pub(super) fn program_counters(map: &Value) -> Result<Vec<String>, String> {
    let jobs = map["ir"]["jobs"]
        .as_array()
        .ok_or("--ag-pin-actor: job一覧がありません")?;
    let vars = &map["variables"];
    let pcs: Vec<_> = (0..jobs.len()).map(|j| format!("pc_j{j}")).collect();
    if pcs.is_empty()
        || vars["actor"]["kind"] != "IVAR"
        || vars["actor"]["domain"] != format!("0..{}", jobs.len())
        || pcs.iter().any(|pc| vars[pc]["kind"] != "VAR")
    {
        return Err("--ag-pin-actor: 操作主体と進行位置の対応が不明です".into());
    }
    Ok(pcs)
}

/// actor=0 は idle．ジョブ内でPCが動かない遷移（並行操作など）にも
/// 実際の入力が必要な場合があるので，その場合はSATの選択を制約しない．
fn changed_job(from: &TraceState, to: &TraceState, pcs: &[String]) -> Option<String> {
    let mut selected = None;
    for (j, pc) in pcs.iter().enumerate() {
        if from.values.get(pc)? != to.values.get(pc)? {
            if selected.is_some() {
                return None;
            }
            selected = Some((j + 1).to_string());
        }
    }
    selected
}

fn seed(
    w: &Witness,
    vars: &serde_json::Map<String, Value>,
    pins: &[Option<String>],
) -> Result<String, String> {
    if w.states.is_empty() || vars.is_empty() {
        return Err("missing AG trace or symbols".into());
    }
    use std::fmt::Write;
    let mut x = String::from(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<counter-example type=\"1\" desc=\"Fixed states\">",
    );
    for (i, s) in w.states.iter().enumerate() {
        write!(x, "<node><state id=\"{}\">", i + 1).unwrap();
        for (name, v) in vars {
            if v["kind"] == "IVAR" {
                continue;
            }
            let val = fixed_value(s, name, v)?;
            write!(x, "<value variable=\"{name}\">{val}</value>").unwrap();
        }
        x.push_str("</state>");
        if let Some(pin) = pins.get(i) {
            write!(x, "<input id=\"{}\">", i + 2).unwrap();
            if let Some(actor) = pin {
                write!(x, "<value variable=\"actor\">{actor}</value>").unwrap();
            }
            x.push_str("</input>");
        }
        x.push_str("</node>");
    }
    x.push_str("<loops> </loops></counter-example>");
    Ok(x)
}

pub(super) fn complete(
    work: &Path,
    map: &Value,
    witnesses: &mut [Witness],
    pcs: &[String],
    log: &mut fs::File,
    started: Instant,
    limit: Duration,
) -> Result<(), String> {
    let vars = map["variables"]
        .as_object()
        .ok_or("AG反例には変数の対応表が必要です")?;
    for (i, w) in witnesses.iter_mut().enumerate() {
        let steps = w.states.len().checked_sub(1).ok_or("empty trace")?;
        let pins: Vec<_> = w
            .states
            .windows(2)
            .map(|pair| changed_job(&pair[0], &pair[1], pcs))
            .collect();
        if !pcs.is_empty() {
            writeln!(
                log,
                "ag_actor_pins: witness={i} bound={} steps={steps}",
                pins.iter().flatten().count()
            )
            .map_err(|e| e.to_string())?;
        }
        let xml = seed(w, vars, &pins)?;
        let d = work.join(format!("replay{i}"));
        fs::create_dir(&d).map_err(|e| e.to_string())?;
        fs::write(d.join("fixed.xml"), xml).map_err(|e| e.to_string())?;
        let mut script = String::from("read_model -i ../model.smv\ngo_bmc\nread_trace fixed.xml\n");
        let index = if steps == 0 {
            1
        } else {
            script.push_str("execute_partial_traces -e sat 1\n");
            2
        };
        script.push_str(&format!(
            "execute_traces -e sat {index}\nshow_traces -p 0 -o verified.txt {index}\nshow_traces -p 1 -d -o full.txt {index}\nquit -x\n"
        ));
        fs::write(d.join("verify.cmd"), script).map_err(|e| e.to_string())?;
        let mut cmd = Command::new("NuSMV");
        cmd.current_dir(&d)
            .args(["-source", "verify.cmd"])
            .stdin(Stdio::null());
        let out = d.join("sat.log");
        let remaining = limit.saturating_sub(started.elapsed());
        if remaining.is_zero() {
            return Err("timeout".into());
        }
        let (exit, timed_out, _) = run_process(
            &fs::File::create(&out).map_err(|e| e.to_string())?,
            &mut cmd,
            remaining,
        )?;
        if timed_out {
            return Err("timeout".into());
        }
        let text = fs::read_to_string(out).map_err(|e| e.to_string())?;
        writeln!(log, "\n--- SAT AG replay {i} ---\n{text}").map_err(|e| e.to_string())?;
        let performed = format!("{steps} steps performed.");
        let ok = format!("Trace {index} execution completed successfully.");
        if !exit.success()
            || super::solver_diagnostic(&text)
            || text.contains("execution failed")
            || text.matches(&ok).count() != 1
            || !text
                .lines()
                .map(str::trim)
                .filter(|s| s.ends_with("steps performed."))
                .eq([performed.as_str()])
            || (steps > 0 && text.matches("Trace was successfully completed.").count() != 1)
        {
            return Err("SATによるAG反例の再生が不成立です".into());
        }
        let rendered = fs::read_to_string(d.join("verified.txt")).map_err(|e| e.to_string())?;
        let mut verified = trace::decode_simulation(&rendered, Some(map))
            .pop()
            .ok_or("missing SAT witness")?;
        let full = fs::read_to_string(d.join("full.txt")).map_err(|e| e.to_string())?;
        let complete = trace::decode_simulation(&full, None)
            .pop()
            .ok_or("missing full SAT witness")?;
        if complete.states.len() != w.states.len() || verified.states.len() != w.states.len() {
            return Err("SAT trace length mismatch".into());
        }
        for (t, (a, b)) in w.states.iter().zip(&verified.states).enumerate() {
            if let Some(Some(actor)) = pins.get(t)
                && b.inputs.get("actor") != Some(actor)
            {
                return Err(format!("SAT actor mismatch at {t}"));
            }
            for (n, v) in vars {
                if v["kind"] == "IVAR" {
                    if t < steps && fixed_value(b, n, v)? != fixed_value(&complete.states[t], n, v)?
                    {
                        return Err(format!("SAT input display mismatch at {t}: {n}"));
                    }
                } else if fixed_value(a, n, v)? != fixed_value(b, n, v)? {
                    return Err(format!("SAT trace state {t} changed {n}"));
                }
            }
        }
        let target = super::ag_atom(&w.property).ok_or("missing AG target")?;
        if verified
            .states
            .last()
            .and_then(|s| s.values.get(target))
            .is_none_or(|x| x != "TRUE")
        {
            return Err("AG target absent at end of replay".into());
        }
        verified.property = w.property.clone();
        *w = verified;
    }
    Ok(())
}
