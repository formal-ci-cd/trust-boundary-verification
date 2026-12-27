use super::*;

fn pipeline(step: &str) -> String {
    format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo test > note.txt\n      - {step}\n"
    )
}

#[test]
fn do_not_assume_background_upload_finishes_before_successor() {
    for input in ["true", "'${{ matrix.bg }}'", "null", "'false'"] {
        let f = Fixture::new();
        let p=f.put("input.yml",&pipeline(&format!(
            "uses: actions/upload-artifact@v4\n        with: {{name: report, path: note.txt}}\n        background: {input}\n      - run: echo done")));
        let msg = parser::parse_workflows(&[p]).err().unwrap();
        assert!(
            msg.contains("unsupported-step-scheduling")
                && msg.contains("jobs.build.steps[1].background"),
            "{msg}"
        );
    }
}

#[test]
fn asynchronous_controls_are_not_empty_steps() {
    for block in [
        "wait: other",
        "wait-all:",
        "cancel: other",
        "parallel: [{run: echo ok}, {run: echo more}]",
        "Background: true\n        run: echo ok",
    ] {
        let f = Fixture::new();
        let p = f.put("flow.yml", &pipeline(block));
        let msg = parser::parse_workflows(&[p]).err().unwrap();
        let key = block.split_once(':').unwrap().0;
        assert!(
            msg.contains("unsupported-step-scheduling") && msg.contains(&format!("steps[1].{key}")),
            "{msg}"
        );
    }
}

#[test]
fn false_background_keeps_the_sequential_model_and_nested_names_are_not_controls() {
    let f = Fixture::new();
    let action = "name: parallel\n        env: {wait: ready, cancel: off}\n        run: echo background parallel";
    let a = f.put("a.yml", &pipeline(action));
    let b = f.put(
        "b.yml",
        &pipeline(&format!("{action}\n        background: false")),
    );
    let render = |p| {
        let ir = parser::parse_workflows(&[p]).unwrap();
        assert!(!ir.diagnostics.iter().any(|d| d.code == "step-key"));
        compiler::compile(ir, Restrictions::default()).unwrap().smv
    };
    assert_eq!(render(a), render(b));
}

#[test]
fn reusable_workflow_cannot_hide_a_background_step() {
    let f = Fixture::new();
    let path = "lab/repo/.github/workflows/build.yml@v1";
    let callee = f.put(
        "build.yml",
        &pipeline("run: echo start\n        background: true")
            .replace("on: push", "on: workflow_call"),
    );
    let caller = f.put(
        "caller.yml",
        &format!("on: push\njobs:\n  call:\n    uses: {path}\n"),
    );
    let sources = std::collections::BTreeMap::from([(path.to_owned(), callee)]);
    let msg = parser::parse_workflows_with_sources(&[caller], Some(32), &sources)
        .err()
        .unwrap();
    assert!(
        msg.contains("unsupported-step-scheduling") && msg.contains("steps[1].background"),
        "{msg}"
    );
}

const UPLOAD: &str =
    "uses: actions/upload-artifact@v4\n          with: {name: report, path: note.txt}";
fn group(two: &str) -> String {
    format!("parallel:\n        - {UPLOAD}\n        - {two}")
}

fn one_push() -> Restrictions {
    let mut r = fixed("push");
    r.runs.truncate(1);
    r
}

fn build_group(f: &Fixture, step: &str, present: bool) -> compiler::Compiled {
    let p = f.put("parallel.yml", &pipeline(step));
    let ir = parser::parse_workflows(&[p]).unwrap();
    let mut r = one_push();
    r.disable_cancel_input = true;
    r.trace_upload_presence = true;
    r.assume_upload_present = present;
    compiler::compile(ir, r).unwrap()
}

