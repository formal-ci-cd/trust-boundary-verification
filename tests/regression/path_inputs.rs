use super::*;
use workflow_smv::ir::Operation;
use workflow_smv::smv::atom;

const SAVE: &str = r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - id: mark
        run: |
          mkdir -p store
          echo blue > store/color.txt
          echo "folder=old" >> "$GITHUB_OUTPUT"
          echo "folder=store" >> "$GITHUB_OUTPUT"
          echo "LATER=store" >> "$GITHUB_ENV"
      - uses: actions/upload-artifact@v4
        with:
          path: ${{ steps.mark.outputs.folder }}/color.txt
          name: colour
"#;

fn parse(f: &Fixture, yaml: &str) -> workflow_smv::ir::ModelInput {
    parser::parse_workflows(&[f.put("example.yml", yaml)]).unwrap()
}

fn build(f: &Fixture, yaml: &str) -> compiler::Compiled {
    compiler::compile(
        parse(f, yaml),
        Restrictions {
            trace_member_receipts: true,
            ..Default::default()
        },
    )
    .unwrap()
}

fn reaches(f: &Fixture, c: &compiler::Compiled, q: &str) -> bool {
    // 初期のCache版は複数．全初期状態からEFを求めず，安全性の反例を1本探す．
    !additional_property(f, c, &format!("AG !({q})"))
}

#[test]
fn output_and_env_use_the_last_value_at_the_action() {
    for selector in ["steps.mark.outputs.folder", "env.LATER"] {
        let f = Fixture::new();
        let c = build(&f, &SAVE.replace("steps.mark.outputs.folder", selector));
        let args = &c.manifest.ir.jobs[0].steps[1].path_inputs;
        assert_eq!(args.len(), 1);
        assert_eq!(args[0].value, "store");
        assert_eq!(
            c.manifest.objects[0].patterns,
            ["/workspace/store/color.txt"]
        );
        assert!(reaches(
            &f,
            &c,
            "pc_j0 = done & object_0 & path_ready_j0_s1"
        ));
        assert!(reaches(
            &f,
            &c,
            &format!("outcome_j0_s0 = {} & !object_0", atom("failure"))
        ));
        assert!(!reaches(&f, &c, "object_0 & !path_ready_j0_s1"));
    }
}

#[test]
fn command_file_paths_link_both_ends_of_the_transfer() {
    for (save, load, selector) in [
        ("upload-artifact", "download-artifact", "name"),
        ("cache/save", "cache/restore", "key"),
        ("cache", "cache/restore", "key"),
    ] {
        let f = Fixture::new();
        let yaml = SAVE
            .replace("upload-artifact", save)
            .replace("name: colour", &format!("{selector}: colour"))
            .replace("steps.mark.outputs.folder }}/color.txt", "env.LATER }}")
            + &format!(
                r#"  read:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - id: where
        run: |
          echo "target=store" >> "$GITHUB_OUTPUT"
          echo "DEST=store" >> "$GITHUB_ENV"
      - uses: actions/{load}@v4
        with:
          path: ${{{{ steps.where.outputs.target }}}}
          {selector}: colour
      - run: cat store/color.txt
"#
            );
        let c = build(&f, &yaml);
        let r = c
            .manifest
            .member_receipts
            .iter()
            .find(|r| r.key.destination == "/workspace/store/color.txt")
            .expect(save);
        assert!(
            reaches(
                &f,
                &c,
                &format!(
                    "pc_j1 = done & {} & object_0 & path_ready_j0_s1 & path_ready_j1_s1",
                    r.received
                )
            ),
            "{save}"
        );
        assert!(!reaches(
            &f,
            &c,
            &format!("{} & !(path_ready_j0_s1 & path_ready_j1_s1)", r.received)
        ));
    }
}

#[test]
fn path_inputs_do_not_invent_a_missing_or_ambiguous_output() {
    for y in [
        SAVE.replace("steps.mark", "steps.other"),
        SAVE.replace("folder=store", "folder=$UNKNOWN"),
        SAVE.replace("folder=store", "folder=../outside"),
        SAVE.replace("id: mark", "id: mark\n        if: false"),
        SAVE.replace("id: mark", "id: mark\n        continue-on-error: true"),
        SAVE.replace("steps.mark.outputs.folder", "env.folder"),
        SAVE.replace("steps.mark.outputs.folder", "steps.mark.outputs.LATER"),
        SAVE.replace(
            "          echo \"folder=store",
            "          exit 0\n          echo \"folder=store",
        ),
    ] {
        let f = Fixture::new();
        let m = parse(&f, &y);
        assert!(m.jobs[0].steps[1].path_inputs.is_empty());
        assert!(
            m.diagnostics.iter().any(|d| d.code == "workspace-path"),
            "{y}"
        );
    }
}

#[test]
fn unambiguous_step_output_survives_intervening_commands() {
    let f = Fixture::new();
    let y = SAVE.replace(
        "      - uses:",
        "      - run: echo green > unrelated\n      - uses:",
    );
    let c = build(&f, &y);
    assert!(reaches(
        &f,
        &c,
        "pc_j0 = done & object_0 & path_ready_j0_s2"
    ));
}

