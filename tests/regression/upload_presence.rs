//! 保存対象の存在を，step への到達・成否・保存物の存在と区別する対照．
use super::*;
use workflow_smv::smv::atom;

fn fixture(steps: &str, strict: bool, successful: Option<bool>) -> (Fixture, compiler::Compiled) {
    let f = Fixture::new();
    let p = f.put(
        "check.yml",
        &format!("on: push\njobs:\n  sample:\n    runs-on: ubuntu-latest\n    steps:\n{steps}\n"),
    );
    let (c, result) = f.check(
        &[p],
        Restrictions {
            assume_upload_present: strict,
            trace_upload_presence: !strict,
            trace_member_receipts: true,
            operation_outcome: successful,
            ..Default::default()
        },
    );
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert_eq!(result.properties.len(), c.manifest.properties.len());
    for row in &c.manifest.upload_presence {
        assert_eq!(row.assumed, strict && !row.objects.is_empty());
    }
    (f, c)
}

fn reach(f: &Fixture, c: &compiler::Compiled, target: &str) -> bool {
    additional_property(f, c, &format!("EF ({target})"))
}

const SAVE: &str =
    "      - uses: actions/upload-artifact@v4\n        with: {name: test, path: a.txt}";
const WRITE: &str = "      - run: echo yes > a.txt";

#[test]
fn parent_file_blocks_search_only_while_present() {
    for (init, fails) in [
        ("      - run: echo text > root", true),
        ("      - if: false\n        run: echo text > root", false),
        (
            "      - run: |\n          echo text > root\n          rm root",
            false,
        ),
    ] {
        let steps = format!(
            "{init}\n{WRITE}\n      - uses: actions/upload-artifact@v4\n        with:\n          name: example\n          path: |\n            root/sub/a.txt\n            a.txt"
        );
        for strict in [false, true] {
            let (f, c) = fixture(&steps, strict, Some(true));
            let row = &c.manifest.upload_presence[0];
            assert_eq!(reach(&f, &c, row.selector_error.as_ref().unwrap()), fails);
            assert!(!reach(&f, &c, &row.empty));
            assert_eq!(reach(&f, &c, "pc_j0 = failed & !object_0"), fails);
            assert_eq!(reach(&f, &c, "pc_j0 = done & object_0"), !fails);
        }
    }
}

#[test]
fn failed_search_cannot_delete_the_previous_artifact() {
    let steps = format!(
        "{WRITE}\n{SAVE}\n      - run: echo text > root\n      - uses: actions/upload-artifact@v4\n        with:\n          name: test\n          overwrite: true\n          path: |\n            root/sub/a.txt\n            a.txt"
    );
    let (f, c) = fixture(&steps, false, Some(true));
    assert!(reach(&f, &c, "pc_j0 = failed & object_0 & !object_1"));
    assert!(!reach(&f, &c, "object_1 | (pc_j0 = failed & !object_0)"));
}

#[test]
fn cache_save_search_error_does_not_create_a_partial_archive_or_fail_the_job() {
    let steps = format!(
        "{WRITE}\n      - run: echo text > root\n      - uses: actions/cache/save@v4\n        with:\n          key: test\n          path: |\n            root/sub/a.txt\n            a.txt"
    );
    let (f, c) = fixture(&steps, false, Some(true));
    assert!(reach(&f, &c, "pc_j0 = done"));
    assert!(!reach(&f, &c, "object_0 | pc_j0 = failed"));
}

