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

fn event_build(source: &str) -> compiler::Compiled {
    let f = Fixture::new();
    let p = f.put("event.yml", source);
    compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap()
}

const MIXED_BUILD: &str = r#"on: [pull_request, push]
jobs:
  plan:
    runs-on: ubuntu-latest
    outputs:
      list: ${{ steps.emit.outputs.list }}
    steps:
      - id: emit
        if: true
        run: echo 'list=["computed"]' >> "$GITHUB_OUTPUT"
  build:
    needs: plan
    runs-on: ubuntu-latest
    strategy:
      matrix:
        letter: ${{ fromJson(github.event_name == 'pull_request' && needs.plan.outputs.list || '["fixed"]') }}
    steps:
      - run: echo sample > report
      - uses: actions/upload-artifact@v4
        with: {name: 'package-${{ matrix.letter }}', path: report}
"#;

#[test]
fn mixed_matrix_correlates_the_event_and_actual_output_including_skip() {
    let f = Fixture::new();
    let pr = workflow_smv::smv::atom("pull_request");
    for (src, emitted) in [
        (MIXED_BUILD.to_owned(), true),
        (
            MIXED_BUILD.replace("${{ steps.emit.outputs.list }}", r#"'["computed"]'"#),
            true,
        ),
        (MIXED_BUILD.replace("if: true", "if: false"), false),
        (
            MIXED_BUILD
                .replace("  plan:\n", "  plan:\n    if: false\n")
                .replace("    needs: plan", "    needs: plan\n    if: always()")
                .replace("${{ steps.emit.outputs.list }}", r#"'["computed"]'"#),
            false,
        ),
    ] {
        let c = event_build(&src);
        assert!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "runtime-matrix")
        );
        let object = |name: &str| {
            &c.manifest
                .objects
                .iter()
                .find(|o| o.name == name)
                .unwrap()
                .id
        };
        let a = object("package-computed");
        let b = object("package-fixed");
        for (query, expected) in [
            (format!("{a} & event_r0 = {pr}"), emitted),
            (format!("{b} & event_r0 = {pr}"), !emitted),
            (format!("{b} & event_r0 != {pr}"), true),
            (format!("({a} & {b}) | ({a} & event_r0 != {pr})"), false),
        ] {
            assert_eq!(
                !additional_property(&f, &c, &format!("AG !({query})")),
                expected,
                "{query}"
            );
        }
    }
}

#[test]
fn mixed_matrix_never_silently_uses_the_literal_arm() {
    let f = Fixture::new();
    for (from, to) in [
        (
            r#"echo 'list=["computed"]' >> "$GITHUB_OUTPUT""#,
            "python generate.py",
        ),
        ("[\"computed\"]", "invalid"),
        ("[\"fixed\"]", "invalid"),
        ("computed", "${{ github.actor }}"),
        ("[\"fixed\"]", "[]"),
        ("&& needs", "&& && needs"),
        (
            r#"github.event_name == 'pull_request' && needs.plan.outputs.list || '["fixed"]'"#,
            "${{ needs.plan.outputs.list }}",
        ),
        (
            "- id: emit",
            "- id: EMIT\n        run: echo ok\n      - id: emit",
        ),
        ("needs: plan", ""),
        ("needs.plan.outputs.list", "needs.plan.outputs.unknown"),
        ("github.event_name", "github.missing"),
    ] {
        let src = MIXED_BUILD.replace(from, to);
        assert_ne!(src, MIXED_BUILD);
        assert!(
            parser::parse_workflows(&[f.put("mixed.yml", &src)]).is_err(),
            "{src}"
        );
    }
}

const EVENT_BUILD: &str = r#"on: [push, schedule]
jobs:
  matrix:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        letter: ${{ fromJSON(github.event_name == 'schedule' && '["a"]' || '["b"]') }}
    steps:
      - run: echo blue > f.txt
      - uses: actions/upload-artifact@v4
        with:
          name: package-${{ matrix.letter }}
          path: f.txt
