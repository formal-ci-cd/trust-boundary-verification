use super::*;
use workflow_smv::ir::Operation;

fn fixture(
    f: &Fixture,
    extra: &str,
    dir: &str,
    permissions: &str,
    condition: &str,
) -> Vec<PathBuf> {
    let p = f.put(
        "produce.yml",
        r#"name: Sample
on: pull_request_review
permissions: read-all
jobs:
  pack:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/github-script@v9
        with:
          script: |
            const fs = require('fs');
            fs.writeFileSync('sample.json', 'example');
      - uses: actions/upload-artifact@v4
        with: {name: output, path: sample.json}
"#,
    );
    let c = f.put(
        "receive.yml",
        &r#"on:
  workflow_run:
    workflows: [Sample]
    types: [completed]
permissions: {contents: write, actions: PERM}
jobs:
  unpack:
    runs-on: ubuntu-latest
    steps:
      - uses: dawidd6/action-download-artifact@v6
        with:
          name: output
          run_id: ${{ github.event.workflow_run.id }}
          path: DIR
          EXTRA
      - uses: actions/github-script@v9
        if: CONDITION
        with:
          script: |
            const fs = require('fs');
            const unused = require('./config.js');
            const data = fs.readFileSync('sample.json', 'utf8');
"#
        .replace("PERM", permissions)
        .replace("EXTRA", extra)
        .replace("DIR", dir)
        .replace("CONDITION", condition),
    );
    vec![p, c]
}

fn options(fork: bool) -> Restrictions {
    let mut r = fixed("pull_request_review");
    r.runs[0].fork = Some(fork);
    r.runs[0].activity = Some("submitted".into());
    r.send_write_tokens = Some(false);
    r.trace_uses = true;
    r
}

#[test]
fn assumed_read_is_path_specific_and_never_explicit() {
    for (dir, cond, fork, expected) in [
        (".", "true", true, true),
        ("${{ runner.temp }}/inbox", "true", true, false),
        ("../data-${{ github.run_id }}", "true", true, false),
        (".", "false", true, false),
        (".", "true", false, false),
    ] {
        let f = Fixture::new();
        let (c, r) = f.check(&fixture(&f, "", dir, "read", cond), options(fork));
        assert!(!property(&r, "transfer"), "{dir}");
        assert_eq!(!property(&r, "untrusted_transfer"), fork);
        assert!(property(&r, "privileged_untrusted_use"));
        for (kind, reachable) in [
            ("candidate-data-read", expected),
            ("candidate-module-read", false),
        ] {
            let site = c
                .manifest
                .use_sites
                .iter()
                .find(|s| s.kind == kind)
                .unwrap();
            assert_eq!(
                !property(&r, &site.privileged_symbol),
                reachable,
                "{dir} {cond} {kind}"
            );
        }
    }
}

#[test]
fn permission_block_is_not_a_successful_download() {
    let f = Fixture::new();
    let (c, r) = f.check(&fixture(&f, "", ".", "none", "true"), options(true));
    assert!(property(&r, "transfer"));
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "artifact-read-permission")
    );
}

#[test]
fn unsupported_selection_is_not_rebound_to_local_artifacts() {
    for (extra, path) in [
        ("repo: another/source", "."),
        ("name_is_regexp: true", "."),
        ("skip_unpack: true", "."),
        ("", "../other"),
        ("", "../x-${{ github.actor }}"),
    ] {
        let f = Fixture::new();
        let ir = parser::parse_workflows(&fixture(&f, extra, path, "read", "true")).unwrap();
        assert!(
            ir.jobs[1].steps[0]
                .operations
                .iter()
                .any(|op| matches!(op, Operation::Unsupported { .. }))
        );
        assert!(
            !ir.jobs[1].steps[0]
                .operations
                .iter()
                .any(|op| matches!(op, Operation::Download { .. }))
        );
        if extra.starts_with("repo:") {
            assert!(
                ir.diagnostics
                    .iter()
                    .any(|d| d.code == "external-artifact-history")
            );
        }
    }
}

