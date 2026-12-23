//! 既存モデルをNuSMVで例示する．YAMLのShellやActionは実行しない．
use crate::{trace, verification::Scratch};
use serde::Serialize;
use serde_json::Value;
use std::{
    fs::{self, OpenOptions},
    io::Write,
    path::Path,
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant},
};

#[derive(Serialize)]
pub struct Simulation {
    pub status: String,
    pub seconds: f64,
    pub exit_code: Option<i32>,
    pub witnesses: Vec<trace::Witness>,
}

pub fn simulate(
    model: &Path,
    log: &Path,
    steps: usize,
    timeout: u64,
) -> Result<Simulation, String> {
    if !(1..=1000).contains(&steps) || timeout == 0 {
        return Err("stepsは1〜1000，timeoutは1秒以上にしてください".into());
    }
    let scratch = Scratch::new()?;
    fs::copy(model, scratch.path.join("model.smv")).map_err(|e| e.to_string())?;
    let manifest = fs::read_to_string(format!("{}.map.json", model.display()))
        .ok()
        .and_then(|s| serde_json::from_str::<Value>(&s).ok());
    let copy = fs::read_to_string(scratch.path.join("model.smv")).map_err(|e| e.to_string())?;
    crate::route_binding::check(&copy, manifest.as_ref())?;
    // コマンド中のpathと数値を固定し，利用者の文字列をNuSMVコマンドへ埋め込まない．
    fs::write(scratch.path.join("commands"),format!("read_model -i model.smv\ngo\npick_state -r\nsimulate -r -k {steps}\nshow_traces -v\nquit\n")).map_err(|e|e.to_string())?;
    let mut output = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(log)
        .map_err(|e| e.to_string())?;
    writeln!(
        output,
        "model simulation; max transitions={steps}; timeout={timeout}"
    )
    .map_err(|e| e.to_string())?;
    let start = Instant::now();
    let mut child = Command::new("NuSMV")
        .args(["-source", "commands"])
        .current_dir(&scratch.path)
        .stdin(Stdio::null())
        .stdout(output.try_clone().map_err(|e| e.to_string())?)
        .stderr(output)
        .spawn()
        .map_err(|e| e.to_string())?;
    let mut timed_out = false;
    let exit = loop {
        if let Some(status) = child.try_wait().map_err(|e| e.to_string())? {
            break status;
        }
        if start.elapsed() >= Duration::from_secs(timeout) {
            timed_out = true;
            child.kill().map_err(|e| e.to_string())?;
            break child.wait().map_err(|e| e.to_string())?;
        }
        thread::sleep(Duration::from_millis(25));
    };
    let text = fs::read_to_string(log).map_err(|e| e.to_string())?;
    let mut witnesses = trace::decode_simulation(&text, manifest.as_ref());
    witnesses.retain(|w| !w.states.is_empty());
    let failed = regex::Regex::new(r"(?im)^(?:\*\*\*\s*)?error|syntax error|cannot assign value")
        .unwrap()
        .is_match(&text);
    let status = if timed_out {
        "timeout"
    } else if !exit.success() || failed || witnesses.is_empty() {
        "simulation-failed"
    } else {
        "completed-model-simulation"
    };
    if status != "completed-model-simulation" {
        witnesses.clear();
    }
    Ok(Simulation {
        status: status.into(),
        seconds: start.elapsed().as_secs_f64(),
        exit_code: exit.code(),
        witnesses,
    })
}
