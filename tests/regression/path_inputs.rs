use super::*;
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