#[test]
fn data_path_aliases_do_not_become_definite_uses() {
    let f = Fixture::new();
    let paths = fixture(&f, "", "${{ runner.temp }}/nested", "read", "true");
    let c = fs::read_to_string(&paths[1]).unwrap().replace(
        "const data = fs.readFileSync('sample.json', 'utf8');",
        r#"const target = path.join(process.env.RUNNER_TEMP, 'nested', 'sample.json');
            const data = fs.readFileSync(target, 'utf8');
      - run: |
          folder="${{ runner.temp }}/nested"
          data="$(head -n1 "$folder/sample.json" | tr -d '\r\n')"
"#,
    );
    fs::write(&paths[1], c).unwrap();
    let model = compiler::compile(parser::parse_workflows(&paths).unwrap(), options(true)).unwrap();
    for kind in ["candidate-data-read", "candidate-metadata-read"] {
        assert!(
            model
                .manifest
                .use_sites
                .iter()
                .any(|s| s.kind == kind
                    && s.file.as_deref() == Some("/tmp/runner/nested/sample.json"))
        );
    }
    assert!(
        !model
            .manifest
            .use_sites
            .iter()
            .any(|s| s.kind == "file-read")
    );
}

fn with_boundary(fork: bool, read: bool, extra: bool) -> Restrictions {
    use workflow_smv::ir::ArtifactAssumption::*;
    let mut r = options(fork);
    r.trace_uses = false;
    r.trace_artifact_origins = true;
    if read {
        r.artifact_assumptions.push(UpstreamRead {
            job: 1,
            step: 0,
            name: "output".into(),
        });
    }
    if extra {
        r.artifact_assumptions.push(ForkMember {
            job: 0,
            step: 1,
            name: "output".into(),
            relative: "config.js".into(),
        });
    }
    r
}

#[test]
fn direct_member_requires_permission_fork_and_destination_in_one_execution() {
    for (dir, fork, grant, extra, data, module) in [
        (".", true, false, true, false, false),
        (".", true, true, false, true, false),
        (".", true, true, true, true, true),
        (".", false, true, true, false, false),
        ("${{ runner.temp }}/inbox", true, true, true, false, false),
    ] {
        let f = Fixture::new();
        let (c, r) = f.check(
            &fixture(&f, "", dir, "none", "true"),
            with_boundary(fork, grant, extra),
        );
        assert_eq!(!property(&r, "transfer"), grant);
        for (role, expected) in [("data", data), ("module", module)] {
            let site = c
                .manifest
                .use_sites
                .iter()
                .find(|s| s.kind == format!("candidate-{role}-read"))
                .unwrap();
            let obs = site.direct_artifact.as_ref().unwrap();
            assert_eq!(
                !property(&r, &obs.privileged_symbol),
                expected,
                "{dir} {fork} {grant} {extra} {role}"
            );
            if expected {
                assert_eq!(obs.members.len(), 1);
                assert!(
                    c.manifest
                        .members
                        .iter()
                        .any(|m| m.presence == obs.members[&1] && m.object == "object_0")
                );
            }
        }
        assert!(property(&r, "privileged_untrusted_use"));
    }
}

#[test]
fn no_synthetic_save_or_write_right_from_assumptions() {
    for (generate, upload, write, transfer) in [
        (true, false, true, false),
        (true, true, false, true),
        (false, true, true, false),
    ] {
        let f = Fixture::new();
        let paths = fixture(&f, "", ".", "none", "true");
        fs::write(
            &paths[0],
            format!(
                r#"name: Sample
on: pull_request_review
permissions: read-all
jobs:
  pack:
    runs-on: ubuntu-latest
    steps:
      - if: {generate}
        run: echo demo > sample.json
      - if: {upload}
        uses: actions/upload-artifact@v4
        with: {{name: output, path: sample.json}}
"#
            ),
        )
        .unwrap();
        if !write {
            let c = fs::read_to_string(&paths[1])
                .unwrap()
                .replace("contents: write", "contents: read");
            fs::write(&paths[1], c).unwrap();
        }
        let (c, r) = f.check(&paths, with_boundary(true, true, true));
        assert_eq!(!property(&r, "transfer"), transfer);
        assert_eq!(!property(&r, "untrusted_saved"), transfer);
        let s = c
            .manifest
            .use_sites
            .iter()
            .find(|s| s.kind == "candidate-module-read")
            .unwrap();
        assert!(property(
            &r,
            &s.direct_artifact.as_ref().unwrap().privileged_symbol
        ));
        assert_eq!(!property(&r, &s.symbol), transfer);
    }
}