fn needs_path(export: &str, consumer_first: bool) -> String {
    let a = format!(
        r#"  produce:
    runs-on: ubuntu-latest
    outputs:
      folder: {export}
    steps:
      - id: mark
        run: |
          echo "folder=old" >> "$GITHUB_OUTPUT"
          echo "folder=store" >> "$GITHUB_OUTPUT"
"#
    );
    let b = r#"  build:
    runs-on: ubuntu-latest
    needs: produce
    steps:
      - run: echo blue > store/color.txt
      - uses: actions/upload-artifact@v4
        with:
          path: ${{ needs.produce.outputs.folder }}/color.txt
          name: colour
"#;
    if consumer_first {
        format!("on: push\njobs:\n{b}{a}")
    } else {
        format!("on: push\njobs:\n{a}{b}")
    }
}

#[test]
fn path_through_needs_waits_for_the_right_producer_in_both_orders() {
    for export in ["store", "${{ steps.mark.outputs.folder }}"] {
        for order in [false, true] {
            let f = Fixture::new();
            let id = if order { "z_produce" } else { "a_produce" };
            let c = build(&f, &needs_path(export, order).replace("produce", id));
            assert_eq!(
                c.manifest.objects.len(),
                1,
                "{:?}",
                c.manifest.ir.diagnostics
            );
            let producer = c.manifest.ir.jobs.iter().position(|j| j.id == id).unwrap();
            let reader = 1 - producer;
            assert_eq!(
                c.manifest.objects[0].patterns,
                ["/workspace/store/color.txt"]
            );
            assert!(reaches(
                &f,
                &c,
                &format!("object_0 & pc_j{reader} = done & path_ready_j{reader}_s1")
            ));
            assert!(!reaches(
                &f,
                &c,
                &format!("object_0 & pc_j{producer} != done")
            ));
        }
    }
}

#[test]
fn unbound_needs_and_ambiguous_job_outputs_are_not_constants() {
    let y = needs_path("${{ steps.mark.outputs.folder }}", false);
    for source in [
        y.replace("    needs: produce\n", ""),
        y.replace("    needs: produce", "    needs: produce\n    if: always()"),
        y.replace(
            "  produce:",
            "  produce:\n    strategy:\n      matrix:\n        target: [red, blue]",
        ),
        y.replace("      - id: mark", "      - id: mark\n        if: false"),
        y.replace("steps.mark.outputs.folder", "steps.other.outputs.folder"),
        y.replace(
            "needs.produce.outputs.folder",
            "needs.produce.outputs.missing",
        ),
    ] {
        let f = Fixture::new();
        let m = parse(&f, &source);
        assert!(
            m.diagnostics.iter().any(|d| d.code == "workspace-path"),
            "{source}"
        );
        assert!(
            m.jobs
                .iter()
                .flat_map(|j| &j.steps)
                .all(|s| s.path_inputs.is_empty())
        );
    }
}

#[test]
fn cache_version_disagreement_prevents_receipt_even_with_the_right_path() {
    let f = Fixture::new();
    let y = SAVE
        .replace("upload-artifact", "cache/save")
        .replace("name: colour", "key: colour\n          version: v1")
        .replace("steps.mark.outputs.folder }}/color.txt", "env.LATER }}")
        + r#"  read:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {key: colour, path: store, version: v2}
      - run: cat store/color.txt
"#;
    let c = build(&f, &y);
    let receipt = &c.manifest.member_receipts[0].received;
    assert!(reaches(&f, &c, "object_0 & pc_j1 = s1"));
    assert!(!reaches(&f, &c, receipt));
}

#[test]
fn shell_roots_match_official_contexts_without_leaking_into_env() {
    for (name, context, dir) in [
        ("RUNNER_TEMP", "runner.temp", "/tmp/runner"),
        (
            "RUNNER_TOOL_CACHE",
            "runner.tool_cache",
            "/runner-tool-cache",
        ),
        ("GITHUB_WORKSPACE", "github.workspace", "/workspace"),
    ] {
        let f = Fixture::new();
        let yaml = format!(
            r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: |
          echo blue > "${{{name}}}/color.txt"
          cat "${name}/color.txt"
      - uses: actions/upload-artifact@v4
        with:
          name: colour
          path: ${{{{ {context} }}}}/color.txt
"#
        );
        let c = build(&f, &yaml);
        let step = &c.manifest.ir.jobs[0].steps[0];
        assert_eq!(step.shell_roots[name], dir);
        assert!(!step.env.contains_key(name));
        assert!(reaches(&f, &c, "object_0 & pc_j0 = done"));
        assert!(
            !c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "shell-program-domain")
        );
    }
}

