//! 単一の受渡しで保存物，受信，権限，読取りを区別する．入力は実行しない．
use super::*;

fn observe(c: &compiler::Compiled, f: &Fixture, symbols: &[&str]) -> Vec<bool> {
    let mut model = c.smv.clone();
    for symbol in symbols {
        model += &format!("CTLSPEC AG !{symbol};\n");
    }
    let result =
        verification::verify(&f.put("probe.smv", &model), &f.root.join("check.log"), 40).unwrap();
    assert_eq!(result.exit_code, Some(0));
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert!(
        fs::read_to_string(f.root.join("check.log"))
            .unwrap()
            .contains("No deadlock state exists")
    );
    symbols.iter().map(|s| !property(&result, s)).collect()
}

#[test]
fn threat_model_artifact_receipt_distinguishes_event_fork_and_receiver_scope() {
    // The legacy influence bit also includes a same-repository PR. It is
    // insufficient to identify the external-fork threat model on its own.
    for (event, fork, write, affected, external_write) in [
        ("pull_request", true, true, true, true),
        ("pull_request", true, false, true, false),
        ("pull_request", false, true, true, false),
        ("push", false, true, false, false),
    ] {
        let f = Fixture::new();
        let paths = f.pair(event, "echo done", write);
        let producer = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            producer.replace("python build.py", "echo item > result.txt"),
        )
        .unwrap();
        let mut options = Restrictions {
            trace_member_receipts: true,
            trace_write_scopes: vec!["contents".into()],
            send_write_tokens: Some(false),
            ..fixed(event)
        };
        options.runs[0].fork = Some(fork);
        let mut c = compiler::compile(parser::parse_workflows(&paths).unwrap(), options).unwrap();
        let [m] = &c.manifest.member_receipts[..] else {
            panic!("one named receipt required")
        };
        assert_eq!((m.key.job, m.key.step), (1, 0));
        assert_eq!(m.key.destination, "/workspace/payload/result.txt");
        c.smv.push_str(&format!(
            "\nDEFINE\n  external_receipt := fork_r0 & {};\n",
            m.scoped_write["contents"]
        ));
        assert_eq!(
            observe(
                &c,
                &f,
                &[
                    &m.received,
                    &m.untrusted,
                    &m.scoped_write["contents"],
                    "external_receipt",
                    "privileged_untrusted_use",
                ]
            ),
            [true, affected, affected && write, external_write, false],
            "{event} fork={fork} write={write}"
        );
    }
}

#[test]
fn threat_model_cache_merge_scope_does_not_flow_back_to_main() {
    for (event, fork, visible) in [("pull_request", true, false), ("push", false, true)] {
        let f = Fixture::new();
        let paths = f.pair(event, "echo done", true);
        // Preserve the run dependency. The only medium is now a cache.
        let source = fs::read_to_string(&paths[0]).unwrap();
        let target = fs::read_to_string(&paths[1]).unwrap();
        let header = "      - uses: actions/";
        let body = "        with:\n          key: sample\n          path: result.txt\n";
        fs::write(
            &paths[0],
            format!(
                "{}{header}cache/save@v4\n{body}",
                source
                    .split_once(header)
                    .unwrap()
                    .0
                    .replace("python build.py", "echo item > result.txt")
            ),
        )
        .unwrap();
        fs::write(
            &paths[1],
            format!(
                "{}{header}cache/restore@v4\n{body}",
                target.split_once(header).unwrap().0
            ),
        )
        .unwrap();
        let mut options = fixed(event);
        options.runs[0].fork = Some(fork);
        options.send_write_tokens = Some(false);
        for run in &mut options.runs {
            run.base_branch = Some("main".into());
            run.default_branch = Some("main".into());
            run.runner_os = Some("Linux".into());
        }
        let c = compiler::compile(parser::parse_workflows(&paths).unwrap(), options).unwrap();
        let [o] = &c.manifest.objects[..] else {
            panic!("one cache required")
        };
        assert!(o.cache);
        assert_eq!(
            observe(&c, &f, &[&o.id, "transfer"]),
            [true, visible],
            "{event}"
        );
    }
}

#[test]
fn run_pair_primary_checks_a_real_update_and_preserves_its_history() {
    for (skip, later, reached, retained) in [
        (false, "echo done", true, true),
        (false, "echo local > payload/result.txt", true, false),
        (true, "echo local > payload/result.txt", false, false),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", later, false);
        let source = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            source.replace("python build.py", "echo item > result.txt"),
        )
        .unwrap();
        if skip {
            let text = fs::read_to_string(&paths[1]).unwrap();
            fs::write(
                &paths[1],
                text.replace(
                    "- uses: actions/download",
                    "- if: false\n        uses: actions/download",
                ),
            )
            .unwrap();
        }
        let mut opt = fixed("pull_request");
        opt.repository_visibility = Some("public".into());
        opt.runs[0].fork = Some(true);
        opt.trace_run_pair = Some([0, 1]);
        let mut c = compiler::compile(parser::parse_workflows(&paths).unwrap(), opt).unwrap();
        let pair = c.manifest.run_pair.as_ref().unwrap();
        assert_eq!(c.manifest.primary_property, "no_run_pair_placement");
        assert_eq!((pair.from, pair.to), (0, 1));
        assert!(pair.without_named_member.is_empty());
        let [p] = pair.placements.as_slice() else {
            panic!("one destination")
        };
        assert_eq!(p.receipt.destination, "/workspace/payload/result.txt");
        c.smv.push_str(&format!(
            "\nDEFINE\n  pair_done := (pc_j1 = done & {});\n  pair_kept := (pair_done & {} & {}_shared);\n  pair_detached := ({} & !{});\n",
            p.placed, p.file, p.file, p.placed, p.member_receipt
        ));
        assert_eq!(
            observe(&c, &f, &["pair_done", "pair_kept", "pair_detached"]),
            [reached, retained, false]
        );
    }
}

#[test]
fn run_pair_rejects_missing_members_and_ambiguous_requests() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "echo done", true);
    let text = fs::read_to_string(&paths[0]).unwrap();
    fs::write(
        &paths[0],
        text.replace("path: result.txt", "path: unknown-dir/"),
    )
    .unwrap();
    for (pair, error) in [
        ([0, 0], "異なる2つ"),
        ([0, 2], "異なる2つ"),
        ([1, 0], "no-object-candidate"),
        ([0, 1], "no-named-member"),
    ] {
        let mut r = fixed("pull_request");
        r.trace_run_pair = Some(pair);
        let outcome = compiler::compile(parser::parse_workflows(&paths).unwrap(), r);
        assert!(outcome.err().is_some_and(|e| e.contains(error)), "{pair:?}");
    }
}

#[test]
fn run_pair_never_credits_another_origin_with_the_same_name() {
    let f = Fixture::new();
    let paths = f.pair("push", "echo done", false);
    let original = fs::read_to_string(&paths[0])
        .unwrap()
        .replace("python build.py", "echo item > result.txt");
    fs::write(&paths[0], &original).unwrap();
    let second = f.put(
        "second.yml",
        &original.replace(
            "name: Producer\non: push",
            "name: Second\non:\n  workflow_run:\n    workflows: [Producer]\n    types: [completed]",
        ),
    );
    let reader = fs::read_to_string(&paths[1])
        .unwrap()
        .replace("[Producer]", "[Second]");
    let inputs = [&paths[0], &second, &paths[1]];
    for from in [0, 1] {
        let source = format!("run{from}");
        fs::write(
            &paths[1],
            reader.replace("${{ github.event.workflow_run.id }}", &source),
        )
        .unwrap();
        let mut r = fixed("push");
        r.runs.push(RunRestriction {
            run: "run2".into(),
            workflow_present: Some(true),
            ..Default::default()
        });
        r.trace_run_pair = Some([from, 2]);
        let model = parser::parse_workflows(&inputs).unwrap();
        let c = compiler::compile(model.clone(), r.clone()).unwrap();
        let [p] = c.manifest.run_pair.as_ref().unwrap().placements.as_slice() else {
            panic!("one source")
        };
        assert_eq!(p.receipt.object, format!("object_{from}"));
        // Each verification writes its own create-new solver log.
        assert_eq!(observe(&c, &Fixture::new(), &[&p.placed]), [true]);
        r.trace_run_pair = Some([1 - from, 2]);
        let outcome = compiler::compile(model, r);
        assert!(
            outcome
                .err()
                .is_some_and(|e| e.contains("no-object-candidate"))
        );
    }
}

#[test]
fn selection_contract_keeps_authorization_existence_and_step_guards() {
    for (mode, rule, expected) in [
        ("normal", false, [true, true, false]),
        ("normal", true, [true, false, false]),
        ("no-source", true, [false, true, false]),
        ("denied", true, [false, true, false]),
        ("skipped", true, [false, false, true]),
    ] {
        let f = Fixture::new();
        let paths = f.pair("push", "echo done", false);
        let source = fs::read_to_string(&paths[0]).unwrap();
        let action = if mode == "no-source" {
            "echo done"
        } else {
            "echo item > result.txt"
        };
        fs::write(&paths[0], source.replace("python build.py", action)).unwrap();
        let reader = fs::read_to_string(&paths[1]).unwrap();
        let updated = match mode {
            "denied" => reader.replace("actions: read", "actions: none"),
            "skipped" => reader.replace(
                "- uses: actions/download",
                "- if: false\n        uses: actions/download",
            ),
            _ => reader,
        };
        fs::write(&paths[1], updated).unwrap();
        let mut opt = fixed("push");
        opt.require_artifact_selection = rule;
        let mut c = compiler::compile(parser::parse_workflows(&paths).unwrap(), opt).unwrap();
        assert_eq!(c.manifest.require_artifact_selection, rule);
        // A cancellation can skip the download independently of the selection.
        c.smv.push_str(&format!(
            "\nDEFINE\n  settled := pc_j0 = done & !cancelled_j1;\n  attempted_failure := settled & outcome_j1_s0 = {};\n  never_attempted := settled & outcome_j1_s0 = {};\n  cancelled_before := cancelled_j1 & outcome_j1_s0 = {};\n",
            workflow_smv::smv::atom("failure"),
            workflow_smv::smv::atom("skipped"),
            workflow_smv::smv::atom("skipped")
        ));
        assert_eq!(observe(&c, &Fixture::new(), &["cancelled_before"]), [true]);
        assert_eq!(
            observe(
                &c,
                &f,
                &["transfer", "attempted_failure", "never_attempted"]
            ),
            expected,
            "{mode}/{rule}"
        );
    }
}

#[test]
fn run_pair_can_select_one_of_two_receipts_of_the_same_member() {
    for (target, legitimate) in [(0, false), (1, true)] {
        let f = Fixture::new();
        let paths = f.pair("push", "echo done", false);
        let src = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            src.replace("python build.py", "echo item > result.txt"),
        )
        .unwrap();
        let text = fs::read_to_string(&paths[1]).unwrap();
        let (prefix, body) = text.split_once("    steps:\n").unwrap();
        let (op, _) = body.split_once("      - run:").unwrap();
        let skipped = op.replace("      - uses:", "      - if: false\n        uses:");
        fs::write(&paths[1], format!("{prefix}    steps:\n{skipped}{body}")).unwrap();
        let mut opt = fixed("push");
        opt.trace_run_pair = Some([0, 1]);
        opt.trace_lineage = Some("object_0:result.txt".into());
        opt.lineage_receipt = Some([1, target]);
        let c = compiler::compile(parser::parse_workflows(&paths).unwrap(), opt).unwrap();
        let pair = c.manifest.run_pair.as_ref().unwrap();
        assert_eq!(pair.placements.len(), 2);
        let selected = pair.selected.as_deref().unwrap();
        assert_eq!(c.manifest.primary_property, "no_run_pair_selected");
        assert_eq!(
            c.manifest.properties["no_run_pair_selected"],
            format!("AG !{selected}")
        );
        let result = observe(&c, &f, &["object_0"]);
        assert_eq!(result, [true]);
        let check =
            verification::verify(&f.put("full.smv", &c.smv), &f.root.join("full.log"), 40).unwrap();
        assert_eq!(check.exit_code, Some(0));
        assert!(!property(&check, "run_pair_placement"));
        assert_eq!(!property(&check, selected), legitimate);
    }
}

#[test]
fn run_pair_does_not_fall_back_from_a_missing_target() {
    let f = Fixture::new();
    let paths = f.pair("push", "echo done", false);
    let src = fs::read_to_string(&paths[0]).unwrap();
    fs::write(
        &paths[0],
        src.replace("python build.py", "echo item > result.txt"),
    )
    .unwrap();
    let model = parser::parse_workflows(&paths).unwrap();
    let mut opt = fixed("push");
    opt.trace_run_pair = Some([0, 1]);
    opt.trace_lineage = Some("object_0:result.txt".into());
    assert!(compiler::compile(model.clone(), opt.clone()).is_err());
    opt.lineage_receipt = Some([0, 0]);
    assert!(compiler::compile(model.clone(), opt.clone()).is_err());
    opt.lineage_receipt = Some([1, 0]);
    opt.lineage_destination = Some("/workspace/elsewhere".into());
    assert!(compiler::compile(model, opt).is_err());
}

#[test]
fn named_member_without_reader_is_observable_and_scope_specific() {
    for write in [false, true] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", write);
        let producer = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            producer.replace("python build.py", "echo item > result.txt"),
        )
        .unwrap();
        let r = Restrictions {
            trace_write_scopes: vec!["contents".into()],
            ..fixed("pull_request")
        };
        let plain = compiler::compile(parser::parse_workflows(&paths).unwrap(), r.clone()).unwrap();
        assert!(!plain.smv.contains("member_receipt_"));
        assert!(
            serde_json::to_value(&plain.manifest)
                .unwrap()
                .get("member_receipts")
                .is_none()
        );
        let c = compiler::compile(
            parser::parse_workflows(&paths).unwrap(),
            Restrictions {
                trace_member_receipts: true,
                ..r
            },
        )
        .unwrap();
        let [m] = &c.manifest.member_receipts[..] else {
            panic!("expected one receipt")
        };
        assert_eq!(m.key.destination, "/workspace/payload/result.txt");
        assert_eq!((m.key.job, m.key.step), (1, 0));
        assert_eq!(
            observe(
                &c,
                &f,
                &[&m.received, &m.untrusted, &m.scoped_write["contents"]]
            ),
            [true, true, write]
        );
    }
}

