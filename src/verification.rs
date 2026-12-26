//! NuSMVを実行し，コマンド，診断，反例，所要時間，条件の復号結果を1つのlogへ保存する．
//! 初期状態が空のモデル，timeout，検証失敗を，CTLのtrue/falseと別に扱う．
mod ag_inputs;
mod completions;
mod delivery;
pub use delivery::{DeliveryPoint, DeliveryPoints, ReceiptAlternatives};
pub mod decision;
mod order;
mod tables;
pub use completions::{Checkpoint, CompletionClasses};
pub mod safety;
use crate::trace;
use serde::Serialize;
use serde_json::Value;
use std::{
    fs::{self, OpenOptions},
    io::{Read, Seek, SeekFrom, Write},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::atomic::{AtomicUsize, Ordering},
    thread,
    time::{Duration, Instant},
};

#[derive(Debug, Serialize)]
pub struct CheckResult {
    pub status: String,
    pub exit_code: Option<i32>,
    pub seconds: f64,
    pub initial_states_nonempty: Option<bool>,
    /// CTLプローブに反例があるか．行き止まりや公平性のため初期集合とは区別する．
    pub ctl_initial_states_nonempty: Option<bool>,
    /// 省略時は全問．一部だけを検査した場合は未回答と区別するため名前と式を残す．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub selected_properties: Option<std::collections::BTreeMap<String, String>>,
    pub properties: Vec<PropertyResult>,
    /// --classify-completionsで生成した全問を検査できた場合にのみ付ける．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub completions: Option<std::collections::BTreeMap<String, Checkpoint>>,
    /// 保存世代ごとの起点の有無．該当する全式を照合できたときのみ出力する．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub deliveries: Option<std::collections::BTreeMap<String, DeliveryPoints>>,
    /// AG専用探索で固定した状態列に対し，SATで入力を補完し再実行した場合だけtrue．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ag_inputs_replayed: Option<bool>,
    /// 真なら反例を要求していない．空の経路一覧を全式の成立と解釈しない．
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub answers_only: bool,
    pub witnesses: Vec<trace::Witness>,
}
#[derive(Debug, Serialize)]
pub struct PropertyResult {
    pub expression: String,
    pub value: bool,
}

/// 一時モデルは既存SMVを編集せずに作り，処理終了時に自分のdirectoryだけを削除する．
pub(crate) struct Scratch {
    pub path: PathBuf,
}
impl Scratch {
    pub(crate) fn new() -> Result<Self, String> {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        for _ in 0..32 {
            let path = std::env::temp_dir().join(format!(
                "workflow-smv-check-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            match fs::create_dir(&path) {
                Ok(()) => return Ok(Self { path }),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(e.to_string()),
            }
        }
        Err("一時検証directoryを作成できません".into())
    }
}
impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.path);
    }
}

/// stdout/stderrを直接fileへ流し，大きな反例がパイプに詰まることを防ぐ．
// 生成器が出力する1行単位の名前付きCTL式を対象とする．NuSMVは名前でなく
// 式を返し，回答順も入力順と異なるため，宣言と回答を別々に突き合わせる．
fn queries_match(original: &str, manifest: &Value, properties: &[PropertyResult]) -> bool {
    let Some(expected) = manifest["properties"].as_object() else {
        return false;
    };
    let mut seen = std::collections::BTreeSet::new();
    let mut planned = Vec::new();
    for line in original.lines().map(str::trim) {
        let Some(declaration) = line.strip_prefix("CTLSPEC NAME ") else {
            continue;
        };
        let Some((name, expression)) = declaration
            .strip_suffix(';')
            .and_then(|v| v.split_once(":="))
        else {
            return false;
        };
        let (name, expression) = (name.trim(), expression.trim());
        if !seen.insert(name) || expected.get(name).and_then(Value::as_str) != Some(expression) {
            return false;
        }
        planned.push(expression);
    }
    // 同じ式に複数の名前があっても，真偽が矛盾した回答を採用しない．
    let mut values = std::collections::BTreeMap::new();
    for answer in properties {
        if values
            .insert(answer.expression.as_str(), answer.value)
            .is_some_and(|v| v != answer.value)
        {
            return false;
        }
    }
    let mut actual: Vec<_> = properties.iter().map(|p| p.expression.as_str()).collect();
    planned.sort_unstable();
    actual.sort_unstable();
    seen.len() == expected.len() && planned == actual
}

