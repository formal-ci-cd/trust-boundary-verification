//! raw job failure vs. step toleration and run conclusion.
use super::*;
use workflow_smv::smv::atom;

fn pair(job_soft: bool, step_soft: bool, second_failure: bool) -> (Fixture, compiler::Compiled) {
    let f = Fixture::new();
    let extra = if second_failure {
        "  strict:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/upload-artifact@v4\n        with: {name: other, path: nowhere, if-no-files-found: error}\n"
    } else {
        ""
    };
    let src = f.put(
        "notes.yml",
        &format!(
            "name: Notes
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    continue-on-error: {job_soft}
    steps:
      - uses: actions/upload-artifact@v4
        continue-on-error: {step_soft}
        with: {{name: absent, path: missing.txt, if-no-files-found: error}}
      - run: echo normal
{extra}"
        ),
    );
    let dst = f.put(
        "view.yml",
        "on:
  workflow_run:
    workflows: [Notes]
    types: [completed]
jobs:
  accept:
    if: github.event.workflow_run.conclusion == 'success'
    runs-on: ubuntu-latest
    steps:
      - run: echo done
",
    );
    let mut r = fixed("push");
    r.runs[1].event = Some("workflow_run".into());
    r.disable_cancel_input = true;
    let c = compiler::compile(parser::parse_workflows(&[src, dst]).unwrap(), r).unwrap();
    (f, c)
}

#[test]
fn only_step_tolerance_runs_the_next_step_but_both_allow_successful_upstream() {
    for job in [false, true] {
        for step in [false, true] {
            let (f, c) = pair(job, step, false);
            let state = if step { "done" } else { "failed" };
            let next = atom(if step { "success" } else { "skipped" });
            assert!(!additional_property(
                &f,
                &c,
                &format!("AG !(pc_j0 = {state} & outcome_j0_s1 = {next})")
            ));
            assert_eq!(
                !additional_property(&f, &c, "AG !(pc_j1 = done)"),
                job || step
            );
            assert_eq!(
                !additional_property(&f, &c, "AG !(pc_j1 = skipped)"),
                !(job || step)
            );
        }
    }
}

#[test]
fn unrelated_strict_failure_is_still_visible() {
    let (f, c) = pair(true, false, true);
    assert!(!additional_property(
        &f,
        &c,
        "AG !(pc_j0 = failed & pc_j1 = failed & pc_j2 = skipped)"
    ));
    assert!(additional_property(&f, &c, "AG !(pc_j2 = done)"));
}

#[test]
fn downstream_job_result_is_an_explicit_model_assumption() {
    let f = Fixture::new();
    let src = f.put(
        "jobs.yml",
        "on: push
jobs:
  build:
    continue-on-error: true
    runs-on: ubuntu-latest
    steps:
      - uses: actions/upload-artifact@v4
        with: {name: absent, path: nowhere, if-no-files-found: error}
  next:
    needs: build
    if: success() && !failure() && needs.build.result == 'success'
    runs-on: ubuntu-latest
    steps:
      - run: echo done
",
    );
    let mut r = fixed("push");
    r.runs.truncate(1);
    r.disable_cancel_input = true;
    let ir = parser::parse_workflows(&[src]).unwrap();
    assert!(
        ir.diagnostics
            .iter()
            .any(|d| d.code == "assumed-tolerated-job-result")
    );
    let c = compiler::compile(ir, r).unwrap();
    assert!(!additional_property(
        &f,
        &c,
        "AG !(pc_j0 = failed & pc_j1 = done)"
    ));
}

#[test]
fn unresolved_job_policy_is_not_silently_strict() {
    let f = Fixture::new();
    let src=f.put("dynamic.yml","on: push\njobs:\n  one:\n    runs-on: ubuntu-latest\n    continue-on-error: ${{ github.event_name == 'push' }}\n    steps:\n      - run: echo ok\n");
    let msg = parser::parse_workflows(&[src]).err().unwrap();
    assert!(msg.contains("unsupported-job-failure-policy"), "{msg}");
}

fn policies(matrix: &str, expr: &str) -> Result<Vec<bool>, String> {
    let f = Fixture::new();
    let yaml = format!(
        "on: push
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix: {matrix}
    continue-on-error: ${{{{ {expr} }}}}
    steps:
      - run: echo hello
"
    );
    Ok(parser::parse_workflows(&[f.put("matrix.yml", &yaml)])?
        .jobs
        .into_iter()
        .map(|job| job.continue_on_error)
        .collect())
}