#[test]
fn restore_without_member_or_skipped_step_is_not_a_receipt() {
    for skip in [false, true] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let producer = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            producer.replace(
                "python build.py",
                if skip {
                    "echo item > result.txt"
                } else {
                    "echo done"
                },
            ),
        )
        .unwrap();
        if skip {
            let reader = fs::read_to_string(&paths[1]).unwrap();
            fs::write(
                &paths[1],
                reader.replace(
                    "- uses: actions/download",
                    "- if: false\n        uses: actions/download",
                ),
            )
            .unwrap();
        }
        let c = compiler::compile(
            parser::parse_workflows(&paths).unwrap(),
            Restrictions {
                trace_member_receipts: true,
                ..fixed("pull_request")
            },
        )
        .unwrap();
        let mut names = vec!["transfer"];
        for m in &c.manifest.member_receipts {
            names.extend([m.received.as_str(), m.untrusted.as_str()]);
        }
        if skip {
            assert_eq!(names.len(), 3);
        }
        assert!(!observe(&c, &f, &names).contains(&true));
    }
}

#[test]
fn cache_branches_share_an_observation_and_lookup_does_not_restore() {
    for lookup in [true, false] {
        let f = Fixture::new();
        let path=f.put("in.yml",&format!("on: push\njobs:\n  read:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/restore@v4\n        with:\n          key: sample\n          path: restored\n          lookup-only: {lookup}\n"));
        let r: Restrictions = serde_json::from_str(
            r#"{
          "trace_member_receipts":true, "operation_outcome":true,
          "runs":[{"run":"run0","event":"push","default_branch":"main","base_branch":"main"}],
          "cache_inventory_complete":true,
          "cache_inventory":[{"id":"first","scope":{"branch":"main"},"created_order":1,
             "path":"/workspace/original","key":"sample","untrusted":false,
             "members":[{"relative_path":"entry.txt","contents":["item"]}]}]
        }"#,
        )
        .unwrap();
        let c = compiler::compile(parser::parse_workflows(&[path]).unwrap(), r).unwrap();
        if lookup {
            assert!(c.manifest.member_receipts.is_empty());
        } else {
            let [m] = &c.manifest.member_receipts[..] else {
                panic!("expected a single receipt")
            };
            assert_eq!(m.key.destination, "/workspace/original/entry.txt");
            assert_eq!(observe(&c, &f, &[&m.received, &m.untrusted]), [true, false]);
        }
    }
}

#[test]
fn lineage_follows_the_instruction_frame_even_for_equal_bytes() {
    for (command, expected) in [
        ("cp payload/result.txt b.txt\n          cat b.txt", true),
        (
            "echo item > payload/result.txt\n          cat payload/result.txt",
            false,
        ),
        (
            "if [ false = true ]; then\n            echo item > payload/result.txt\n          fi\n          cat payload/result.txt",
            true,
        ),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", &format!("|\n          {command}"), true);
        let source = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            source.replace("python build.py", "echo item > result.txt"),
        )
        .unwrap();
        let c = compiler::compile(
            parser::parse_workflows(&paths).unwrap(),
            Restrictions {
                trace_lineage: Some("object_0:result.txt".into()),
                trace_write_scopes: vec!["contents".into()],
                ..fixed("pull_request")
            },
        )
        .unwrap();
        let trace = c.manifest.lineage.as_ref().unwrap();
        assert_eq!(trace.reads.len(), 1, "{command}");
        let tag = trace.reads.values().next().unwrap();
        let received = &c.manifest.member_receipts[0].received;
        assert_eq!(
            observe(&c, &f, &[received, tag, &format!("{tag}_write_contents")]),
            [true, expected, expected],
            "{command}"
        );
    }
}

#[test]
fn lineage_requires_a_concrete_source() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "cat payload/result.txt", true);
    for key in [
        "object_0",
        "object_0:",
        "object_1:result.txt",
        "object_0:absent",
    ] {
        let err = compiler::compile(
            parser::parse_workflows(&paths).unwrap(),
            Restrictions {
                trace_lineage: Some(key.into()),
                ..fixed("pull_request")
            },
        )
        .err()
        .unwrap();
        assert!(err.contains("trace-lineage"), "{err}");
    }
}

#[test]
fn lineage_does_not_require_a_trust_difference() {
    let f = Fixture::new();
    let path=f.put("in.yml","on: push\njobs:\n  read:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: read\n    steps:\n      - uses: actions/cache/restore@v4\n        with:\n          key: sample\n          path: restored\n      - run: cat restored/entry.txt\n");
    let r: Restrictions = serde_json::from_str(
        r#"{
        "trace_lineage":"object_0:entry.txt","operation_outcome":true,
        "trace_write_scopes":["contents"],
        "runs":[{"run":"run0","event":"push","default_branch":"main","base_branch":"main"}],
        "cache_inventory_complete":true,
        "cache_inventory":[{"id":"first","scope":{"branch":"main"},"created_order":1,
        "path":"/workspace/restored","key":"sample","untrusted":false,"version":"match",
        "members":[{"relative_path":"entry.txt","contents":["item"]}]}]}"#,
    )
    .unwrap();
    let c = compiler::compile(parser::parse_workflows(&[path]).unwrap(), r).unwrap();
    let trace = c.manifest.lineage.as_ref().unwrap();
    let tag = trace.reads.values().next().unwrap();
    assert_eq!(
        observe(
            &c,
            &f,
            &[tag, &format!("{tag}_write_contents"), "untrusted_use"]
        ),
        [true, false, false]
    );
}

#[test]
fn shared_save_condition_matches_both_epoch_and_member_updates() {
    let f = Fixture::new();
    let p = f.put(
        "cache.yml",
        r#"on: push
jobs:
  replay:
    runs-on: ubuntu-latest
    steps:
      - run: echo item > pkg/a
      - uses: actions/cache/save@v4
        with:
          key: known
          path: pkg
      - uses: actions/cache/save@v4
        with:
          key: known
          path: pkg
      - uses: actions/cache/restore@v4
        with:
          key: known
          path: pkg
      - run: cat pkg/a
"#,
    );
    let input = parser::parse_workflows(&[p]).unwrap();
    let mut settings = fixed("push");
    settings.runs.truncate(1);
    let base = compiler::compile(input.clone(), settings.clone()).unwrap();
    let optimized = compiler::compile(
        input,
        Restrictions {
            share_cache_save_guards: true,
            ..settings
        },
    )
    .unwrap();
    let mut restored = String::new();
    let mut defs = Vec::new();
    for line in optimized.smv.lines() {
        if line.starts_with("  cache_save_guard_") {
            let (name, body) = line
                .trim()
                .trim_end_matches(';')
                .split_once(" := ")
                .unwrap();
            defs.push((name, body));
        } else {
            restored.push_str(line);
            restored.push('\n');
        }
    }
    assert_eq!(defs.len(), 2);
    defs.sort_by_key(|(k, _)| std::cmp::Reverse(k.len()));
    for (name, expr) in defs {
        restored = restored.replace(name, expr);
    }
    if !base.smv.contains("\nDEFINE\n") {
        restored = restored.replace("\nDEFINE\n", "\n");
    }
    assert_eq!(base.smv, restored);
    assert_eq!(observe(&optimized, &f, &["transfer"]), [true]);
}

#[test]
fn object_receipts_independent_of_member_names() {
    for skip in [false, true] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let producer = fs::read_to_string(&paths[0])
            .unwrap()
            .replace("path: result.txt", "path: dist/");
        fs::write(&paths[0], producer).unwrap();
        if skip {
            let consumer = fs::read_to_string(&paths[1]).unwrap().replace(
                "- uses: actions/download-artifact",
                "- if: false\n        uses: actions/download-artifact",
            );
            fs::write(&paths[1], consumer).unwrap();
        }
        let model = parser::parse_workflows(&paths).unwrap();
        let plain = compiler::compile(model.clone(), fixed("pull_request")).unwrap();
        assert!(plain.manifest.object_receipts.is_empty());
        assert!(!plain.smv.contains("object_receipt_"));
        let c = compiler::compile(
            model,
            Restrictions {
                trace_object_receipts: true,
                trace_member_receipts: true,
                ..fixed("pull_request")
            },
        )
        .unwrap();
        assert!(c.manifest.member_receipts.is_empty());
        let [o] = &c.manifest.object_receipts[..] else {
            panic!("one object")
        };
        assert_eq!(o.key.job, 1);
        assert_eq!(o.key.step, 0);
        assert_eq!(o.key.destination, "/workspace/payload");
        assert_eq!(o.key.object, "object_0");
        assert_eq!(
            observe(&c, &f, &[&o.received, &o.untrusted]),
            [!skip, !skip]
        );
        assert!(additional_property(
            &f,
            &c,
            &format!(
                "AG (({} <-> transfer) & ({} <-> untrusted_transfer))",
                o.received, o.untrusted
            )
        ));
    }
}

#[test]
fn object_receipts_follow_the_chosen_cache_only() {
    for lookup in [true, false] {
        let f = Fixture::new();
        let path=f.put("in.yml",&format!("on: push\njobs:\n  read:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/restore@v4\n        with:\n          key: group-a\n          restore-keys: group-\n          path: restored\n          version: match\n          lookup-only: {lookup}\n"));
        let r: Restrictions = serde_json::from_str(
            r#"{
            "trace_object_receipts":true,"trace_member_receipts":true,"operation_outcome":true,
            "runs":[{"run":"run0","event":"push","default_branch":"main","base_branch":"main"}],
            "cache_inventory_complete":true,
            "cache_inventory":[
             {"id":"A","scope":{"branch":"main"},"created_order":1,
             "path":"/workspace/restored","key":"group-a","version":"match","untrusted":true,
             "members":[{"relative_path":"a","contents":["value"]}]},
             {"id":"B","scope":{"branch":"main"},"created_order":2,
             "path":"/workspace/restored","key":"group-b","version":"match","untrusted":true,
             "members":[{"relative_path":"a","contents":["value"]}]}]}"#,
        )
        .unwrap();
        let c = compiler::compile(parser::parse_workflows(&[path]).unwrap(), r).unwrap();
        if lookup {
            assert!(c.manifest.object_receipts.is_empty());
            assert_eq!(observe(&c, &f, &["transfer"]), [false]);
        } else {
            let [a, b] = &c.manifest.object_receipts[..] else {
                panic!("two candidates")
            };
            assert_eq!(a.key.object, "object_0");
            assert_eq!(b.key.object, "object_1");
            assert_eq!(observe(&c, &f, &[&a.received, &b.received]), [true, false]);
            for member in &c.manifest.member_receipts {
                let parent = c
                    .manifest
                    .object_receipts
                    .iter()
                    .find(|o| o.key.object == member.key.object)
                    .unwrap();
                assert!(additional_property(
                    &f,
                    &c,
                    &format!("AG ({} -> {})", member.received, parent.received)
                ));
            }
        }
    }
}

#[test]
fn run_pair_pr_requires_pair_and_distinguishes_the_actual_receiving_job() {
    use workflow_smv::ir::PrPlacement;
    for (event, fork, writer, expected) in [
        ("push", false, true, false),
        ("pull_request", false, true, false),
        ("pull_request", true, false, true),
        ("pull_request", true, true, true),
    ] {
        let f = Fixture::new();
        let paths = f.pair(event, "echo replaced > payload/result.txt", writer);
        let producer = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            producer.replace("python build.py", "echo amber > result.txt"),
        )
        .unwrap();
        let reader = fs::read_to_string(&paths[1]).unwrap();
        // 別jobに書込み権限があっても，そのjobの取得が無効なら使えない．
        let (_, jobs) = reader.split_once("jobs:\n").unwrap();
        let other = jobs
            .replace(
                "  use:",
                "  other:\n    permissions: {actions: read, contents: write}",
            )
            .replace(
                "- uses: actions/download",
                "- if: false\n        uses: actions/download",
            );
        fs::write(&paths[1], format!("{reader}{other}")).unwrap();
        let mut opt = fixed(event);
        opt.runs[0].fork = Some(fork);
        opt.repository_visibility = Some("public".into());
        opt.trace_pr_placement = Some(PrPlacement::ContentsWrite);
        let input = parser::parse_workflows(&paths).unwrap();
        assert!(
            compiler::compile(input.clone(), opt.clone())
                .err()
                .unwrap()
                .contains("trace-run-pair")
        );
        opt.trace_run_pair = Some([0, 1]);
        let c = compiler::compile(input, opt).unwrap();
        assert_eq!(
            c.manifest.primary_property,
            "no_pr_placement_contents_write"
        );
        let pair = c.manifest.run_pair.as_ref().unwrap();
        assert_eq!(pair.placements.len(), 2);
        assert!(pair.placements.iter().all(|x| x.pr_placed.is_some()));
        let check =
            verification::verify(&f.put("pair.smv", &c.smv), &f.root.join("pair.log"), 40).unwrap();
        assert_eq!(check.initial_states_nonempty, Some(true));
        assert_eq!(check.exit_code, Some(0));
        assert!(!property(&check, "run_pair_placement"));
        assert_eq!(!property(&check, "pr_placement"), expected);
        assert_eq!(
            !property(&check, "pr_placement_contents_write"),
            expected && writer
        );
    }
}

