//! 受理したときの式を変えずに，展開後のjob長の上限を調節する．
use super::*;
use std::{num::NonZeroUsize, process::Command};

fn chain(n: usize) -> String {
    format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n{}",
        "      - run: echo blue > sample\n".repeat(n)
    )
}

#[test]
fn boundary_and_raised_step_limit_keep_the_exact_program() {
    for n in [64, 65] {
        let f = Fixture::new();
        let p = f.put("input.yml", &chain(n));
        let ir = parser::parse_workflows(&[p]).unwrap();
        let default = compiler::compile_with_job_limit(ir.clone(), Restrictions::default(), None);
        let c = compiler::compile(
            ir,
            Restrictions {
                step_limit: NonZeroUsize::new(65),
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(c.manifest.ir.jobs[0].steps.len(), n);
        if n == 64 {
            assert_eq!(default.unwrap().smv, c.smv);
        } else {
            assert!(default.err().unwrap().contains("step数64"));
            // 受理時に末尾を切り捨てないことを確認する．長い系列の到達検査は第60回で別に測る．
            assert!(c.smv.contains("pc_j0 = s64"));
            assert!(c.smv.contains("next(outcome_j0_s64)"));
        }
    }
}

#[test]
fn step_limit_cannot_be_injected_by_scenario_or_silently_ignored() {
    let f = Fixture::new();
    let p = f.put("input.yml", &chain(3));
    let q = f.put("bad.json", r#"{"step_limit":300}"#);
    for flags in [
        vec!["--step-limit", "0"],
        vec!["--step-limit", "5", "--step-limit", "8"],
        vec!["--no-job-limit", "--step-limit", "2"],
        vec!["--scenario", q.to_str().unwrap()],
    ] {
        let output = p.with_extension("smv");
        let result = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("compile")
            .arg(&p)
            .arg("--output")
            .arg(&output)
            .args(&flags)
            .output()
            .unwrap();
        assert!(!result.status.success(), "{flags:?}");
        assert!(!output.exists());
    }
}

#[test]
fn a_deadlocked_initial_state_is_real_but_not_a_valid_ctl_domain() {
    for dynamic in [false, true] {
        for (condition, status, nonempty, ctl) in [
            ("TRANS FALSE", "non-total-model", true, false),
            ("INIT FALSE", "empty-initial-domain", false, false),
            ("FAIRNESS FALSE", "empty-ctl-initial-domain", true, false),
            ("TRANS TRUE", "completed-with-unknown-coverage", true, true),
        ] {
            let f = Fixture::new();
            let model=f.put("dead.smv",&format!("MODULE main\nVAR z : boolean;\nASSIGN init(z) := FALSE; next(z) := !z;\n{condition}\nCTLSPEC AG !z;\n"));
            let result =
                verification::verify_ordered(&model, &f.root.join("check.log"), 15, dynamic)
                    .unwrap();
            assert_eq!(
                result.initial_states_nonempty,
                Some(nonempty),
                "{condition}"
            );
            assert_eq!(result.ctl_initial_states_nonempty, Some(ctl), "{condition}");
            assert_eq!(result.status, status, "{condition}");
            if ctl {
                assert_eq!(result.witnesses.len(), 1);
                assert_eq!(result.witnesses[0].states.len(), 2);
            }
        }
    }
}