#[test]
fn windows_relative_separators_preserve_version_and_reject_unbound_roots() {
    for (action, selector) in [
        ("upload-artifact", "name"),
        ("cache/save", "key"),
        ("cache/restore", "key"),
        ("cache", "key"),
        ("download-artifact", "name"),
    ] {
        for (path, valid) in [
            (r".\store\file.txt", true),
            (r"C:\external\file.txt", false),
            (r"\\host\dir\file.txt", false),
            (r"..\store\file.txt", false),
        ] {
            let f = Fixture::new();
            let m = parse(
                &f,
                &format!(
                    "on: push\njobs:\n  a:\n    runs-on: windows-latest\n    steps:\n      - uses: actions/{action}@v4\n        with:\n          {selector}: colour\n          path: '{path}'\n"
                ),
            );
            let op = &m.jobs[0].steps[0].operations[0];
            use workflow_smv::ir::Operation;
            let target = match op {
                Operation::Cache {
                    path: p,
                    cache_version_paths,
                    ..
                } => {
                    assert_eq!(cache_version_paths, &[path]);
                    Some(p)
                }
                Operation::Upload { paths, .. } => paths.first(),
                Operation::Download { path, .. } => Some(path),
                _ => None,
            };
            if valid {
                assert_eq!(target.unwrap(), "/workspace/store/file.txt")
            } else {
                assert!(target.is_none(), "{path} {op:?}")
            }
        }
    }
}

#[test]
fn server_url_is_a_shared_frozen_value_not_an_unbound_shell_variable() {
    let f = Fixture::new();
    let c = build(
        &f,
        r#"on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - id: a
        run: echo "value=$GITHUB_SERVER_URL" >> "$GITHUB_OUTPUT"
      - id: b
        run: echo "value=$GITHUB_SERVER_URL" >> "$GITHUB_OUTPUT"
      - if: steps.a.outputs.value == 'https://example.invalid'
        run: echo blue > store.txt
"#,
    );
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "server-url-domain")
    );
    let val = atom("value");
    for status in ["success", "skipped"] {
        assert!(reaches(
            &f,
            &c,
            &format!("pc_j0 = done & outcome_j0_s2 = {}", atom(status))
        ));
    }
    assert!(reaches(&f, &c, "pc_j0 = done"));
    assert!(!reaches(
        &f,
        &c,
        &format!("pc_j0 = done & output_j0_s0_{val} != output_j0_s1_{val}")
    ));
}

const CHOOSE: &str = r#"      - id: choose
        env:
          BRANCH: ${{ github.head_ref }}
        run: |
          set -eu
          if [ "$BRANCH" = 'topic' ]; then
            echo 'folder=blue' >> "$GITHUB_OUTPUT"
          else
            echo 'folder=red' >> "$GITHUB_OUTPUT"
          fi
"#;

fn branch_prefix() -> String {
    r#"on: pull_request
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: |
          mkdir -p blue
          mkdir -p red
          echo blue > blue/file.txt
          echo red > red/file.txt
"#
    .to_owned()
        + CHOOSE
}

fn branch_action(action: &str, path: &str) -> String {
    let selector = if action.starts_with("cache") {
        "key"
    } else {
        "name"
    };
    format!(
        "      - uses: actions/{action}@v4\n        with:\n          {selector}: colour\n          path: {path}\n"
    )
}

#[test]
fn two_paths_select_only_the_file_in_the_taken_branch() {
    for action in ["upload-artifact", "cache/save", "cache"] {
        for env in [true, false] {
            let f = Fixture::new();
            let mut y =
                branch_prefix() + &branch_action(action, "${{ steps.choose.outputs.folder }}");
            if env {
                y = y
                    .replace("GITHUB_OUTPUT", "GITHUB_ENV")
                    .replace("steps.choose.outputs.folder", "env.folder");
            }
            let c = build(&f, &y);
            assert_eq!(
                c.manifest.ir.jobs[0].steps[2].path_cases.len(),
                2,
                "{:?}",
                c.manifest.ir.diagnostics
            );
            let [a, b] = c.manifest.objects.as_slice() else {
                panic!("one object per path")
            };
            assert_eq!(a.path, "/workspace/blue");
            assert_eq!(b.path, "/workspace/red");
            for (i, o) in [a, b].iter().enumerate() {
                let q = format!("path_case_j0_s2_{i}");
                assert!(
                    reaches(&f, &c, &format!("pc_j0 = done & {} & {q}", o.id)),
                    "{action}, {i}"
                );
                assert!(!reaches(&f, &c, &format!("{} & !{q}", o.id)));
            }
            assert!(!reaches(&f, &c, "object_0 & object_1"));
        }
    }
}