#[test]
fn same_name_winner_is_the_selected_child_and_job_fails_only_at_join() {
    let f = Fixture::new();
    let c = build_group(&f, &group(UPLOAD), true);
    let children = &c.manifest.ir.jobs[0].steps;
    assert_eq!(children.len(), 3);
    for (i, child) in children[1..].iter().enumerate() {
        assert!(child.source.ends_with(&format!(".steps[1].parallel[{i}]")));
        let g = child.parallel.unwrap();
        assert_eq!((g.first, g.count), (1, 2));
    }
    for (won, other) in [(0, 1), (1, 0)] {
        assert!(!additional_property(
            &f,
            &c,
            &format!("AG !(object_{won} & !object_{other} & pc_j0 = failed)")
        ));
    }
    assert!(additional_property(&f, &c, "AG !(object_0 & object_1)"));
    assert!(additional_property(&f, &c, "AG !(pc_j0 = done)"));
    assert!(additional_property(
        &f,
        &c,
        "AG !(pc_j0 = s1 & had_failure_j0)"
    ));
}

#[test]
fn join_respects_earlier_failure_and_runs_remaining_children_before_normal_steps() {
    let f = Fixture::new();
    let third = UPLOAD.replace("report", "other");
    let step = format!(
        "{}\n        - {third}\n      - run: echo normal\n      - if: always()\n        run: echo after",
        group(UPLOAD)
    );
    let c = build_group(&f, &step, true);
    let steps = &c.manifest.ir.jobs[0].steps;
    assert!(steps[4].source.ends_with(".steps[2]"));
    assert!(steps[5].source.ends_with(".steps[3]"));
    let value = workflow_smv::smv::atom;
    // 2件目の衝突が先に確定していても，3件目を必ず試行できる．
    assert!(!additional_property(
        &f,
        &c,
        &format!(
            "AG !(pc_j0 = s1 & outcome_j0_s2 = {} & outcome_j0_s3 = {})",
            value("failure"),
            value("pending")
        )
    ));
    assert!(additional_property(
        &f,
        &c,
        "AG (pc_j0 = s4 -> (object_2 & had_failure_j0))"
    ));
    assert!(!additional_property(
        &f,
        &c,
        &format!(
            "AG !(pc_j0 = failed & object_2 & outcome_j0_s4 = {} & outcome_j0_s5 = {})",
            value("skipped"),
            value("success")
        )
    ));
    assert!(additional_property(
        &f,
        &c,
        "AG (pc_j0 = failed -> object_2)"
    ));
}

#[test]
fn soft_failure_keeps_raw_result_and_the_final_step_can_change_job_status() {
    let f = Fixture::new();
    let step = group(&format!("{UPLOAD}\n          continue-on-error: true"));
    let c = build_group(&f, &step, true);
    let value = workflow_smv::smv::atom;
    assert!(!additional_property(
        &f,
        &c,
        &format!(
            "AG !(pc_j0 = done & object_0 & outcome_j0_s2 = {} & conclusion_j0_s2 = {})",
            value("failure"),
            value("success")
        )
    ));
    assert!(!additional_property(
        &f,
        &c,
        "AG !(pc_j0 = failed & object_1)"
    ));
    assert!(additional_property(&f, &c, "AG !(pc_j0 = done & object_1)"));
}

#[test]
fn previous_failure_skips_the_entire_group() {
    let f = Fixture::new();
    let step = format!(
        "uses: actions/upload-artifact@v4\n        with: {{name: absent, path: missing.txt, if-no-files-found: error}}\n      - {}",
        group(UPLOAD)
    );
    let c = build_group(&f, &step, false);
    let skipped = workflow_smv::smv::atom("skipped");
    assert!(!additional_property(
        &f,
        &c,
        &format!("AG !(pc_j0 = failed & outcome_j0_s2 = {skipped} & outcome_j0_s3 = {skipped})")
    ));
    assert!(additional_property(&f, &c, "AG !(object_1 | object_2)"));
}

#[test]
fn missing_group_member_does_not_prevent_an_independent_member_from_saving_first() {
    let f = Fixture::new();
    let step = group(
        &UPLOAD
            .replace("note.txt", "missing.txt")
            .replace("report", "missing"),
    );
    let c = build_group(&f, &step, true);
    assert!(!additional_property(&f, &c, "AG !object_0"));
    assert!(additional_property(&f, &c, "AG !object_1"));
    assert!(additional_property(&f, &c, "AG !(pc_j0 = done)"));
}