"#;

#[test]
fn event_matrix_conditions_preserve_exclusive_reachability() {
    use workflow_smv::smv::atom;
    for (condition, chosen) in [
        ("github.event_name == 'schedule'", "schedule"),
        ("github.event_name != 'push'", "schedule"),
        ("'PUSH' == github.event_name", "push"),
        ("!(github.event_name == 'push')", "schedule"),
    ] {
        let f = Fixture::new();
        let c = event_build(&EVENT_BUILD.replace("github.event_name == 'schedule'", condition));
        let objects = &c.manifest.objects;
        let a = &objects.iter().find(|o| o.name == "package-a").unwrap().id;
        let b = &objects.iter().find(|o| o.name == "package-b").unwrap().id;
        let ev = atom(chosen);
        for (target, expected) in [
            (format!("{a} & event_r0 = {ev}"), true),
            (format!("{b} & event_r0 != {ev}"), true),
            (
                format!("({a} & {b}) | ({b} & event_r0 = {ev}) | ({a} & event_r0 != {ev})"),
                false,
            ),
        ] {
            assert_eq!(
                !additional_property(&f, &c, &format!("AG !({target})")),
                expected,
                "{condition} {target}"
            );
        }
    }
}

#[test]
fn event_matrix_crosses_only_compatible_axes() {
    let second =
        "        digit: ${{ fromJson(github.event_name == 'push' && '[\"1\"]' || '[\"2\"]') }}\n";
    let c = event_build(
        &EVENT_BUILD
            .replace("    steps:", &format!("{second}    steps:"))
            .replace(
                "package-${{ matrix.letter }}",
                "package-${{ matrix.letter }}-${{ matrix.digit }}",
            ),
    );
    let f = Fixture::new();
    assert_eq!(c.manifest.objects.len(), 4);
    for label in ["a-1", "a-2", "b-1", "b-2"] {
        let obj = c
            .manifest
            .objects
            .iter()
            .find(|o| o.name == format!("package-{label}"))
            .unwrap();
        assert_eq!(
            !additional_property(&f, &c, &format!("AG !{}", obj.id)),
            matches!(label, "a-2" | "b-1"),
            "{label}"
        );
    }
}

#[test]
fn event_matrix_excludes_missing_events_and_unbounded_selectors() {
    let f = Fixture::new();
    let c = event_build(&EVENT_BUILD.replace("'schedule'", "'workflow_dispatch'"));
    let blocked = c
        .manifest
        .objects
        .iter()
        .find(|o| o.name == "package-a")
        .unwrap();
    assert!(additional_property(&f, &c, &format!("AG !{}", blocked.id)));
    for wrong in [
        "inputs.raw == 'schedule'",
        "github.unknown == 'missing'",
        "github.event_name == inputs.key",
        "github.event_name == true",
        "github.event_name == '任意'",
    ] {
        let yaml = EVENT_BUILD.replace("github.event_name == 'schedule'", wrong);
        assert!(
            parser::parse_workflows(&[f.put("bad.yml", &yaml)]).is_err(),
            "{wrong}"
        );
    }
}

#[test]
fn known_runner_os_shell_value_selects_the_same_lane_as_runner_context() {
    let f = Fixture::new();
    for (runner, os) in [
        ("ubuntu-latest", "Linux"),
        ("macos-14", "macOS"),
        ("windows-latest", "Windows"),
    ] {
        let yaml = format!(
            r#"on: push
jobs:
  a:
    runs-on: {runner}
    steps:
      - id: mark
        shell: bash
        run: echo "host=${{RUNNER_OS}}" >> "$GITHUB_OUTPUT"
      - if: steps.mark.outputs.host == runner.os
        shell: bash
        run: echo blue > marker
      - uses: actions/upload-artifact@v4
        with: {{name: test, path: marker}}
"#
        );
        let c = event_build(&yaml);
        let writer = &c.manifest.ir.jobs[0].steps[0];
        assert_eq!(
            writer.shell_roots.get("RUNNER_OS").map(String::as_str),
            Some(os)
        );
        assert!(!writer.env.contains_key("RUNNER_OS"));
        assert!(!additional_property(&f, &c, "AG !object_0"));
        let wrong = event_build(&yaml.replace("== runner.os", "!= runner.os"));
        assert!(additional_property(&f, &wrong, "AG !object_0"));
    }
}