#[test]
fn policy_reads_typed_rows_and_cannot_turn_data_into_operators() {
    let axis = r#"{x: [false, "false", "0", 0, "", null, true, "true", 1, "1"]}"#;
    for (expr, flags) in [
        ("matrix.x == false", "1011110000"),
        ("matrix.x != 'true'", "1111111011"),
        ("matrix.x == 1", "0000001011"),
        ("!matrix.x", "1001110000"),
    ] {
        let expected: Vec<_> = flags.bytes().map(|b| b == b'1').collect();
        assert_eq!(policies(axis, expr).unwrap(), expected, "{expr}");
    }
    let labels = r#"{x: ["A||B", "O'Reilly", "' || true || '", "x"]}"#;
    assert_eq!(
        policies(labels, "contains('A||B, O''REILLY', matrix.x)").unwrap(),
        [true, true, false, false]
    );
    assert_eq!(
        policies("{soft: [true, false, 'false']}", "matrix.soft").unwrap(),
        [true, false, false]
    );
}

#[test]
fn missing_matrix_leaf_is_empty_before_boolean_fallback() {
    let rows = "{include: [{optional: true}, {optional: false}, {other: 1}]}";
    assert_eq!(
        policies(rows, "matrix.optional || false").unwrap(),
        [true, false, false]
    );
    assert_eq!(
        policies("{include: [{other: 1}]}", "matrix.optional || true").unwrap(),
        [true]
    );
    // 異なる型の比較では false と空文字はいずれも数値の 0 になる．
    assert_eq!(
        policies(rows, "matrix.OPTIONAL == ''").unwrap(),
        [false, true, true]
    );
    assert_eq!(
        policies(
            "{include: [{config: {soft: true}}, {config: {other: 1}}]}",
            "matrix.config.soft || false"
        )
        .unwrap(),
        [true, false]
    );
}

#[test]
fn matrix_fallback_still_requires_unambiguous_typed_leaves() {
    for (rows, expr) in [
        ("null", "matrix.optional || false"),
        ("{'${{ true }}': [true]}", "matrix.optional || false"),
        ("{optional: ['false']}", "matrix.optional || false"),
        ("{optional: ['true']}", "matrix.optional || false"),
        (
            "{optional: [true], Optional: [false]}",
            "matrix.optional || false",
        ),
        ("{other: [1]}", "matrix.optional.inner || false"),
        ("{other: [1]}", "matrix.optional[0] || false"),
        ("{other: [1]}", "matrix.optional || github.event_name"),
        ("{other: [1]}", "matrix.optional || 'false'"),
    ] {
        let msg = policies(rows, expr).unwrap_err();
        assert!(
            msg.contains("unsupported-job-failure-policy"),
            "{rows}: {expr}: {msg}"
        );
    }
}

#[test]
fn fixed_tuple_index_preserves_the_direct_policy_and_scalar_type() {
    let axis = "{x: [[true, 'true'], [false, 'false']]}";
    assert_eq!(policies(axis, "matrix.x[0]").unwrap(), [true, false]);
    assert_eq!(policies(axis, "matrix.x[1]").unwrap(), [true, false]);
    assert_eq!(
        policies(axis, "matrix.x[0] == true").unwrap(),
        [true, false]
    );
    assert_eq!(
        policies(axis, "matrix.x[1] == true").unwrap(),
        [false, false]
    );
    for expr in ["matrix.x[2]", "matrix.x[-1]", "matrix.x[matrix.i]"] {
        assert!(
            policies(axis, expr)
                .unwrap_err()
                .contains("unsupported-job-failure-policy")
        );
    }
}

#[test]
fn policy_respects_exclusion_include_overrides_and_precedence() {
    let rows = "{os: [a, b, c], exclude: [{os: b}], include: [{soft: false}, {os: c, soft: true}, {os: d, soft: false}]}";
    assert_eq!(
        policies(rows, "matrix.os == 'a' || matrix.soft && matrix.os != 'd'").unwrap(),
        [true, true, false]
    );
    assert_eq!(
        policies(
            rows,
            "!(matrix.os == 'A' || matrix.soft) && contains('d', matrix.os)"
        )
        .unwrap(),
        [false, false, true]
    );
}

#[test]
fn ambiguous_dynamic_or_partial_policy_does_not_default_a_row() {
    for (matrix, expr) in [
        ("{x: [true]}", "true || github.event_name == 'push'"),
        ("{x: [true]}", "matrix.x }}${{ false"),
        ("{x: [true]}", "matrix.x ||"),
        ("{x: [true]}", "contains(matrix.x)"),
        ("{x: [true]}", "contains(matrix.x, 'a', 'b')"),
        ("{x: [true]}", "matrix.x == 'unclosed"),
        ("{x: [true]}", "matrix.x == 'a' 'b'"),
        ("{x: ['${{ true }}']}", "matrix.x == 'true'"),
        ("{x: ['false']}", "matrix.x || true"),
        ("{x: ['01']}", "matrix.x == 1"),
        ("{x: [false]}", "matrix.x == 1.5"),
        ("{x: [true], X: [false]}", "matrix.x"),
        ("{include: [{soft: true}, {other: false}]}", "matrix.soft"),
    ] {
        let msg = policies(matrix, expr).unwrap_err();
        assert!(
            msg.contains("unsupported-job-failure-policy"),
            "{expr}: {msg}"
        );
    }
}