#[test]
fn parallel_group_limits_and_assumptions_are_enforced() {
    let f = Fixture::new();
    for width in [1, 10, 11] {
        let step = format!(
            "parallel:\n{}",
            format!("        - {UPLOAD}\n").repeat(width)
        );
        let p = f.put(&format!("width{width}.yml"), &pipeline(&step));
        let parsed = parser::parse_workflows(&[p]);
        if width > 10 {
            assert!(
                parsed
                    .err()
                    .unwrap()
                    .contains("unsupported-step-scheduling")
            );
        } else {
            let ir = parsed.unwrap();
            assert!(
                compiler::compile(ir.clone(), one_push())
                    .err()
                    .unwrap()
                    .contains("unsupported-step-scheduling")
            );
            let mut opts = one_push();
            opts.disable_cancel_input = true;
            assert!(compiler::compile(ir, opts).is_ok());
        }
    }
    for suffix in [
        "\n          if: true",
        "\n          background: true",
        "\n          continue-on-error: '${{ true }}'",
    ] {
        let p = f.put(
            "dynamic.yml",
            &pipeline(&group(&format!("{UPLOAD}{suffix}"))),
        );
        assert!(
            parser::parse_workflows(&[p])
                .err()
                .unwrap()
                .contains("unsupported-step-scheduling")
        );
    }
    for bad in [
        "name: report, overwrite: true",
        "name: '${{ matrix.name }}'",
    ] {
        let p = f.put(
            "other.yml",
            &pipeline(&group(&UPLOAD.replace("name: report", bad))),
        );
        assert!(
            parser::parse_workflows(&[p])
                .err()
                .unwrap()
                .contains("unsupported-step-scheduling")
        );
    }
}

fn bg(id: &str) -> String {
    format!(
        "id: {id}\n        background: true\n        uses: actions/upload-artifact@v4\n        with: {{name: report, path: note.txt}}"
    )
}

#[test]
fn implicit_all_and_reverse_wait_are_the_same_race() {
    use workflow_smv::ir::UploadJoin::*;
    let f = Fixture::new();
    let first = bg("a");
    let second = bg("b");
    let ordinary = build_group(&f, &group(UPLOAD), true);
    for (suffix, join) in [
        ("", Implicit),
        ("\n      - wait-all:", WaitAll { step: 3 }),
        (
            "\n      - name: finish\n        wait: [b, a]",
            Wait { step: 3 },
        ),
    ] {
        let c = build_group(&f, &format!("{first}\n      - {second}{suffix}"), true);
        let steps = &c.manifest.ir.jobs[0].steps;
        assert_eq!(steps.len(), 3);
        for (i, s) in steps.iter().enumerate().skip(1) {
            assert!(s.source.ends_with(&format!(".steps[{i}]")));
            assert_eq!(s.parallel.unwrap().join, Some(join));
        }
        assert_eq!(ordinary.smv, c.smv);
    }
}

#[test]
fn two_waits_retain_original_positions_and_explicit_ids_after_a_barrier() {
    let f = Fixture::new();
    let step = format!(
        "{}\n      - wait: a\n      - {}\n      - wait-all:\n      - run: echo skipped\n      - if: always() && steps.b.outcome == 'failure'\n        run: echo after",
        bg("a"),
        bg("b")
    );
    let c = build_group(&f, &step, true);
    let steps = &c.manifest.ir.jobs[0].steps;
    assert_eq!(steps.len(), 5);
    for (s, i) in steps.iter().zip([0, 1, 3, 5, 6]) {
        assert!(s.source.ends_with(&format!(".steps[{i}]")));
    }
    assert_eq!(steps[2].parallel.unwrap().first, 2);
    let value = workflow_smv::smv::atom;
    assert!(additional_property(&f, &c, "AG !object_1"));
    assert!(!additional_property(
        &f,
        &c,
        &format!(
            "AG !(pc_j0 = failed & object_0 & outcome_j0_s3 = {} & outcome_j0_s4 = {})",
            value("skipped"),
            value("success")
        )
    ));
}

