//! NuSMVのプロセス内だけでBDDの2設定を変更する．既存の初期化ファイルには触れない．
use std::{fs, path::Path};

const OPTIONS: [&str; 2] = [
    "Hard limit for cache size",
    "Limit for fast unique table growth",
];
const ENTRIES: usize = 4_194_304;
const FINISHED: &str = "TBV_BDD_CHECKS_FINISHED";

pub(super) fn prepare(path: &Path, no_forward: bool) -> Result<(), String> {
    let mut commands = String::new();
    for name in OPTIONS {
        commands.push_str(&format!("set \"BDD.{name}\" {ENTRIES}\n"));
    }
    // モデルはNuSMVの引数で渡す．利用者の指定値をスクリプトに挿入しない．
    commands.push_str("set_bdd_parameters -s\nread_model\ngo\n");
    if !no_forward {
        commands.push_str("compute_reachable\n");
    }
    commands.push_str("check_fsm\ncheck_ctlspec\ncheck_invar\nprint_bdd_stats\n");
    commands.push_str(&format!("echo {FINISHED}\nquit -x\n"));
    fs::write(path, commands).map_err(|e| format!("large-bdd-tables: {e}"))
}

pub(super) fn confirmed(output: &str) -> bool {
    // 設定時と検査後の両方を照合する．既定の値で暗黙に再実行しない．
    output.lines().filter(|l| l.trim() == FINISHED).count() == 1
        && OPTIONS.iter().all(|name| {
            let label = format!("{name}: ");
            output
                .lines()
                .filter_map(|l| l.trim().strip_prefix(&label))
                .eq([ENTRIES.to_string(), ENTRIES.to_string()])
        })
}

#[test]
fn incomplete_reports_do_not_confirm_parameters() {
    let set = OPTIONS.map(|n| format!("{n}: {ENTRIES}\n")).concat();
    let report = format!("{set}{set}{FINISHED}\n");
    assert!(confirmed(&report));
    assert!(!confirmed(&format!("{set}{FINISHED}\n")));
    assert!(!confirmed(&report.replacen("4194304", "524288", 1)));
    assert!(!confirmed(&report.replace(FINISHED, "")));
}
