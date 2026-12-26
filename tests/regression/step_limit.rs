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

#[test]
fn no_forward_preserves_ctl_domains_and_real_witnesses() {
    for dynamic in [false, true] {
        for (initial, update, guard, status) in [
            ("FALSE", "z", "TRANS FALSE", "non-total-model"),
            ("FALSE", "!z", "TRANS !z", "non-total-model"),
            ("FALSE", "z", "INIT FALSE", "empty-initial-domain"),
            ("FALSE", "z", "FAIRNESS FALSE", "empty-ctl-initial-domain"),
            // z=TRUEには到達しないが，遷移関係全体は非全域．
            // -df はその状態の到達性まで確定しない．両方とも採用しない．
            ("FALSE", "z", "TRANS !z", "non-total-model"),
            (
                "{TRUE, FALSE}",
                "z",
                "TRANS TRUE",
                "completed-with-unknown-coverage",
            ),
            (
                "FALSE",
                "!z",
                "TRANS TRUE",
                "completed-with-unknown-coverage",
            ),
        ] {
            let f = Fixture::new();
            let model=f.put("reach.smv",&format!("MODULE main\nVAR z : boolean;\nASSIGN\n init(z) := {initial};\n next(z) := {update};\n{guard}\nCTLSPEC AG !z;\n"));
            let old =
                verification::verify_ordered(&model, &f.root.join("old.log"), 15, dynamic).unwrap();
            let log = f.root.join("df.log");
            let fast = verification::verify_with_options(
                &model,
                &log,
                15,
                verification::CtlOptions {
                    dynamic,
                    no_forward: true,
                },
            )
            .unwrap();
            assert!(fs::read_to_string(&log).unwrap().contains("-df -ctt "));
            assert_eq!(old.status, status, "{initial} {update} {guard}");
            assert_eq!(fast.status, old.status, "{initial} {update} {guard}");
            assert_eq!(fast.initial_states_nonempty, old.initial_states_nonempty);
            assert_eq!(
                fast.ctl_initial_states_nonempty,
                old.ctl_initial_states_nonempty
            );
            assert_eq!(fast.properties.len(), old.properties.len());
            assert_eq!(fast.properties[0].value, old.properties[0].value);
            if status.starts_with("completed-") && !old.properties[0].value {
                assert_eq!(fast.witnesses.len(), 1);
            }
        }
    }
}

#[test]
fn no_forward_rejects_unimplemented_cli_combinations() {
    let f = Fixture::new();
    let model = f.put("m.smv", "MODULE main\nCTLSPEC FALSE;\n");
    let log = f.root.join("must-not-run.log");
    for more in [
        vec!["--no-forward"],
        vec!["--safety-only", "bdd"],
        vec!["--condition", "run0.fork"],
    ] {
        let result = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(&model)
            .arg("--log")
            .arg(&log)
            .arg("--no-forward")
            .args(more)
            .output()
            .unwrap();
        assert!(!result.status.success());
        assert!(String::from_utf8_lossy(&result.stderr).contains("--no-forward"));
        assert!(!log.exists());
    }
}

#[test]
fn single_ctl_decision_matches_normal_ctl_and_checks_the_domain() {
    for (guard, expected) in [
        ("TRANS TRUE", Some(false)),
        ("TRANS !next(z)", Some(true)),
        ("TRANS FALSE", None),
        ("INIT FALSE", None),
    ] {
        let f = Fixture::new();
        let smv = format!(
            "MODULE main\nVAR z : boolean;\nASSIGN\n init(z) := FALSE;\n next(z) := {{TRUE,FALSE}};\nCTLSPEC NAME hit := AG !z;\nCTLSPEC NAME miss := AG !absent;\nDEFINE\n absent := FALSE;\n{guard}\n"
        );
        let model = f.put("select.smv", &smv);
        let map = serde_json::json!({"properties":{"hit":"AG !z","miss":"AG !absent"},"ir":{"diagnostics":[{"code":"expression"}]}});
        f.put("select.smv.map.json", &map.to_string());
        let log = f.root.join("decision.log");
        let result = verification::decision::verify(&model, &log, 20, "hit").unwrap();
        assert_eq!(
            result.formula_value,
            expected,
            "{guard} {}",
            fs::read_to_string(&log).unwrap()
        );
        assert_eq!(result.status.starts_with("completed-"), expected.is_some());
        if let Some(truth) = expected {
            let ordinary = verification::verify(&model, &f.root.join("all.log"), 20).unwrap();
            assert_eq!(result.status, "completed-with-unknown-coverage");
            assert_eq!(ordinary.status, result.status);
            assert_eq!(property(&ordinary, "z"), truth);
        } else {
            assert!(result.query_seconds.is_none());
        }
        assert_eq!(fs::read_to_string(&model).unwrap(), smv);
        assert!(verification::decision::verify(&model, &log, 20, "miss").is_err());
    }
}