pub fn verify(model: &Path, log: &Path, timeout: u64) -> Result<CheckResult, String> {
    verify_ordered(model, log, timeout, false)
}

/// 全域性と全CTLを保持し，必要に応じてBDDの動的変数順変更を許す．
pub fn verify_ordered(
    model: &Path,
    log: &Path,
    timeout: u64,
    dynamic: bool,
) -> Result<CheckResult, String> {
    verify_with_options(
        model,
        log,
        timeout,
        CtlOptions {
            dynamic,
            ..CtlOptions::default()
        },
    )
}

/// 通常の全式検査のNuSMVオプション．初期集合と全域性の検査は常に保持する．
#[derive(Debug, Default, Clone, Copy)]
pub struct CtlOptions {
    pub dynamic: bool,
    /// 到達状態全体を求める事前計算を要求しない．各CTLの評価は行う．
    pub no_forward: bool,
}

pub fn verify_with_options(
    model: &Path,
    log: &Path,
    timeout: u64,
    options: CtlOptions,
) -> Result<CheckResult, String> {
    verify_with_layout(model, log, timeout, options, BddLayout::default())
}

#[derive(Debug, Default, Clone, Copy)]
pub struct BddLayout {
    pub job_order: bool,
    pub monolithic: bool,
}

pub fn verify_with_layout(
    model: &Path,
    log: &Path,
    timeout: u64,
    options: CtlOptions,
    layout: BddLayout,
) -> Result<CheckResult, String> {
    verify_selected(model, log, timeout, options, layout, &[])
}

fn solver_diagnostic(output: &str) -> bool {
    output.lines().any(|line| {
        let text = line.trim();
        // 実行中の変数値や式の識別子に error 等が含まれても，診断と取り違えない．
        if text.starts_with("-- ") || text.contains(" = ") || text.starts_with("WARNING:") {
            return false;
        }
        text.split(|c: char| !c.is_ascii_alphanumeric() && c != '_')
            .any(|word| {
                ["error", "fatal", "undefined", "aborting"]
                    .iter()
                    .any(|s| word.eq_ignore_ascii_case(s))
            })
    })
}

/// 真の回答直後や最初の回答より前の反例は，decode では対応先を持たない．
/// 初期確認の FALSE も含め，反例は直前の偽の回答だけに属する．
fn unexpected_trace(output: &str, answers_only: bool) -> bool {
    let mut permitted = false;
    output.lines().any(|line| {
        if line.starts_with("-- specification ") || line.starts_with("-- invariant ") {
            permitted = !answers_only && line.trim_end().ends_with(" is false");
            return false;
        }
        if permitted {
            return false;
        }
        let line = line.trim_start();
        [
            "-> State:",
            "-> Input:",
            "Trace Type:",
            "Trace Description:",
            "-- Loop starts here",
            "-- as demonstrated by the following execution sequence",
        ]
        .iter()
        .any(|marker| line.starts_with(marker))
    })
}

fn witnesses_match(rows: &[PropertyResult], ws: &[trace::Witness]) -> bool {
    let mut negative: Vec<_> = rows
        .iter()
        .filter(|v| !v.value)
        .map(|v| v.expression.as_str())
        .collect();
    let mut paths: Vec<_> = ws.iter().map(|w| w.property.as_str()).collect();
    negative.sort_unstable();
    paths.sort_unstable();
    negative == paths
        && ws.iter().all(|w| {
            let Some(atom) = ag_atom(&w.property) else {
                return !w.states.is_empty();
            };
            w.states
                .last()
                .and_then(|s| s.values.get(atom))
                .is_some_and(|v| v == "TRUE")
        })
}