#[test]
fn run_pair_pr_uses_only_the_selected_receipt() {
    use workflow_smv::ir::PrPlacement;
    let f = Fixture::new();
    let paths = f.pair("pull_request", "echo done", true);
    let s = fs::read_to_string(&paths[0]).unwrap();
    fs::write(
        &paths[0],
        s.replace("python build.py", "echo amber > result.txt"),
    )
    .unwrap();
    let r = fs::read_to_string(&paths[1]).unwrap();
    let (prefix, body) = r.split_once("    steps:\n").unwrap();
    let (get, _) = body.split_once("      - run:").unwrap();
    let miss = get.replace("      - uses:", "      - if: false\n        uses:");
    fs::write(&paths[1], format!("{prefix}    steps:\n{miss}{body}")).unwrap();
    for step in 0..2 {
        let mut opt = fixed("pull_request");
        opt.runs[0].fork = Some(true);
        opt.trace_run_pair = Some([0, 1]);
        opt.trace_lineage = Some("object_0:result.txt".into());
        opt.lineage_receipt = Some([1, step]);
        opt.trace_pr_placement = Some(PrPlacement::Any);
        let c = compiler::compile(parser::parse_workflows(&paths).unwrap(), opt).unwrap();
        assert_eq!(c.manifest.primary_property, "no_pr_placement");
        let check = verification::verify(
            &f.put("pair.smv", &c.smv),
            &f.root.join(format!("pair{step}.log")),
            40,
        )
        .unwrap();
        assert_eq!(check.initial_states_nonempty, Some(true));
        assert_eq!(check.exit_code, Some(0));
        assert!(!property(&check, "run_pair_placement"));
        assert_eq!(!property(&check, "pr_placement"), step == 1);
        assert_eq!(!property(&check, "pr_placement_contents_write"), step == 1);
    }
}

#[test]
fn run_pair_stages_separates_origin_storage_placement_and_write() {
    for (fork, save, enabled, write, expected) in [
        (false, true, true, true, [false, false, false, false]),
        (true, false, true, true, [true, false, false, false]),
        (true, true, false, true, [true, true, false, false]),
        (true, true, true, false, [true, true, true, false]),
        (true, true, true, true, [true, true, true, true]),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", write);
        let producer = fs::read_to_string(&paths[0])
            .unwrap()
            .replace("python build.py", "echo amber > result.txt");
        fs::write(
            &paths[0],
            producer.replace("- uses:", &format!("- if: {save}\n        uses:")),
        )
        .unwrap();
        let mut opt = fixed("pull_request");
        opt.trace_run_pair = Some([0, 1]);
        opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Stages);
        opt.runs[0].fork = Some(fork);
        opt.runs[1].workflow_present = Some(enabled);
        let c = compiler::compile(parser::parse_workflows(&paths).unwrap(), opt).unwrap();
        assert_eq!(c.manifest.primary_property, "no_pr_placement");
        let check =
            verification::verify(&f.put("stages.smv", &c.smv), &f.root.join("stages.log"), 40)
                .unwrap();
        f.put(
            "stages.smv.map.json",
            &serde_json::to_string(&c.manifest).unwrap(),
        );
        let fast = verification::safety::verify(
            &f.root.join("stages.smv"),
            &f.root.join("staged-bdd.log"),
            40,
            "bdd-stages",
        )
        .unwrap();
        assert_eq!(fast["status"], "completed-safety-only");
        assert_eq!(fast["totality_checked"], false);
        assert_eq!(fast["reachability"], fast["pr_stages"]["pr_placement"]);
        for (symbol, hit) in [
            "pr_placement_context",
            "pr_member_available",
            "pr_placement",
            "pr_placement_contents_write",
        ]
        .into_iter()
        .zip(expected)
        {
            assert_eq!(
                fast["pr_stages"][symbol],
                if hit { "reachable" } else { "unreachable" }
            );
        }
        assert_eq!(check.exit_code, Some(0));
        assert_eq!(check.initial_states_nonempty, Some(true));
        assert_eq!(
            [
                "pr_placement_context",
                "pr_member_available",
                "pr_placement",
                "pr_placement_contents_write"
            ]
            .map(|s| !property(&check, s)),
            expected
        );
    }
}

#[test]
fn run_pair_observes_an_explicit_absent_member_without_inventing_a_write() {
    for (write, subject) in [
        (false, "sample.txt"),
        (true, "sample.txt"),
        (false, "sibling.txt"),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let content = if write {
            "echo amber > data/sample.txt"
        } else {
            "echo ready"
        };
        let y = fs::read_to_string(&paths[0])
            .unwrap()
            .replace(
                "python build.py",
                &format!(
                    "mkdir -p data && echo 'green' > data/sibling.txt\n      - run: {content}"
                ),
            )
            .replace("path: result.txt", "path: data/");
        fs::write(&paths[0], y).unwrap();
        let target = format!("object_0:{subject}");
        let mut r = Restrictions {
            trace_pr_placement: Some(workflow_smv::ir::PrPlacement::Stages),
            trace_run_pair: Some([0, 1]),
            lineage_receipt: Some([1, 0]),
            trace_lineage: Some(target.clone()),
            assume_upload_input: true,
            ..fixed("pull_request")
        };
        r.runs[0].fork = Some(true);
        let input = parser::parse_workflows(&paths).unwrap();
        let reached = write || subject == "sibling.txt";
        if !reached {
            assert!(compiler::compile(input.clone(), r.clone()).is_err());
        }
        r.observe_members.push(target);
        let c = compiler::compile(input, r).unwrap();
        assert_eq!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "observed-member-path"),
            !reached
        );
        let model = f.put("selected.smv", &c.smv);
        let reply = verification::verify(&model, &f.root.join("selected.log"), 40).unwrap();
        assert_eq!(reply.initial_states_nonempty, Some(true));
        assert_eq!(reply.exit_code, Some(0));
        assert!(!property(&reply, "run_pair_placement"));
        for key in [
            "pr_member_available",
            "pr_placement",
            "pr_placement_contents_write",
        ] {
            assert_eq!(!property(&reply, key), reached, "{key}");
        }
    }
}

#[test]
fn run_pair_explicit_observation_does_not_turn_files_or_exclusions_into_children() {
    for (folder, member) in [
        ("data/", "sibling.txt/child"),
        ("data/", ".hidden"),
        ("data", "unseen.txt"),
        ("data/sibling.txt", "unseen.txt"),
        (
            "|\n            data/\n            !data/unseen.txt",
            "unseen.txt",
        ),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let y = fs::read_to_string(&paths[0])
            .unwrap()
            .replace(
                "python build.py",
                "mkdir -p data && echo 'green' > data/sibling.txt",
            )
            .replace("path: result.txt", &format!("path: {folder}"));
        fs::write(&paths[0], y).unwrap();
        let target = format!("object_0:{member}");
        let opt = Restrictions {
            trace_run_pair: Some([0, 1]),
            lineage_receipt: Some([1, 0]),
            observe_members: vec![target.clone()],
            trace_lineage: Some(target),
            ..fixed("pull_request")
        };
        let err = compiler::compile(parser::parse_workflows(&paths).unwrap(), opt)
            .err()
            .expect("no eligible concrete member");
        assert!(err.contains("trace-lineage"), "{err}");
    }
}

fn object_pair() -> Restrictions {
    let mut r = fixed("pull_request");
    r.runs[0].fork = Some(true);
    r.runs[1].event = Some("workflow_run".into());
    r.trace_run_pair = Some([0, 1]);
    r.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Objects);
    r
}

fn check_object_stages(
    f: &Fixture,
    paths: &[PathBuf],
    r: Restrictions,
    expected: [bool; 4],
) -> compiler::Compiled {
    let (c, check) = f.check(paths, r);
    assert_eq!(check.initial_states_nonempty, Some(true));
    assert_eq!(c.manifest.primary_property, "no_pr_object_restored");
    let pair = c.manifest.run_pair.as_ref().unwrap();
    assert_eq!(pair.object_restorations.len(), pair.object_receipts.len());
    assert!(!pair.object_restorations.is_empty());
    let fast = verification::safety::verify(
        &f.root.join("model.smv"),
        &f.root.join("objects.log"),
        40,
        "bdd-stages",
    )
    .unwrap();
    assert_eq!(fast["status"], "completed-safety-only");
    assert_eq!(
        fast["reachability"],
        fast["pr_stages"]["pr_object_restored"]
    );
    for (name, yes) in [
        "pr_placement_context",
        "pr_object_available",
        "pr_object_restored",
        "pr_object_restored_contents_write",
    ]
    .into_iter()
    .zip(expected)
    {
        assert_eq!(!property(&check, name), yes, "{name}");
        assert_eq!(
            fast["pr_stages"][name],
            if yes { "reachable" } else { "unreachable" },
            "{name}"
        );
    }
    c
}

#[test]
fn object_pair_tracks_unnamed_directory_without_claiming_individual_members() {
    for (fork, generate, down, write, expected) in [
        (true, true, true, true, [true, true, true, true]),
        (true, true, true, false, [true, true, true, false]),
        (true, true, false, true, [true, true, false, false]),
        (true, false, true, true, [true, false, false, false]),
        (false, true, true, true, [false, false, false, false]),
    ] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "echo done", write);
        let src = fs::read_to_string(&p[0])
            .unwrap()
            .replace("result.txt", "dist/")
            .replace(
                "- run: python build.py",
                &format!("- if: {generate}\n        run: make build"),
            );
        fs::write(&p[0], src).unwrap();
        let dst = fs::read_to_string(&p[1])
            .unwrap()
            .replace("- uses:", &format!("- if: {down}\n        uses:"));
        fs::write(&p[1], dst).unwrap();
        let mut opts = object_pair();
        opts.runs[0].fork = Some(fork);
        let c = check_object_stages(&f, &p, opts, expected);
        assert!(c.manifest.members.is_empty());
        let pair = c.manifest.run_pair.as_ref().unwrap();
        assert!(pair.placements.is_empty());
        assert_eq!(pair.without_named_member, pair.object_receipts);
        assert!(!c.manifest.properties.contains_key("no_pr_placement"));
    }
}

#[test]
fn object_pair_rejects_member_request_and_non_extraction() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let mut opts = object_pair();
    opts.trace_lineage = Some("object_0:result.txt".into());
    opts.lineage_receipt = Some([1, 0]);
    let compile = |o| compiler::compile(parser::parse_workflows(&p).unwrap(), o);
    assert!(compile(opts).err().unwrap().contains("objects"));
    let dst = fs::read_to_string(&p[1])
        .unwrap()
        .replace("download-artifact@v4", "download-artifact@v8")
        .replace(
            "path: payload",
            "path: payload\n          skip-decompress: true",
        );
    fs::write(&p[1], dst).unwrap();
    assert!(
        compile(object_pair())
            .err()
            .unwrap()
            .contains("no-object-candidate")
    );
}

#[test]
fn object_pair_does_not_count_a_directory_only_cache_as_files() {
    for (has_file, lookup) in [(false, false), (true, false), (true, true)] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "echo done", true);
        let header = "      - uses: actions/";
        let args = "        with:\n          key: sample\n          path: |\n            dist\n            vendor\n";
        for (i, action) in [(0, "save"), (1, "restore")] {
            let orig = fs::read_to_string(&p[i]).unwrap();
            let base = orig.split_once(header).unwrap().0.replace(
                "python build.py",
                if has_file {
                    "mkdir -p dist && echo amber > dist/a.txt"
                } else {
                    "mkdir -p dist"
                },
            );
            let more = if lookup && i == 1 {
                "          lookup-only: true\n"
            } else {
                ""
            };
            fs::write(
                &p[i],
                format!("{base}{header}cache/{action}@v4\n{args}{more}"),
            )
            .unwrap();
        }
        let mut r = object_pair();
        for run in &mut r.runs {
            run.base_branch = Some("main".into());
            run.default_branch = Some("main".into());
            run.runner_os = Some("Linux".into());
        }
        if lookup {
            assert!(
                compiler::compile(parser::parse_workflows(&p).unwrap(), r)
                    .err()
                    .unwrap()
                    .contains("no-object-candidate")
            );
        } else {
            let c = check_object_stages(&f, &p, r, [true, has_file, false, false]);
            assert_eq!(observe(&c, &Fixture::new(), &["object_0"]), [true]);
        }
    }
}

#[test]
fn object_pair_keeps_receiving_job_and_saved_generation_together() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", false);
    let src = fs::read_to_string(&p[0])
        .unwrap()
        .replace("python build.py", "echo item > result.txt");
    let second = src
        .split_once("      - uses:")
        .unwrap()
        .1
        .replace("name: result", "name: result\n          overwrite: true");
    fs::write(&p[0], format!("{src}      - uses:{second}")).unwrap();
    let dst = fs::read_to_string(&p[1]).unwrap();
    let other = dst
        .split_once("jobs:\n")
        .unwrap()
        .1
        .replace(
            "  use:",
            "  other:\n    permissions: {actions: read, contents: write}",
        )
        .replace("- uses:", "- if: false\n        uses:");
    fs::write(&p[1], format!("{dst}{other}")).unwrap();
    let mut c = check_object_stages(&f, &p, object_pair(), [true, true, true, false]);
    let histories = &c.manifest.run_pair.as_ref().unwrap().object_restorations;
    let rows = &c.manifest.object_receipts;
    assert_eq!(rows.len(), 4);
    let symbols: Vec<_> = rows
        .iter()
        .map(|r| histories[&r.received].as_str())
        .collect();
    // workflow_run(completed) は overwrite 完了前に停止した上流も含む．
    // 旧世代・新世代は別々の経路で届くが，1回の受信で両方は届かない．
    let mut reader = Vec::new();
    for (r, hit) in rows.iter().zip(observe(&c, &Fixture::new(), &symbols)) {
        let enabled = c.manifest.ir.jobs[r.key.job].id == "use";
        assert_eq!(hit, enabled);
        if enabled {
            reader.push(&histories[&r.received]);
        }
    }
    assert_eq!(reader.len(), 2);
    c.smv.push_str(&format!(
        "\nDEFINE\n  mixed_generations := {} & {};\n",
        reader[0], reader[1]
    ));
    assert_eq!(
        observe(&c, &Fixture::new(), &["mixed_generations"]),
        [false]
    );
}

#[test]
fn saved_sibling_after_chain_removal_is_not_a_receipt_of_the_removed_member() {
    for detail in [false, true] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let source=fs::read_to_string(&paths[0]).unwrap()
            .replace("path: result.txt","path: dist/")
            .replace("python build.py","mkdir -p dist && echo 'amber' > dist/a.txt && echo blue > dist/b.txt && rm -f dist/a.txt");
        fs::write(&paths[0], source).unwrap();
        let mut r = object_pair();
        r.assume_upload_input = true;
        if detail {
            r.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Stages);
            r.trace_lineage = Some("object_0:a.txt".into());
            r.lineage_receipt = Some([1, 0]);
            let (c, check) = f.check(&paths, r);
            assert!(
                !c.manifest
                    .ir
                    .diagnostics
                    .iter()
                    .any(|d| d.code == "shell-contract")
            );
            assert!(property(&check, "pr_member_available"));
            assert!(property(&check, "pr_placement"));
        } else {
            check_object_stages(&f, &paths, r, [true; 4]);
        }
    }
}