#[test]
fn single_ctl_decision_rejects_mismatched_or_extra_query_modes() {
    let f = Fixture::new();
    let input = f.put(
        "one.smv",
        "MODULE main\nVAR z : boolean;\nCTLSPEC NAME a := AG !z;\nCTLSPEC NAME b := AG !z;\n",
    );
    f.put(
        "one.smv.map.json",
        r#"{"properties":{"a":"AG !z","b":"AG !w"}}"#,
    );
    for flags in [
        vec![],
        vec!["--safety-only", "bdd"],
        vec!["--condition", "run0.fork"],
        vec!["--ctl-decision", "b"],
        vec!["--no-forward"],
    ] {
        let log = f.root.join("rejected.log");
        let result = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(&input)
            .args(["--ctl-decision", "a", "--log"])
            .arg(&log)
            .args(flags)
            .output()
            .unwrap();
        assert!(!result.status.success());
        assert!(!log.exists());
    }
}

#[test]
fn single_ctl_forward_changes_the_decision_only() {
    let f = Fixture::new();
    let smv=f.put("forward.smv","MODULE main\nVAR z : boolean;\nASSIGN init(z) := FALSE; next(z) := {TRUE,FALSE};\nCTLSPEC NAME a := AG !(!z & EF z);\n");
    f.put(
        "forward.smv.map.json",
        r#"{"properties":{"a":"AG !(!z & EF z)"},"ir":{"diagnostics":[]}}"#,
    );
    for fixed in [true, false] {
        for mode in [true, false] {
            let log = f.root.join(format!("{mode}-{fixed}.log"));
            let mut cmd = Command::new(env!("CARGO_BIN_EXE_workflow-smv"));
            cmd.arg("verify")
                .arg(&smv)
                .args(["--ctl-decision", "a", "--log"])
                .arg(&log);
            if mode {
                cmd.arg("--ctl-forward");
            }
            if fixed {
                cmd.arg("--ctl-static-domain");
            }
            let out = cmd.output().unwrap();
            assert!(
                out.status.success(),
                "{}",
                String::from_utf8_lossy(&out.stderr)
            );
            let r: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
            assert_eq!(r["formula_value"], false);
            assert_eq!(r["ctl_forward"], mode);
            let text = fs::read_to_string(log).unwrap();
            assert_eq!(
                r.get("ctl_static_domain"),
                fixed.then_some(&serde_json::Value::Bool(true))
            );
            assert_eq!(
                text.contains("NuSMV -dynamic -df -dcx -ctt domain.smv"),
                !fixed
            );
            assert_eq!(text.contains("NuSMV -df -dcx -ctt domain.smv"), fixed);
            assert_eq!(text.contains("NuSMV -dynamic -dcx -coi decision.smv"), mode);
            assert_eq!(
                text.contains("NuSMV -dynamic -df -dcx -coi decision.smv"),
                !mode
            );
        }
    }
    for args in [
        vec!["--ctl-static-domain"],
        vec![
            "--ctl-decision",
            "a",
            "--ctl-static-domain",
            "--ctl-static-domain",
        ],
        vec!["--ctl-forward"],
        vec!["--ctl-decision", "a", "--ctl-forward", "--ctl-forward"],
        vec!["--ctl-decision", "a", "--ctl-forward", "--no-forward"],
    ] {
        let log = f.root.join("unexpected.log");
        let out = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(&smv)
            .arg("--log")
            .arg(&log)
            .args(args)
            .output()
            .unwrap();
        assert!(!out.status.success() && !log.exists());
    }
}