#[test]
fn path_case_receipt_never_updates_the_other_destination() {
    for (save, restore) in [
        ("upload-artifact", "download-artifact"),
        ("cache/save", "cache/restore"),
        ("cache", "cache/restore"),
    ] {
        let f = Fixture::new();
        let path = "${{ steps.choose.outputs.folder }}";
        let text = branch_prefix()
            + &branch_action(save, path)
            + "  b:\n    runs-on: ubuntu-latest\n    needs: a\n    steps:\n"
            + CHOOSE
            + &branch_action(restore, path)
            + "      - run: |\n          cat blue/file.txt 2>/dev/null || true\n          cat red/file.txt 2>/dev/null || true\n";
        let m = parse(&f, &text);
        let c = compiler::compile(
            m,
            Restrictions {
                track_received_paths: true,
                trace_cache_sources: true,
                constrain_cache_priority: true,
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(
            c.manifest.ir.jobs[1].steps[1].path_cases.len(),
            2,
            "{restore}"
        );
        for (i, name) in ["blue", "red"].iter().enumerate() {
            let dest = format!("/workspace/{name}/file.txt");
            let items: Vec<_> = c
                .manifest
                .member_receipts
                .iter()
                .filter(|r| r.key.destination == dest)
                .map(|r| r.received.clone())
                .collect();
            assert!(!items.is_empty(), "{save} {name}");
            let any = items.join(" | ");
            assert!(
                reaches(&f, &c, &format!("pc_j1 = done & object_{i} & ({any})")),
                "{save} {name}"
            );
            assert!(
                !reaches(&f, &c, &format!("({any}) & !path_case_j1_s1_{i}")),
                "{save} {name}"
            );
        }
    }
}

#[test]
fn same_receipt_site_two_destinations_only_the_selected_one_can_reach_l2() {
    let f = Fixture::new();
    let y = r#"on: pull_request
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: echo blue > file.txt
      - uses: actions/upload-artifact@v4
        with: {name: colour, path: file.txt}
  b:
    needs: a
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
"#
    .to_owned()
        + CHOOSE
        + &branch_action("download-artifact", "${{ steps.choose.outputs.folder }}")
        + "      - run: cat blue/file.txt\n";
    let ir = parse(&f, &y);
    let options = Restrictions {
        trace_lineage: Some("object_0:file.txt".into()),
        lineage_receipt: Some([1, 1]),
        l2_site: Some([1, 2]),
        trace_write_scopes: vec!["contents".into()],
        ..Default::default()
    };
    assert!(compiler::compile(ir.clone(), options.clone()).is_err());
    for name in ["blue", "red", "absent"] {
        let result = compiler::compile(
            ir.clone(),
            Restrictions {
                lineage_destination: Some(format!("/workspace/{name}/file.txt")),
                ..options.clone()
            },
        );
        if name == "absent" {
            assert!(result.is_err());
            continue;
        }
        let c = result.unwrap();
        assert_eq!(c.manifest.member_receipts.len(), 2);
        let target = c.manifest.l2_target.as_ref().unwrap();
        assert_eq!(
            target.receipt.destination,
            format!("/workspace/{name}/file.txt")
        );
        let receipt = c
            .manifest
            .member_receipts
            .iter()
            .find(|r| r.key == target.receipt)
            .unwrap();
        assert!(reaches(&f, &c, &receipt.received));
        assert_eq!(reaches(&f, &c, "l2_target"), name == "blue");
    }
}

#[test]
fn failed_miss_and_candidate_versions_follow_only_the_chosen_path() {
    let f = Fixture::new();
    let text = r#"on: pull_request
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: |
          mkdir -p blue
          echo blue > blue/file.txt
      - uses: actions/cache/save@v4
        with: {key: colour, path: blue}
  b:
    needs: a
    runs-on: ubuntu-latest
    steps:
"#
    .to_owned()
        + CHOOSE
        + &branch_action("cache/restore", "${{ steps.choose.outputs.folder }}")
        + "          fail-on-cache-miss: true\n      - run: cat blue/file.txt\n";
    let c = build(&f, &text);
    assert_eq!(c.manifest.ir.jobs[1].steps[1].path_cases.len(), 2);
    let hit = format!("outcome_j1_s1 = {}", atom("success"));
    assert!(reaches(
        &f,
        &c,
        &format!("pc_j1 = done & object_0 & path_case_j1_s1_0 & {hit}")
    ));
    assert!(reaches(
        &f,
        &c,
        &format!(
            "pc_j1 = failed & object_0 & path_case_j1_s1_1 & outcome_j1_s1 = {}",
            atom("failure")
        )
    ));
    assert!(!reaches(&f, &c, &format!("path_case_j1_s1_1 & {hit}")));
}

#[test]
fn missing_branch_value_does_not_become_the_other_paths_literal() {
    for assigned in [
        "echo none",
        "echo 'folder=' >> \"$GITHUB_OUTPUT\"",
        "echo 'folder=../unsafe' >> \"$GITHUB_OUTPUT\"",
    ] {
        let f = Fixture::new();
        let y = branch_prefix().replace("echo 'folder=red' >> \"$GITHUB_OUTPUT\"", assigned)
            + &branch_action("upload-artifact", "${{ steps.choose.outputs.folder }}");
        let ir = parse(&f, &y);
        assert!(
            ir.diagnostics.iter().any(|d| d.code == "workspace-path"),
            "{assigned}"
        );
        let last = &ir.jobs[0].steps[2];
        assert!(last.path_inputs.is_empty() && last.path_cases.is_empty());
    }
}

#[test]
fn the_selected_upload_alone_controls_file_absence_and_error() {
    let f = Fixture::new();
    let text = branch_prefix().replace("          echo red > red/file.txt\n", "")
        + &branch_action("upload-artifact", "${{ steps.choose.outputs.folder }}")
        + "          if-no-files-found: error\n";
    let c = build(&f, &text);
    assert!(reaches(
        &f,
        &c,
        "path_case_j0_s2_0 & object_0 & pc_j0 = done"
    ));
    assert!(reaches(&f, &c, "path_case_j0_s2_1 & pc_j0 = failed"));
    assert!(!reaches(
        &f,
        &c,
        "path_case_j0_s2_1 & (pc_j0 = done | object_0 | object_1)"
    ));
}

#[test]
fn literal_external_directories_do_not_alias_workspace_or_each_other() {
    for root in ["/opt/sdk", "/var/cache/app", "/home/sample/out"] {
        let yaml = format!(
            r#"on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: echo blue > {root}/color.txt
      - uses: actions/upload-artifact@v4
        with:
          name: colour
          path: {root}/color.txt
  b:
    needs: a
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: colour
          path: {root}/dest
      - run: cat {root}/dest/color.txt
"#
        );
        let f = Fixture::new();
        let c = build(&f, &yaml);
        let [member] = c.manifest.member_receipts.as_slice() else {
            panic!("{root}")
        };
        assert_eq!(member.key.destination, format!("{root}/dest/color.txt"));
        assert!(reaches(
            &f,
            &c,
            &format!("pc_j1 = done & {}", member.received)
        ));
        assert!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|x| x.code == "runner-absolute-path")
        );
        for other in [root[1..].to_owned(), format!("{root}-other")] {
            let g = Fixture::new();
            let wrong = yaml.replacen(&format!("> {root}/"), &format!("> {other}/"), 1);
            let d = build(&g, &wrong);
            assert!(!reaches(&g, &d, "object_0"), "{root}/{other}");
        }
    }
}