fn ag_atom(expr: &str) -> Option<&str> {
    expr.strip_prefix("AG !").filter(|s| {
        s.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
            && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
    })
}

/// namesが空なら従来どおり全問．指定時も初期点・全域性・反例の扱いは共通．
pub fn verify_selected(
    model: &Path,
    log: &Path,
    timeout: u64,
    options: CtlOptions,
    layout: BddLayout,
    names: &[String],
) -> Result<CheckResult, String> {
    verify_selected_mode(model, log, timeout, options, layout, names, false)
}

/// AG専用探索の適用を，明示的に選択した単純な禁止式のみに制限する．
pub fn verify_selected_mode(
    model: &Path,
    log: &Path,
    timeout: u64,
    options: CtlOptions,
    layout: BddLayout,
    names: &[String],
    ag_only: bool,
) -> Result<CheckResult, String> {
    let strategy = if ag_only {
        Search::AgOnly
    } else {
        Search::Standard
    };
    verify_with_search(model, log, timeout, options, layout, names, strategy)
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub enum Search {
    #[default]
    Standard,
    AgOnly,
    /// AGの状態列が決まってから，進行位置の変化をSATの入力制約に使用する．
    AgWithPinnedActor,
    LargeTables,
    /// 通常CTLの検査対象・全域性・初期点を維持し，反例の計算だけを省く．
    AnswersOnly {
        large_tables: bool,
    },
}

/// BDDの初期変数順．従来のBddLayoutを受け取る関数も引き続き利用できる．
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum BddOrder {
    #[default]
    Solver,
    Job,
    Dependency,
}

#[derive(Clone, Copy, Debug, Default)]
pub struct BddEncoding {
    pub order: BddOrder,
    pub monolithic: bool,
}

pub fn verify_with_search(
    model: &Path,
    log: &Path,
    timeout: u64,
    options: CtlOptions,
    layout: BddLayout,
    names: &[String],
    strategy: Search,
) -> Result<CheckResult, String> {
    let encoding = BddEncoding {
        order: if layout.job_order {
            BddOrder::Job
        } else {
            BddOrder::Solver
        },
        monolithic: layout.monolithic,
    };
    verify_with_encoding(model, log, timeout, options, encoding, names, strategy)
}

pub fn verify_with_encoding(
    model: &Path,
    log: &Path,
    timeout: u64,
    options: CtlOptions,
    layout: BddEncoding,
    names: &[String],
    strategy: Search,
) -> Result<CheckResult, String> {
    let ordered = layout.order != BddOrder::Solver;
    let ag_only = matches!(strategy, Search::AgOnly | Search::AgWithPinnedActor);
    let answers_only = matches!(strategy, Search::AnswersOnly { .. });
    let large = matches!(
        strategy,
        Search::LargeTables | Search::AnswersOnly { large_tables: true }
    );
    if ag_only && (names.is_empty() || options.no_forward) {
        return Err("--ag-only には --property と前向き計算が必要です".into());
    }
    // 読込みに失敗したモデルを，空のモデルや検査成功として扱わない．
    let original = fs::read_to_string(model).map_err(|e| format!("{}: {e}", model.display()))?;
    let map = PathBuf::from(format!("{}.map.json", model.display()));
    let manifest = match fs::read_to_string(&map) {
        Ok(s) => {
            Some(serde_json::from_str::<Value>(&s).map_err(|e| format!("{}: {e}", map.display()))?)
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
        Err(e) => return Err(format!("{}: {e}", map.display())),
    };
    crate::route_binding::check(&original, manifest.as_ref())?;
    let actor_pcs = if strategy == Search::AgWithPinnedActor {
        ag_inputs::program_counters(
            manifest
                .as_ref()
                .ok_or("--ag-pin-actor には対応表が必要です")?,
        )?
    } else {
        Vec::new()
    };
    // 省く式も含め，元の宣言と対応表を先に検査．制約は宣言より後ろにあるものも残す．
    let mut selected_properties = None;
    let original = if names.is_empty() {
        if large || answers_only {
            let m = manifest.as_ref().ok_or(if answers_only {
                "--answers-only には対応表が必要です"
            } else {
                "--large-bdd-tables には対応表が必要です"
            })?;
            // 指定したコマンドが検査しない種類の式を黙って省略しない．
            decision::checked_core(&original, m)?;
        }
        original
    } else {
        let m = manifest.as_ref().ok_or("--property には対応表が必要です")?;
        let mut text = decision::checked_core(&original, m)?;
        let mut selected = std::collections::BTreeMap::new();
        text.push('\n');
        for name in names {
            if name.is_empty() || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
                return Err("--property の式名が不正です".into());
            }
            let expr = decision::expression(m, name)?;
            if ag_only && ag_atom(expr).is_none() {
                return Err(format!(
                    "--ag-only: {name} は AG !状態名 の形式ではありません"
                ));
            }
            if selected.insert(name.clone(), expr.to_owned()).is_some() {
                return Err(format!("--property {name} が重複しています"));
            }
            text.push_str(&format!("CTLSPEC NAME {name} := {expr};\n"));
        }
        selected_properties = Some(selected);
        text
    };
    let scratch = Scratch::new()?;
    let checked = scratch.path.join("model.smv");
    // CTLのFALSEだけでは，初期状態があっても無限に進めない場合にtrueとなる．
    // 到達可能な有限接頭辞に対する不変条件は初期集合の有無を別に観測できる．
    let probe = "CTLSPEC NAME compiler_initial_state_probe := FALSE;\nINVARSPEC NAME compiler_finite_initial_probe := FALSE;\n";
    let position = original.find("CTLSPEC").unwrap_or(original.len());
    let instrumented = format!(
        "{}\n{}{}",
        &original[..position],
        probe,
        &original[position..]
    );
    fs::write(&checked, instrumented).map_err(|e| e.to_string())?;
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(log)
        .map_err(|e| format!("{}: {e}", log.display()))?;
    let started = Instant::now();
    let limit = Duration::from_secs(timeout);
    if let Some(chosen) = &selected_properties {
        writeln!(file, "selected_properties: {}", serde_json::json!(chosen))
            .map_err(|e| e.to_string())?;
    }
    let mut flags = Vec::new();
    let order_path;
    if ordered {
        order_path = order::prepare(
            &scratch.path,
            manifest.as_ref(),
            &mut file,
            started,
            limit,
            layout.order == BddOrder::Dependency,
        )
        .inspect_err(|e| {
            let _ = writeln!(file, "job_order_error: {e}");
        })?;
        flags.extend([
            "-i",
            order_path
                .to_str()
                .ok_or("job-order: 一時パスがUTF-8ではありません")?,
        ]);
    }
    if layout.monolithic {
        flags.push("-mono");
    }
    if options.dynamic {
        flags.push("-dynamic");
    }
    if options.no_forward {
        flags.push("-df");
    }
    if ag_only {
        writeln!(
            file,
            "AG inputs below are unverified. Use only the SAT replay in the final summary."
        )
        .map_err(|e| e.to_string())?;
        flags.push("-AG");
    }
    if answers_only {
        flags.push("-dcx");
    }
    let script;
    if large {
        script = scratch.path.join("checks.cmd");
        tables::prepare(&script, options.no_forward)?;
        flags.extend([
            "-source",
            script
                .to_str()
                .ok_or("large-bdd-tables: 一時パスがUTF-8ではありません")?,
        ]);
    } else {
        flags.push("-ctt");
    }
    let flag = flags.join(" ");
    writeln!(file,"command: NuSMV {flag} {}\noriginal_model: {}\ntimeout_seconds: {timeout}\ninitial_state_probe: INVARSPEC FALSE\nctl_initial_probe: CTLSPEC FALSE\n",checked.display(),model.display()).map_err(|e|e.to_string())?;
    if let Some(m) = &manifest {
        writeln!(
            file,
            "coverage: {}\ndiagnostics: {}\n",
            m["coverage"], m["ir"]["diagnostics"]
        )
        .map_err(|e| e.to_string())?;
    }
    file.flush().map_err(|e| e.to_string())?;
    let body_start = file.stream_position().map_err(|e| e.to_string())?;
    let (exit, timed_out, seconds) = run_checked(
        &file,
        &checked,
        &flags,
        if ordered {
            limit.saturating_sub(started.elapsed())
        } else {
            limit
        },
    )?;
    let seconds = if ordered {
        started.elapsed().as_secs_f64()
    } else {
        seconds
    };
    // 検査の前に記録した入力パス，診断，変数順の準備を判定に使わない．
    let mut body = fs::File::open(log).map_err(|e| e.to_string())?;
    body.seek(SeekFrom::Start(body_start))
        .map_err(|e| e.to_string())?;
    let mut output = String::new();
    body.read_to_string(&mut output)
        .map_err(|e| e.to_string())?;
    let total = decision::totality_report(&output);
    let diagnostic_error = solver_diagnostic(&output);
    let mut initial_states_nonempty = None;
    let mut ctl_initial_states_nonempty = None;
    let mut duplicate_initial_probe = false;
    let mut invalid_response = false;
    let mut properties = Vec::new();
    for line in output.lines() {
        if let Some(answer) = line.strip_prefix("-- invariant ") {
            let value = match answer.split_whitespace().collect::<Vec<_>>().as_slice() {
                ["FALSE", "is", "true"] => false,
                ["FALSE", "is", "false"] => true,
                _ => {
                    invalid_response |= answers_only || answer.starts_with("FALSE ");
                    continue;
                }
            };
            duplicate_initial_probe |= initial_states_nonempty.replace(value).is_some();
            continue;
        }
        let Some(s) = line.strip_prefix("-- specification ") else {
            let t = line.trim_start();
            invalid_response |= t.starts_with("-- specification")
                || (answers_only && t.starts_with("-- invariant"));
            continue;
        };
        let parsed = s
            .strip_suffix(" is true")
            .map(|e| (e.trim(), true))
            .or_else(|| s.strip_suffix(" is false").map(|e| (e.trim(), false)));
        if let Some((expression, value)) = parsed {
            if expression == "FALSE" {
                duplicate_initial_probe |= ctl_initial_states_nonempty.replace(!value).is_some();
            } else {
                properties.push(PropertyResult {
                    expression: expression.into(),
                    value,
                });
            }
        } else {
            invalid_response = true;
        }
    }
    let incomplete = manifest.as_ref().is_none_or(|m| {
        m["ir"]["diagnostics"].as_array().is_none_or(|d| {
            d.iter()
                .any(|v| v["code"].as_str() != Some("NoModeledSharedObject"))
        })
    });
    let no_shared_object = manifest
        .as_ref()
        .and_then(|m| m["objects"].as_array())
        .is_some_and(|o| o.is_empty());
    let subset = selected_properties
        .as_ref()
        .map(|chosen| serde_json::json!({"properties":chosen}));
    let mismatch = subset
        .as_ref()
        .or(manifest.as_ref())
        .is_some_and(|m| !queries_match(&original, m, &properties));
    if mismatch && !timed_out {
        writeln!(
            file,
            "\nCTL query mismatch between model, map and NuSMV output."
        )
        .map_err(|e| e.to_string())?;
    }
    let table_mismatch = large && !tables::confirmed(&output);
    if table_mismatch && !timed_out {
        writeln!(
            file,
            "large-bdd-tables: 実効値または検査コマンドの完了を確認できません"
        )
        .map_err(|e| e.to_string())?;
    }
    let unexpected = unexpected_trace(&output, answers_only);
    if unexpected && !timed_out {
        writeln!(
            file,
            "Unexpected trace without a matching false response or in answers-only mode."
        )
        .map_err(|e| e.to_string())?;
    }
    let (mut witnesses, invalid_witness) = if answers_only {
        (Vec::new(), unexpected)
    } else {
        let paths = trace::decode(&output, manifest.as_ref());
        let invalid = unexpected || !witnesses_match(&properties, &paths);
        (paths, invalid)
    };
    // 初期集合とFSMの検査が完了しなければ，通常の到達性結果へ分類しない．
    let status = if timed_out {
        "timeout"
    } else if !exit.success()
        || properties.is_empty()
        || mismatch
        || diagnostic_error
        || table_mismatch
        || duplicate_initial_probe
        || invalid_response
        || initial_states_nonempty.is_none()
        || ctl_initial_states_nonempty.is_none()
    {
        "verification-failed"
    } else if initial_states_nonempty == Some(false) {
        "empty-initial-domain"
    } else if total.is_none() {
        "verification-failed"
    } else if total == Some(false) {
        "non-total-model"
    } else if ctl_initial_states_nonempty != Some(true) {
        "empty-ctl-initial-domain"
    } else if invalid_witness {
        "verification-failed"
    } else if incomplete {
        "completed-with-unknown-coverage"
    } else if no_shared_object {
        "completed-no-modeled-shared-object"
    } else {
        "completed-within-finite-model"
    };
    let mut status = status;
    let mut ag_inputs_replayed = None;
    if ag_only && !witnesses.is_empty() && status.starts_with("completed-") {
        match ag_inputs::complete(
            &scratch.path,
            manifest.as_ref().ok_or("AG map missing")?,
            &mut witnesses,
            &actor_pcs,
            &mut file,
            started,
            limit,
        ) {
            Ok(()) => ag_inputs_replayed = Some(true),
            Err(e) => {
                writeln!(file, "AG witness replay failed: {e}").map_err(|e| e.to_string())?;
                status = if e == "timeout" {
                    "timeout"
                } else {
                    "verification-failed"
                };
            }
        }
    }
    if !status.starts_with("completed-") {
        witnesses.clear();
    }
    let seconds = if ag_only {
        started.elapsed().as_secs_f64()
    } else {
        seconds
    };
    let result = CheckResult {
        status: status.into(),
        exit_code: exit.code(),
        seconds,
        initial_states_nonempty,
        ctl_initial_states_nonempty,
        completions: manifest
            .as_ref()
            .filter(|_| selected_properties.is_none())
            .and_then(|m| completions::summarize(status, m, &properties)),
        deliveries: manifest
            .as_ref()
            .filter(|_| selected_properties.is_none())
            .and_then(|m| delivery::summarize(status, m, &properties)),
        ag_inputs_replayed,
        answers_only,
        selected_properties,
        properties,
        witnesses,
    };
    writeln!(
        file,
        "\n--- verification summary ---\n{}",
        serde_json::to_string_pretty(&result).map_err(|e| e.to_string())?
    )
    .map_err(|e| e.to_string())?;
    Ok(result)
}

fn run_checked(
    file: &fs::File,
    checked: &Path,
    flags: &[&str],
    limit: Duration,
) -> Result<(std::process::ExitStatus, bool, f64), String> {
    let mut cmd = Command::new("NuSMV");
    cmd.args(flags).arg(checked).stdin(Stdio::null());
    run_process(file, &mut cmd, limit)
}

fn run_process(
    file: &fs::File,
    cmd: &mut Command,
    limit: Duration,
) -> Result<(std::process::ExitStatus, bool, f64), String> {
    // try_cloneは同じfileの書込み位置を共有し，stdoutとstderrを同じlogへ集める．
    let stdout = file.try_clone().map_err(|e| e.to_string())?;
    let stderr = file.try_clone().map_err(|e| e.to_string())?;
    let started = Instant::now();
    let mut child = cmd
        .stdout(stdout)
        .stderr(stderr)
        .spawn()
        .map_err(|e| format!("NuSMV起動失敗: {e}"))?;
    let mut timed_out = false;
    let exit = loop {
        if let Some(status) = child.try_wait().map_err(|e| e.to_string())? {
            break status;
        }
        if started.elapsed() >= limit {
            timed_out = true;
            child.kill().map_err(|e| e.to_string())?;
            break child.wait().map_err(|e| e.to_string())?;
        }
        thread::sleep(Duration::from_millis(25));
    };
    let seconds = started.elapsed().as_secs_f64();
    Ok((exit, timed_out, seconds))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn repeated_expressions_need_consistent_answers_for_every_name() {
        let model = "CTLSPEC NAME first := AG !x;\nCTLSPEC NAME second := AG !x;\n";
        let map = serde_json::json!({"properties":{"first":"AG !x","second":"AG !x"}});
        let row = |value| PropertyResult {
            expression: "AG !x".into(),
            value,
        };
        for v in [true, false] {
            assert!(queries_match(model, &map, &[row(v), row(v)]));
            assert!(!queries_match(model, &map, &[row(v), row(!v)]));
            assert!(!queries_match(model, &map, &[row(v)]));
        }
    }

    #[test]
    fn solver_answers_are_compared_as_a_multiset() {
        let model = "CTLSPEC NAME a := AG !p;\nCTLSPEC NAME b := AG !q;\n";
        let map = serde_json::json!({"properties":{"a":"AG !p","b":"AG !q"}});
        let result = |s: &str| PropertyResult {
            expression: s.to_owned(),
            value: true,
        };
        assert!(queries_match(
            model,
            &map,
            &[result("AG !q"), result("AG !p")]
        ));
        assert!(!queries_match(
            model,
            &map,
            &[result("AG !p"), result("AG !p")]
        ));
        assert!(!queries_match(model, &map, &[result("AG !p")]));
    }
}

#[cfg(test)]
mod response_controls {
    use super::*;
    #[test]
    fn a_prefix_ending_before_the_target_is_not_a_witness() {
        let rows = [PropertyResult {
            expression: "AG !finished".into(),
            value: false,
        }];
        let prefix =
            "-- specification AG !finished  is false\n-> State: 1.1 <-\n  finished = FALSE\n";
        assert!(!witnesses_match(&rows, &trace::decode(prefix, None)));
        let good = format!("{prefix}-> State: 1.2 <-\n  finished = TRUE\n");
        assert!(witnesses_match(&rows, &trace::decode(&good, None)));
        assert!(!witnesses_match(&rows, &[]));
    }
    #[test]
    fn a_false_nested_property_with_no_states_is_not_a_trace() {
        let rows = [PropertyResult {
            expression: "AG !(x & EF !x)".into(),
            value: false,
        }];
        let output = "-- specification AG !(x & EF !x) is false\n";
        assert!(!witnesses_match(&rows, &trace::decode(output, None)));
        assert!(!unexpected_trace(output, true));
        assert!(unexpected_trace(
            &format!("{output}  -> State: 1.1 <-\n"),
            true
        ));
        assert!(unexpected_trace("Trace Type: Counterexample", true));
    }
    #[test]
    fn true_answer_cannot_own_a_counterexample() {
        let probe =
            "-- specification FALSE  is false\nTrace Type: Counterexample\n  -> State: 1.1 <-\n";
        let finite = "-- invariant FALSE is false\n  -> State: 3.1 <-\n";
        let good = format!("{probe}-- specification AG !x  is true\n{finite}");
        assert!(!unexpected_trace(&good, false));
        assert!(unexpected_trace(&good, true));
        for part in [
            "Trace Type: Counterexample",
            "Trace Description: CTL Counterexample",
            "  -> State: 2.1 <-",
            "  -> Input: 2.2 <-",
            "-- Loop starts here",
            "-- as demonstrated by the following execution sequence",
        ] {
            let sample = format!("{probe}-- specification AG !x  is true\n{part}\n{finite}");
            assert!(unexpected_trace(&sample, false), "{part}");
            assert!(unexpected_trace(&format!("{part}\n{good}"), false));
            assert!(!unexpected_trace(
                &sample.replace("x  is true", "x  is false"),
                false
            ));
        }
    }

    #[test]
    fn ignore_diagnostic_words_in_values_but_reject_solver_errors() {
        assert!(!solver_diagnostic(
            "    outcome = error\n-- specification AG !error is false\n"
        ));
        assert!(solver_diagnostic("Parser error\n"));
        assert!(solver_diagnostic("TYPE ERROR file model.smv: line 123"));
    }
}