#[test]
fn whole_model_layout_options_retain_the_answers_and_witnesses() {
    let f = Fixture::new();
    let src=f.put("case.yml","on: pull_request\npermissions: {contents: write}\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok > message.txt\n      - uses: actions/upload-artifact@v4\n        with: {name: test, path: message.txt}\n");
    let c = compiler::compile(
        parser::parse_workflows(&[src]).unwrap(),
        Restrictions::default(),
    )
    .unwrap();
    let model = f.put("case.smv", &c.smv);
    f.put(
        "case.smv.map.json",
        &serde_json::to_string(&c.manifest).unwrap(),
    );
    let plain = verification::verify(&model, &f.root.join("standard.log"), 30).unwrap();
    assert!(plain.status.starts_with("completed-"));
    assert!(!plain.witnesses.is_empty());
    for (i, (job_order, monolithic)) in [(true, false), (false, true), (true, true)]
        .into_iter()
        .enumerate()
    {
        let log = f.root.join(format!("check-{i}.log"));
        let result = verification::verify_with_layout(
            &model,
            &log,
            30,
            Default::default(),
            verification::BddLayout {
                job_order,
                monolithic,
            },
        )
        .unwrap();
        assert_eq!(result.status, plain.status);
        assert_eq!(result.initial_states_nonempty, Some(true));
        assert_eq!(result.ctl_initial_states_nonempty, Some(true));
        assert_eq!(result.witnesses.len(), plain.witnesses.len());
        assert_eq!(
            serde_json::to_value(result.properties).unwrap(),
            serde_json::to_value(&plain.properties).unwrap()
        );
        let text = fs::read_to_string(log).unwrap();
        assert_eq!(text.contains("job_order_sha256: "), job_order);
        assert_eq!(text.contains(" -mono "), monolithic);
        assert!(text.contains("-ctt "));
    }
}

#[test]
fn layout_flags_do_not_silently_change_other_verification_modes() {
    let f = Fixture::new();
    let model = f.put("case.smv", "MODULE main\nVAR x: boolean;\nCTLSPEC AG x;\n");
    for flag in ["--job-order", "--monolithic"] {
        for args in [
            vec![flag],
            vec!["--ctl-decision", "q"],
            vec!["--condition", "run0.fork"],
            vec!["--safety-only", "bdd"],
        ] {
            let log = f.root.join("untouched.log");
            let out = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
                .arg("verify")
                .arg(&model)
                .arg("--log")
                .arg(&log)
                .arg(flag)
                .args(args)
                .output()
                .unwrap();
            assert!(!out.status.success());
            assert!(String::from_utf8_lossy(&out.stderr).contains(flag));
            assert!(!log.exists());
        }
    }
    let result = verification::verify_with_layout(
        &model,
        &f.root.join("missing.log"),
        30,
        Default::default(),
        verification::BddLayout {
            job_order: true,
            monolithic: false,
        },
    );
    assert!(result.unwrap_err().contains("対応表"));
}

#[test]
fn job_order_retains_domain_checks_and_rejects_unlisted_bits() {
    for (constraint, expected) in [
        ("TRANS FALSE", "non-total-model"),
        ("INIT FALSE", "empty-initial-domain"),
        ("FAIRNESS FALSE", "empty-ctl-initial-domain"),
        ("TRANS TRUE", "completed-with-unknown-coverage"),
    ] {
        let f = Fixture::new();
        let model=f.put("guarded.smv",&format!("MODULE main\nVAR z : boolean;\nASSIGN init(z) := FALSE; next(z) := !z;\n{constraint}\nCTLSPEC NAME first := AG !z;\n"));
        let metadata = serde_json::json!({
          "ir":{"jobs":[]},
          "variables":{"z":{"kind":"VAR","domain":"boolean"}},
          "properties":{"first":"AG !z"}
        });
        f.put("guarded.smv.map.json", &metadata.to_string());
        let opt = verification::BddLayout {
            job_order: true,
            monolithic: true,
        };
        let result = verification::verify_with_layout(
            &model,
            &f.root.join("ordered.log"),
            15,
            Default::default(),
            opt,
        )
        .unwrap();
        assert_eq!(result.status, expected);
        let late = verification::verify_with_layout(
            &model,
            &f.root.join("timeout.log"),
            0,
            Default::default(),
            opt,
        );
        assert_eq!(late.unwrap_err(), "timeout");
        let mut incomplete = metadata;
        incomplete["variables"] = serde_json::json!({});
        f.put("guarded.smv.map.json", &incomplete.to_string());
        let error = verification::verify_with_layout(
            &model,
            &f.root.join("bad.log"),
            15,
            Default::default(),
            opt,
        )
        .unwrap_err();
        assert!(error.contains("job-order"));
    }
}