#[test]
fn system_paths_need_a_specific_static_subdirectory() {
    for value in [
        "/home",
        "/home/user",
        "/home/*/dir",
        "/home/./user/../x",
        "/var/cache",
        "/var/cache/*",
        "/var/tmp/foo",
        "/opt/*/x",
        "/opt",
        "/etc/config",
        "/proc/self",
        "/opt/a/../b",
        "/var/cache/${{ env.UNBOUND }}",
    ] {
        assert!(
            workflow_smv::artifact_path::resolve(value).is_none(),
            "{value}"
        );
        assert!(parser::workspace_path(value).is_none(), "{value}");
    }
    assert_eq!(
        workflow_smv::artifact_path::resolve("!/var/cache/app/log/*.txt").as_deref(),
        Some("!/var/cache/app/log/*.txt")
    );
    assert_eq!(
        parser::workspace_path("opt/a").as_deref(),
        Some("/workspace/opt/a")
    );
}

#[test]
fn cache_matches_a_literal_absolute_root_without_rewriting_its_version() {
    for action in ["cache", "cache/save"] {
        let f = Fixture::new();
        let yaml = format!(
            r#"on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: echo blue > /var/cache/app/color.txt
      - uses: actions/{action}@v4
        with:
          key: colour
          path: /var/cache/app
  b:
    needs: a
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with:
          key: colour
          path: /var/cache/app
      - run: cat /var/cache/app/color.txt
"#
        );
        let c = build(&f, &yaml);
        let [r] = c.manifest.member_receipts.as_slice() else {
            panic!("{action}")
        };
        assert_eq!(r.key.destination, "/var/cache/app/color.txt");
        assert!(reaches(&f, &c, &format!("pc_j1 = done & {}", r.received)));
        let g = Fixture::new();
        let wrong = yaml.replace(
            "path: /var/cache/app\n      - run:",
            "path: /var/cache/./app\n      - run:",
        );
        let other = build(&g, &wrong);
        for rec in &other.manifest.member_receipts {
            assert!(!reaches(&g, &other, &rec.received));
        }
    }
}

#[test]
fn external_directories_are_not_written_by_checkout() {
    for (action, arg) in [("upload-artifact", "name"), ("cache/save", "key")] {
        for root in [
            "/opt/colour",
            "/home/demo/result",
            "/var/cache/demo",
            "${{ runner.tool_cache }}/store",
        ] {
            let f = Fixture::new();
            let yaml = format!(
                r#"on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/{action}@v4
        with:
          {arg}: colours
          path: {root}/
"#
            );
            let c = build(&f, &yaml);
            assert_eq!(c.manifest.objects.len(), 1);
            assert!(reaches(&f, &c, "pc_j0 = done"), "{action}: {root}");
            assert!(!reaches(&f, &c, "object_0"), "{action}: {root}");
        }
    }
}

