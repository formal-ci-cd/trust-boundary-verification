use super::*;

#[test]
fn visibility_restricts_fork_tokens_without_downgrading_other_events() {
    for (visibility, event, fork, send, write) in [
        ("public", "pull_request", true, None, false),
        ("private", "pull_request", true, Some(true), true),
        ("internal", "pull_request", true, Some(true), true),
        ("public", "pull_request", false, None, true),
        ("public", "pull_request_target", true, None, true),
    ] {
        let f = Fixture::new();
        let source=f.put("permissions.yml",&format!("on: {event}\npermissions:\n  contents: write\njobs:\n  use:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ready\n"));
        let restrictions = Restrictions {
            repository_visibility: Some(visibility.into()),
            send_write_tokens: send,
            runs: vec![RunRestriction {
                run: "run0".into(),
                event: Some(event.into()),
                fork: Some(fork),
                ..Default::default()
            }],
            ..Default::default()
        };
        let c = compiler::compile_with_transitions(
            parser::parse_workflows(&[source]).unwrap(),
            restrictions,
            Some(32),
        )
        .unwrap();
        assert_eq!(
            c.manifest.repository_visibility.as_deref(),
            Some(visibility)
        );
        assert_eq!(
            additional_property(&f, &c, "AG !visual_write_j0"),
            !write,
            "{visibility}/{event}/{fork}"
        );
    }
}

#[test]
fn visibility_rejects_invalid_and_impossible_settings() {
    let f = Fixture::new();
    let source=f.put("workflow.yml","on: push\njobs:\n  use:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ready\n");
    for (visibility, send) in [("public", Some(true)), ("unknown", None), ("PUBLIC", None)] {
        let r = Restrictions {
            repository_visibility: Some(visibility.into()),
            send_write_tokens: send,
            ..Default::default()
        };
        assert!(compiler::compile(parser::parse_workflows(&[&source]).unwrap(), r).is_err());
    }
}

#[test]
fn public_visibility_keeps_cross_run_artifact_use_reachable() {
    let f = Fixture::new();
    let inputs = f.pair("pull_request", "cat payload/result.txt", true);
    let mut restrictions = fixed("pull_request");
    restrictions.runs[0].fork = Some(true);
    restrictions.repository_visibility = Some("public".into());
    let (_, r) = f.check(&inputs, restrictions);
    assert!(!property(&r, "privileged_untrusted_use"));
}

#[test]
fn visibility_cli_and_scenario_preserve_constraints_and_reject_conflicts() {
    let f = Fixture::new();
    let source=f.put("workflow.yml","on: pull_request\npermissions:\n  contents: write\njobs:\n  use:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ready\n");
    let scenario = f.put("public.json", r#"{"repository_visibility":"public"}"#);
    for mode in ["cli", "json", "conflict", "impossible"] {
        let model = f.root.join(format!("{mode}.smv"));
        let mut command = std::process::Command::new(env!("CARGO_BIN_EXE_workflow-smv"));
        command
            .arg("compile")
            .arg(&source)
            .arg("--output")
            .arg(&model);
        if mode != "json" {
            command.args(["--repository-visibility", "public"]);
        }
        if matches!(mode, "json" | "conflict") {
            command.arg("--scenario").arg(&scenario);
        }
        if mode == "impossible" {
            command.args(["--send-write-tokens", "true"]);
        }
        let output = command.output().unwrap();
        assert_eq!(
            output.status.success(),
            matches!(mode, "cli" | "json"),
            "{mode}: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        if output.status.success() {
            let map: serde_json::Value = serde_json::from_str(
                &fs::read_to_string(format!("{}.map.json", model.display())).unwrap(),
            )
            .unwrap();
            assert_eq!(map["repository_visibility"], "public");
            assert!(
                fs::read_to_string(&model)
                    .unwrap()
                    .contains("send_write_tokens = FALSE")
            );
        } else {
            assert!(!model.exists());
        }
    }
}