#[test]
fn an_unknown_runner_is_not_a_literal_operating_system() {
    let f = Fixture::new();
    let path = f.put(
        "unknown.yml",
        r#"on: push
jobs:
  a:
    runs-on: self-hosted
    steps:
      - id: mark
        shell: bash
        run: echo "host=$RUNNER_OS" >> "$GITHUB_OUTPUT"
"#,
    );
    let ir = parser::parse_workflows(&[path]).unwrap();
    assert!(!ir.jobs[0].steps[0].shell_roots.contains_key("RUNNER_OS"));
}

#[test]
fn external_home_values_are_shared_by_job_and_not_across_names() {
    let f = Fixture::new();
    let y = r#"on: push
jobs:
  sample:
    runs-on: ubuntu-latest
    steps:
      - id: one
        run: echo "location=$HOME" >> "$GITHUB_OUTPUT"
      - id: two
        run: echo "location=$HOME" >> "$GITHUB_OUTPUT"
      - id: three
        run: echo "location=$USERPROFILE" >> "$GITHUB_OUTPUT"
      - if: steps.one.outputs.location != steps.two.outputs.location
        run: echo red > unstable
      - uses: actions/upload-artifact@v4
        with: {name: mismatch, path: unstable}
"#;
    let c = event_build(y);
    assert_eq!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .filter(|d| d.code == "runner-home-value")
            .count(),
        2
    );
    assert!(additional_property(&f, &c, "AG !object_0"));
    assert!(!additional_property(&f, &c, "AG !(pc_j0 = done)"));
    assert!(!additional_property(
        &f,
        &c,
        "AG !(runner_home_j0_HOME != runner_home_j0_USERPROFILE)"
    ));
}

#[test]
fn home_environment_overrides_are_not_frozen_external_values() {
    let c = event_build(
        r#"on: push
jobs:
  sample:
    runs-on: ubuntu-latest
    steps:
      - id: mark
        env: {HOME: folder}
        run: echo "location=$HOME" >> "$GITHUB_OUTPUT"
"#,
    );
    assert!(
        !c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "runner-home-value")
    );
}

const GENERATED: &str = r#"on: push
jobs:
  prepare:
    runs-on: ubuntu-latest
    outputs:
      platforms: ${{ steps.generate.outputs.os }}
      flavors: ${{ steps.generate.outputs.kind }}
    steps:
      - id: generate
        if: true
        run: python generate.py
  consume:
    needs: prepare
    runs-on: ubuntu-latest
    strategy:
      matrix:
        platform: ${{ fromJSON(needs.prepare.outputs.platforms) }}
        flavor: ${{ fromJSON(needs.prepare.outputs.flavors) }}
    steps:
      - run: echo data > result
      - uses: actions/upload-artifact@v4
        with:
          name: ${{ matrix.platform }}-${{ matrix.flavor }}
          path: result
"#;