#[test]
fn selected_ctl_retains_witnesses_domain_checks_and_late_constraints() {
    let body = "MODULE main\nVAR x : boolean;\nDEFINE y := !x; z := x & !x;\nINIT !x\nCTLSPEC NAME no_x := AG !x;\nCTLSPEC NAME no_y := AG !y;\nCTLSPEC NAME no_z := AG !z;\n";
    let map = r#"{"properties":{"no_x":"AG !x","no_y":"AG !y","no_z":"AG !z"}}"#;
    for (suffix, status) in [
        ("TRANS !next(x)", "completed-with-unknown-coverage"),
        ("INIT FALSE", "empty-initial-domain"),
        ("TRANS FALSE", "non-total-model"),
    ] {
        let f = Fixture::new();
        let text = format!("{body}{suffix}\n");
        let model = f.put("case.smv", &text);
        f.put("case.smv.map.json", map);
        let log = f.root.join("selected.log");
        let output = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(&model)
            .arg("--log")
            .arg(&log)
            .args(["--property", "no_y", "--monolithic", "--property", "no_x"])
            .output()
            .unwrap();
        assert_eq!(
            output.status.success(),
            status.starts_with("completed-"),
            "{output:?}"
        );
        let r: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
        assert_eq!(r["status"], status);
        assert_eq!(
            r["selected_properties"],
            serde_json::json!({"no_x":"AG !x","no_y":"AG !y"})
        );
        assert!(r.get("completions").is_none());
        if output.status.success() {
            let rows = r["properties"].as_array().unwrap();
            assert_eq!(rows.len(), 2);
            for (expr, want) in [("AG !x", true), ("AG !y", false)] {
                assert!(
                    rows.iter()
                        .any(|v| v["expression"] == expr && v["value"] == want)
                );
            }
            assert_eq!(r["witnesses"].as_array().unwrap().len(), 1);
            assert_eq!(r["witnesses"][0]["property"], "AG !y");
            assert!(
                r["witnesses"][0]["states"]
                    .as_array()
                    .is_some_and(|s| !s.is_empty())
            );
        }
        assert_eq!(fs::read_to_string(model).unwrap(), text);
    }
}

#[test]
fn subset_requires_unambiguous_names_full_map_and_compatible_mode() {
    let body = "MODULE main\nVAR x : boolean;\nCTLSPEC NAME q := AG !x;\n";
    let map = r#"{"properties":{"q":"AG !x"}}"#;
    for (suffix, with_map, args) in [
        ("", false, vec![]),
        ("", true, vec!["--property", "q"]),
        ("", true, vec!["--property", "missing"]),
        ("", true, vec!["--condition", "run0.fork"]),
        ("", true, vec!["--safety-only", "bdd"]),
        ("", true, vec!["--ctl-decision", "q"]),
        ("CTLSPEC NAME other := AG !x;", true, vec![]),
        ("CTLSPEC AG !x;", true, vec![]),
        ("FAIRNESS FALSE", true, vec![]),
    ] {
        let f = Fixture::new();
        let model = f.put("bad.smv", &format!("{body}{suffix}\n"));
        if with_map {
            f.put("bad.smv.map.json", map);
        }
        let log = f.root.join("untouched.log");
        let out = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(&model)
            .args(["--property", "q", "--log"])
            .arg(&log)
            .args(&args)
            .output()
            .unwrap();
        assert!(
            !out.status.success() && !log.exists(),
            "{suffix} {args:?} {out:?}"
        );
    }
}

#[test]
fn ag_selection_requires_simple_named_state_expressions_and_forward_states() {
    let f = Fixture::new();
    let model=f.put("ag.smv","MODULE main\nVAR x: boolean;\nCTLSPEC NAME simple := AG !x;\nCTLSPEC NAME branch := AG !(x & EF !x);\n");
    f.put(
        "ag.smv.map.json",
        r#"{"properties":{"simple":"AG !x","branch":"AG !(x & EF !x)"}}"#,
    );
    for args in [
        vec![],
        vec!["--property", "simple", "--ag-only"],
        vec!["--property", "simple", "--property", "branch"],
        vec!["--property", "simple", "--no-forward"],
        vec!["--safety-only", "bdd"],
    ] {
        let log = f.root.join("not-started.log");
        let out = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(&model)
            .arg("--log")
            .arg(&log)
            .arg("--ag-only")
            .args(&args)
            .output()
            .unwrap();
        assert!(!out.status.success() && !log.exists(), "{args:?}");
    }
}