#[test]
fn tolerated_matrix_failure_preserves_raw_failure_and_changes_the_next_run() {
    let f = Fixture::new();
    let dst = f.put(
        "view.yml",
        "on:
  workflow_run:
    workflows: [Notes]
    types: [completed]
jobs:
  view:
    if: github.event.workflow_run.conclusion == 'success'
    runs-on: ubuntu-latest
    steps:
      - run: echo done
",
    );
    for (label, reaches) in [("preview", true), ("stable", false)] {
        let src = f.put(
            "notes.yml",
            &format!(
                "name: Notes
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        include:
          - {{tag: preview, probe: true}}
          - {{tag: stable, probe: false}}
    continue-on-error: ${{{{ contains(matrix.tag, '{label}') }}}}
    steps:
      - if: ${{{{ matrix.probe }}}}
        uses: actions/upload-artifact@v4
        with: {{name: absent, path: missing.txt, if-no-files-found: error}}
"
            ),
        );
        let mut r = fixed("push");
        r.runs[1].event = Some("workflow_run".into());
        r.disable_cancel_input = true;
        let ir = parser::parse_workflows(&[src, dst.clone()]).unwrap();
        let c = compiler::compile(ir, r).unwrap();
        for (end, expected) in [("done", reaches), ("skipped", !reaches)] {
            let query = format!("AG !(pc_j0 = failed & pc_j1 = done & pc_j2 = {end})");
            assert_eq!(
                !additional_property(&f, &c, &query),
                expected,
                "{label}: {query}"
            );
        }
    }
}

fn bridge(
    first: &str,
    last: &str,
    successors: &str,
    ancestors: bool,
) -> (Fixture, compiler::Compiled) {
    let f = Fixture::new();
    let src = f.put(
        "chain.yml",
        &format!(
            "on: push
jobs:
  a:
    runs-on: ubuntu-latest
    {first}
    steps:
      - uses: actions/upload-artifact@v4
        with: {{name: draft, path: absent, if-no-files-found: error}}
  b:
    needs: a
    if: always()
    runs-on: ubuntu-latest
    steps:
      - if: success()
        run: echo ready
  c:
    needs: {successors}
    {last}
    runs-on: ubuntu-latest
    steps:
      - run: echo selected
"
        ),
    );
    let mut r = fixed("push");
    r.runs.truncate(1);
    r.disable_cancel_input = true;
    r.require_successful_ancestors = ancestors;
    let c = compiler::compile(parser::parse_workflows(&[src]).unwrap(), r).unwrap();
    assert_eq!(c.manifest.require_successful_ancestors, ancestors);
    (f, c)
}

#[test]
fn indirect_scope_only_changes_job_success_guards() {
    for (first, state) in [("", "failed"), ("if: false", "skipped")] {
        for ancestors in [false, true] {
            for (last, ok) in [
                ("", !ancestors),
                ("if: success()", !ancestors),
                ("if: failure()", state == "failed"),
                ("if: always() && needs.b.result == 'success'", true),
            ] {
                let (f, c) = bridge(first, last, "b", ancestors);
                let end = if ok { "done" } else { "skipped" };
                let expected = format!(
                    "pc_j0 = {state} & pc_j1 = done & outcome_j1_s0 = {} & pc_j2 = {end}",
                    atom("success")
                );
                assert!(
                    !additional_property(&f, &c, &format!("AG !({expected})")),
                    "{first} {last} {ancestors}"
                );
                assert!(additional_property(
                    &f,
                    &c,
                    if ok {
                        "AG !(pc_j2 = skipped)"
                    } else {
                        "AG !(pc_j2 = done)"
                    }
                ));
            }
        }
    }
}

#[test]
fn listing_the_grandparent_explicitly_differs_only_under_direct_checks() {
    for ancestors in [false, true] {
        for (first, end) in [("", "skipped"), ("continue-on-error: true", "done")] {
            let (f, c) = bridge(first, "", "[a, b]", ancestors);
            assert!(!additional_property(
                &f,
                &c,
                &format!("AG !(pc_j0 = failed & pc_j1 = done & pc_j2 = {end})")
            ));
        }
        let (f, c) = bridge("continue-on-error: true", "if: success()", "b", ancestors);
        assert!(!additional_property(
            &f,
            &c,
            "AG !(pc_j0 = failed & pc_j1 = done & pc_j2 = done)"
        ));
    }
}