#[test]
fn generated_length_constraints_share_the_same_value_until_a_new_write() {
    for length in [0, 1, 7, 97] {
        for across in [false, true] {
            for extra in [0, 1] {
                let f = Fixture::new();
                let producer = LITERAL_UPLOAD.replace(
                    "echo hi > x.txt",
                    "echo hi > x.txt\n      - run: python build.py",
                );
                let between = if across {
                    "      - run: |\n          set -eu\n          copy=$(cat got/x.txt)"
                } else {
                    "          copy=$value"
                };
                let reader = format!(
                    "      - run: |\n          set -eu\n          value=$(cat got/x.txt)\n          test \"${{#value}}\" -eq {length}\n{between}\n          test \"${{#copy}}\" -eq {}\n",
                    length + extra
                );
                let pair = literal_pair(&f, &producer, &reader);
                let c = compiler::compile(parser::parse_workflows(&pair).unwrap(), auto_success())
                    .unwrap();
                assert!(
                    c.manifest
                        .ir
                        .diagnostics
                        .iter()
                        .any(|d| d.code == "content-abstraction")
                );
                assert_eq!(
                    observe(&c, &f, &["(pc_j1 = done)"]),
                    [extra == 0],
                    "{length} {across} {extra}"
                );
            }
        }
    }
}

#[test]
fn generated_saturation_requires_a_prior_visible_save() {
    let base = fs::read_to_string(saturation::fixture_yaml("placement-edge.yml")).unwrap();
    let f = Fixture::new();
    for key in ["x", "artifact-cache", "word_1", "Test-123"] {
        for root in ["~/cache", "build", "cache/item"] {
            let y = base.replace("build-x", key).replace("~/.npm", root);
            let source = parser::parse_workflows(&[f.put("s.yml", &y)]).unwrap();
            let opts = Restrictions {
                saturation: true,
                ..Default::default()
            };
            assert!(
                compiler::compile(source.clone(), opts)
                    .err()
                    .is_some_and(|e| e.contains("restore 点")),
                "{key} {root}"
            );
            let c = compiler::compile(source, Restrictions::default()).unwrap();
            assert!(c.manifest.objects.iter().all(|o| !o.saturation_rep));
        }
    }
}

#[test]
fn generated_character_test_excludes_zero_length_in_both_orders() {
    for length in [0, 1, 2, 9, 97] {
        for reverse in [false, true] {
            let f = Fixture::new();
            let character = r#"          case "$value" in
            *[!0-9a-f]*|'')
              exit 1
              ;;
          esac"#;
            let length_test = format!(r#"          test "${{#value}}" -eq {length}"#);
            let mut checks = [character, &length_test];
            if reverse {
                checks.reverse();
            }
            let reader = format!(
                "      - run: |\n          set -eu\n          value=$(cat got/x.txt)\n{}\n",
                checks.join("\n")
            );
            let producer = LITERAL_UPLOAD.replace(
                "echo hi > x.txt",
                "echo hi > x.txt\n      - run: python build.py",
            );
            let paths = literal_pair(&f, &producer, &reader);
            let c = compiler::compile(parser::parse_workflows(&paths).unwrap(), auto_success())
                .unwrap();
            assert!(matches!(
                c.manifest.ir.jobs[1].steps[1].operations.as_slice(),
                [workflow_smv::ir::Operation::Program { .. }]
            ));
            assert_eq!(
                observe(&c, &f, &["(pc_j1 = done)"]),
                [length > 0],
                "{reverse} {length}"
            );
        }
    }
}

#[test]
fn generated_unknown_producer_receipt_requires_execution_and_correct_job_permission() {
    for mask in 0..16 {
        let (produce, take, write, external) =
            (mask & 1 != 0, mask & 2 != 0, mask & 4 != 0, mask & 8 != 0);
        let f = Fixture::new();
        let p = f.pair("pull_request", "echo done", write);
        let src = fs::read_to_string(&p[0])
            .unwrap()
            .replace("result.txt", "folder/")
            .replace(
                "- run: python build.py",
                &format!("- if: {produce}\n        run: make example"),
            );
        fs::write(&p[0], src).unwrap();
        let receiver = fs::read_to_string(&p[1])
            .unwrap()
            .replace("- uses:", &format!("- if: {take}\n        uses:"));
        fs::write(&p[1], receiver).unwrap();
        let mut r = object_pair();
        r.runs[0].fork = Some(external);
        let saved = external && produce;
        let placed = saved && take;
        check_object_stages(&f, &p, r, [external, saved, placed, placed && write]);
    }
}

#[test]
fn input_assumption_can_remove_the_only_restoring_branch_while_another_finishes() {
    // v172, 2-1. A completion witness on its own does not establish that the
    // branch where the receiver can get the file still reaches completion.
    for (global, target_only) in [(false, false), (true, false), (false, true)] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        fs::write(
            &paths[0],
            r#"name: Producer
on: pull_request
jobs:
  send:
    runs-on: ubuntu-latest
    steps:
      - if: github.head_ref != 'topic'
        run: echo note > earlier.txt
      - uses: actions/upload-artifact@v4
        with: {name: note, path: earlier.txt}
      - run: echo dot > .hidden
      - if: github.head_ref == 'topic'
        run: echo card > result.txt
      - uses: actions/upload-artifact@v4
        with:
          name: result
          path: |
            .hidden
            result.txt
"#,
        )
        .unwrap();
        let mut opts = object_pair();
        opts.trace_upload_presence = true;
        opts.assume_upload_input = global;
        if target_only {
            opts.assume_upload_input_at.push(
                parser::parse_workflows(&paths).unwrap().jobs[0].steps[4]
                    .source
                    .clone(),
            );
        }
        let c = check_object_stages(&f, &paths, opts, [true, !global, !global, !global]);
        let topic = workflow_smv::smv::atom("topic");
        let complete = "pc_j0 = done & upload_j0_s1_attempted & upload_j0_s4_attempted";
        for (op, expected) in [("!=", true), ("=", !global)] {
            let target = format!("head_branch_r0 {op} {topic} & {complete}");
            // head_branch_r0 differs across initial states. EF alone would
            // require a path from every initial state, including the opposite head.
            assert!(!additional_property(&f, &c, &format!("EF ({target})")));
            assert_eq!(
                !additional_property(&f, &c, &format!("AG !({target})")),
                expected
            );
        }
        assert!(additional_property(
            &f,
            &c,
            &format!("AG !(head_branch_r0 != {topic} & pr_object_restored)")
        ));
    }
}

#[test]
fn a_failure_in_an_unrelated_job_does_not_enable_the_receiver() {
    for linked in [false, true] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let src = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            src.replace("python build.py", "echo card > result.txt"),
        )
        .unwrap();
        let link = if linked { "    needs: gate\n" } else { "" };
        let dst = fs::read_to_string(&paths[1]).unwrap();
        let jobs = format!(
            "  gate:
    runs-on: ubuntu-latest
    steps:
      - run: exit 1
  bridge:
{link}    runs-on: ubuntu-latest
    steps:
      - run: echo done
  use:
    needs: bridge
    if: failure() && github.event.workflow_run.conclusion == 'success'"
        );
        fs::write(&paths[1], dst.replace("  use:", &jobs)).unwrap();
        let mut c =
            compiler::compile(parser::parse_workflows(&paths).unwrap(), object_pair()).unwrap();
        c.smv.push_str("\nTRANS cancel_job = 0\n");
        assert_eq!(
            observe(
                &c,
                &f,
                &[
                    "pr_object_available",
                    "pr_object_restored",
                    "pr_object_restored_contents_write"
                ]
            ),
            [true, linked, linked]
        );
    }
}

#[test]
fn receipt_alternatives_need_the_same_checkpoint_for_a_branching_claim() {
    // v181: both generations can reach the consumer, even if the choice was
    // already fixed by the initial head. Check this with nested CTL.
    for success_only in [false, true] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "echo done", false);
        let first = fs::read_to_string(&p[0])
            .unwrap()
            .replace("python build.py", "echo first > result.txt");
        fs::write(
            &p[0],
            format!(
                "{first}      - run: echo last > second.txt
      - if: github.head_ref == 'topic'
        uses: actions/upload-artifact@v4
        with: {{name: result, path: second.txt, overwrite: true}}
"
            ),
        )
        .unwrap();
        if success_only {
            let dst = fs::read_to_string(&p[1]).unwrap();
            fs::write(
                &p[1],
                dst.replace(
                    "  use:",
                    "  use:\n    if: github.event.workflow_run.conclusion == 'success'",
                ),
            )
            .unwrap();
        }
        let mut opts = object_pair();
        opts.require_artifact_selection = true;
        let mut c = compiler::compile(parser::parse_workflows(&p).unwrap(), opts).unwrap();
        c.smv.push_str("\nTRANS cancel_job = 0\n");
        let histories = &c.manifest.run_pair.as_ref().unwrap().object_restorations;
        let symbol = |s| {
            let object = c
                .manifest
                .objects
                .iter()
                .find(|x| x.job == Some(0) && x.step == Some(s))
                .unwrap();
            let r = c
                .manifest
                .object_receipts
                .iter()
                .find(|r| r.key.object == object.id && r.key.job == 1 && r.key.step == 0)
                .unwrap();
            histories[&r.received].clone()
        };
        let (old, new) = (symbol(1), symbol(3));
        assert_ne!(old, new);
        let possible = |x: &str| !additional_property(&f, &c, &format!("AG !({x})"));
        assert!(possible(&old) && possible(&new));
        assert!(!possible(&format!("{old} & {new}")));
        for (stage, expected) in [
            ("pc_j0 = s2", !success_only),
            ("(pc_j0 = done | pc_j0 = failed)", false),
        ] {
            let at = format!("{stage} & pc_j1 = waiting");
            assert!(possible(&at));
            assert_eq!(
                possible(&format!("{at} & (EF {old}) & (EF {new})")),
                expected
            );
        }
    }
}

#[test]
fn generation_queries_keep_transitions_and_bind_each_receiving_job() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "echo done", false);
    let src = fs::read_to_string(&paths[0])
        .unwrap()
        .replace("python build.py", "echo one > result.txt");
    fs::write(
        &paths[0],
        format!(
            "{src}      - uses: actions/upload-artifact@v4
        with: {{name: result, path: result.txt, overwrite: true}}
      - uses: actions/upload-artifact@v4
        with: {{name: unrelated, path: result.txt}}
"
        ),
    )
    .unwrap();
    let dst = fs::read_to_string(&paths[1]).unwrap();
    let other = dst
        .split_once("jobs:\n")
        .unwrap()
        .1
        .replace(
            "  use:",
            "  other:\n    permissions: {actions: read, contents: write}",
        )
        .replace("- uses:", "- if: false\n        uses:");
    fs::write(&paths[1], format!("{dst}{other}")).unwrap();
    let base = compiler::compile(parser::parse_workflows(&paths).unwrap(), object_pair()).unwrap();
    let mut opts = object_pair();
    opts.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Generations);
    let (c, check) = f.check(&paths, opts);
    assert!(check.status.starts_with("completed-"), "{}", check.status);
    let filtered = c
        .smv
        .lines()
        .filter(|x| !x.starts_with("  pr_gen_") && !x.starts_with("CTLSPEC NAME no_pr_gen_"))
        .collect::<Vec<_>>();
    assert_eq!(filtered, base.smv.lines().collect::<Vec<_>>());
    let pair = c.manifest.run_pair.as_ref().unwrap();
    let q = pair.artifact_queries.as_ref().unwrap();
    assert_eq!(
        (q.saves.len(), q.restored.len(), q.branches.len()),
        (3, 4, 2)
    );
    let reached = |name: &str| {
        let expr = &c.manifest.properties[name];
        !check
            .properties
            .iter()
            .find(|v| v.expression == *expr)
            .unwrap()
            .value
    };
    for r in &c.manifest.object_receipts {
        let enabled = c.manifest.ir.jobs[r.key.job].id == "use";
        assert_eq!(reached(&format!("no_{}", q.restored[&r.received])), enabled);
        assert!(!reached(&format!("no_{}", q.writable[&r.received])));
    }
    for b in &q.branches {
        let id = |symbol: &str| {
            c.manifest
                .object_receipts
                .iter()
                .find(|r| r.received == symbol)
                .unwrap()
                .key
                .job
        };
        assert_eq!(id(&b.earlier_receipt), id(&b.later_receipt));
        assert!(!reached(&format!("no_{}", b.together)));
        assert_eq!(
            reached(&b.no_branch_property),
            c.manifest.ir.jobs[id(&b.earlier_receipt)].id == "use"
        );
    }
}

#[test]
fn single_upload_generation_has_no_branch_query() {
    for fork in [false, true] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let src = fs::read_to_string(&paths[0])
            .unwrap()
            .replace("python build.py", "echo one > result.txt");
        fs::write(&paths[0], src).unwrap();
        let mut opts = object_pair();
        opts.runs[0].fork = Some(fork);
        opts.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Generations);
        let (c, check) = f.check(&paths, opts);
        let q = c
            .manifest
            .run_pair
            .as_ref()
            .unwrap()
            .artifact_queries
            .as_ref()
            .unwrap();
        assert!(q.branches.is_empty());
        for table in [&q.saves, &q.restored, &q.writable] {
            assert_eq!(table.len(), 1);
            assert_eq!(!property(&check, table.values().next().unwrap()), fork);
        }
    }
}