#[test]
fn runner_cache_context_is_distinct_from_a_machine_specific_default() {
    let paths = |p: &str| {
        let f = Fixture::new();
        let yaml = format!(
            "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache@v4\n        with:\n          key: k\n          path: '{p}'\n"
        );
        let m = parse(&f, &yaml);
        let workflow_smv::ir::Operation::Cache {
            path,
            cache_version_paths,
            ..
        } = &m.jobs[0].steps[0].operations[0]
        else {
            panic!("not a Cache: {p}")
        };
        (path.clone(), cache_version_paths.clone())
    };
    let canonical = paths("${{ runner.tool_cache }}/bin");
    assert_eq!(canonical.0, "/runner-tool-cache/bin");
    assert_eq!(canonical, paths("${{RUNNER.Tool_Cache}}/bin"));
    assert_ne!(canonical, paths("/opt/hostedtoolcache/bin"));
    assert_ne!(canonical, paths("runner-tool-cache/bin"));
    let f = Fixture::new();
    for (machine, p) in [
        ("ubuntu-latest", "//opt/app"),
        ("windows-latest", "/opt/app"),
        ("windows-latest", "/home/user/foo"),
    ] {
        let m = parse(
            &f,
            &format!(
                "on: push\njobs:\n  a:\n    runs-on: {machine}\n    steps:\n      - uses: actions/cache@v4\n        with:\n          key: k\n          path: '{p}'\n"
            ),
        );
        assert!(
            m.diagnostics.iter().any(|d| d.code == "workspace-path"),
            "{machine}, {p}"
        );
    }
}

const QUERY: &str = r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - id: query
        run: echo "dir=$(yarn cache dir)" >> "$GITHUB_OUTPUT"
      - uses: actions/cache/save@v4
        with:
          path: ${{ steps.query.outputs.dir }}
          key: demo
"#;

fn query_ir(f: &Fixture, yaml: &str) -> workflow_smv::ir::ModelInput {
    parser::parse_with_path_options(
        &[f.put("query.yml", yaml)],
        Some(16),
        &Default::default(),
        None,
        false,
        None,
        true,
    )
    .unwrap()
}
fn query_compile(f: &Fixture, yaml: &str) -> compiler::Compiled {
    compiler::compile(
        query_ir(f, yaml),
        Restrictions {
            trace_object_receipts: true,
            ..Default::default()
        },
    )
    .unwrap()
}

#[test]
fn directory_query_is_optional_and_checks_the_producer() {
    let f = Fixture::new();
    assert!(
        parse(&f, QUERY)
            .diagnostics
            .iter()
            .any(|d| d.code == "workspace-path")
    );
    let c = query_compile(&f, QUERY);
    let [obj] = c.manifest.objects.as_slice() else {
        panic!("{:?}", c.manifest.ir.diagnostics)
    };
    assert_eq!(obj.path, "/cache-query/j0/s0");
    assert!(obj.cache_version_paths.is_empty());
    let ok = atom("success");
    let fail = atom("failure");
    let available = "cache_directory_available_j0_s0";
    assert!(reaches(&f, &c, &obj.id));
    assert!(!reaches(
        &f,
        &c,
        &format!("{} & (!{available} | outcome_j0_s0 != {ok})", obj.id)
    ));
    assert!(reaches(
        &f,
        &c,
        &format!("outcome_j0_s0 = {ok} & !{available} & outcome_j0_s1 = {fail}")
    ));
    let skipped = QUERY.replace("- id: query", "- id: query\n        if: false");
    let c = query_compile(&f, &skipped);
    assert!(reaches(
        &f,
        &c,
        &format!("outcome_j0_s0 = {}", atom("skipped"))
    ));
    assert!(!reaches(&f, &c, &c.manifest.objects[0].id));
    let always = QUERY.replace("        with:", "        if: always()\n        with:");
    let c = query_compile(&f, &always);
    assert!(reaches(
        &f,
        &c,
        &format!("outcome_j0_s0 = {fail} & outcome_j0_s1 = {fail}")
    ));
    assert!(!reaches(
        &f,
        &c,
        &format!("outcome_j0_s0 = {fail} & {}", c.manifest.objects[0].id)
    ));
}

#[test]
fn directory_query_shares_only_the_same_write() {
    let f = Fixture::new();
    let second = QUERY.split_once("      - uses:").unwrap().1;
    let same = format!("{QUERY}      - uses:{second}");
    let c = query_compile(&f, &same);
    assert_eq!(c.manifest.objects[0].path, c.manifest.objects[1].path);
    assert!(reaches(&f, &c, "path_ready_j0_s1 & path_ready_j0_s2"));
    assert!(!reaches(&f, &c, "path_ready_j0_s1 != path_ready_j0_s2"));
    let text = format!(
        "{QUERY}{}",
        QUERY
            .split_once("    steps:\n")
            .unwrap()
            .1
            .replace("query", "next_query")
    );
    let c = query_compile(&f, &text);
    assert_ne!(c.manifest.objects[0].path, c.manifest.objects[1].path);
    assert!(reaches(
        &f,
        &c,
        &format!(
            "outcome_j0_s2 = {} & path_ready_j0_s1 & !path_ready_j0_s3",
            atom("success")
        )
    ));
}