#[test]
fn origin_is_cleared_by_later_write_and_missing_for_other_destinations() {
    for (middle, expected) in [
        ("", true),
        ("      - run: echo demo > config.js\n", false),
        ("      - run: rm config.js\n", false),
    ] {
        let f = Fixture::new();
        let paths = fixture(&f, "", ".", "none", "true");
        let c = fs::read_to_string(&paths[1])
            .unwrap()
            .replace(
                "      - uses: actions/github-script",
                &format!("{middle}      - uses: actions/github-script"),
            )
            .replace(
                "require('./config.js')",
                "await import('${{ github.workspace }}/config.js')",
            );
        fs::write(&paths[1], c).unwrap();
        let (c, r) = f.check(&paths, with_boundary(true, true, true));
        assert!(!property(&r, "transfer"));
        let site = c
            .manifest
            .use_sites
            .iter()
            .find(|s| s.kind == "candidate-module-read")
            .unwrap();
        assert_eq!(
            !property(
                &r,
                &site.direct_artifact.as_ref().unwrap().privileged_symbol
            ),
            expected,
            "{middle:?}"
        );
    }
}

#[test]
fn invalid_assumptions_do_not_silently_target_another_operation() {
    use workflow_smv::ir::ArtifactAssumption::*;
    let f = Fixture::new();
    let paths = fixture(&f, "", ".", "none", "true");
    let ir = parser::parse_workflows(&paths).unwrap();
    for relative in [
        "",
        "..",
        "a//b",
        "/p",
        "a/../b",
        "config.js",
        "sample.json",
        "sample.json/extra",
        "x\\y",
    ] {
        let mut r = with_boundary(true, true, true);
        r.artifact_assumptions.push(ForkMember {
            job: 0,
            step: 1,
            name: "output".into(),
            relative: relative.into(),
        });
        assert!(compiler::compile(ir.clone(), r).is_err(), "{relative}");
    }
    for (job, step, name) in [
        (0, 1, "output"),
        (1, 0, "output"),
        (1, 0, "typo"),
        (1, 2, "output"),
        (3, 0, "output"),
    ] {
        let mut r = with_boundary(true, true, true);
        r.artifact_assumptions.push(UpstreamRead {
            job,
            step,
            name: name.into(),
        });
        assert!(compiler::compile(ir.clone(), r).is_err());
    }
}

#[test]
fn derived_opaque_file_has_no_direct_member_origin() {
    let f = Fixture::new();
    let paths = fixture(&f, "", "${{ runner.temp }}/inbox", "read", "true");
    let c = fs::read_to_string(&paths[1]).unwrap().replace(
        "      - uses: actions/github-script",
        "      - run: python generate.py\n      - uses: actions/github-script",
    );
    fs::write(&paths[1], c).unwrap();
    let (c, r) = f.check(&paths, with_boundary(true, false, true));
    let site = c
        .manifest
        .use_sites
        .iter()
        .find(|s| s.kind == "candidate-module-read")
        .unwrap();
    assert!(!property(&r, &site.privileged_symbol));
    assert!(property(
        &r,
        &site.direct_artifact.as_ref().unwrap().privileged_symbol
    ));
    assert!(site.direct_artifact.as_ref().unwrap().members.is_empty());
}

#[test]
fn external_selector_preserves_filters_without_linking_local_objects() {
    let f = Fixture::new();
    let paths = fixture(
        &f,
        "repo: other/source\n          event: push\n          branch: stable\n          github_token: ${{ secrets.TEST }}",
        ".",
        "read",
        "true",
    );
    let ir = parser::parse_workflows(&paths).unwrap();
    let step = &ir.jobs[1].steps[0];
    let fields = step.external_artifact_selector.as_ref().unwrap();
    assert_eq!(fields["event"], "push");
    assert_eq!(fields["branch"], "stable");
    assert_eq!(fields["run_id"], "<unresolved>");
    assert!(!fields.contains_key("github_token"));
    assert!(compiler::compile(ir, with_boundary(true, true, false)).is_err());
}

#[test]
fn read_access_applies_to_only_one_step() {
    let f = Fixture::new();
    let paths = fixture(&f, "", ".", "none", "true");
    let c = fs::read_to_string(&paths[1]).unwrap();
    let (_, steps) = c.split_once("    steps:\n").unwrap();
    let (download, _) = steps
        .split_once("      - uses: actions/github-script")
        .unwrap();
    fs::write(&paths[1], format!("{c}{download}")).unwrap();
    let (c, r) = f.check(&paths, with_boundary(true, true, false));
    assert!(!property(&r, "transfer"));
    let denials: Vec<_> = c
        .manifest
        .ir
        .diagnostics
        .iter()
        .filter(|d| d.code == "artifact-read-permission")
        .collect();
    assert_eq!(denials.len(), 1);
    assert!(denials[0].source.ends_with("steps[2]"));
}