#[test]
fn split_overwrite_allows_another_writer_between_delete_and_create() {
    // The two ordinary writers both have to succeed. The intervening
    // overwriter alone permits its final create to fail.
    for split in [false, true] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "echo done", false);
        let mut producer = String::from("name: Producer\non: pull_request\njobs:\n");
        for author in ["first", "middle", "last"] {
            let overwrite = author == "middle";
            producer += &format!(
                "  {author}:
    runs-on: ubuntu-latest
    steps:
      - run: echo {author} > result.txt
      - uses: actions/upload-artifact@v4
        continue-on-error: {overwrite}
        with: {{name: result, path: result.txt, overwrite: {overwrite}}}
"
            );
        }
        fs::write(&p[0], producer).unwrap();
        let consumer = fs::read_to_string(&p[1]).unwrap().replace(
            "  use:",
            "  use:\n    if: github.event.workflow_run.conclusion == 'success'",
        );
        fs::write(&p[1], consumer).unwrap();
        let mut opts = object_pair();
        opts.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Generations);
        opts.split_artifact_overwrite = split;
        opts.require_artifact_selection = true;
        let mut c = compiler::compile(parser::parse_workflows(&p).unwrap(), opts).unwrap();
        c.smv.push_str("\nTRANS cancel_job = 0\n");
        let queries = c
            .manifest
            .run_pair
            .as_ref()
            .unwrap()
            .artifact_queries
            .as_ref()
            .unwrap();
        assert!(queries.branches.is_empty());
        let mut symbols = vec!["pr_object_restored"];
        for author in ["first", "middle", "last"] {
            let o = c
                .manifest
                .objects
                .iter()
                .find(|o| c.manifest.ir.jobs[o.job.unwrap()].id == author)
                .unwrap();
            let r = c
                .manifest
                .object_receipts
                .iter()
                .find(|r| r.key.object == o.id)
                .unwrap();
            symbols.push(&queries.restored[&r.received]);
        }
        assert_eq!(observe(&c, &f, &symbols), [split, split, false, split]);
    }
}

#[test]
fn split_overwrite_does_not_delete_on_skip_or_empty_input() {
    for (en, path, pending) in [
        (false, "result.txt", false),
        (true, "missing.txt", false),
        (true, "result.txt", true),
    ] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "echo done", false);
        let src = fs::read_to_string(&p[0])
            .unwrap()
            .replace("python build.py", "echo item > result.txt");
        fs::write(
            &p[0],
            format!(
                "{src}      - if: {en}
        uses: actions/upload-artifact@v4
        with: {{name: result, path: {path}, overwrite: true}}
"
            ),
        )
        .unwrap();
        let mut opts = object_pair();
        opts.split_artifact_overwrite = true;
        opts.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Generations);
        let mut c = compiler::compile(parser::parse_workflows(&p).unwrap(), opts).unwrap();
        c.smv
            .push_str("\nTRANS cancel_job = 0\nTRANS artifact_delete_j0_s2\n");
        let q = c
            .manifest
            .run_pair
            .as_ref()
            .unwrap()
            .artifact_queries
            .as_ref()
            .unwrap();
        let pair = &q.branches[0];
        let old = &q.restored[&pair.earlier_receipt];
        let new = &q.restored[&pair.later_receipt];
        assert_eq!(
            observe(&c, &f, &["artifact_pending_j0_s2", old, new]),
            [pending, !pending, pending]
        );
        assert!(additional_property(
            &Fixture::new(),
            &c,
            &format!("AG !({} & artifact_pending_j0_s2)", pair.checkpoint)
        ));
    }
}

#[test]
fn direct_needs_result_is_bound_to_actual_completion_before_artifact_save() {
    for (run, enabled, condition, available) in [
        (
            "exit 1",
            "true",
            "always() && needs.prepare.result == 'success'",
            false,
        ),
        (
            "exit 1",
            "true",
            "always() && 'FAILURE' == needs.prepare.result",
            true,
        ),
        ("exit 1", "true", "needs.prepare.result == 'failure'", false),
        (
            "echo ok",
            "false",
            "always() && needs.prepare.result == 'skipped'",
            true,
        ),
        (
            "echo ok",
            "false",
            "always() && needs.prepare.result != 'skipped'",
            false,
        ),
        (
            "echo ok",
            "true",
            "always() && needs.prepare.result == 'cancelled'",
            false,
        ),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let y = fs::read_to_string(&paths[0])
            .unwrap()
            .replace("python build.py", "echo ok > result.txt")
            .replace(
                "  build:",
                &format!(
                    "  prepare:
    if: {enabled}
    runs-on: ubuntu-latest
    steps:
      - run: {run}
  build:
    needs: prepare
    if: {condition}"
                ),
            );
        fs::write(&paths[0], y).unwrap();
        let mut c =
            compiler::compile(parser::parse_workflows(&paths).unwrap(), object_pair()).unwrap();
        assert!(
            !c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "expression"),
            "{condition}"
        );
        c.smv.push_str("\nTRANS cancel_job = 0\n");
        assert_eq!(
            observe(&c, &f, &["pr_object_available", "pr_object_restored"]),
            [available; 2],
            "{condition}"
        );
    }
}

#[test]
fn indirect_needs_result_is_not_bound_as_a_direct_prerequisite() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "echo done", true);
    let y = fs::read_to_string(&paths[0]).unwrap().replace(
        "  build:",
        "  first:
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
  second:
    needs: first
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
  build:
    needs: second
    if: always() && needs.first.result == 'success'",
    );
    fs::write(&paths[0], y).unwrap();
    let c = compiler::compile(parser::parse_workflows(&paths).unwrap(), object_pair()).unwrap();
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "expression" && d.message.contains("needs.first.result"))
    );
}

fn outcome_answer(c: &compiler::Compiled, check: &verification::CheckResult, suffix: &str) -> bool {
    let expression = &c.manifest.properties[&format!("no_pr_outcome_{suffix}")];
    !check
        .properties
        .iter()
        .find(|p| p.expression == *expression)
        .unwrap()
        .value
}

#[test]
fn receipt_outcomes_separate_choice_and_cancellation_from_observations() {
    for (select, disable, branch) in [
        (false, false, true),
        (false, true, true),
        (true, false, true),
        (true, true, false),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let src = fs::read_to_string(&paths[0])
            .unwrap()
            .replace("python build.py", "echo one > result.txt");
        fs::write(&paths[0], src).unwrap();
        let mut opt = object_pair();
        opt.require_artifact_selection = select;
        opt.disable_cancel_input = disable;
        let base =
            compiler::compile(parser::parse_workflows(&paths).unwrap(), opt.clone()).unwrap();
        opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Outcomes);
        let (c, check) = f.check(&paths, opt);
        assert!(check.status.starts_with("completed-"), "{}", check.status);
        assert_eq!(c.manifest.primary_property, "no_pr_object_restored");
        assert_eq!(c.manifest.disable_cancel_input, disable);
        assert_eq!(c.smv.lines().any(|l| l == "TRANS cancel_job = 0"), disable);
        let original: Vec<_> = c
            .smv
            .lines()
            .filter(|l| {
                !l.starts_with("  pr_outcome_") && !l.starts_with("CTLSPEC NAME no_pr_outcome_")
            })
            .collect();
        assert_eq!(original, base.smv.lines().collect::<Vec<_>>());
        for t in ["saved", "sent"] {
            for (key, expected) in [
                ("", true),
                ("_yes", true),
                ("_no", branch),
                ("_branch", branch),
                ("_stuck", false),
            ] {
                assert_eq!(
                    outcome_answer(&c, &check, &format!("{t}{key}")),
                    expected,
                    "{t}{key} {select} {disable}"
                );
            }
        }
    }
}

#[test]
fn receipt_outcomes_require_a_single_checkpoint_and_observe_the_end_of_both_runs() {
    for overwrite in [false, true] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "echo done", false);
        let mut src = fs::read_to_string(&p[0])
            .unwrap()
            .replace("python build.py", "echo first > result.txt");
        if overwrite {
            src.push_str("      - uses: actions/upload-artifact@v4\n        with: {name: result, path: result.txt, overwrite: true}\n");
        }
        fs::write(&p[0], src).unwrap();
        let dst = fs::read_to_string(&p[1]).unwrap();
        let condition = if overwrite {
            "github.event.workflow_run.conclusion == 'success'"
        } else {
            "github.event.workflow_run.head_branch == 'topic'"
        };
        fs::write(
            &p[1],
            dst.replace("  use:", &format!("  use:\n    if: {condition}")),
        )
        .unwrap();
        let mut opt = object_pair();
        opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Outcomes);
        opt.disable_cancel_input = true;
        opt.require_artifact_selection = true;
        opt.compare_initial_outcomes = true;
        let (c, check) = f.check(&p, opt);
        assert!(check.status.starts_with("completed-"), "{}", check.status);
        for t in ["saved", "sent"] {
            assert!(outcome_answer(&c, &check, &format!("{t}_yes")));
            assert!(outcome_answer(&c, &check, &format!("{t}_no")));
            // headは初期状態で固定．上書きの成否は初期状態の後で選択する．
            assert_eq!(
                outcome_answer(&c, &check, &format!("{t}_same_initial")),
                overwrite,
                "{overwrite} {t}"
            );
            assert_eq!(
                outcome_answer(&c, &check, &format!("{t}_branch")),
                overwrite && t == "saved",
                "{overwrite} {t}"
            );
        }
        assert!(
            !c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code.contains("expression"))
        );
    }
}

fn explicit_denial(to: &str, step: usize) -> Restrictions {
    let mut r = object_pair();
    r.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Outcomes);
    r.require_artifact_selection = true;
    r.disable_cancel_input = true;
    r.denied_artifact_route = Some(workflow_smv::ir::DeniedArtifactRoute {
        from_job: "build".into(),
        from_step: workflow_smv::ir::RouteStep::Index(step),
        to_job: to.into(),
        to_step: workflow_smv::ir::RouteStep::Index(0),
        name: "result".into(),
    });
    r
}

#[test]
fn explicit_rule_common_initial_only_adds_ctl_questions() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let mut opt = explicit_denial("use", 1);
    let base = compiler::compile(parser::parse_workflows(&p).unwrap(), opt.clone()).unwrap();
    assert!(!base.smv.contains("_same_initial"));
    let json = serde_json::to_value(&opt).unwrap();
    assert!(json.get("compare_initial_outcomes").is_none());
    opt.compare_initial_outcomes = true;
    let (c, check) = f.check(&p, opt);
    assert!(check.status.starts_with("completed-"), "{}", check.status);
    assert_eq!(c.manifest.primary_property, base.manifest.primary_property);
    assert_eq!(
        c.manifest.properties.len(),
        base.manifest.properties.len() + 4
    );
    let rest: Vec<_> = c
        .smv
        .lines()
        .filter(|l| !l.contains("_same_initial :="))
        .collect();
    assert!(rest.into_iter().eq(base.smv.lines()));
    for target in ["pr", "denied"] {
        for phase in ["saved", "sent"] {
            let name = format!("no_{target}_outcome_{phase}_same_initial");
            let q = &c.manifest.properties[&name];
            let single = verification::decision::verify(
                &f.root.join("model.smv"),
                &f.root.join(format!("{name}.log")),
                40,
                &name,
            )
            .unwrap();
            assert_eq!(single.formula_value, Some(true));
            assert_eq!(single.expression, *q);
            assert!(
                check
                    .properties
                    .iter()
                    .any(|r| &r.expression == q && r.value)
            );
        }
    }
}

#[test]
fn explicit_rule_common_initial_requires_outcomes() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let mut opt = object_pair();
    opt.compare_initial_outcomes = true;
    let error = compiler::compile(parser::parse_workflows(&p).unwrap(), opt)
        .err()
        .unwrap();
    assert!(error.contains("compare_initial_outcomes"), "{error}");
}

#[test]
fn explicit_denial_binds_one_receiver_and_preserves_allowed_receipts() {
    for to in ["use", "off"] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "exit 1", false);
        let source = fs::read_to_string(&p[0])
            .unwrap()
            .replace("python build.py", "echo item > result.txt");
        fs::write(&p[0], source).unwrap();
        let dst = fs::read_to_string(&p[1]).unwrap();
        let extra = dst.split_once("jobs:\n").unwrap().1.replace(
            "  use:",
            "  off:\n    if: false\n    permissions: {actions: read, contents: write}",
        );
        fs::write(&p[1], format!("{dst}{extra}")).unwrap();
        let opt = explicit_denial(to, 1);
        let mut ordinary = opt.clone();
        ordinary.denied_artifact_route = None;
        let base = compiler::compile(parser::parse_workflows(&p).unwrap(), ordinary).unwrap();
        let (c, check) = f.check(&p, opt);
        assert!(check.status.starts_with("completed-"));
        assert_eq!(base.manifest.primary_property, "no_pr_object_restored");
        assert_eq!(c.manifest.primary_property, "no_denied_artifact_restored");
        assert_eq!(base.smv.lines().collect::<Vec<_>>(),c.smv.lines().filter(|s|!s.starts_with("  denied_") && !s.starts_with("CTLSPEC NAME no_denied_")).collect::<Vec<_>>());
        let binding = c
            .manifest
            .run_pair
            .as_ref()
            .unwrap()
            .denied_artifact_route
            .as_ref()
            .unwrap();
        assert!(binding.receiver.ends_with(&format!(":jobs.{to}.steps[0]")));
        assert!(!property(&check, "pr_object_restored"));
        assert!(!property(&check, "denied_artifact_available"));
        assert_eq!(property(&check, "denied_artifact_restored"), to == "off");
        assert!(property(&check, "denied_artifact_restored_contents_write"));
        let fast = verification::safety::verify(
            &f.root.join("model.smv"),
            &f.root.join("staged.log"),
            40,
            "bdd-stages",
        )
        .unwrap();
        assert_eq!(fast["status"], "completed-safety-only");
        assert_eq!(
            fast["reachability"],
            if to == "off" {
                "unreachable"
            } else {
                "reachable"
            }
        );
        assert_eq!(
            fast["pr_stages"]["denied_artifact_restored_contents_write"],
            "unreachable"
        );
    }
}