#[test]
fn observing_is_inert_and_assumption_only_filters_transitions() {
    let text = format!("      - run: make\n{SAVE}");
    let (f, c) = fixture(&text, false, Some(true));
    let (g, d) = fixture(&text, true, Some(true));
    let empty = "pc_j0 = done & !object_0";
    for (f, c) in [(&f, &c), (&g, &d)] {
        assert!(reach(
            f,
            c,
            "pc_j0 = done & object_0 & upload_j0_s1_attempted"
        ));
        assert!(reach(f, c, "upload_j0_s1_empty"));
        assert!(reach(f, c, "upload_j0_s1_available"));
    }
    assert!(reach(&f, &c, empty));
    assert!(!reach(&g, &d, empty));
    let pure = d
        .smv
        .lines()
        .filter(|s| !s.starts_with("TRANS actor = 1 -> !upload_"))
        .collect::<Vec<_>>()
        .join("\n");
    assert_eq!(pure, c.smv.trim_end());
}

#[test]
fn no_producer_or_removed_file_is_not_evidence_of_safety() {
    for (text, s) in [
        (SAVE.to_string(), 0),
        (format!("{WRITE}\n      - run: rm a.txt\n{SAVE}"), 2),
    ] {
        let (f, c) = fixture(&text, true, Some(true));
        assert!(reach(&f, &c, &format!("upload_j0_s{s}_empty")));
        assert!(!reach(
            &f,
            &c,
            &format!("upload_j0_s{s}_attempted | object_0")
        ));
        assert!(!reach(&f, &c, "pc_j0 = done"));
    }
}

#[test]
fn skipped_upload_does_not_require_a_file() {
    let text = SAVE.replace("        with:", "        if: false\n        with:");
    let (f, c) = fixture(&text, true, Some(true));
    assert!(reach(
        &f,
        &c,
        "pc_j0 = done & !object_0 & !upload_j0_s0_attempted"
    ));
    assert!(!reach(
        &f,
        &c,
        "upload_j0_s0_empty | upload_j0_s0_available"
    ));
}

#[test]
fn existing_file_does_not_force_upload_success_or_remove_collision() {
    let (f, c) = fixture(&format!("{WRITE}\n{SAVE}"), true, None);
    assert!(reach(
        &f,
        &c,
        &format!(
            "upload_j0_s1_attempted & !object_0 & outcome_j0_s1 = {}",
            atom("failure")
        )
    ));
    assert!(reach(&f, &c, "object_0 & pc_j0 = done"));
    let (g, d) = fixture(&format!("{WRITE}\n{SAVE}\n{SAVE}"), true, Some(true));
    assert!(reach(
        &g,
        &d,
        "pc_j0 = failed & object_0 & !object_1 & upload_j0_s2_attempted"
    ));
    assert!(!reach(&g, &d, "object_1"));
}

#[test]
fn nonempty_directory_does_not_imply_a_given_member() {
    let save = SAVE.replace("path: a.txt", "path: dist/");
    let text = format!(
        "      - run: make\n{save}\n      - uses: actions/download-artifact@v4\n        with: {{name: test, path: out}}\n      - run: cat out/a.txt"
    );
    let (f, c) = fixture(&text, true, Some(true));
    let r = c
        .manifest
        .member_receipts
        .iter()
        .find(|r| r.key.relative_path == "a.txt")
        .unwrap();
    for sign in ["", "!"] {
        assert!(reach(
            &f,
            &c,
            &format!("pc_j0 = s3 & object_0 & {sign}{}", r.received)
        ));
    }
}

#[test]
fn hidden_and_excluded_are_not_assumed_present() {
    for (file, path) in [
        (".hidden", "'.hidden'"),
        ("a.txt", "|\n            a.txt\n            !a.txt"),
    ] {
        let text = format!(
            "      - run: echo ok > {file}\n      - uses: actions/upload-artifact@v4\n        with:\n          name: test\n          path: {path}"
        );
        let (f, c) = fixture(&text, true, Some(true));
        assert!(reach(&f, &c, "upload_j0_s1_empty"));
        assert!(!reach(&f, &c, "upload_j0_s1_attempted | object_0"));
    }
}