#[test]
fn directory_query_is_a_closed_command_and_slot_contract() {
    let f = Fixture::new();
    let env = QUERY
        .replace("GITHUB_OUTPUT", "GITHUB_ENV")
        .replace("steps.query.outputs.dir", "env.dir");
    for cmd in [
        "pnpm store path --silent",
        "pnpm store path",
        "composer config cache-files-dir",
        "yarn config get cacheFolder",
        "npm config get cache",
    ] {
        let ir = query_ir(&f, &env.replace("yarn cache dir", cmd));
        assert!(
            ir.diagnostics
                .iter()
                .any(|d| d.code == "cache-directory-query"),
            "{cmd}"
        );
    }
    for bad in [
        QUERY.replace("yarn cache dir", "yarn cache dir; echo other"),
        QUERY.replace("steps.query.outputs.dir", "steps.query.outputs.other"),
        QUERY.replace("steps.query.outputs.dir }}", "steps.query.outputs.dir }}/x"),
        QUERY.replace("dir=$(", "wrong=$("),
        QUERY.replace("GITHUB_OUTPUT", "GITHUB_ENV"),
        QUERY.replace("run: echo", "shell: pwsh\n        run: echo"),
        QUERY.replace("run: echo", "continue-on-error: true\n        run: echo"),
        QUERY.replace("ubuntu-latest", "windows-latest"),
        env.replace(
            "      - uses:",
            "      - run: python other.py\n      - uses:",
        ),
        env.replace(
            "        with:",
            "        env: {dir: override}\n        with:",
        ),
        env.replace("cache/save", "cache") + "      - run: echo 'dir=changed' >> \"$GITHUB_ENV\"\n",
    ] {
        let ir = query_ir(&f, &bad);
        assert!(
            ir.jobs[0]
                .steps
                .iter()
                .all(|s| s.path_inputs.iter().all(|a| !matches!(
                    a.source,
                    workflow_smv::ir::PathSource::DirectoryQuery { .. }
                ))),
            "{bad}"
        )
    }
}

#[test]
fn directory_query_windows_and_macos_roots_do_not_alias_workspace() {
    let f = Fixture::new();
    for (os, raw, expected) in [
        (
            "windows-latest",
            r"C:\Users\ci\AppData\cache",
            "/windows-drive/C/Users/ci/AppData/cache",
        ),
        (
            "windows-latest",
            r"D:\Program Files (x86)\Tools",
            "/windows-drive/D/Program Files (x86)/Tools",
        ),
        (
            "macos-latest",
            "/Users/ci/Library/Caches/demo",
            "/Users/ci/Library/Caches/demo",
        ),
    ] {
        let yaml = QUERY
            .replace("ubuntu-latest", os)
            .replace("${{ steps.query.outputs.dir }}", raw);
        let ir = parse(&f, &yaml);
        assert!(
            matches!(&ir.jobs[0].steps[1].operations[0],Operation::Cache{path,cache_version_paths,..} if path==expected && cache_version_paths==&[raw])
        );
    }
    for raw in [
        r"C:\Users\ci\..\escape",
        r"C:\Users\ci",
        r"\\host\share\file",
        r"C:\Users\ci\%TEMP%",
        r"C:\Users\ci\file:stream",
        r"C:\Users\ci\dir.",
        r"/Users/ci/app",
    ] {
        let ir = parse(
            &f,
            &QUERY
                .replace("ubuntu-latest", "windows-latest")
                .replace("${{ steps.query.outputs.dir }}", raw),
        );
        assert!(
            ir.diagnostics.iter().any(|d| d.code == "workspace-path"),
            "{raw}"
        );
    }
}

#[test]
fn directory_query_missing_matrix_suffix_preserves_known_paths() {
    let f = Fixture::new();
    let yaml = r#"on: push
jobs:
  test:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        include:
          - {os: ubuntu-latest, dir: '~/.cargo'}
          - {os: windows-latest, dir: 'C:\Users\ci\cargo', suffix: '.exe'}
    steps:
      - uses: actions/cache@v4
        with:
          key: tool
          path: ${{ matrix.dir }}/bin/tool${{ matrix.suffix }}
"#;
    let ir = parse(&f, yaml);
    for (job, expected) in ir.jobs.iter().zip([
        "/runner-home/.cargo/bin/tool",
        "/windows-drive/C/Users/ci/cargo/bin/tool.exe",
    ]) {
        assert!(
            matches!(&job.steps[0].operations[0],Operation::Cache{path,..} if path==expected),
            "{:?}",
            job.steps
        );
    }
    assert_eq!(ir.jobs.len(), 2);
}

#[test]
fn directory_query_post_restore_requires_both_results() {
    let f = Fixture::new();
    let text = QUERY.replace("cache/save", "cache")
        + r#"  use:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - id: query
        run: echo "dir=$(yarn cache dir)" >> "$GITHUB_OUTPUT"
      - uses: actions/cache/restore@v4
        with:
          path: ${{ steps.query.outputs.dir }}
          key: demo
"#;
    let c = query_compile(&f, &text);
    let [receipt] = c.manifest.object_receipts.as_slice() else {
        panic!("{:?}", c.manifest.object_receipts)
    };
    let r = &receipt.received;
    assert!(reaches(&f, &c, &format!("{r} & pc_j1 = done")));
    assert!(!reaches(
        &f,
        &c,
        &format!("{r} & (!cache_directory_available_j0_s0 | !cache_directory_available_j1_s0)")
    ));
    let miss = query_compile(&f, &text.replace("key: demo\n  use:", "key: other\n  use:"));
    assert!(miss.manifest.object_receipts.is_empty());
}