#[test]
fn explicit_denial_tracks_the_saved_generation_when_an_overwrite_is_possible() {
    for step in [1, 2] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "echo done", true);
        let first = fs::read_to_string(&p[0])
            .unwrap()
            .replace("python build.py", "echo item > result.txt");
        fs::write(&p[0],format!("{first}      - uses: actions/upload-artifact@v4\n        with: {{name: result, path: result.txt, overwrite: true}}\n")).unwrap();
        let (c, r) = f.check(&p, explicit_denial("use", step));
        assert!(r.status.starts_with("completed-"));
        assert!(!property(&r, "denied_artifact_restored_contents_write"));
        let reachable = |name: &str| {
            !r.properties
                .iter()
                .find(|v| v.expression == c.manifest.properties[name])
                .unwrap()
                .value
        };
        assert!(!reachable("no_pr_outcome_saved_branch"));
        assert_eq!(reachable("no_denied_outcome_saved_branch"), step == 1);
        assert!(!reachable("no_denied_outcome_sent_branch"));
        let route = c.manifest.run_pair.unwrap().denied_artifact_route.unwrap();
        assert_eq!(route.object, format!("object_{}", step - 1));
    }
}

#[test]
fn explicit_denial_rejects_unresolved_locations_and_wrong_modes() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let parse = || parser::parse_workflows(&p).unwrap();
    let mut mode = explicit_denial("use", 1);
    mode.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Objects);
    let mut name = explicit_denial("use", 1);
    name.denied_artifact_route.as_mut().unwrap().name = "other".into();
    for r in [
        mode,
        name,
        explicit_denial("missing", 1),
        explicit_denial("use", 0),
        explicit_denial("use", 99),
    ] {
        let error = compiler::compile(parse(), r).err().expect("no fallback");
        assert!(error.contains("denied_artifact_route"), "{error}");
    }
    for bad in [
        "null",
        "{}",
        "[]",
        r#"{"name":"result","from_job":"build","from_step":1,"to_job":"use","to_step":0,"extra":true}"#,
    ] {
        assert!(
            serde_json::from_str::<Restrictions>(&format!(r#"{{"denied_artifact_route":{bad}}}"#))
                .is_err()
        );
    }
}

#[test]
fn explicit_denial_resolves_declared_ids_and_ignores_synthetic_ids() {
    use workflow_smv::ir::RouteStep;
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let mut opt = explicit_denial("use", 1);
    let rule = opt.denied_artifact_route.as_mut().unwrap();
    rule.from_step = RouteStep::Id("index1".into());
    assert!(compiler::compile(parser::parse_workflows(&p).unwrap(), opt.clone()).is_err());
    let src = fs::read_to_string(&p[0])
        .unwrap()
        .replace("python build.py", "echo item > result.txt")
        .replace(
            "- uses: actions/upload",
            "- id: publish\n        uses: actions/upload",
        );
    let dst = fs::read_to_string(&p[1]).unwrap().replace(
        "- uses: actions/download",
        "- run: echo ready\n      - id: inspect\n        uses: actions/download",
    );
    fs::write(&p[0], src).unwrap();
    fs::write(&p[1], dst).unwrap();
    let rule = opt.denied_artifact_route.as_mut().unwrap();
    rule.from_step = RouteStep::Id("publish".into());
    rule.to_step = RouteStep::Id("inspect".into());
    let (c, result) = f.check(&p, opt.clone());
    assert!(!property(&result, "denied_artifact_restored"));
    let binding = c.manifest.run_pair.unwrap().denied_artifact_route.unwrap();
    assert!(binding.receiver.ends_with(":jobs.use.steps[1]"));
    let mut input = parser::parse_workflows(&p).unwrap();
    input.jobs[0].steps[0].id = "PUBLISH".into();
    input.jobs[0].steps[0].explicit_id = true;
    assert!(
        compiler::compile(input, opt)
            .err()
            .unwrap()
            .contains("denied_artifact_route")
    );
}

#[test]
fn explicit_denial_rejects_swapped_maps_before_invoking_the_solver() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let first = fs::read_to_string(&p[0])
        .unwrap()
        .replace("python build.py", "echo item > result.txt");
    fs::write(&p[0],format!("{first}      - if: false\n        uses: actions/upload-artifact@v4\n        with: {{name: result, path: result.txt}}\n")).unwrap();
    let compile = |index| {
        compiler::compile(
            parser::parse_workflows(&p).unwrap(),
            explicit_denial("use", index),
        )
        .unwrap()
    };
    let a = compile(1);
    let b = compile(2);
    assert_eq!(a.manifest.properties, b.manifest.properties);
    assert_ne!(a.smv, b.smv);
    let path = f.put("rule.smv", &a.smv);
    let log = f.root.join("reject.log");
    let mut wrong = serde_json::to_value(&a.manifest).unwrap();
    wrong["run_pair"]["denied_artifact_route"]["rule"]["name"] = "unrelated".into();
    let mut no_marker = serde_json::to_value(&a.manifest).unwrap();
    no_marker
        .as_object_mut()
        .unwrap()
        .remove("denied_route_binding");
    for map in [serde_json::to_value(&b.manifest).unwrap(), wrong, no_marker] {
        f.put("rule.smv.map.json", &map.to_string());
        let fail = |e: String| {
            assert!(e.contains("denied_artifact_route"), "{e}");
            assert!(!log.exists());
        };
        fail(verification::verify(&path, &log, 20).err().unwrap());
        fail(
            verification::decision::verify(&path, &log, 20, "no_denied_artifact_restored")
                .err()
                .unwrap(),
        );
        fail(
            verification::safety::verify(&path, &log, 20, "bdd-stages")
                .err()
                .unwrap(),
        );
        fail(
            workflow_smv::conditional::verify_condition(&path, &log, 20, "run0.fork")
                .err()
                .unwrap(),
        );
        fail(
            workflow_smv::simulation::simulate(&path, &log, 1, 20)
                .err()
                .unwrap(),
        );
    }
}

#[test]
fn explicit_denial_condition_verifies_the_pair_then_applies_the_requested_init() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let y = fs::read_to_string(&p[0])
        .unwrap()
        .replace("python build.py", "echo item > result.txt");
    fs::write(&p[0], y).unwrap();
    let mut r = explicit_denial("use", 1);
    r.runs[0].fork = None;
    let c = compiler::compile(parser::parse_workflows(&p).unwrap(), r).unwrap();
    let model = f.put("condition.smv", &c.smv);
    let sidecar = serde_json::to_string_pretty(&c.manifest).unwrap();
    let path = f.put("condition.smv.map.json", &sidecar);
    let result = workflow_smv::conditional::verify_condition(
        &model,
        &f.root.join("condition.log"),
        30,
        "run0.fork",
    )
    .unwrap();
    assert_eq!(result.checks.len(), 2);
    for item in result.checks {
        assert!(item.result.status.starts_with("completed-"));
        assert_eq!(
            !property(&item.result, "denied_artifact_restored"),
            item.value
        );
    }
    assert_eq!(fs::read_to_string(path).unwrap(), sidecar);
    assert_eq!(fs::read_to_string(model).unwrap(), c.smv);
}

#[test]
fn explicit_rule_reports_workflow_name_mismatch_only_for_trigger_selected_downloads() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "echo done", true);
    let original = fs::read_to_string(&paths[1]).unwrap();
    let other = original.replace("[Producer]", "[Another]");
    let compile = |receiver: &str, options| {
        fs::write(&paths[1], receiver).unwrap();
        compiler::compile(parser::parse_workflows(&paths).unwrap(), options)
    };
    let rule = || explicit_denial("use", 1);
    let code = "workflow-run-name-mismatch";
    let e = compile(&other, rule()).err().unwrap();
    for text in [code, "no-object-candidate", "Producer", "Another", "未判定"] {
        assert!(e.contains(text), "{e}");
    }
    let ordinary = compile(&other, object_pair()).err().unwrap();
    assert!(ordinary.contains("no-object-candidate") && !ordinary.contains(code));
    let local = other.replace(
        "          run-id: ${{ github.event.workflow_run.id }}\n",
        "",
    );
    assert_ne!(other, local);
    let e = compile(&local, rule()).err().unwrap();
    assert!(!e.contains(code), "{e}");
    let listed = other.replace("[Another]", "[Another, Producer]");
    assert!(compile(&listed, rule()).is_ok());
}

#[test]
fn explicit_rule_single_upstream_constrains_the_receiver_head() {
    let f = Fixture::new();
    let pair = f.pair("pull_request", "echo done", true);
    let mut opt = object_pair();
    opt.runs[1].head_branch = Some("topic".into());
    let compiled = compiler::compile(parser::parse_workflows(&pair).unwrap(), opt).unwrap();
    assert_eq!(
        observe(&compiled, &f, &["(head_branch_r0 != head_branch_r1)"]),
        [false]
    );
}

#[test]
fn explicit_rule_rejects_unresolved_repositories_before_matching_the_name() {
    let f = Fixture::new();
    let pair = f.pair("pull_request", "echo done", true);
    let original = fs::read_to_string(&pair[1]).unwrap();
    for repo in [
        "example/other",
        "${{ inputs.repository }}",
        "${{ github.repository }}-extra",
        "${{github.repository}}",
        "${{ github.repository }}",
    ] {
        fs::write(
            &pair[1],
            original.replace(
                "          path: payload",
                &format!("          path: payload\n          repository: {repo}"),
            ),
        )
        .unwrap();
        for opt in [object_pair(), explicit_denial("use", 1)] {
            let r = compiler::compile(parser::parse_workflows(&pair).unwrap(), opt);
            if matches!(repo, "${{github.repository}}" | "${{ github.repository }}") {
                assert!(r.is_ok(), "{repo}");
            } else {
                let err = r.err().expect("repository must be identified");
                assert!(err.contains("artifact-repository"), "{err}");
            }
        }
    }
}

#[test]
fn explicit_rule_mixed_event_download_cannot_succeed_as_upstream_on_push() {
    for list in [false, true] {
        let f = Fixture::new();
        let pair = f.pair("pull_request", "echo done", true);
        let original = fs::read_to_string(&pair[1])
            .unwrap()
            .replace("on:\n", "on:\n  push:\n");
        let reader = if list {
            original.replace("name: result", "pattern: 'result*'")
        } else {
            original
        };
        fs::write(&pair[1], reader).unwrap();
        let mut opt = object_pair();
        opt.require_artifact_selection = true;
        opt.disable_cancel_input = true;
        opt.runs[1].event = Some("push".into());
        let compiled = compiler::compile(parser::parse_workflows(&pair).unwrap(), opt).unwrap();
        assert_eq!(
            observe(
                &compiled,
                &f,
                &[
                    "(outcome_j1_s0 = v73756363657373)",
                    "(outcome_j1_s0 = v6661696c757265)",
                    "pr_object_restored"
                ]
            ),
            [false, true, false]
        );
    }
}

#[test]
fn explicit_rule_reports_unrepresented_alternative_even_with_a_valid_upstream() {
    let f = Fixture::new();
    let pair = f.pair("pull_request", "echo done", true);
    let original = fs::read_to_string(&pair[1]).unwrap();
    fs::write(
        &pair[1],
        original.replace("[Producer]", "[Producer, Other]"),
    )
    .unwrap();
    let c = compiler::compile(
        parser::parse_workflows(&pair).unwrap(),
        explicit_denial("use", 1),
    )
    .unwrap();
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "partial-workflow-run")
    );
}

#[test]
fn artifact_boundary_compares_actual_source_and_receiver_contents_rights() {
    for (ask_write, send, receiver, gain) in [
        (false, true, true, true),
        (true, true, true, false),
        (true, false, true, true),
        (false, false, false, false),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", receiver);
        let mut producer = fs::read_to_string(&paths[0])
            .unwrap()
            .replace("python build.py", "echo demo > result.txt");
        if ask_write {
            producer = producer.replace("contents: read", "contents: write");
        }
        fs::write(&paths[0], producer).unwrap();
        let mut opt = object_pair();
        opt.send_write_tokens = Some(send);
        opt.require_artifact_selection = true;
        opt.disable_cancel_input = true;
        let old = compiler::compile(parser::parse_workflows(&paths).unwrap(), opt.clone()).unwrap();
        opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Boundary);
        let (c, r) = f.check(&paths, opt);
        assert!(r.status.starts_with("completed-"), "{}", r.status);
        assert_eq!(c.manifest.primary_property, "no_pr_artifact_boundary");
        assert!(!property(&r, "pr_object_restored"));
        assert_eq!(!property(&r, "pr_object_restored_contents_write"), receiver);
        assert_eq!(!property(&r, "pr_artifact_boundary"), gain);
        assert!(
            c.smv
                .lines()
                .filter(|l| !l.contains("pr_artifact_boundary"))
                .eq(old.smv.lines())
        );
        let staged = verification::safety::verify(
            &f.root.join("model.smv"),
            &f.root.join("stages.log"),
            40,
            "bdd-stages",
        )
        .unwrap();
        assert_eq!(staged["property_value"], !gain);
        assert_eq!(staged["pr_stages"]["pr_object_restored"], "reachable");
        assert_eq!(
            staged["pr_stages"]["pr_artifact_boundary"],
            staged["reachability"]
        );
    }
}

#[test]
fn artifact_boundary_rejects_absent_receipts_and_ambiguous_configuration() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let mut opt = explicit_denial("use", 1);
    opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Boundary);
    let compile = |r| {
        compiler::compile(parser::parse_workflows(&p).unwrap(), r)
            .err()
            .unwrap()
    };
    assert!(compile(opt.clone()).contains("denied_artifact_route"));
    opt.denied_artifact_route = None;
    let source = fs::read_to_string(&p[0])
        .unwrap()
        .replace("name: result", "name: unrelated");
    fs::write(&p[0], source).unwrap();
    assert!(compile(opt).contains("no-object-candidate"));
}

fn nonarchive_pair(f: &Fixture, prepare: &str, target: &str, format: &str) -> Vec<PathBuf> {
    let p = f.pair("pull_request", "echo done", true);
    let src = fs::read_to_string(&p[0])
        .unwrap()
        .replace("python build.py", prepare)
        .replace("upload-artifact@v4", "upload-artifact@v7")
        .replace("name: result", "name: ignored\n          archive: false");
    let dst = fs::read_to_string(&p[1])
        .unwrap()
        .replace("download-artifact@v4", format)
        .replace("name: result", &format!("name: {target}"));
    fs::write(&p[0], src).unwrap();
    fs::write(&p[1], dst).unwrap();
    p
}