#[test]
fn independent_job_can_advance_when_upload_cannot() {
    let text =
        format!("{SAVE}\n  peer:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo done");
    let (f, c) = fixture(&text, true, Some(true));
    let idx = c
        .manifest
        .ir
        .jobs
        .iter()
        .position(|j| j.id == "peer")
        .unwrap();
    let row = &c.manifest.upload_presence[0];
    assert_ne!(row.job, idx);
    assert!(reach(&f, &c, &format!("pc_j{idx} = done & {}", row.empty)));
}

#[test]
fn cache_only_is_byte_identical() {
    let step = "      - uses: actions/cache/save@v4\n        with: {key: result, path: dist}";
    let (f, c) = fixture(step, true, Some(true));
    let d = compiler::compile(
        parser::parse_workflows(&[f.root.join("check.yml")]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            trace_member_receipts: true,
            ..Default::default()
        },
    )
    .unwrap();
    assert!(c.manifest.upload_presence.is_empty());
    assert_eq!(c.smv, d.smv);
    assert_eq!(
        serde_json::to_value(&c.manifest).unwrap(),
        serde_json::to_value(&d.manifest).unwrap()
    );
    assert!(reach(&f, &c, "pc_j0 = done & !object_0"));
}

#[test]
fn multi_path_is_a_union_and_error_does_not_create_a_file() {
    let paths = "      - uses: actions/upload-artifact@v4\n        with:\n          name: test\n          if-no-files-found: error\n          path: |\n            a.txt\n            b.txt";
    let (f, c) = fixture(&format!("{WRITE}\n{paths}"), true, Some(true));
    assert!(reach(&f, &c, "pc_j0 = done & object_0"));
    let (g, d) = fixture(paths, true, Some(true));
    assert!(reach(&g, &d, "upload_j0_s0_empty"));
    assert!(!reach(&g, &d, "upload_j0_s0_attempted | object_0"));
}

#[test]
fn unresolved_selector_is_not_a_missing_file() {
    let steps = r#"      - id: emit
        if: false
        run: echo "label=proof" >> "$GITHUB_OUTPUT"
      - uses: actions/upload-artifact@v4
        with:
          name: ${{ steps.emit.outputs.label }}
          path: a.txt"#;
    let (f, c) = fixture(steps, true, Some(true));
    assert!(reach(&f, &c, "upload_j0_s1_unresolved"));
    assert!(!reach(
        &f,
        &c,
        "upload_j0_s1_empty | upload_j0_s1_available"
    ));
    assert!(reach(&f, &c, "upload_j0_s1_attempted & pc_j0 = failed"));
}

fn typed(step: usize, strict: bool) -> Restrictions {
    serde_json::from_value(serde_json::json!({
        "upload_file_roots":[{"job":0,"step":step,"path":"/workspace/pkg"}],
        "trace_member_receipts":true,"trace_upload_presence":true,
        "assume_upload_present":strict,"operation_outcome":true
    }))
    .unwrap()
}

const PACK: &str =
    "      - uses: actions/upload-artifact@v4\n        with: {name: blob, path: pkg}";
const UNPACK: &str =
    "      - uses: actions/download-artifact@v4\n        with: {name: blob, path: dst}";
fn path_case(f: &Fixture, steps: &str) -> PathBuf {
    f.put(
        "typed.yml",
        &format!("on: push\njobs:\n  sample:\n    runs-on: ubuntu-latest\n    steps:\n{steps}\n"),
    )
}

#[test]
fn declaring_a_regular_file_is_not_an_input_generator() {
    let f = Fixture::new();
    let p = path_case(&f, &format!("{PACK}\n{UNPACK}"));
    let (c, _) = f.check(&[p], typed(0, false));
    assert_eq!(c.manifest.upload_file_roots.len(), 1);
    let [r] = c.manifest.member_receipts.as_slice() else {
        panic!("one explicit member")
    };
    assert_eq!(r.key.destination, "/workspace/dst/pkg");
    assert!(reach(&f, &c, "upload_j0_s0_attempted & !object_0"));
    assert!(!reach(&f, &c, &format!("object_0 | {}", r.received)));
}

