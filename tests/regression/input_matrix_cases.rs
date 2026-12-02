use super::*;

fn input_symbol(c: &compiler::Compiled, name: &str) -> String {
    c.manifest
        .external_conditions
        .iter()
        .find(|v| v.name == format!("inputs.{name}"))
        .unwrap()
        .symbol
        .clone()
}

#[test]
fn input_matrix_preserves_user_choice_through_save_and_download() {
    let f = Fixture::new();
    let source = f.put(
        "matrix.yml",
        r#"on:
  workflow_dispatch:
    inputs:
      mobile:
        type: boolean
        default: true
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        platform: ${{ fromJSON(inputs.mobile && '["android"]' || '["windows", "android"]') }}
    steps:
      - run: echo data > output.txt
      - uses: actions/upload-artifact@v4
        with:
          name: pkg-${{ matrix.platform }}
          path: output.txt
  use:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: pkg-windows
          path: payload
      - run: cat payload/output.txt
"#,
    );
    let (c, r) = f.check(
        &[source],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    let flag = input_symbol(&c, "mobile");
    assert_eq!(
        c.manifest
            .ir
            .jobs
            .iter()
            .filter(|j| j.original_id == "build")
            .count(),
        3
    );
    assert_eq!(r.status, "completed-with-unknown-coverage");
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "trigger-filter")
    );
    // default:trueで入力を固定しない．falseへ変更すればWindows成果物も保存・取得できる．
    assert!(additional_property(
        &f,
        &c,
        &format!("AG !({flag} & transfer)")
    ));
    assert!(!additional_property(
        &f,
        &c,
        &format!("AG !(!{flag} & transfer)")
    ));
    assert!(property(&r, "untrusted_transfer"));
}

#[test]
fn input_matrix_axes_share_one_run_input_and_missing_event_is_false() {
    let f = Fixture::new();
    let source = f.put(
        "axes.yml",
        r#"on:
  push:
  workflow_dispatch:
    inputs:
      small:
        type: boolean
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        os: ${{ fromJSON(inputs.small && '["linux"]' || '["windows"]') }}
        size: ${{ fromJSON(inputs.small && '["small"]' || '["large"]') }}
    steps:
      - run: echo selected
"#,
    );
    let (c, _) = f.check(
        &[source],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    let flag = input_symbol(&c, "small");
    for (j, job) in c.manifest.ir.jobs.iter().enumerate() {
        let correlated = matches!(
            (job.matrix["os"].as_str(), job.matrix["size"].as_str()),
            ("linux", "small") | ("windows", "large")
        );
        let success = format!("outcome_j{j}_s0 = {}", workflow_smv::smv::atom("success"));
        assert_eq!(
            additional_property(&f, &c, &format!("AG !({success})")),
            !correlated
        );
        if job.matrix["os"] == "linux" {
            assert!(additional_property(
                &f,
                &c,
                &format!("AG !(!{flag} & {success})")
            ));
            assert!(additional_property(
                &f,
                &c,
                &format!(
                    "AG !(event_r0 = {} & {success})",
                    workflow_smv::smv::atom("push")
                )
            ));
        }
    }
    assert_eq!(
        c.manifest
            .external_conditions
            .iter()
            .filter(|v| v.name == "inputs.small")
            .count(),
        1
    );
}

#[test]
fn input_matrix_nested_boolean_choices_preserve_negation() {
    let f = Fixture::new();
    let source=f.put("nested.yml",r#"on:
  workflow_dispatch:
    inputs:
      small:
        type: boolean
      experimental:
        type: boolean
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        target: ${{ fromJSON(!inputs.small && '["desktop"]' || inputs.experimental && '["preview"]' || '["mobile"]') }}
    steps:
      - run: echo selected
"#);
    let (c, _) = f.check(
        &[source],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    let small = input_symbol(&c, "small");
    let experimental = input_symbol(&c, "experimental");
    for (j, job) in c.manifest.ir.jobs.iter().enumerate() {
        let expected = match job.matrix["target"].as_str() {
            "desktop" => format!("!{small}"),
            "preview" => format!("{small} & {experimental}"),
            "mobile" => format!("{small} & !{experimental}"),
            other => panic!("unexpected {other}"),
        };
        let success = format!("outcome_j{j}_s0 = {}", workflow_smv::smv::atom("success"));
        assert!(additional_property(
            &f,
            &c,
            &format!("AG !(!({expected}) & {success})")
        ));
        assert!(!additional_property(
            &f,
            &c,
            &format!("AG !(({expected}) & {success})")
        ));
    }
}

#[test]
fn input_matrix_rejects_unbounded_values_and_invalid_json_branches() {
    for (kind, expression) in [
        ("string", "inputs.value"),
        ("boolean", "inputs.missing && '[1]' || '[2]'"),
        ("boolean", "github.event.inputs.value && '[1]' || '[2]'"),
        ("boolean", "format('[{0}]', inputs.value)"),
        ("boolean", "inputs.value && '[1]'"),
        ("boolean", "inputs.value && 'not-json' || '[1]'"),
    ] {
        let f = Fixture::new();
        let source=f.put("invalid.yml",&format!("on:\n  workflow_dispatch:\n    inputs:\n      value:\n        type: {kind}\njobs:\n  build:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        axis: ${{{{ fromJSON({expression}) }}}}\n    steps:\n      - run: echo selected\n"));
        assert!(parser::parse_workflows(&[source]).is_err(), "{expression}");
    }
}

#[test]
fn input_matrix_literal_operators_and_string_false_are_values() {
    for (expression, expected) in [
        ("'false' && '[\"windows\"]' || '[\"android\"]'", "windows"),
        ("'0' && '[\"windows\"]' || '[\"android\"]'", "windows"),
        ("false && '[\"windows\"]' || '[\"android\"]'", "android"),
        ("'[\"a&&b\",\"c||d\"]'", "a&&b"),
    ] {
        let f = Fixture::new();
        let source=f.put("literal.yml",&format!("on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        axis: ${{{{ fromJSON({expression}) }}}}\n    steps:\n      - run: echo selected\n"));
        let c = compiler::compile(
            parser::parse_workflows(&[source]).unwrap(),
            Restrictions::default(),
        )
        .unwrap();
        assert_eq!(c.manifest.ir.jobs[0].matrix["axis"], expected);
    }
}

#[test]
fn input_matrix_reusable_boolean_binding_selects_only_matching_jobs() {
    for selected in [false, true] {
        let f = Fixture::new();
        f.put(
            "called.yml",
            r#"on:
  workflow_call:
    inputs:
      small:
        type: boolean
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        target: ${{ fromJSON(inputs.small && '["mobile"]' || '["desktop"]') }}
    steps:
      - run: echo selected
"#,
        );
        let source=f.put("caller.yml",&format!("on: push\njobs:\n  invoke:\n    uses: ./.github/workflows/called.yml\n    with:\n      small: {selected}\n"));
        let (c, _) = f.check(
            &[source],
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        );
        let builds: Vec<_> = c
            .manifest
            .ir
            .jobs
            .iter()
            .filter(|j| j.original_id == "invoke__build")
            .collect();
        assert_eq!(builds.len(), 1);
        assert_eq!(
            builds[0].matrix["target"],
            if selected { "mobile" } else { "desktop" }
        );
    }
}