fn regular_upload() -> Vec<workflow_smv::ir::UploadFileRoot> {
    vec![workflow_smv::ir::UploadFileRoot {
        job: 0,
        step: 1,
        path: "/workspace/result.txt".into(),
    }]
}

fn parse_regular(p: &[PathBuf]) -> Result<workflow_smv::ir::ModelInput, String> {
    parser::parse_with_upload_roots(
        p,
        Some(16),
        &Default::default(),
        None,
        false,
        None,
        false,
        &regular_upload(),
    )
}

#[test]
fn nonarchive_file_matches_basename_but_does_not_force_creation() {
    for (setup, skip, expected) in [
        ("echo ok > result.txt", false, true),
        ("echo ok > different.txt", false, false),
        ("echo ok > result.txt", true, false),
    ] {
        let f = Fixture::new();
        let p = nonarchive_pair(&f, setup, "result.txt", "download-artifact@v8");
        if skip {
            let raw = fs::read_to_string(&p[0]).unwrap();
            fs::write(
                &p[0],
                raw.replace("      - uses:", "      - if: false\n        uses:"),
            )
            .unwrap();
        }
        let mut opt = object_pair();
        opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Boundary);
        opt.upload_file_roots = regular_upload();
        opt.send_write_tokens = Some(false);
        let c = compiler::compile(parse_regular(&p).unwrap(), opt).unwrap();
        assert!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "raw-artifact-single-file")
        );
        assert_eq!(c.manifest.objects[0].name, "result.txt");
        assert_eq!(
            observe(
                &c,
                &f,
                &[
                    "pr_object_available",
                    "pr_object_restored",
                    "pr_artifact_boundary"
                ]
            ),
            [expected; 3]
        );
    }
}
#[test]
fn nonarchive_file_rejects_unverified_formats_and_missing_type() {
    for dl in ["download-artifact@v8", "download-artifact@v4"] {
        let f = Fixture::new();
        let p = nonarchive_pair(&f, "echo ok > result.txt", "ignored", dl);
        let legacy = parser::parse_workflows(&p).unwrap();
        assert!(
            legacy
                .diagnostics
                .iter()
                .any(|d| d.code == "artifact-format")
        );
        if dl.ends_with("v4") {
            assert!(
                parse_regular(&p)
                    .err()
                    .unwrap()
                    .contains("raw-artifact-single-file")
            );
            continue;
        }
        let mut opt = object_pair();
        opt.upload_file_roots = regular_upload();
        assert!(
            compiler::compile(parse_regular(&p).unwrap(), opt.clone())
                .err()
                .unwrap()
                .contains("no-object-candidate")
        );
        let p = nonarchive_pair(&f, "echo ok > result.txt", "result.txt", dl);
        opt.upload_file_roots.clear();
        assert!(
            compiler::compile(parse_regular(&p).unwrap(), opt)
                .err()
                .unwrap()
                .contains("upload_file_roots")
        );
        let raw = fs::read_to_string(&p[0]).unwrap();
        for path in [
            "'*.txt'",
            "folder/",
            "result.ZIP",
            "result.txt\n          overwrite: true",
            "other.txt",
        ] {
            fs::write(
                &p[0],
                raw.replace("path: result.txt", &format!("path: {path}")),
            )
            .unwrap();
            let mut roots = regular_upload();
            if path == "result.ZIP" {
                roots[0].path = "/workspace/result.ZIP".into();
            }
            let ir = parser::parse_with_upload_roots(
                &p,
                Some(16),
                &Default::default(),
                None,
                false,
                None,
                false,
                &roots,
            )
            .unwrap();
            assert!(
                ir.diagnostics.iter().any(|d| d.code == "artifact-format"),
                "{path}"
            );
        }
    }
}

const SAME_HEAD: &str = "github.event.workflow_run.head_repository.full_name == github.repository";

fn origin_inputs(f: &Fixture, event: &str, guard: &str) -> Vec<PathBuf> {
    let p = f.pair(event, "echo done", true);
    fs::write(
        &p[0],
        fs::read_to_string(&p[0])
            .unwrap()
            .replace("python build.py", "echo note > result.txt"),
    )
    .unwrap();
    fs::write(
        &p[1],
        fs::read_to_string(&p[1])
            .unwrap()
            .replace("  use:\n", &format!("  use:\n    if: {guard}\n")),
    )
    .unwrap();
    p
}

#[test]
fn workflow_origin_same_receipt_is_local_only_even_when_fork_is_free() {
    for (guard, local, external) in [
        (SAME_HEAD, true, false),
        (
            "github.repository != github.event.workflow_run.head_repository.full_name",
            false,
            true,
        ),
        (
            "github.event.workflow_run.head_repository.full_name == github.repository || github.event.workflow_run.event == 'pull_request'",
            true,
            true,
        ),
    ] {
        let f = Fixture::new();
        let p = origin_inputs(&f, "pull_request", guard);
        let mut opt = object_pair();
        opt.runs[0].fork = None;
        opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Boundary);
        let mut compiled = compiler::compile(parser::parse_workflows(&p).unwrap(), opt).unwrap();
        let [rec] = compiled.manifest.object_receipts.as_slice() else {
            panic!("one receipt")
        };
        assert!(!compiled.manifest.ir.diagnostics.iter().any(|d| matches!(
            d.code.as_str(),
            "expression" | "workflow-run-origin-unresolved"
        )));
        compiled.smv += &format!(
            "\nDEFINE\n  local_delivery := !fork_r0 & {};\n  foreign_delivery := fork_r0 & {};\n",
            rec.received, rec.received
        );
        assert_eq!(
            observe(
                &compiled,
                &f,
                &["local_delivery", "foreign_delivery", "pr_artifact_boundary"]
            ),
            [local, external, external],
            "{guard}"
        );
    }
}

#[test]
fn workflow_origin_compares_only_the_selected_parent() {
    let f = Fixture::new();
    let p = origin_inputs(&f, "pull_request", SAME_HEAD);
    let other = f.put(
        "second.yml",
        &fs::read_to_string(&p[0])
            .unwrap()
            .replace("name: Producer", "name: Other"),
    );
    fs::write(
        &p[1],
        fs::read_to_string(&p[1])
            .unwrap()
            .replace("[Producer]", "[Producer, Other]"),
    )
    .unwrap();
    for first_fork in [false, true] {
        let mut opt = fixed("pull_request");
        opt.runs[0].fork = Some(first_fork);
        opt.runs[1].fork = Some(!first_fork);
        opt.runs.push(RunRestriction {
            run: "run2".into(),
            workflow_present: Some(true),
            ..Default::default()
        });
        opt.trace_run_pair = Some([0, 2]);
        opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Objects);
        let c = compiler::compile(
            parser::parse_workflows(&[&p[0], &other, &p[1]]).unwrap(),
            opt,
        )
        .unwrap();
        let mut rec = c
            .manifest
            .object_receipts
            .iter()
            .filter(|r| r.key.job == 2)
            .collect::<Vec<_>>();
        rec.sort_by_key(|r| &r.key.object);
        assert_eq!(rec.len(), 2);
        assert_eq!(
            observe(&c, &Fixture::new(), &[&rec[0].received, &rec[1].received]),
            [!first_fork, first_fork]
        );
    }
}

#[test]
fn workflow_origin_non_pr_is_unknown_but_cannot_disagree_with_itself() {
    for (guard, possible) in [
        (SAME_HEAD, true),
        (
            "github.repository != github.event.workflow_run.head_repository.full_name",
            true,
        ),
        (
            "github.event.workflow_run.head_repository.full_name == github.repository && github.repository != github.event.workflow_run.head_repository.full_name",
            false,
        ),
    ] {
        let f = Fixture::new();
        let p = origin_inputs(&f, "push", guard);
        let mut opt = fixed("push");
        opt.trace_run_pair = Some([0, 1]);
        let c = compiler::compile(parser::parse_workflows(&p).unwrap(), opt).unwrap();
        assert!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "workflow-run-origin-unresolved")
        );
        assert_eq!(
            observe(&c, &f, &[&c.manifest.object_receipts[0].received]),
            [possible]
        );
    }
}

#[test]
fn workflow_origin_never_resolves_unrelated_fields_or_literal_names() {
    for raw in [
        "github.event.workflow_run.head_repository.name == github.repository",
        "github.event.workflow_run.head_repository.full_name == 'owner/example'",
    ] {
        let f = Fixture::new();
        let p = origin_inputs(&f, "pull_request", raw);
        let c = compiler::compile(parser::parse_workflows(&p).unwrap(), object_pair()).unwrap();
        assert!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "expression")
        );
    }
}

#[test]
fn workflow_origin_a_required_check_blocks_external_receipt_even_with_an_unknown_actor() {
    let actor = "github.event.workflow_run.actor.login == 'example'";
    for (op, possible) in [("&&", false), ("||", true)] {
        let f = Fixture::new();
        let p = origin_inputs(&f, "pull_request", &format!("{SAME_HEAD} {op} {actor}"));
        let c = compiler::compile(parser::parse_workflows(&p).unwrap(), object_pair()).unwrap();
        assert!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "expression")
        );
        assert_eq!(
            observe(&c, &f, &[&c.manifest.object_receipts[0].received]),
            [possible]
        );
    }
}

#[test]
fn workflow_origin_absent_event_differs_from_unknown_upstream() {
    for (trigger, unknown) in [
        ("push", false),
        (
            "\n  workflow_run:\n    workflows: [External]\n    types: [completed]",
            true,
        ),
    ] {
        let f = Fixture::new();
        let raw = format!(
            "on: {trigger}\njobs:\n  check:\n    if: {SAME_HEAD}\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo done\n"
        );
        let input = parser::parse_workflows(&[f.put("reader.yml", &raw)]).unwrap();
        let c = compiler::compile(
            input,
            Restrictions {
                operation_outcome: Some(true),
                disable_cancel_input: true,
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "workflow-run-origin-unresolved"),
            unknown
        );
        assert_eq!(
            observe(&c, &f, &["(pc_j0 = done)", "(pc_j0 = skipped)"]),
            [unknown, true]
        );
    }
}

fn possible_completion(
    c: &compiler::Compiled,
    check: &verification::CheckResult,
    name: &str,
) -> bool {
    let q = &c.manifest.properties[&format!("no_{name}")];
    let mut answers = check.properties.iter().filter(|p| p.expression == *q);
    let answer = answers.next().expect("missing classification");
    assert!(answers.next().is_none());
    !answer.value
}

#[test]
fn classify_completions_distinguishes_boundary_from_receipt_and_idle() {
    for (write, enabled, required) in [
        (true, true, true),
        (false, true, true),
        (true, false, true),
        (true, true, false),
    ] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "echo done", write);
        let s = fs::read_to_string(&p[0])
            .unwrap()
            .replace("python build.py", "echo note > result.txt")
            .replace(
                "      - uses:",
                &format!("      - if: {enabled}\n        uses:"),
            );
        fs::write(&p[0], s).unwrap();
        let mut opt = object_pair();
        opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Boundary);
        opt.disable_cancel_input = true;
        opt.require_artifact_selection = required;
        let prior = compiler::compile(parser::parse_workflows(&p).unwrap(), opt.clone()).unwrap();
        opt.classify_completions = true;
        let (c, r) = f.check(&p, opt);
        assert!(r.status.starts_with("completed-"), "{}", r.status);
        let checkpoints = r.completions.as_ref().unwrap();
        assert_eq!(checkpoints.len(), 2);
        for q in checkpoints.values() {
            assert_eq!(q.reachable, enabled);
            assert_eq!(q.on_entry.branch, enabled && write && !required);
            assert_eq!(
                q.yes_required_on_completion,
                enabled.then_some(write && required)
            );
            assert_eq!(q.no_required_on_completion, enabled.then_some(!write));
            assert_eq!(q.may_run_forever, enabled);
            assert!(!q.may_lose_completion);
        }
        assert!(
            c.smv
                .lines()
                .filter(|l| !l.starts_with("  boundary_outcome_")
                    && !l.starts_with("CTLSPEC NAME no_boundary_outcome_"))
                .eq(prior.smv.lines())
        );
        assert_eq!(c.manifest.primary_property, "no_pr_artifact_boundary");
        assert_eq!(!property(&r, "pr_object_restored"), enabled);
        for phase in ["saved", "sent"] {
            for (suffix, want) in [
                ("", enabled),
                ("_only_yes", enabled && write && required),
                ("_only_no", enabled && !write),
                ("_entry_only_yes", enabled && write && required),
                ("_entry_only_no", enabled && !write),
                ("_entry_branch", enabled && write && !required),
                ("_entry_stuck", false),
                ("_may_block", false),
                ("_may_diverge", enabled),
            ] {
                let name = format!("boundary_outcome_{phase}{suffix}");
                assert_eq!(
                    possible_completion(&c, &r, &name),
                    want,
                    "{name}: {write}/{enabled}/{required}"
                );
            }
        }
    }
}

#[test]
fn classify_completions_only_adds_properties_for_denied_outcomes() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    fs::write(
        &p[0],
        fs::read_to_string(&p[0])
            .unwrap()
            .replace("python build.py", "echo value > result.txt"),
    )
    .unwrap();
    let mut opt = explicit_denial("use", 1);
    opt.compare_initial_outcomes = true;
    let base = compiler::compile(parser::parse_workflows(&p).unwrap(), opt.clone()).unwrap();
    opt.classify_completions = true;
    let (c, r) = f.check(&p, opt);
    assert!(r.status.starts_with("completed-"), "{}", r.status);
    assert_eq!(
        c.manifest.properties.len(),
        base.manifest.properties.len() + 32
    );
    let old = c.smv.lines().filter(|l| {
        l.strip_prefix("CTLSPEC NAME ").is_none_or(|s| {
            base.manifest
                .properties
                .contains_key(s.split_whitespace().next().unwrap())
        })
    });
    assert!(old.eq(base.smv.lines()));
    let summaries = r.completions.as_ref().unwrap();
    assert_eq!(summaries.len(), 4);
    assert!(
        summaries
            .values()
            .all(|s| s.yes_required_on_completion == Some(true))
    );
    for name in [
        "denied_outcome_saved_entry_only_yes",
        "pr_outcome_saved_may_diverge",
        "pr_outcome_sent_may_block",
    ] {
        let result = verification::decision::verify(
            &f.root.join("model.smv"),
            &f.root.join(format!("{name}.log")),
            40,
            &format!("no_{name}"),
        )
        .unwrap();
        assert_eq!(
            result.formula_value,
            Some(!possible_completion(&c, &r, name))
        );
    }
    let mut bad = object_pair();
    bad.classify_completions = true;
    assert!(
        compiler::compile(parser::parse_workflows(&p).unwrap(), bad)
            .err()
            .unwrap()
            .contains("classify_completions")
    );
}