#[test]
fn explicit_wait_does_not_mask_or_create_failure() {
    let f = Fixture::new();
    let pair = format!(
        "{}\n      - {}\n        continue-on-error: true\n      - wait: [a,b]",
        bg("a"),
        bg("b")
    );
    let c = build_group(&f, &pair, true);
    assert!(!additional_property(
        &f,
        &c,
        "AG !(pc_j0 = done & object_0)"
    ));
    assert!(!additional_property(
        &f,
        &c,
        "AG !(pc_j0 = failed & object_1)"
    ));
    let missing = format!(
        "uses: actions/upload-artifact@v4\n        with: {{name: absent, path: missing.txt, if-no-files-found: error}}\n      - {pair}"
    );
    let d = build_group(&f, &missing, false);
    assert!(additional_property(&f, &d, "AG !(object_1 | object_2)"));
    assert!(!additional_property(&f, &d, "AG !(pc_j0 = failed)"));
}

#[test]
fn background_controls_preserve_unsupported_cases() {
    let f = Fixture::new();
    let pair = format!("{}\n      - {}", bg("one"), bg("two"));
    let mut rows = vec![
        pair.replace("id: two", "id: ONE"),
        pair.replace("id: two", "id: '${{ matrix.name }}'"),
        pair.replace("id: two", "if: true"),
        pair.replace("path: note.txt", "path: note.txt, overwrite: true"),
        pair.replace("note.txt", "'${{ matrix.file }}'"),
        format!("{}\n      - wait: one", pair.replace("id: two", "name: x")),
        (0..11)
            .map(|i| bg(&format!("s{i}")))
            .collect::<Vec<_>>()
            .join("\n      - "),
    ];
    for barrier in [
        "wait: one",
        "wait: [one, one]",
        "wait: [two, other]",
        "wait: [two, one, three]",
        "wait: []",
        "wait: [one,two]\n        if: true",
        "wait-all: yes",
        "wait-all:\n        id: seen",
        "wait-all:\n        continue-on-error: true",
        "wait-all:\n      - wait: two",
        "cancel: one",
        "run: echo meanwhile\n      - wait-all:",
    ] {
        rows.push(format!("{pair}\n      - {barrier}"));
    }
    for row in rows {
        let p = f.put("neg.yml", &pipeline(&row));
        let e = parser::parse_workflows(&[p])
            .err()
            .unwrap_or_else(|| panic!("{row}"));
        assert!(e.contains("unsupported-step-scheduling"), "{e}");
    }
    let p = f.put("normal.yml", &pipeline(&pair));
    let ir = parser::parse_workflows(&[p]).unwrap();
    assert!(
        compiler::compile(ir, one_push())
            .err()
            .unwrap()
            .contains("unsupported-step-scheduling")
    );
}

fn fg(id: &str) -> String {
    bg(id).replace("        background: true\n", "")
}

fn mixed(members: &[String], wait: &str) -> String {
    format!("{}\n      - {wait}", members.join("\n      - "))
}

#[test]
fn mixed_group_waits_only_for_the_started_background_members() {
    let f = Fixture::new();
    let members = [bg("a"), fg("b"), bg("c"), fg("d")];
    let c = build_group(&f, &mixed(&members, "wait: [c,a]"), true);
    let g = c.manifest.ir.jobs[0].steps[4].parallel.unwrap();
    assert_eq!(g.foreground_mask, Some(0b1010));
    assert_eq!(g.count, 4);
    let value = workflow_smv::smv::atom;
    for later in [3, 4] {
        // cとdはbに先着できない．bが失敗した場合は両方とも起動しない．
        assert!(additional_property(
            &f,
            &c,
            &format!(
                "AG (outcome_j0_s2 = {} -> outcome_j0_s{later} = {})",
                value("pending"),
                value("pending")
            )
        ));
        assert!(additional_property(
            &f,
            &c,
            &format!(
                "AG !(pc_j0 = failed & object_0 & outcome_j0_s{later} != {})",
                value("skipped")
            )
        ));
        assert!(additional_property(
            &f,
            &c,
            &format!("AG !object_{}", later - 1)
        ));
    }
    assert!(!additional_property(
        &f,
        &c,
        "AG !(pc_j0 = failed & object_0)"
    ));
    assert!(!additional_property(
        &f,
        &c,
        "AG !(pc_j0 = failed & object_1)"
    ));
    for wait in ["wait: [a,b,c,d]", "wait: b", "wait: [a,b]", "wait: c"] {
        let p = f.put("invalid.yml", &pipeline(&mixed(&members, wait)));
        assert!(
            parser::parse_workflows(&[p])
                .err()
                .unwrap()
                .contains("unsupported-step-scheduling")
        );
    }
}