fn matrix_assumption(text: &str) -> serde_json::Value {
    use sha2::{Digest, Sha256};
    serde_json::json!({"workflow_sha256":format!("{:x}",Sha256::digest(text.as_bytes())),"job":"prepare","step":"generate","rows":[
    {"os":"[\"linux\"]","kind":"[\"small\"]"},{"os":"[\"mac\"]","kind":"[\"large\"]"}]})
}
fn assumed_model(
    f: &Fixture,
    text: &str,
    domain: serde_json::Value,
) -> Result<compiler::Compiled, String> {
    let path = f.put("matrix.json", &domain.to_string());
    let ir = parser::parse_with_matrix_domain(
        &[f.put("generated.yml", text)],
        Some(16),
        &Default::default(),
        None,
        false,
        Some(&path),
    )?;
    compiler::compile(ir, Restrictions::default())
}
#[test]
fn matrix_domain_pairing_and_execution_are_shared() {
    let f = Fixture::new();
    assert!(parser::parse_workflows(&[f.put("no.yml", GENERATED)]).is_err());
    let c = assumed_model(&f, GENERATED, matrix_assumption(GENERATED)).unwrap();
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "matrix-output-assumption")
    );
    let object = |n: &str| {
        c.manifest
            .objects
            .iter()
            .find(|o| o.name == n)
            .unwrap()
            .id
            .clone()
    };
    let a = object("linux-small");
    let b = object("mac-large");
    for p in [&a, &b] {
        assert!(!additional_property(&f, &c, &format!("AG !({p})")));
    }
    assert!(additional_property(
        &f,
        &c,
        &format!(
            "AG !(({a} & {b}) | {} | {})",
            object("linux-large"),
            object("mac-small")
        )
    ));
    let ok = workflow_smv::smv::atom("success");
    let j = c
        .manifest
        .ir
        .jobs
        .iter()
        .position(|job| job.id == "prepare")
        .unwrap();
    assert!(additional_property(
        &f,
        &c,
        &format!("AG (({a} | {b}) -> outcome_j{j}_s0 = {ok})")
    ));
    let skipped = GENERATED.replace("if: true", "if: false");
    let c = assumed_model(&f, &skipped, matrix_assumption(&skipped)).unwrap();
    assert!(additional_property(&f, &c, &format!("AG !({a} | {b})")));
}
#[test]
fn matrix_domain_checks_origin_shape_and_producer() {
    let f = Fixture::new();
    let mut d = matrix_assumption(GENERATED);
    for y in [
        GENERATED.replace("python generate.py", "echo ok"),
        GENERATED.replace("needs: prepare", ""),
        GENERATED.replace("id: generate", "id: other"),
    ] {
        assert!(assumed_model(&f, &y, matrix_assumption(&y)).is_err());
    }
    assert!(assumed_model(&f, &format!("{GENERATED}\n"), d.clone()).is_err());
    for bad in ["garbage", "null", "[\"${{ github.ref }}\"]", "[1]\n[2]"] {
        d["rows"][0]["os"] = serde_json::json!(bad);
        assert!(assumed_model(&f, GENERATED, d.clone()).is_err());
    }
    d = matrix_assumption(GENERATED);
    d["rows"][0]["unused"] = serde_json::json!("[1]");
    assert!(assumed_model(&f, GENERATED, d).is_err());
}

#[test]
fn matrix_domain_unknown_action_supports_a_single_row_without_guessing() {
    let f = Fixture::new();
    let text = GENERATED.replace("run: python generate.py", "uses: lab/generate@v1");
    assert!(parser::parse_workflows(&[f.put("action.yml", &text)]).is_err());
    let mut d = matrix_assumption(&text);
    d["rows"].as_array_mut().unwrap().truncate(1);
    let c = assumed_model(&f, &text, d).unwrap();
    assert_eq!(c.manifest.objects.len(), 1);
    assert_eq!(c.manifest.objects[0].name, "linux-small");
    assert!(!additional_property(
        &f,
        &c,
        &format!("AG !{}", c.manifest.objects[0].id)
    ));
}