#[test]
fn scoped_history_does_not_promote_other_permissions_or_actions_read() {
    for (permissions, contents, issues, actions, any) in [
        (
            "contents: read, issues: write, actions: read",
            false,
            true,
            false,
            true,
        ),
        ("contents: write, actions: read", true, false, false, true),
        ("actions: write", false, false, true, true),
        ("id-token: write, actions: read", false, false, false, true),
        ("actions: read", false, false, false, false),
    ] {
        let f = Fixture::new();
        let paths = fixture(&f, "", ".", "read", "true");
        let text = fs::read_to_string(&paths[1])
            .unwrap()
            .replace(
                "permissions: {contents: write, actions: read}",
                "permissions: write-all",
            )
            .replace(
                "    runs-on: ubuntu-latest",
                &format!("    permissions: {{{permissions}}}\n    runs-on: ubuntu-latest"),
            );
        fs::write(&paths[1], text).unwrap();
        let mut r = options(true);
        r.trace_uses = false;
        r.trace_write_scopes = vec!["contents".into(), "issues".into(), "actions".into()];
        let (c, checked) = f.check(&paths, r);
        let site = c
            .manifest
            .use_sites
            .iter()
            .find(|s| s.kind == "candidate-data-read")
            .unwrap();
        assert!(!property(&checked, &site.symbol));
        assert_eq!(!property(&checked, &site.privileged_symbol), any);
        for (scope, allowed) in [
            ("contents", contents),
            ("issues", issues),
            ("actions", actions),
        ] {
            assert_eq!(
                !property(&checked, &site.scoped_write[scope]),
                allowed,
                "{scope} {permissions}"
            );
        }
    }
}

#[test]
fn invalid_or_repeated_scope_names_are_errors() {
    let f = Fixture::new();
    let paths = fixture(&f, "", ".", "read", "true");
    let ir = parser::parse_workflows(&paths).unwrap();
    for scopes in [
        vec!["contents", "contents"],
        vec!["id-token"],
        vec!["other"],
        vec![""],
    ] {
        let mut r = options(true);
        r.trace_write_scopes = scopes.into_iter().map(String::from).collect();
        assert!(compiler::compile(ir.clone(), r).is_err());
    }
}

#[test]
fn forced_literal_removal_handles_absence_and_clears_only_the_selected_member() {
    for (prior, force, success) in [
        (false, true, true),
        (true, true, true),
        (false, false, false),
        (true, false, true),
    ] {
        let f = Fixture::new();
        let applied = if prior {
            "echo initial > x"
        } else {
            "echo ready"
        };
        let path=f.put("x.yml",&format!("on: pull_request\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: {applied}\n      - run: echo second > kept.txt\n      - run: rm {}x\n      - uses: actions/upload-artifact@v4\n        with: {{name: data, path: kept.txt}}\n",if force {"-f "}else{""}));
        let mut r = fixed("pull_request");
        r.runs.truncate(1);
        let (c, out) = f.check(&[path], r);
        assert_eq!(
            !property(&out, "untrusted_saved"),
            success,
            "{prior} {force}"
        );
        assert!(
            !c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "shell-contract")
        );
    }
    for invalid in [
        "rm -f",
        "rm -f -q",
        "rm -f $path",
        "rm -f *",
        "rm -rf dir",
        "rm -f a b",
        "rm -f ../x",
        "rm -f a/",
        "rm -f /x",
        "rm -f '",
        "rm -f \"",
    ] {
        assert!(workflow_smv::shell::parse(invalid).is_err(), "{invalid}");
    }
}