#[test]
fn ag_selection_preserves_witnesses_and_empty_or_partial_domains() {
    for (constraint, status) in [
        ("TRANS TRUE", "completed-with-unknown-coverage"),
        ("TRANS FALSE", "non-total-model"),
        ("INIT FALSE", "empty-initial-domain"),
    ] {
        let f = Fixture::new();
        let model=f.put("case.smv",&format!("MODULE main\nVAR x : boolean;\nASSIGN init(x) := FALSE; next(x) := !x;\n{constraint}\nCTLSPEC NAME q := AG !x;\n"));
        f.put(
            "case.smv.map.json",
            r#"{"variables":{"x":{"kind":"VAR","domain":"boolean"}},"properties":{"q":"AG !x"}}"#,
        );
        let log = f.root.join("ag.log");
        let result = verification::verify_selected_mode(
            &model,
            &log,
            20,
            Default::default(),
            Default::default(),
            &["q".into()],
            true,
        )
        .unwrap();
        assert_eq!(
            result.status,
            status,
            "{}",
            fs::read_to_string(&log).unwrap()
        );
        assert!(fs::read_to_string(&log).unwrap().contains(" -AG -ctt "));
        if result.status.starts_with("completed-") {
            assert_eq!(result.properties.len(), 1);
            assert!(!result.properties[0].value);
            assert_eq!(result.ag_inputs_replayed, Some(true));
            assert_eq!(result.witnesses.len(), 1);
            let w = &result.witnesses[0];
            assert_eq!(w.states.first().unwrap().values["x"], "FALSE");
            assert_eq!(w.states.last().unwrap().values["x"], "TRUE");
        }
    }
}

#[test]
fn large_tables_preserve_totality_both_initial_probes_and_nested_formula() {
    for (constraint, status) in [
        ("TRANS TRUE", "completed-with-unknown-coverage"),
        ("TRANS FALSE", "non-total-model"),
        ("INIT FALSE", "empty-initial-domain"),
    ] {
        let f = Fixture::new();
        let model=f.put("case.smv",&format!("MODULE main\nVAR x : boolean;\nASSIGN init(x) := FALSE; next(x) := !x;\n{constraint}\nCTLSPEC NAME q := AG !x;\nCTLSPEC NAME q2 := AG !(x & EF !x);\n"));
        f.put(
            "case.smv.map.json",
            r#"{"properties":{"q":"AG !x","q2":"AG !(x & EF !x)"}}"#,
        );
        for (i, names) in [Vec::new(), vec!["q2".to_string()]].iter().enumerate() {
            let log = f.root.join(format!("large-{i}.log"));
            let result = verification::verify_with_search(
                &model,
                &log,
                20,
                verification::CtlOptions {
                    no_forward: i == 1,
                    dynamic: false,
                },
                verification::BddLayout {
                    monolithic: true,
                    job_order: false,
                },
                names,
                verification::Search::LargeTables,
            )
            .unwrap();
            let txt = fs::read_to_string(&log).unwrap();
            assert_eq!(result.status, status, "{txt}");
            assert_eq!(
                result.initial_states_nonempty,
                Some(constraint != "INIT FALSE")
            );
            assert!(result.ctl_initial_states_nonempty.is_some());
            assert_eq!(result.properties.len(), 2 - i);
            assert!(txt.contains(" -source ") && txt.contains("TBV_BDD_CHECKS_FINISHED"));
            if result.status.starts_with("completed-") {
                assert!(result.properties.iter().all(|p| !p.value));
                assert_eq!(result.witnesses.len(), 2 - i);
                assert!(result.witnesses.iter().all(|w| !w.states.is_empty()));
            }
        }
    }
}