#[test]
fn directory_query_combined_output_survives_a_later_env_write() {
    let f = Fixture::new();
    let yaml = QUERY
        .replace("cache/save", "cache")
        .replace("yarn cache dir", "npm config get cache")
        .replace("\"$GITHUB_OUTPUT\"", "${GITHUB_OUTPUT}")
        + "      - run: echo 'dir=changed' >> \"$GITHUB_ENV\"\n";
    let c = query_compile(&f, &yaml);
    let [o] = c.manifest.objects.as_slice() else {
        panic!("{:?}", c.manifest.ir.diagnostics)
    };
    assert!(o.post);
    assert!(reaches(&f, &c, &format!("{} & pc_j0 = done", o.id)));
    assert!(!reaches(
        &f,
        &c,
        &format!("{} & !cache_directory_available_j0_s0", o.id)
    ));
}

#[test]
fn directory_query_windows_absolute_destination_is_separate() {
    let f = Fixture::new();
    let yaml = QUERY
        .replace("ubuntu-latest", "windows-latest")
        .replace("cache/save", "download-artifact")
        .replace("key: demo", "name: demo")
        .replace("${{ steps.query.outputs.dir }}", r"C:\Users\ci\Downloads\");
    let ir = parse(&f, &yaml);
    assert!(
        matches!(&ir.jobs[0].steps[1].operations[0],Operation::Download{path,..} if path=="/windows-drive/C/Users/ci/Downloads")
    );
    for bad in [
        r"C:\Users\ci\NUL.txt",
        r"C:\Users\ci\..\other",
        r"C:relative",
        r"\\host\share\foo",
    ] {
        let ir = parse(&f, &yaml.replace(r"C:\Users\ci\Downloads\", bad));
        assert!(ir.diagnostics.iter().any(|d| d.code == "workspace-path"));
    }
}

const RECORDED_IDENTITY: &str = r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - id: project
        run: echo "name=$GITHUB_REPOSITORY" >> "$GITHUB_OUTPUT"
      - id: number
        run: echo "name=$GITHUB_RUN_ID" >> "$GITHUB_OUTPUT"
      - if: github.repository == steps.project.outputs.name && github.run_id == steps.number.outputs.name
        run: echo same > out.txt
      - if: github.run_id == '123'
        run: echo first > flag.txt
"#;
const IDENTITY_SETTINGS: &str = r#"{"github_repository":"demo/sample","runs":[{"run":"run0","github_run_id":"123"},{"run":"run1","github_run_id":"456"}],"operation_outcome":true,"disable_cancel_input":true}"#;

#[test]
fn recorded_identity_is_shared_by_context_and_shell_but_scoped_to_each_run() {
    let f = Fixture::new();
    let files = [
        f.put("a.yml", RECORDED_IDENTITY),
        f.put("b.yml", RECORDED_IDENTITY),
    ];
    let ir = parser::parse_workflows(&files).unwrap();
    assert!(compiler::compile(ir.clone(), Restrictions::default()).is_err());
    let c = compiler::compile(ir, serde_json::from_str(IDENTITY_SETTINGS).unwrap()).unwrap();
    let ok = atom("success");
    let skipped = atom("skipped");
    let cond = format!(
        "outcome_j0_s2 = {ok} & outcome_j1_s2 = {ok} & outcome_j0_s3 = {ok} & outcome_j1_s3 = {skipped}"
    );
    assert!(reaches(
        &f,
        &c,
        &format!("pc_j0 = done & pc_j1 = done & ({cond})")
    ));
    assert!(!reaches(
        &f,
        &c,
        &format!("pc_j0 = done & pc_j1 = done & !({cond})")
    ));
    let output = f.root.join("pair.smv");
    let result = std::process::Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
        .arg("compile")
        .args(&files)
        .arg("--scenario")
        .arg(f.put("settings.json", IDENTITY_SETTINGS))
        .arg("--output")
        .arg(&output)
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(std::fs::read_to_string(output).unwrap(), c.smv);
}

#[test]
fn recorded_identity_rejects_invalid_evidence() {
    let f = Fixture::new();
    let files = [
        f.put("a.yml", RECORDED_IDENTITY),
        f.put("b.yml", RECORDED_IDENTITY),
    ];
    let ir = parser::parse_workflows(&files).unwrap();
    for raw in [
        "0",
        "00017",
        "123",
        "-1",
        "12x",
        "",
        "999999999999999999999999",
    ] {
        let cfg = serde_json::from_str(&IDENTITY_SETTINGS.replace("456", raw)).unwrap();
        assert!(compiler::compile(ir.clone(), cfg).is_err());
    }
    for raw in ["empty", "demo/../abc", "demo/", "/project", "x/y/z"] {
        let cfg = serde_json::from_str(&IDENTITY_SETTINGS.replace("demo/sample", raw)).unwrap();
        assert!(compiler::compile(ir.clone(), cfg).is_err());
    }
}