#[test]
fn reusable_matrix_fallback_uses_only_known_values() {
    let f = Fixture::new();
    f.put(
        "called.yml",
        r#"on:
  workflow_call:
    inputs:
      platforms: {type: string}
      fallback: {type: string, default: '["linux","mac"]'}
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        platform: ${{ fromJSON(inputs.platforms || inputs.fallback) }}
    steps:
      - run: echo selected
"#,
    );
    for (value, expected) in [
        ("''", vec!["linux", "mac"]),
        ("'[\"win\"]'", vec!["win"]),
        ("'false'", vec![]),
        ("${{ needs.setup.outputs.value }}", vec![]),
    ] {
        let text = format!(
            "on: push\njobs:\n  call:\n    uses: ./.github/workflows/called.yml\n    with:\n      platforms: {value}\n"
        );
        let ir = parser::parse_workflows(&[f.put("caller.yml", &text)]);
        if expected.is_empty() {
            assert!(ir.is_err());
            continue;
        }
        let ir = ir.unwrap();
        let got: Vec<_> = ir
            .jobs
            .iter()
            .filter_map(|j| j.matrix.get("platform").map(|v| v.as_str()))
            .collect();
        assert_eq!(got, expected);
    }
}

fn local_matrix(script: &str) -> String {
    GENERATED
        .replace("on: push", "on: [push, pull_request]")
        .replace(
            "run: python generate.py",
            &format!(
                "env:\n          EVENT: ${{{{ github.event_name }}}}\n        run: |\n{}",
                script
                    .lines()
                    .map(|s| format!("          {s}\n"))
                    .collect::<String>()
            ),
        )
}