#[test]
fn large_tables_never_skip_unhandled_properties_or_other_modes() {
    for (suffix, extra) in [
        ("LTLSPEC G !x;", vec![]),
        ("", vec!["--ag-only", "--property", "q"]),
        ("", vec!["--large-bdd-tables"]),
        ("", vec!["--ctl-decision", "q"]),
        ("", vec!["--safety-only", "bdd"]),
        ("", vec!["--condition", "run0.fork"]),
    ] {
        let f = Fixture::new();
        let model = f.put(
            "case.smv",
            &format!("MODULE main\nVAR x : boolean;\nCTLSPEC NAME q := AG !x;\n{suffix}\n"),
        );
        f.put("case.smv.map.json", r#"{"properties":{"q":"AG !x"}}"#);
        let log = f.root.join("untouched.log");
        let out = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(model)
            .args(["--large-bdd-tables", "--log"])
            .arg(&log)
            .args(&extra)
            .output()
            .unwrap();
        assert!(
            !out.status.success() && !log.exists(),
            "{suffix} {extra:?} {out:?}"
        );
    }
}

#[test]
fn ag_replays_the_selected_actor_even_when_consecutive_jobs_change() {
    let f = Fixture::new();
    let model=f.put("chain.smv","MODULE main\nVAR n : 0..4;\nIVAR actor : 1..2;\nDEFINE done := n = 4;\nASSIGN init(n) := 0; next(n) := case n < 2 & actor = 1 : n + 1; n >= 2 & n < 4 & actor = 2 : n + 1; TRUE : n; esac;\nCTLSPEC NAME q := AG !done;\n");
    f.put("chain.smv.map.json",r#"{"variables":{"actor":{"kind":"IVAR","domain":"1..2"},"n":{"kind":"VAR","domain":"0..4"}},"properties":{"q":"AG !done"}}"#);
    let log = f.root.join("verify.log");
    let r = verification::verify_selected_mode(
        &model,
        &log,
        25,
        Default::default(),
        Default::default(),
        &["q".into()],
        true,
    )
    .unwrap();
    assert_eq!(
        r.ag_inputs_replayed,
        Some(true),
        "{}",
        fs::read_to_string(log).unwrap()
    );
    assert_eq!(r.witnesses.len(), 1);
    let states = &r.witnesses[0].states;
    assert_eq!(states.len(), 5);
    for (i, state) in states.iter().enumerate() {
        assert_eq!(state.values["n"], i.to_string());
        if i < 4 {
            assert_eq!(state.inputs["actor"], if i < 2 { "1" } else { "2" });
        }
    }
}

#[test]
fn ag_does_not_publish_unreplayed_input_values() {
    let f = Fixture::new();
    let model = f.put(
        "case.smv",
        "MODULE main\nVAR x:boolean;\nINIT x\nCTLSPEC NAME q := AG !x;\n",
    );
    f.put("case.smv.map.json", r#"{"properties":{"q":"AG !x"}}"#);
    let r = verification::verify_selected_mode(
        &model,
        &f.root.join("verify.log"),
        25,
        Default::default(),
        Default::default(),
        &["q".into()],
        true,
    )
    .unwrap();
    assert_eq!(r.status, "verification-failed");
    assert!(r.witnesses.is_empty() && r.ag_inputs_replayed.is_none());
}

#[test]
fn answers_only_keeps_both_initial_probes_and_every_requested_answer() {
    for (constraint, status) in [
        ("TRANS TRUE", "completed-with-unknown-coverage"),
        ("TRANS FALSE", "non-total-model"),
        ("INIT FALSE", "empty-initial-domain"),
    ] {
        let f = Fixture::new();
        let model = f.put("case.smv",&format!("MODULE main\nVAR x : boolean;\nASSIGN init(x) := FALSE; next(x) := !x;\n{constraint}\nCTLSPEC NAME nested := AG !(x & EF !x);\nCTLSPEC NAME unreachable := AG !(x & !x);\n"));
        f.put(
            "case.smv.map.json",
            r#"{"properties":{"nested":"AG !(x & EF !x)","unreachable":"AG !(x & !x)"}}"#,
        );
        for (i, opt) in [
            vec![],
            vec!["--large-bdd-tables"],
            vec!["--property", "nested"],
            vec!["--large-bdd-tables", "--property", "nested", "--no-forward"],
        ]
        .iter()
        .enumerate()
        {
            let log = f.root.join(format!("answers-{i}.log"));
            let out = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
                .arg("verify")
                .arg(&model)
                .args(opt)
                .args(["--answers-only", "--log"])
                .arg(&log)
                .output()
                .unwrap();
            let data: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
            let text = fs::read_to_string(log).unwrap();
            assert_eq!(data["status"], status, "{text}");
            assert_eq!(out.status.success(), status.starts_with("completed-"));
            assert_eq!(data["answers_only"], true);
            assert_eq!(data["initial_states_nonempty"], constraint != "INIT FALSE");
            assert!(data["ctl_initial_states_nonempty"].is_boolean());
            assert_eq!(data["witnesses"], serde_json::json!([]));
            assert!(data.get("ag_inputs_replayed").is_none());
            assert!(text.contains(" -dcx ") && !text.contains("-> State:"));
            let rows = data["properties"].as_array().unwrap();
            assert_eq!(rows.len(), if i < 2 { 2 } else { 1 });
            if out.status.success() {
                for row in rows {
                    assert_eq!(row["value"], row["expression"] == "AG !(x & !x)");
                }
            }
        }
    }
}

#[test]
fn answers_only_rejects_mixed_modes_and_missing_or_mismatched_maps() {
    for (with_map, extra) in [
        (false, vec![]),
        (true, vec!["--ag-only", "--property", "q"]),
        (true, vec!["--condition", "run0.fork"]),
        (true, vec!["--ctl-decision", "q"]),
        (true, vec!["--safety-only", "bdd"]),
        (true, vec!["--answers-only"]),
        (true, vec![]),
    ] {
        let f = Fixture::new();
        let model = f.put(
            "case.smv",
            "MODULE main\nVAR x : boolean;\nCTLSPEC NAME q := AG !x;\n",
        );
        if with_map {
            let map = if extra.is_empty() {
                r#"{"properties":{"q":"AG !y"}}"#
            } else {
                r#"{"properties":{"q":"AG !x"}}"#
            };
            f.put("case.smv.map.json", map);
        }
        let log = f.root.join("unused.log");
        let out = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(model)
            .arg("--answers-only")
            .args(extra)
            .arg("--log")
            .arg(&log)
            .output()
            .unwrap();
        assert!(!out.status.success() && !log.exists());
    }
}

fn actor_case(f: &Fixture, rule: &str) -> std::path::PathBuf {
    let smv = format!(
        "MODULE main
VAR pc_j0 : boolean;
    pc_j1 : boolean;
    flag : boolean;
IVAR actor : 0..2;
ASSIGN
    init(pc_j0) := FALSE;
    init(pc_j1) := FALSE;
    init(flag) := FALSE;
    next(flag) := flag | actor = 2;
    next(pc_j0) := pc_j0 | (flag & {rule});
    next(pc_j1) := pc_j1 | (pc_j0 & actor = 2);
CTLSPEC NAME q := AG !pc_j1;
"
    );
    f.put("case.smv.map.json",r#"{"ir":{"jobs":[{"id":"a"},{"id":"b"}]},"variables":{"pc_j0":{"kind":"VAR","domain":"boolean"},"pc_j1":{"kind":"VAR","domain":"boolean"},"flag":{"kind":"VAR","domain":"boolean"},"actor":{"kind":"IVAR","domain":"0..2"}},"properties":{"q":"AG !pc_j1"}}"#);
    f.put("case.smv", &smv)
}

#[test]
fn ag_pin_actor_retains_unbound_inputs_for_stationary_counters() {
    let f = Fixture::new();
    let model = actor_case(&f, "actor = 1");
    let log = f.root.join("pin.log");
    let out = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
        .arg("verify")
        .arg(model)
        .args(["--ag-pin-actor", "--ag-only", "--property", "q", "--log"])
        .arg(&log)
        .output()
        .unwrap();
    let text = fs::read_to_string(log).unwrap();
    assert!(out.status.success(), "{out:?} {text}");
    assert!(
        text.contains("ag_actor_pins: witness=0 bound=2 steps=3"),
        "{text}"
    );
    let doc: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(doc["ag_inputs_replayed"], true);
    let states = doc["witnesses"][0]["states"].as_array().unwrap();
    for (i, a) in ["2", "1", "2"].iter().enumerate() {
        assert_eq!(states[i]["inputs"]["actor"], *a);
    }
}

#[test]
fn ag_pin_actor_does_not_accept_a_wrong_scheduler_assumption() {
    let f = Fixture::new();
    let model = actor_case(&f, "actor = 2");
    for (mode, pass) in [
        (verification::Search::AgOnly, true),
        (verification::Search::AgWithPinnedActor, false),
    ] {
        let result = verification::verify_with_search(
            &model,
            &f.root.join(format!("case-{pass}.log")),
            30,
            Default::default(),
            Default::default(),
            &["q".into()],
            mode,
        )
        .unwrap();
        assert_eq!(result.ag_inputs_replayed, pass.then_some(true));
        assert_eq!(result.witnesses.len(), usize::from(pass));
        if !pass {
            assert_eq!(result.status, "verification-failed");
        }
    }
}

#[test]
fn ag_pin_actor_rejects_missing_or_conflicting_options_before_solving() {
    let f = Fixture::new();
    let model = actor_case(&f, "actor = 1");
    for args in [
        vec![],
        vec!["--ag-only", "--ag-pin-actor"],
        vec!["--ag-only", "--answers-only"],
        vec!["--ag-only", "--no-forward"],
        vec!["--large-bdd-tables"],
    ] {
        let log = f.root.join("invalid.log");
        let output = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(&model)
            .args(["--ag-pin-actor", "--property", "q", "--log"])
            .arg(&log)
            .args(&args)
            .output()
            .unwrap();
        assert!(
            !output.status.success() && !log.exists(),
            "{args:?} {output:?}"
        );
    }
    for bad in ["0..3", "1..2"] {
        let f = Fixture::new();
        let m = actor_case(&f, "actor = 1");
        let p = f.root.join("case.smv.map.json");
        fs::write(&p, fs::read_to_string(&p).unwrap().replace("0..2", bad)).unwrap();
        let log = f.root.join("incompatible.log");
        let result = verification::verify_with_search(
            &m,
            &log,
            20,
            Default::default(),
            Default::default(),
            &["q".into()],
            verification::Search::AgWithPinnedActor,
        );
        assert!(result.unwrap_err().contains("--ag-pin-actor") && !log.exists());
    }
}

#[test]
fn dependency_order_reorders_independent_siblings_without_changing_the_model() {
    let f = Fixture::new();
    let workflow = f.put(
        "needs.yml",
        r#"on: pull_request
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: echo ok > message.txt
      - uses: actions/upload-artifact@v4
        with: {name: test, path: message.txt}
  b:
    runs-on: ubuntu-latest
    steps:
      - run: echo local > note.txt
  c:
    needs: a
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with: {name: test}
"#,
    );
    let c = compiler::compile(
        parser::parse_workflows(&[workflow]).unwrap(),
        Restrictions::default(),
    )
    .unwrap();
    let model = f.put("example.smv", &c.smv);
    let map = serde_json::to_string(&c.manifest).unwrap();
    let file = f.put("example.smv.map.json", &map);
    let inspect = |flag: &str| {
        let log = f.root.join(format!("{flag}.log"));
        let output = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(&model)
            .args([flag, "--monolithic", "--answers-only", "--log"])
            .arg(&log)
            .output()
            .unwrap();
        let text = fs::read_to_string(log).unwrap();
        assert!(output.status.success(), "{output:?} {text}");
        assert_eq!(
            text.contains("job_order_mode: dependency"),
            flag == "--dependency-order"
        );
        let digest = text
            .lines()
            .find_map(|s| s.strip_prefix("job_order_sha256: "))
            .unwrap()
            .to_string();
        let doc: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
        assert_eq!(doc["initial_states_nonempty"], true);
        assert_eq!(doc["ctl_initial_states_nonempty"], true);
        assert_eq!(doc["answers_only"], true);
        assert!(
            doc["properties"]
                .as_array()
                .is_some_and(|rows| !rows.is_empty())
        );
        (digest, doc["properties"].clone())
    };
    let direct = inspect("--job-order");
    let adjacent = inspect("--dependency-order");
    assert_ne!(direct.0, adjacent.0);
    assert_eq!(direct.1, adjacent.1);
    assert_eq!(fs::read_to_string(model).unwrap(), c.smv);
    assert_eq!(fs::read_to_string(file).unwrap(), map);
}

#[test]
fn dependency_order_rejects_conflicting_layouts_and_other_verifiers() {
    let f = Fixture::new();
    let model = f.put(
        "src.smv",
        "MODULE main\nVAR x:boolean;\nCTLSPEC NAME test := AG !x;\n",
    );
    for args in [
        vec!["--job-order"],
        vec!["--dependency-order"],
        vec!["--condition", "run0.fork"],
        vec!["--safety-only", "bdd"],
        vec!["--ctl-decision", "test"],
    ] {
        let log = f.root.join("not-started.log");
        let r = Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(&model)
            .arg("--dependency-order")
            .args(&args)
            .arg("--log")
            .arg(&log)
            .output()
            .unwrap();
        assert!(!r.status.success() && !log.exists(), "{args:?}");
        assert!(
            String::from_utf8_lossy(&r.stderr).contains("--dependency-order"),
            "{args:?} {r:?}"
        );
    }
}