#[test]
fn failing_foreground_skips_unstarted_uploads_but_keeps_in_flight_background() {
    let f = Fixture::new();
    let group = |soft: &str| {
        mixed(
            &[
                bg("slow").replace("report", "older"),
                bg("blocker"),
                fg("now") + soft,
                bg("new").replace("report", "later"),
            ],
            "wait-all:",
        )
    };
    let hard = build_group(&f, &group(""), true);
    let v = workflow_smv::smv::atom;
    assert!(!additional_property(
        &f,
        &hard,
        &format!(
            "AG !(outcome_j0_s1 = {} & outcome_j0_s3 = {})",
            v("pending"),
            v("failure")
        )
    ));
    assert!(!additional_property(
        &f,
        &hard,
        &format!(
            "AG !(pc_j0 = failed & object_1 & object_0 & outcome_j0_s4 = {})",
            v("skipped")
        )
    ));
    assert!(additional_property(&f, &hard, "AG !(object_1 & object_3)"));
    // 前景が先着していれば背景の失敗は待ちまで伝播せず，新しい保存は起動する．
    assert!(!additional_property(
        &f,
        &hard,
        "AG !(pc_j0 = failed & object_2 & object_3)"
    ));
    let soft = build_group(&f, &group("\n        continue-on-error: true"), true);
    assert!(!additional_property(
        &f,
        &soft,
        "AG !(pc_j0 = done & object_0 & object_1 & object_3)"
    ));
    assert!(additional_property(
        &f,
        &soft,
        "AG (pc_j0 = done -> object_3)"
    ));
}

#[test]
fn a_single_foreground_can_finish_before_an_earlier_background_upload() {
    let f = Fixture::new();
    let members = [bg("one"), fg("two")];
    let implicit = build_group(&f, &members.join("\n      - "), true);
    let explicit = build_group(&f, &mixed(&members, "wait: one"), true);
    assert_eq!(implicit.smv, explicit.smv);
    assert!(!additional_property(&f, &implicit, "AG !object_0"));
    assert!(!additional_property(&f, &implicit, "AG !object_1"));
    assert!(additional_property(
        &f,
        &implicit,
        "AG !(object_0 & object_1)"
    ));
}

#[test]
fn failed_foreground_skips_in_source_order_while_an_old_background_is_pending() {
    let f = Fixture::new();
    let step = mixed(
        &[
            bg("old"),
            fg("err").replace(
                "path: note.txt",
                "path: absent.txt, if-no-files-found: error",
            ),
            bg("third"),
            bg("fourth"),
        ],
        "wait-all:",
    );
    let c = build_group(&f, &step, false);
    let v = workflow_smv::smv::atom;
    let skipped = v("skipped");
    let pending = v("pending");
    assert!(additional_property(
        &f,
        &c,
        &format!("AG !(outcome_j0_s4 = {skipped} & outcome_j0_s3 = {pending})")
    ));
    assert!(!additional_property(
        &f,
        &c,
        &format!(
            "AG !(outcome_j0_s4 = {skipped} & outcome_j0_s3 = {skipped} & outcome_j0_s1 = {pending})"
        )
    ));
    assert!(!additional_property(
        &f,
        &c,
        "AG !(pc_j0 = failed & object_0)"
    ));
}