#[test]
fn opaque_single_file_preserves_empty_choice_until_presence_is_required() {
    for strict in [false, true] {
        let f = Fixture::new();
        let p = path_case(&f, &format!("      - run: make\n{PACK}\n{UNPACK}"));
        let (c, _) = f.check(&[p], typed(1, strict));
        let r = &c.manifest.member_receipts[0];
        assert_eq!(r.key.relative_path, "pkg");
        assert!(reach(
            &f,
            &c,
            &format!("pc_j0 = done & object_0 & {}", r.received)
        ));
        assert_eq!(reach(&f, &c, "upload_j0_s1_attempted & !object_0"), !strict);
    }
}

#[test]
fn restore_and_local_replacement_have_distinct_lineage() {
    for replace in [false, true] {
        let f = Fixture::new();
        let local = if replace {
            "      - run: echo fresh > dst/pkg\n"
        } else {
            ""
        };
        let p = path_case(
            &f,
            &format!("      - run: make\n{PACK}\n{UNPACK}\n{local}      - run: cat dst/pkg"),
        );
        let mut opts = typed(1, true);
        opts.trace_lineage = Some("object_0:pkg".into());
        let (c, _) = f.check(&[p], opts);
        let receipt = &c.manifest.member_receipts[0].received;
        let linked = c
            .manifest
            .lineage
            .as_ref()
            .unwrap()
            .reads
            .values()
            .next()
            .unwrap();
        assert!(reach(&f, &c, &format!("pc_j0 = done & {receipt}")));
        assert_eq!(
            reach(&f, &c, &format!("pc_j0 = done & {receipt} & {linked}")),
            !replace
        );
    }
}

#[test]
fn contradictory_root_declarations_fail_closed() {
    for (step,idx) in [
        (PACK.replace("pkg","pkg/"),0),
        (PACK.replace("pkg","pkg/*.zip"),0),
        (PACK.replace("{name: blob, path: pkg}","\n          name: blob\n          path: |\n            pkg\n            !pkg/hidden"),0),
        (format!("      - run: echo x > pkg/child\n{PACK}"),1),
        (format!("{PACK}\n{}",UNPACK.replace("dst","pkg")),0),
        ("      - uses: actions/cache/save@v4\n        with: {key: blob, path: pkg}".into(),0),
        (PACK.into(),1)
    ] {
        let f=Fixture::new();
        let input=parser::parse_workflows(&[path_case(&f,&step)]).unwrap();
        let error=compiler::compile(input,typed(idx,true)).err().expect("must reject contradictory type");
        assert!(error.contains("upload_file_roots"),"{error}");
    }
}