#[test]
fn overwrite_delete_assumption_only_removes_failed_deletions() {
    for split in [false, true] {
        for enabled in [true, false] {
            let f = Fixture::new();
            let p = f.pair("pull_request", "echo done", true);
            let mut src = fs::read_to_string(&p[0])
                .unwrap()
                .replace("python build.py", "echo first > result.txt");
            src += &format!(
                "      - uses: actions/upload-artifact@v4\n        if: {enabled}\n        continue-on-error: true\n        with: {{name: result, path: result.txt, overwrite: true}}\n"
            );
            fs::write(&p[0], src).unwrap();
            let mut opt = explicit_denial("use", 1);
            opt.split_artifact_overwrite = split;
            let base =
                compiler::compile(parser::parse_workflows(&p).unwrap(), opt.clone()).unwrap();
            assert!(!base.manifest.assume_overwrite_delete);
            opt.assume_overwrite_delete = true;
            let (c, r) = f.check(&p, opt);
            let rule = "TRANS artifact_delete_j0_s2";
            assert_eq!(c.smv.lines().filter(|l| *l == rule).count(), 1);
            assert!(c.smv.lines().filter(|l| *l != rule).eq(base.smv.lines()));
            assert_eq!(!property(&r, "denied_artifact_restored"), !enabled);
            assert!(!property(&r, "pr_object_restored"));
        }
    }
}

fn delivery_options() -> Restrictions {
    let mut opt = object_pair();
    opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Boundary);
    opt.disable_cancel_input = true;
    opt.require_artifact_selection = true;
    opt.classify_receipts = true;
    opt
}

#[test]
fn delivery_classification_keeps_the_deleted_generation_separate() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let first = fs::read_to_string(&p[0])
        .unwrap()
        .replace("python build.py", "echo item > result.txt");
    fs::write(&p[0],format!("{first}      - uses: actions/upload-artifact@v4\n        with: {{name: result, path: result.txt, overwrite: true}}\n")).unwrap();
    let mut opt = delivery_options();
    opt.assume_overwrite_delete = true;
    let (c, r) = f.check(&p, opt.clone());
    assert!(r.status.starts_with("completed-"), "{}", r.status);
    opt.classify_receipts = false;
    let baseline = compiler::compile(parser::parse_workflows(&p).unwrap(), opt).unwrap();
    let filtered = c
        .smv
        .lines()
        .filter(|l| !l.starts_with("  delivery_") && !l.starts_with("CTLSPEC NAME no_delivery_"))
        .collect::<Vec<_>>();
    assert_eq!(filtered, baseline.smv.lines().collect::<Vec<_>>());
    assert_eq!(
        c.manifest.properties.len(),
        baseline.manifest.properties.len() + 36
    );
    for (name, expected) in [
        ("object_0_saved", true),
        ("object_0_saved_entry_gain", false),
        ("object_0_saved_entry_missing", true),
        ("object_0_sent", false),
        ("object_1_saved_entry_missing", false),
        ("object_1_sent_entry_gain", true),
        ("object_1_saved_entry_both_received", false),
        ("object_1_saved_entry_three", false),
    ] {
        assert_eq!(
            possible_completion(&c, &r, &format!("delivery_{name}")),
            expected,
            "{name}"
        );
    }
}

#[test]
fn delivery_classification_distinguishes_skip_from_missing_and_any_gain_from_plain() {
    for (saved, second) in [(false, false), (true, false), (true, true)] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "echo done", false);
        let src = fs::read_to_string(&p[0])
            .unwrap()
            .replace("python build.py", "echo item > result.txt")
            .replace(
                "      - uses:",
                &format!("      - if: {saved}\n        uses:"),
            );
        fs::write(&p[0], src).unwrap();
        let dst = fs::read_to_string(&p[1]).unwrap();
        let other = dst.split_once("jobs:\n").unwrap().1.replace(
            "  use:",
            &format!(
                "  other:\n    if: {second}\n    permissions: {{actions: read, contents: write}}"
            ),
        );
        fs::write(&p[1], format!("{dst}{other}")).unwrap();
        let (c, r) = f.check(&p, delivery_options());
        assert!(r.status.starts_with("completed-"), "{}", r.status);
        for at in ["saved", "sent"] {
            for (suffix, expected) in [
                ("", saved),
                ("_entry_missing", false),
                ("_entry_gain", saved && second),
                ("_entry_plain", saved && !second),
                ("_entry_both_received", false),
                ("_entry_stuck", false),
            ] {
                let name = format!("delivery_object_0_{at}{suffix}");
                assert_eq!(
                    possible_completion(&c, &r, &name),
                    expected,
                    "{saved}/{second} {name}"
                );
            }
        }
    }
}

#[test]
fn delivery_classification_requires_the_artifact_boundary_policy() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", false);
    let mut opt = object_pair();
    opt.classify_receipts = true;
    let error = compiler::compile(parser::parse_workflows(&p).unwrap(), opt)
        .err()
        .unwrap();
    assert!(error.contains("classify_receipts"));
}

#[test]
fn delivery_initial_uses_the_same_permissions_and_preserves_all_other_queries() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let src = fs::read_to_string(&p[0])
        .unwrap()
        .replace("python build.py", "echo item > result.txt")
        .replace("contents: read", "contents: write");
    fs::write(&p[0], src).unwrap();
    let mut opt = delivery_options();
    opt.repository_visibility = Some("private".into());
    opt.send_write_tokens = None;
    opt.classify_completions = true;
    let before = compiler::compile(parser::parse_workflows(&p).unwrap(), opt.clone()).unwrap();
    opt.compare_initial_outcomes = true;
    let (c, r) = f.check(&p, opt);
    assert!(r.status.starts_with("completed-"), "{}", r.status);
    assert_eq!(
        c.manifest.properties.len(),
        before.manifest.properties.len() + 2
    );
    assert_eq!(
        c.smv
            .lines()
            .filter(|l| !l.contains("_same_initial :="))
            .collect::<Vec<_>>(),
        before.smv.lines().collect::<Vec<_>>()
    );
    for phase in ["saved", "sent"] {
        let base = format!("delivery_object_0_{phase}");
        for (suffix, want) in [
            ("_entry_gain", true),
            ("_entry_plain", true),
            ("_same_initial", false),
            ("_entry_both_received", false),
        ] {
            assert_eq!(
                possible_completion(&c, &r, &format!("{base}{suffix}")),
                want,
                "{base}{suffix}"
            );
        }
    }
    let expr = "no_delivery_object_0_saved_same_initial";
    let selected = verification::verify_selected(
        &f.root.join("model.smv"),
        &f.root.join("selected.log"),
        30,
        Default::default(),
        Default::default(),
        &[expr.into()],
    )
    .unwrap();
    assert!(selected.status.starts_with("completed-"));
    assert_eq!(selected.properties.len(), 1);
    assert_eq!(
        selected.properties[0].expression,
        c.manifest.properties[expr]
    );
    assert!(selected.properties[0].value);
}

#[test]
fn delivery_initial_does_not_enable_unrequested_classifications() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let mut opt = delivery_options();
    opt.classify_receipts = false;
    opt.classify_completions = true;
    opt.compare_initial_outcomes = true;
    let error = compiler::compile(parser::parse_workflows(&p).unwrap(), opt)
        .err()
        .unwrap();
    assert!(error.contains("classify_receipts"));
}

#[test]
fn exact_delivery_only_adds_queries_and_preserves_the_initial_comparison() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let src = fs::read_to_string(&p[0])
        .unwrap()
        .replace("python build.py", "echo item > result.txt")
        .replace("contents: read", "contents: write");
    fs::write(&p[0], src).unwrap();
    let mut opt = delivery_options();
    opt.repository_visibility = Some("private".into());
    opt.send_write_tokens = None;
    opt.compare_initial_outcomes = true;
    opt.classify_completions = true;
    let before = compiler::compile(parser::parse_workflows(&p).unwrap(), opt.clone()).unwrap();
    opt.classify_receipts = false;
    opt.exact_receipt_outcomes = true;
    let (c, r) = f.check(&p, opt);
    assert!(r.status.starts_with("completed-"), "{}", r.status);
    assert_eq!(
        c.manifest.properties.len(),
        before.manifest.properties.len() + 12
    );
    assert_eq!(
        c.smv
            .lines()
            .filter(|l| !l.contains("_entry_exact_"))
            .collect::<Vec<_>>(),
        before.smv.lines().collect::<Vec<_>>()
    );
    let summary = r.deliveries.as_ref().unwrap();
    let item = &summary["object_0"];
    for point in [&item.saved, &item.sent] {
        assert_eq!(point.both_from_same_initial, Some(false));
        let ends = &point.from_entry.as_ref().unwrap().exact_endings;
        assert_eq!(ends, &Some(vec![vec!["gain"], vec!["plain"]]));
    }
}

#[test]
fn exact_delivery_requires_boundary_and_is_off_by_default() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo done", true);
    let mut opt = object_pair();
    assert!(
        serde_json::to_value(&opt)
            .unwrap()
            .get("exact_receipt_outcomes")
            .is_none()
    );
    opt.exact_receipt_outcomes = true;
    let msg = compiler::compile(parser::parse_workflows(&p).unwrap(), opt)
        .err()
        .unwrap();
    assert!(msg.contains("boundary"), "{msg}");
}

#[test]
fn observed_workflow_head_literals_select_only_the_bound_run() {
    const ID: &str = "abcdef1234567890abcdef1234567890abcdef12";
    let sha = "github.event.workflow_run.head_sha";
    let repo = "github.event.workflow_run.head_repository.full_name";
    for (guard, expected) in [
        (
            format!("('{ID}' == {sha}) && {repo} == 'ExAmPlE/Fork'"),
            true,
        ),
        (
            format!("{sha} == 'different' || 'example/fork' != {repo}"),
            false,
        ),
        (format!("{repo} == 'elsewhere/fork'"), false),
        (
            format!("{repo} != 'elsewhere/fork' && {sha} != 'different'"),
            true,
        ),
        (format!("{repo} == github.repository"), false),
    ] {
        let f = Fixture::new();
        let paths = origin_inputs(&f, "pull_request", &guard);
        let mut opt = object_pair();
        opt.github_repository = Some("example/base".into());
        opt.runs[0].github_head_repository = Some("example/fork".into());
        opt.runs[0].github_head_sha = Some(ID.to_ascii_uppercase());
        opt.runs[0].fork = None;
        opt.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Boundary);
        let c = compiler::compile(parser::parse_workflows(&paths).unwrap(), opt).unwrap();
        assert!(
            !c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "expression"),
            "{guard}"
        );
        assert_eq!(
            observe(
                &c,
                &f,
                &[
                    &c.manifest.object_receipts[0].received,
                    "pr_artifact_boundary"
                ]
            ),
            [expected, expected],
            "{guard}"
        );
    }
}

#[test]
fn observed_workflow_head_rejects_inconsistent_inputs_and_ignores_the_reader_head() {
    let f = Fixture::new();
    let paths = origin_inputs(
        &f,
        "pull_request",
        "github.event.workflow_run.head_sha == 'x'",
    );
    let ir = parser::parse_workflows(&paths).unwrap();
    let mut opt = object_pair();
    opt.github_repository = Some("acme/source".into());
    opt.runs[1].github_head_sha = Some("a".repeat(40));
    let c = compiler::compile(ir.clone(), opt.clone()).unwrap();
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "expression")
    );
    for invalid in ["abc", &"x".repeat(40)] {
        let mut bad = opt.clone();
        bad.runs[0].github_head_sha = Some(invalid.into());
        assert!(compiler::compile(ir.clone(), bad).is_err());
    }
    for invalid in ["no-owner", "a/b/c", "Acme/Source"] {
        let mut bad = opt.clone();
        bad.runs[0].github_head_repository = Some(invalid.into());
        assert!(compiler::compile(ir.clone(), bad).is_err());
    }
}

#[test]
fn observed_workflow_head_uses_the_upstream_selector_for_multiple_sources() {
    let f = Fixture::new();
    let p = origin_inputs(
        &f,
        "pull_request",
        &format!("github.event.workflow_run.head_sha == '{}'", "b".repeat(40)),
    );
    let extra = f.put(
        "second.yml",
        &fs::read_to_string(&p[0])
            .unwrap()
            .replace("name: Producer", "name: Other"),
    );
    fs::write(
        &p[1],
        fs::read_to_string(&p[1])
            .unwrap()
            .replace("[Producer]", "[Producer, Other]"),
    )
    .unwrap();
    let mut r = fixed("pull_request");
    r.runs[0].github_head_sha = Some("a".repeat(40));
    r.runs[1].github_head_sha = Some("b".repeat(40));
    r.runs.push(RunRestriction {
        run: "run2".into(),
        workflow_present: Some(true),
        ..Default::default()
    });
    r.trace_run_pair = Some([0, 2]);
    r.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Objects);
    let ir = parser::parse_workflows(&[&p[0], &extra, &p[1]]).unwrap();
    let c = compiler::compile(ir.clone(), r.clone()).unwrap();
    let mut receipts = c.manifest.object_receipts.iter().collect::<Vec<_>>();
    receipts.sort_by_key(|r| &r.key.object);
    assert_eq!(receipts.len(), 2);
    assert_eq!(
        observe(&c, &f, &[&receipts[0].received, &receipts[1].received]),
        [false, true]
    );
    r.runs[1].github_head_sha = None;
    let open = compiler::compile(ir, r).unwrap();
    assert!(
        open.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "expression")
    );
}