#[test]
fn upload_name_validation_is_after_the_no_files_branch() {
    let f = Fixture::new();
    let invalid = fg("target").replace("name: report", "name: 'note/part'");
    let v = workflow_smv::smv::atom;
    for (path, policy, end) in [
        ("note.txt", "warn", "failed"),
        ("absent.txt", "warn", "done"),
        ("absent.txt", "ignore", "done"),
        ("absent.txt", "error", "failed"),
    ] {
        let row = invalid.replace(
            "path: note.txt",
            &format!("path: {path}, if-no-files-found: {policy}"),
        );
        let c = build_group(&f, &row, false);
        assert!(additional_property(&f, &c, "AG !object_0"));
        assert!(!additional_property(
            &f,
            &c,
            &format!("AG !(pc_j0 = {end})")
        ));
    }
    let mixed = mixed(
        &[bg("normal"), invalid + "\n        continue-on-error: true"],
        "wait-all:",
    );
    let c = build_group(&f, &mixed, true);
    assert!(additional_property(&f, &c, "AG !object_1"));
    assert!(!additional_property(
        &f,
        &c,
        &format!(
            "AG !(pc_j0 = done & object_0 & outcome_j0_s2 = {} & conclusion_j0_s2 = {})",
            v("failure"),
            v("success")
        )
    ));
}

#[test]
fn invalid_name_does_not_issue_an_artifact_id() {
    let f = Fixture::new();
    let raw = fg("part")
        + "\n        continue-on-error: true\n      - uses: actions/download-artifact@v8\n        with:\n          artifact-ids: '${{ steps.part.outputs.artifact-id }}'\n          path: inbox";
    for (name, issued) in [("part-a", true), ("part/a", false)] {
        let c = build_group(
            &f,
            &raw.replace("name: report", &format!("name: {name}")),
            true,
        );
        assert!(c.smv.contains("artifact_id_issued_j0_s1"));
        assert_eq!(
            !additional_property(&f, &c, "AG !artifact_id_issued_j0_s1"),
            issued
        );
        assert_eq!(!additional_property(&f, &c, "AG !object_0"), issued);
    }
}

#[test]
fn activity_literals_dont_expand_pr_domain() {
    for (condition, expected) in [
        ("github.event.action == 'opened'", true),
        ("github.event.action == ''", false),
        ("github.event.action == 'synchronize'", false),
    ] {
        let f = Fixture::new();
        let p=f.put("producer.yml",&format!("on:\n  pull_request:\n    types: [opened]\njobs:\n  save:\n    if: {condition}\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok > note.txt\n"));
        let ir = parser::parse_workflows(&[p]).unwrap();
        let c = compiler::compile(ir, Restrictions::default()).unwrap();
        assert!(c.smv.contains(&format!(
            "activity_r0 : {{{}}};",
            workflow_smv::smv::atom("opened")
        )));
        assert_eq!(!additional_property(&f, &c, "AG !(pc_j0 = done)"), expected);
    }
}

#[test]
fn activity_literals_dont_admit_requested_as_completed() {
    let f = Fixture::new();
    for activity in ["requested", "in_progress", "completed"] {
        let a=f.put("first.yml","name: Sender\non: pull_request\njobs:\n  send:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n");
        let b=f.put("second.yml",&format!("on:\n  workflow_run:\n    types: [{activity}]\n    workflows: [Sender]\njobs:\n  read:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"));
        let ir = parser::parse_workflows(&[a, b]).unwrap();
        assert_eq!(
            ir.diagnostics
                .iter()
                .any(|d| d.code == "workflow-run-activity"),
            activity != "completed"
        );
        let c = compiler::compile(ir, Restrictions::default()).unwrap();
        assert!(c.smv.contains(&format!(
            "activity_r1 : {{{}}};",
            workflow_smv::smv::atom(activity)
        )));
        assert_eq!(
            !additional_property(&f, &c, "AG !(pc_j1 = done)"),
            activity == "completed"
        );
    }
}