#[test]
fn local_matrix_last_assignment_sets_the_whole_object() {
    let f = Fixture::new();
    let json = r#"{"include":[{"platform":"linux","flavor":"small"},{"platform":"mac","flavor":"large"}]}"#;
    let direct = format!(r#"echo 'os={json}' >> "$GITHUB_OUTPUT""#);
    let local = format!(
        r#"DATA='{{"include":[{{"platform":"old"}}]}}'
DATA='{json}'
echo "os=$DATA" >> "$GITHUB_OUTPUT""#
    );
    let mut expansion = Vec::new();
    for script in [direct, local] {
        let workflow=local_matrix(&script)
            .replace("      flavors: ${{ steps.generate.outputs.kind }}\n","")
            .replace("matrix:\n        platform: ${{ fromJSON(needs.prepare.outputs.platforms) }}\n        flavor: ${{ fromJSON(needs.prepare.outputs.flavors) }}","matrix: ${{ fromJSON(needs.prepare.outputs.platforms) }}");
        let file = f.put("whole.yml", &workflow);
        let model = parser::parse_workflows(&[&file]).unwrap();
        assert!(parser::parse_workflows_with_job_limit(&[&file], Some(2)).is_err());
        let builds = model
            .jobs
            .into_iter()
            .filter(|j| j.original_id == "consume")
            .map(|j| {
                (
                    j.matrix["platform"].clone(),
                    j.matrix["flavor"].clone(),
                    j.matrix_conditions,
                )
            })
            .collect::<Vec<_>>();
        assert_eq!(builds.len(), 2);
        assert!(
            builds.iter().all(|(_, _, guards)| guards
                == &[("needs.prepare.outputs.platforms".into(), json.into())])
        );
        expansion.push(builds);
    }
    assert_eq!(expansion[0], expansion[1]);
}

const LOCAL_AXES: &str = r#"PLATFORM='["linux"]'
if [ "$EVENT" = 'push' ]; then
  FLAVOR='["small"]'
else
  PLATFORM='["mac"]'
  FLAVOR='["large"]'
fi
echo "os=$PLATFORM" >> "$GITHUB_OUTPUT"
printf 'kind=%s\n' "${FLAVOR}" >> "$GITHUB_OUTPUT""#;

#[test]
fn local_matrix_axes_share_actual_branch_and_emission() {
    let direct = r#"if [ "$EVENT" = 'push' ]; then
  echo 'os=["linux"]' >> "$GITHUB_OUTPUT"
  echo 'kind=["small"]' >> "$GITHUB_OUTPUT"
else
  echo 'os=["mac"]' >> "$GITHUB_OUTPUT"
  echo 'kind=["large"]' >> "$GITHUB_OUTPUT"
fi"#;
    for (script, enabled) in [(direct, true), (LOCAL_AXES, true), (LOCAL_AXES, false)] {
        let f = Fixture::new();
        let workflow = local_matrix(script).replace("if: true", &format!("if: {enabled}"));
        let ir = parser::parse_workflows(&[f.put("paired.yml", &workflow)]).unwrap();
        assert!(ir.diagnostics.iter().any(|d| d.code == "runtime-matrix"));
        assert!(!ir.diagnostics.iter().any(|d| matches!(
            d.code.as_str(),
            "matrix-output-assumption" | "expression" | "shell-contract"
        )));
        let c = compiler::compile(
            ir,
            Restrictions {
                operation_outcome: Some(true),
                disable_cancel_input: true,
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(c.manifest.objects.len(), 4);
        for o in &c.manifest.objects {
            let event = match o.name.as_str() {
                "linux-small" => Some("push"),
                "mac-large" => Some("pull_request"),
                "linux-large" | "mac-small" => None,
                name => panic!("{name}"),
            };
            assert_eq!(
                !additional_property(&f, &c, &format!("AG !{}", o.id)),
                enabled && event.is_some(),
                "{} enabled={enabled}",
                o.name
            );
            if let Some(event) = event {
                assert!(additional_property(
                    &f,
                    &c,
                    &format!(
                        "AG ({} -> event_r0 = {})",
                        o.id,
                        workflow_smv::smv::atom(event)
                    )
                ));
            }
        }
    }
}

#[test]
fn local_matrix_rechecks_the_actual_output_after_reassignment() {
    let f = Fixture::new();
    let src = local_matrix(
        r#"X='["old"]'
echo "os=$X" >> "$GITHUB_OUTPUT"
X='["new"]'
echo "os=$X" >> "$GITHUB_OUTPUT"
echo 'kind=["small"]' >> "$GITHUB_OUTPUT""#,
    );
    let ir = parser::parse_workflows(&[f.put("reassigned.yml", &src)]).unwrap();
    let c = compiler::compile(
        ir,
        Restrictions {
            operation_outcome: Some(true),
            disable_cancel_input: true,
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(c.manifest.objects.len(), 2);
    for o in &c.manifest.objects {
        assert_eq!(
            !additional_property(&f, &c, &format!("AG !{}", o.id)),
            o.name == "new-small"
        );
    }
}

#[test]
fn local_matrix_does_not_guess_unknown_values_or_missing_owners() {
    let f = Fixture::new();
    let invalid = |s: &str| {
        assert!(
            parser::parse_workflows(&[f.put("invalid.yml", s)]).is_err(),
            "{s}"
        )
    };
    for line in [
        "echo local",
        "X='not-json'",
        r#"X=["linux"]"#,
        r#"X="["linux"]""#,
        "X='[1]'\nGITHUB_OUTPUT=somewhere",
        "X='[1]'\necho 'OS=[2]' >> \"$GITHUB_OUTPUT\"",
        "X=\"$DYNAMIC\"",
        "X='[1]'\nX=$(cat list.txt)",
        "X='[1]'\nX=\"$DYNAMIC\"",
        "if [ \"$EVENT\" = 'push' ]; then\n  X='[1]'\nfi",
        "X='[1]'\nif [ \"$EVENT\" = 'push' ]; then\n  X=$(cat list.txt)\nfi",
    ] {
        invalid(&local_matrix(&format!(
            r#"{line}
echo "os=$X" >> "$GITHUB_OUTPUT"
echo 'kind=["small"]' >> "$GITHUB_OUTPUT""#
        )));
    }
    for s in [
        local_matrix(LOCAL_AXES).replace("os=$PLATFORM", "os=$PLATFORM-extra"),
        local_matrix(LOCAL_AXES).replace("\"${FLAVOR}\"", "${FLAVOR}"),
        local_matrix(LOCAL_AXES).replace("needs: prepare", ""),
        local_matrix(LOCAL_AXES).replace(
            "  prepare:\n",
            "  prepare:\n    strategy:\n      matrix: {axis: [one, two]}\n",
        ),
        local_matrix(LOCAL_AXES).replace(
            "      - id: generate",
            "      - id: generate\n        run: echo ok\n      - id: generate",
        ),
        GENERATED.to_owned(),
    ] {
        invalid(&s);
    }
}

#[test]
fn local_matrix_uses_the_producers_shell_even_when_output_is_last() {
    for (runner, workflow, job, step, accepted) in [
        ("ubuntu-latest", "", "", "", true),
        ("macos-latest", "", "", "", true),
        ("windows-latest", "", "", "", false),
        ("self-hosted", "", "", "", false),
        ("windows-latest", "", "", "bash", true),
        ("ubuntu-latest", "", "", "cmd", false),
        ("ubuntu-latest", "", "", "pwsh", false),
        ("ubuntu-latest", "", "", "python", false),
        ("ubuntu-latest", "", "", "bash {0}", false),
        ("ubuntu-latest", "python", "", "", false),
        ("ubuntu-latest", "python", "sh", "", true),
        ("ubuntu-latest", "bash", "python", "", false),
        ("ubuntu-latest", "bash", "python", "bash", true),
        ("ubuntu-latest", "python", "bash", "python", false),
    ] {
        for strict in ["", "set -e\n"] {
            let f = Fixture::new();
            let mut yaml = local_matrix(&format!(
                "{strict}ROWS='[\"blue\"]'\necho \"os=$ROWS\" >> \"$GITHUB_OUTPUT\""
            ))
            .replace(
                "        flavor: ${{ fromJSON(needs.prepare.outputs.flavors) }}\n",
                "",
            )
            .replace("      flavors: ${{ steps.generate.outputs.kind }}\n", "")
            .replace("-${{ matrix.flavor }}", "")
            .replacen("runs-on: ubuntu-latest", &format!("runs-on: {runner}"), 1);
            if !workflow.is_empty() {
                yaml = format!("defaults:\n  run:\n    shell: {workflow}\n{yaml}");
            }
            if !job.is_empty() {
                yaml = yaml.replace(
                    "  prepare:\n",
                    &format!("  prepare:\n    defaults:\n      run:\n        shell: {job}\n"),
                );
            }
            if !step.is_empty() {
                yaml = yaml.replace(
                    "- id: generate",
                    &format!("- id: generate\n        shell: {step}"),
                );
            }
            let parsed = parser::parse_workflows(&[f.put("producer.yml", &yaml)]);
            if accepted {
                assert!(
                    parsed
                        .unwrap()
                        .jobs
                        .iter()
                        .any(|j| j.matrix.get("platform").is_some_and(|v| v == "blue")),
                    "{yaml}"
                );
            } else {
                let error = parsed.unwrap_err();
                assert!(error.contains("matrix生成Shell"), "{error}\n{yaml}");
            }
        }
    }
}

fn domain_inputs(
    f: &Fixture,
    definitions: &[&str],
    candidate: serde_json::Value,
) -> Result<workflow_smv::ir::ModelInput, String> {
    let paths: Vec<_> = definitions
        .iter()
        .enumerate()
        .map(|(i, s)| f.put(&format!("definition{i}.yml"), s))
        .collect();
    let domain = f.put("matrix-domain.json", &candidate.to_string());
    parser::parse_with_matrix_domain(
        &paths,
        Some(16),
        &Default::default(),
        None,
        false,
        Some(&domain),
    )
}

const OTHER_PRODUCER: &str = r#"on: push
jobs:
  prepare:
    runs-on: ubuntu-latest
    steps:
      - id: generate
        run: python other.py
"#;

#[test]
fn matrix_domain_input_index_does_not_alias_another_run() {
    let f = Fixture::new();
    let mut d = matrix_assumption(GENERATED);
    d["input_index"] = serde_json::json!(2);
    let ir = domain_inputs(
        &f,
        &[OTHER_PRODUCER, "on: workflow_call\njobs: {}\n", GENERATED],
        d,
    )
    .unwrap();
    assert_eq!(ir.workflows.len(), 2);
    let mut jobs = ir.jobs.iter().filter(|j| j.id == "prepare");
    assert!(jobs.next().unwrap().steps[0].matrix_output_rows.is_empty());
    let target = jobs.next().unwrap();
    assert_eq!(target.run, 1);
    assert_eq!(target.steps[0].matrix_output_rows.len(), 2);
    assert!(jobs.next().is_none());
    compiler::compile(ir, Restrictions::default()).unwrap();
}

#[test]
fn matrix_domain_multiple_inputs_require_index_hash_and_a_run() {
    let f = Fixture::new();
    let inputs = [OTHER_PRODUCER, GENERATED];
    assert!(domain_inputs(&f, &inputs, matrix_assumption(GENERATED)).is_err());
    for i in [0, 2] {
        let mut d = matrix_assumption(GENERATED);
        d["input_index"] = serde_json::json!(i);
        assert!(domain_inputs(&f, &inputs, d).is_err());
    }
    let library = GENERATED.replace("on: push", "on: workflow_call");
    let mut d = matrix_assumption(&library);
    d["input_index"] = serde_json::json!(1);
    assert!(
        domain_inputs(&f, &[OTHER_PRODUCER, &library], d)
            .unwrap_err()
            .contains("workflow_call")
    );
}

#[test]
fn matrix_domain_paired_receipts_keep_joint_rows() {
    let f = Fixture::new();
    let source = GENERATED.replace(
        "on: push",
        "name: Producer\non: pull_request\npermissions: {contents: read}",
    );
    let mut receiver = String::from(
        "on:\n  workflow_run:\n    workflows: [Producer]\n    types: [completed]\njobs:\n  receive:\n    runs-on: ubuntu-latest\n    permissions: {contents: write, actions: read}\n    steps:\n",
    );
    for name in ["linux-small", "linux-large", "mac-small", "mac-large"] {
        receiver += &format!(
            "      - uses: actions/download-artifact@v4\n        if: always()\n        with:\n          name: {name}\n          path: {name}\n          github-token: ${{{{ github.token }}}}\n          run-id: ${{{{ github.event.workflow_run.id }}}}\n"
        );
    }
    let mut d = matrix_assumption(&source);
    d["input_index"] = serde_json::json!(0);
    let ir = domain_inputs(&f, &[&source, &receiver], d).unwrap();
    let mut r: Restrictions = serde_json::from_str(include_str!(
        "../../examples/receipt-receiver/settings.json"
    ))
    .unwrap();
    r.classify_completions = false;
    r.classify_receipts = false;
    let c = compiler::compile(ir, r).unwrap();
    let receipt = |name: &str| {
        let item = c.manifest.objects.iter().find(|o| o.name == name).unwrap();
        c.manifest
            .object_receipts
            .iter()
            .find(|r| r.key.object == item.id)
            .unwrap()
            .received
            .clone()
    };
    let a = receipt("linux-small");
    let b = receipt("mac-large");
    for s in [&a, &b] {
        assert!(!additional_property(
            &f,
            &c,
            &format!("AG !({s} & pr_artifact_boundary)")
        ));
    }
    assert!(additional_property(
        &f,
        &c,
        &format!(
            "AG !(({a} & {b}) | {} | {})",
            receipt("linux-large"),
            receipt("mac-small")
        )
    ));
}
