//! CLIでは検査方式の取り違えや上限の黙殺を許さない．
use std::process::Command;

#[test]
fn sat_bound_invalid_combinations_fail_before_accessing_the_model() {
    for options in [
        "--sat-bound 8",
        "--safety-only bdd --sat-bound 8",
        "--safety-only sat --sat-bound 0",
        "--safety-only sat --sat-bound -1",
        "--safety-only sat --sat-bound 2147483648",
        "--safety-only sat --sat-bound 4 --sat-bound 8",
    ] {
        let out = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .args(["verify", "absent.smv", "--log", "unused.log"])
            .args(options.split_ascii_whitespace())
            .output()
            .unwrap();
        assert!(!out.status.success(), "{options}");
        let stderr = String::from_utf8_lossy(&out.stderr);
        assert!(stderr.contains("--sat-bound"), "{options} {stderr}");
    }
}