fn parallel_uploads(left: &str, right: &str, strict: bool) -> (Fixture, compiler::Compiled) {
    let f = Fixture::new();
    let mut text = "on: push\njobs:\n".to_owned();
    for (job, name) in [("a", left), ("b", right)] {
        text.push_str(&format!("  {job}:\n    runs-on: ubuntu-latest\n    steps:\n      - run: make\n      - uses: actions/upload-artifact@v4\n        with:\n          path: dist/\n          name: {name}\n"));
    }
    text.push_str("  c:\n    needs: [a, b]\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/download-artifact@v4\n        with: {path: dst}\n");
    let (c, _) = f.check(
        &[f.put("matrix.yml", &text)],
        Restrictions {
            assume_upload_present: strict,
            trace_upload_presence: true,
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    assert_eq!(c.manifest.upload_presence.len(), 2);
    (f, c)
}

#[test]
fn nonempty_competing_uploads_can_block_their_consumer() {
    for strict in [false, true] {
        let (f, c) = parallel_uploads("part", "part", strict);
        assert_eq!(reach(&f, &c, "pc_j2 = done & transfer"), !strict);
        assert!(reach(&f, &c, "pc_j0 = failed & pc_j1 = done & object_1"));
        let (g, d) = parallel_uploads("part-a", "part-b", strict);
        assert!(reach(
            &g,
            &d,
            "pc_j2 = done & transfer & object_0 & object_1"
        ));
    }
}

#[test]
fn unresolved_name_template_does_not_gain_a_nonempty_constraint() {
    let template = "piece-${{ env.RUNTIME }}";
    for strict in [false, true] {
        let (f, c) = parallel_uploads(template, template, strict);
        assert!(
            c.manifest
                .upload_presence
                .iter()
                .all(|r| !r.assumed && r.objects.is_empty())
        );
        assert!(reach(&f, &c, "upload_j0_s1_unresolved"));
        assert!(!reach(
            &f,
            &c,
            "upload_j0_s1_available | upload_j0_s1_empty"
        ));
        assert!(reach(&f, &c, "pc_j2 = done & transfer"));
    }
}

fn before_filters(steps: &str) -> (Fixture, compiler::Compiled) {
    let f = Fixture::new();
    let p = path_case(&f, steps);
    let (c, check) = f.check(
        &[p],
        Restrictions {
            assume_upload_input: true,
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    assert_eq!(check.initial_states_nonempty, Some(true));
    assert!(
        c.manifest
            .upload_presence
            .iter()
            .all(|r| r.input_empty.is_some())
    );
    (f, c)
}

#[test]
fn before_filter_existence_preserves_warn_and_error() {
    for mode in ["warn", "ignore", "error"] {
        let text = format!(
            "{WRITE}\n      - uses: actions/upload-artifact@v4\n        with:\n          name: test\n          if-no-files-found: {mode}\n          path: |\n            a.txt\n            !a.txt"
        );
        let (f, c) = before_filters(&text);
        let done = if mode == "error" { "failed" } else { "done" };
        assert!(reach(
            &f,
            &c,
            "upload_j0_s1_empty & !upload_j0_s1_input_empty"
        ));
        assert!(reach(
            &f,
            &c,
            &format!("pc_j0 = {done} & upload_j0_s1_attempted & !object_0")
        ));
        assert!(!reach(&f, &c, "object_0"));
    }
}

#[test]
fn explicit_glob_below_hidden_parent_starts_at_the_visible_subdirectory() {
    // v559: when the search starts at sub, the globber never visits .hidden itself.
    let step = SAVE.replace("a.txt", "'pkg/.hidden/sub/*/*.bin'");
    for skip in [true, false] {
        let cond = if skip { "\n        if: false" } else { "" };
        let text = format!("      - run: make{cond}\n{step}");
        let (f, c) = before_filters(&text);
        assert_eq!(reach(&f, &c, "object_0 & pc_j0 = done"), !skip);
        let (g, d) = fixture(&text, true, Some(true));
        assert_eq!(reach(&g, &d, "upload_j0_s1_attempted & object_0"), !skip);
    }
}

#[test]
fn hidden_search_root_requires_an_executed_writer_but_never_implies_save() {
    let step = SAVE.replace("a.txt", "'pkg/.hidden/*/*.bin'");
    for skip in [true, false] {
        let cond = if skip { "\n        if: false" } else { "" };
        let text = format!("      - run: make{cond}\n{step}");
        let (f, c) = before_filters(&text);
        assert_eq!(
            reach(&f, &c, "upload_j0_s1_attempted & pc_j0 = done"),
            !skip
        );
        assert!(!reach(&f, &c, "object_0"));
        let (g, d) = fixture(&text, true, Some(true));
        assert!(!reach(&g, &d, "upload_j0_s1_attempted | object_0"));
    }
}

#[test]
fn ordinary_input_still_needs_to_exist_and_skip_bypasses_assumption() {
    let (f, c) = before_filters(&format!("{WRITE}\n{SAVE}"));
    assert!(reach(&f, &c, "object_0 & pc_j0 = done"));
    let (f, c) = before_filters(SAVE);
    assert!(!reach(&f, &c, "object_0 | upload_j0_s0_attempted"));
    let (f, c) = before_filters(&SAVE.replace("        with:", "        if: false\n        with:"));
    assert!(reach(&f, &c, "pc_j0 = done & !upload_j0_s0_attempted"));
}

#[test]
fn input_assumption_does_not_force_the_selected_set_nonempty() {
    for include in [false, true] {
        let text = format!(
            "      - run: echo value > .hidden\n      - uses: actions/upload-artifact@v4\n        with: {{name: test, path: .hidden, include-hidden-files: {include}}}"
        );
        let (f, c) = before_filters(&text);
        assert!(reach(&f, &c, "pc_j0 = done & upload_j0_s1_attempted"));
        assert_eq!(reach(&f, &c, "object_0"), include);
    }
}

#[test]
fn modes_are_exclusive() {
    let f = Fixture::new();
    let m = parser::parse_workflows(&[path_case(&f, SAVE)]).unwrap();
    let r = compiler::compile(
        m,
        Restrictions {
            assume_upload_input: true,
            assume_upload_present: true,
            ..Default::default()
        },
    );
    assert!(r.err().unwrap().contains("一方だけ"));
}

#[test]
fn scoped_input_does_not_block_a_prior_unrelated_empty_upload() {
    for earlier in [false, true] {
        for fails in [false, true] {
            let f = Fixture::new();
            let first = SAVE.replace("a.txt", "absent.txt").replace(
                "name: test",
                if fails {
                    "name: other, if-no-files-found: error"
                } else {
                    "name: other"
                },
            );
            let p = path_case(&f, &format!("{first}\n{WRITE}\n{SAVE}"));
            let m = parser::parse_workflows(std::slice::from_ref(&p)).unwrap();
            let site = m.jobs[0].steps[if earlier { 0 } else { 2 }].source.clone();
            let (c, _) = f.check(
                &[p],
                Restrictions {
                    assume_upload_input_at: vec![site.clone()],
                    trace_upload_presence: true,
                    operation_outcome: Some(true),
                    ..Default::default()
                },
            );
            assert_eq!(c.manifest.upload_presence.len(), 2);
            for r in &c.manifest.upload_presence {
                assert_eq!(r.assumed, r.source == site);
                assert_eq!(r.input_empty.is_some(), r.assumed);
            }
            assert_eq!(reach(&f, &c, "object_1"), !earlier && !fails);
            assert!(!reach(&f, &c, "object_0"));
        }
    }
}

#[test]
fn scoped_input_must_identify_a_single_resolved_upload() {
    let f = Fixture::new();
    let p = path_case(&f, &format!("{WRITE}\n{SAVE}"));
    let m = parser::parse_workflows(&[p]).unwrap();
    let key = m.jobs[0].steps[1].source.clone();
    for (sites, all, present) in [
        (vec!["missing".into()], false, false),
        (vec![m.jobs[0].steps[0].source.clone()], false, false),
        (vec![key.clone(), key.clone()], false, false),
        (vec![key.clone()], true, false),
        (vec![key.clone()], false, true),
    ] {
        let err = compiler::compile(
            m.clone(),
            Restrictions {
                assume_upload_input_at: sites,
                assume_upload_input: all,
                assume_upload_present: present,
                ..Default::default()
            },
        )
        .err()
        .unwrap();
        assert!(err.contains("assume_upload_input_at"), "{err}");
    }
    let mut repeated = m.clone();
    repeated.jobs[0].steps.push(m.jobs[0].steps[1].clone());
    let err = compiler::compile(
        repeated,
        Restrictions {
            assume_upload_input_at: vec![key],
            ..Default::default()
        },
    )
    .err()
    .unwrap();
    assert!(err.contains("assume_upload_input_at"), "{err}");
}
