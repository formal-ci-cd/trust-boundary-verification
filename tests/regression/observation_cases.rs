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