#[test]
fn metadata_candidate_requires_a_matching_live_producer_and_consumer() {
    for (variant, expect) in [
        ("ordinary", Some(true)),
        ("wrong-name", None),
        ("missing-output", None),
        ("changed", None),
        ("duplicate", None),
        ("no-file", Some(false)),
        ("denied", Some(false)),
        ("output-skip", Some(false)),
        ("checkout-skip", Some(false)),
        ("isolated", Some(false)),
        ("event-ref", None),
    ] {
        let f = Fixture::new();
        let source = f.put(
            "write.yml",
            &r#"name: Source
on: pull_request
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - if: ENABLE
        run: echo token > choice.txt
      - uses: actions/upload-artifact@v4
        with: {name: files, path: choice.txt}
"#
            .replace(
                "ENABLE",
                if variant == "no-file" {
                    "false"
                } else {
                    "true"
                },
            ),
        );
        let mut yaml = r#"on:
  workflow_run:
    workflows: [Source]
    types: [completed]
permissions: {actions: read, contents: write}
jobs:
  b:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: files
          github-token: ${{ github.token }}
          run-id: ${{ github.event.workflow_run.id }}
          path: ${{ runner.temp }}/box
      - id: data
        if: true
        run: |
          dir="${{ runner.temp }}/box"
          unit="$(head -n1 "$dir/choice.txt")"
          echo "value=$unit" >> "$GITHUB_OUTPUT"
      - uses: actions/checkout@v4
        with:
          ref: ${{ steps.data.outputs.value }}
"#
        .to_owned();
        let emit = r#"echo "value=$unit" >> "$GITHUB_OUTPUT""#;
        yaml = match variant {
            "wrong-name" => yaml.replace("outputs.value", "outputs.another"),
            "missing-output" => yaml.replace(emit, "echo other"),
            "changed" => yaml.replace(emit, &format!("unit=other\n          {emit}")),
            "duplicate" => yaml.replace(emit, &format!("{emit}\n          {emit}")),
            "denied" => yaml.replace("actions: read", "actions: none"),
            "output-skip" => yaml.replace("if: true", "if: false"),
            "checkout-skip" => yaml.replace(
                "- uses: actions/checkout@v4",
                "- if: false\n        uses: actions/checkout@v4",
            ),
            "isolated" => yaml.replace(
                "path: ${{ runner.temp }}/box",
                "path: ${{ runner.temp }}/other",
            ),
            "event-ref" => yaml.replace(
                "steps.data.outputs.value",
                "github.event.workflow_run.head_branch",
            ),
            _ => yaml,
        };
        let mut r = fixed("pull_request");
        r.trace_checkout_inputs = true;
        let (c, out) = f.check(&[source, f.put("read.yml", &yaml)], r);
        let [input] = c.manifest.checkout_inputs.as_slice() else {
            panic!("{variant}")
        };
        assert_eq!(
            input
                .joint_candidate
                .as_ref()
                .map(|symbol| !property(&out, symbol)),
            expect,
            "{variant}"
        );
        if variant == "event-ref" {
            assert_eq!(input.ref_source, "workflow_run.head_branch");
            assert!(!property(&out, &input.succeeded));
        }
    }
}

#[test]
fn direct_origin_follows_executed_shell_mutations() {
    // 復元済みファイルをそのまま読む場合と，実際に置き換えた場合を分ける．
    // 失敗後にも観測できるように，後続 step は !cancelled() にする．
    // always() では書換え前のキャンセルで中間 step を飛び越せる．
    let cases = [
        ("test -f sample.json || echo 'fallback' > sample.json", true),
        ("exit 0\necho demo > sample.json", true),
        ("cp missing.txt sample.json", true),
        ("exit 1\nrm sample.json", true),
        ("echo demo > sample.json\nexit 1", false),
        (
            "echo demo > sample.json\ntest -f sample.json || echo 'fallback' > sample.json",
            false,
        ),
        (
            "test -f sample.json || echo 'fallback' > sample.json\necho demo > sample.json",
            false,
        ),
        (
            "rm sample.json\ntest -f sample.json || echo 'fallback' > sample.json",
            false,
        ),
        ("cp sample.json copy.json\ncp copy.json sample.json", false),
        ("echo demo > other.txt", true),
    ];
    let mut differences = Vec::new();
    for (script, expected) in cases {
        let f = Fixture::new();
        let paths = fixture(&f, "", ".", "none", "${{ !cancelled() }}");
        let text = fs::read_to_string(&paths[1]).unwrap().replace(
            "      - uses: actions/github-script",
            &format!(
                "      - run: |\n          {}\n      - uses: actions/github-script",
                script.replace('\n', "\n          ")
            ),
        );
        fs::write(&paths[1], text).unwrap();
        let (c, r) = f.check(&paths, with_boundary(true, true, false));
        assert!(!property(&r, "transfer"), "{script}");
        let site = c
            .manifest
            .use_sites
            .iter()
            .find(|s| s.kind == "candidate-data-read")
            .unwrap();
        let obs = site.direct_artifact.as_ref().unwrap();
        assert_eq!(obs.members.len(), 1, "{script}");
        let reached = !property(&r, &obs.privileged_symbol);
        if reached != expected {
            differences.push((script, expected, reached));
        }
    }
    assert!(differences.is_empty(), "{differences:?}");
}
