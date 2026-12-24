//! YAML→IR→SMV→NuSMVを実行し，構造と到達性の対照を確認する．
//! 実workflowのjobや入力Shellを実行するテストではない．
use std::{
    fs,
    path::PathBuf,
    sync::atomic::{AtomicUsize, Ordering},
};
use workflow_smv::{
    compiler,
    ir::{Restrictions, RunRestriction},
    parser, verification,
};
#[path = "regression/artifact_collection_cases.rs"]
mod artifact_collection_cases;
#[path = "regression/artifact_unknown_directory_cases.rs"]
mod artifact_unknown_directory_cases;
#[path = "regression/cache_file_roots.rs"]
mod cache_file_roots;
#[path = "regression/cache_inventory_cases.rs"]
mod cache_inventory_cases;
#[path = "regression/cache_key_cases.rs"]
mod cache_key_cases;
#[path = "regression/cache_path_sets_cases.rs"]
mod cache_path_sets_cases;
#[path = "regression/codex_inventory_probes.rs"]
mod codex_inventory_probes;
#[path = "regression/composite.rs"]
mod composite;
#[path = "regression/l2_site.rs"]
mod l2_site;
#[path = "regression/member_receipts.rs"]
mod member_receipts;
#[path = "regression/observation_cases.rs"]
mod observation_cases;
#[path = "regression/official_paths.rs"]
mod official_paths;
#[path = "regression/opaque_reads.rs"]
mod opaque_reads;
#[path = "regression/path_inputs.rs"]
mod path_inputs;
#[path = "regression/provenance_v3.rs"]
mod provenance_v3;
#[path = "regression/provenance_v4.rs"]
mod provenance_v4;
// レビュー由来の独立7検査（R1R-1・R1R-2 の再現対照を含む）。書式はレビュー原本のままなので fmt 対象外。
#[rustfmt::skip]
#[path = "regression/codex_r1_probes.rs"]
mod codex_r1_probes;
#[path = "regression/ctl_initial_state_controls.rs"]
mod ctl_initial_state_controls;
#[path = "regression/fixed_path_shell_cases.rs"]
mod fixed_path_shell_cases;
#[path = "regression/input_matrix_cases.rs"]
mod input_matrix_cases;
#[path = "regression/literal_output_cases.rs"]
mod literal_output_cases;
#[path = "regression/post_hook_terminal_cases.rs"]
mod post_hook_terminal_cases;
#[path = "regression/relay_cases.rs"]
mod relay_cases;
#[path = "regression/restore_content_cases.rs"]
mod restore_content_cases;
#[path = "regression/restore_content_rci_probes.rs"]
mod restore_content_rci_probes;
#[path = "regression/setup_cache_cases.rs"]
mod setup_cache_cases;
#[path = "regression/setup_post_save_cases.rs"]
mod setup_post_save_cases;
#[path = "regression/setup_restore_failure_cases.rs"]
mod setup_restore_failure_cases;
#[path = "regression/upload_availability_cases.rs"]
mod upload_availability_cases;
#[path = "regression/upload_merge_cases.rs"]
mod upload_merge_cases;
#[path = "regression/upload_presence.rs"]
mod upload_presence;
#[path = "regression/visibility_cases.rs"]
mod visibility_cases;
static NEXT: AtomicUsize = AtomicUsize::new(0);
struct Fixture {
    root: PathBuf,
}
impl Fixture {
    fn new() -> Self {
        let root = std::env::temp_dir().join(format!(
            "workflow-smv-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir_all(&root).unwrap();
        Self { root }
    }
    fn put(&self, name: &str, text: &str) -> PathBuf {
        let p = self.root.join(name);
        fs::write(&p, text).unwrap();
        p
    }
    fn pair(&self, event: &str, read: &str, write: bool) -> Vec<PathBuf> {
        vec![self.put("producer.yml",&format!("name: Producer\non: {event}\npermissions:\n  contents: read\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python build.py\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: result.txt\n")),self.put("consumer.yml",&format!("name: Consumer\non:\n  workflow_run:\n    workflows: [Producer]\n    types: [completed]\npermissions:\n  actions: read\n  contents: {}\njobs:\n  use:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: result\n          path: payload\n          run-id: ${{{{ github.event.workflow_run.id }}}}\n          github-token: ${{{{ github.token }}}}\n      - run: {read}\n",if write{"write"}else{"read"}))]
    }
    fn check(
        &self,
        paths: &[PathBuf],
        restrictions: Restrictions,
    ) -> (compiler::Compiled, verification::CheckResult) {
        let c = compiler::compile(parser::parse_workflows(paths).unwrap(), restrictions).unwrap();
        let model = self.put("model.smv", &c.smv);
        self.put(
            "model.smv.map.json",
            &serde_json::to_string(&c.manifest).unwrap(),
        );
        let result = verification::verify(&model, &self.root.join("check.log"), 40).unwrap();
        let log = fs::read_to_string(self.root.join("check.log")).unwrap();
        // 失敗時はNuSMVの診断全文を残し，構文エラーを不達と取り違えない．
        assert_eq!(result.exit_code, Some(0), "{log}");
        assert!(!result.properties.is_empty(), "{log}");
        assert!(log.contains("No deadlock state exists"), "{log}");
        if let Ok(out) = std::env::var("SMV_TEST_OUTPUT") {
            let dest = PathBuf::from(out).join(self.root.file_name().unwrap());
            fs::create_dir_all(&dest).unwrap();
            for name in ["model.smv", "model.smv.map.json", "check.log"] {
                fs::copy(self.root.join(name), dest.join(name)).unwrap();
            }
        }
        (c, result)
    }
}
impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.root);
    }
}
fn fixed(event: &str) -> Restrictions {
    Restrictions {
        operation_outcome: Some(true),
        runs: vec![
            RunRestriction {
                run: "run0".into(),
                event: Some(event.into()),
                fork: Some(false),
                ..Default::default()
            },
            RunRestriction {
                run: "run1".into(),
                workflow_present: Some(true),
                ..Default::default()
            },
        ],
        ..Default::default()
    }
}
fn property(result: &verification::CheckResult, name: &str) -> bool {
    result
        .properties
        .iter()
        .find(|p| p.expression == format!("AG !{name}"))
        .unwrap_or_else(|| panic!("propertyなし: {name}: {:?}", result.properties))
        .value
}
#[test]
fn cli_can_compile_more_than_32_jobs_when_requested() {
    let f = Fixture::new();
    let mut yaml = String::from("on: push\njobs:\n");
    for job in 1..=33 {
        yaml.push_str(&format!(
            "  build{job}:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo done\n"
        ));
    }
    let source = f.put("jobs.yml", &yaml);
    let model = f.root.join("jobs.smv");
    let run = |options: &[&str]| {
        std::process::Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("compile")
            .arg(&source)
            .arg("--output")
            .arg(&model)
            .args(options)
            .output()
            .unwrap()
    };
    let limited = run(&[]);
    assert!(!limited.status.success());
    assert!(String::from_utf8_lossy(&limited.stderr).contains("job数32"));
    let unlimited = run(&["--no-job-limit"]);
    assert!(
        unlimited.status.success(),
        "{}",
        String::from_utf8_lossy(&unlimited.stderr)
    );
    let manifest: serde_json::Value =
        serde_json::from_slice(&fs::read(f.root.join("jobs.smv.map.json")).unwrap()).unwrap();
    assert_eq!(manifest["ir"]["jobs"].as_array().unwrap().len(), 33);
}

#[test]
fn mixed_type_comparison_remains_a_valid_unknown_guard() {
    let f = Fixture::new();
    let input = f.put(
        "mixed.yml",
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    env:\n      FLAG: 'false'\n    steps:\n      - if: env.FLAG == false\n        run: echo done\n",
    );
    let (compiled, result) = f.check(&[input], Restrictions::default());
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert!(
        compiled
            .manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "expression")
    );
}

#[test]
fn privileged_artifact_read_is_reachable() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "cat payload/result.txt", true);
    let (c, r) = f.check(&p, fixed("pull_request"));
    assert!(!property(&r, "transfer"));
    assert!(!property(&r, "privileged_untrusted_use"));
    assert!(c.smv.contains("FROZENVAR"));
    assert!(c.smv.contains("IVAR"));
    assert!(c.smv.contains("TRANS"));
}
#[test]
fn download_only_has_no_use() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "echo 'done'", true);
    let (_, r) = f.check(&p, fixed("pull_request"));
    assert!(!property(&r, "transfer"));
    assert!(property(&r, "possible_privileged_untrusted_use"));
}
#[test]
fn read_only_consumer_has_no_privileged_use() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "cat payload/result.txt", false);
    let (_, r) = f.check(&p, fixed("pull_request"));
    assert!(!property(&r, "untrusted_use"));
    assert!(property(&r, "privileged_untrusted_use"));
}
#[test]
fn artifact_read_resolves_relative_path_from_run_working_directory() {
    for (job_default, step_override, operand, resolved, explicit_use) in [
        ("", "", "result.txt", Some("/workspace/app"), true),
        (
            "    defaults: {run: {working-directory: other}}\n",
            "",
            "result.txt",
            Some("/workspace/other"),
            false,
        ),
        (
            "    defaults: {run: {working-directory: other}}\n",
            "        working-directory: app\n",
            "result.txt",
            Some("/workspace/app"),
            true,
        ),
        (
            "    defaults: {run: {working-directory: other}}\n",
            "",
            "/workspace/app/result.txt",
            Some("/workspace/other"),
            true,
        ),
        (
            "",
            "        working-directory: ${{ inputs.dir }}\n",
            "result.txt",
            None,
            false,
        ),
    ] {
        let f = Fixture::new();
        let workflow = f.put(
            "workspace.yml",
            &format!(
                r#"
on: pull_request
defaults:
  run:
    working-directory: app
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo payload > result.txt
      - uses: actions/upload-artifact@v4
        with: {{name: product, path: app/result.txt, if-no-files-found: error}}
  consume:
    needs: build
    runs-on: ubuntu-latest
    permissions: {{contents: write}}
{job_default}    steps:
      - uses: actions/download-artifact@v4
        with: {{name: product, path: app}}
      - run: cat {operand}
{step_override}"#,
            ),
        );
        let mut restrictions = fixed("pull_request");
        restrictions.runs.truncate(1);
        let (compiled, result) = f.check(&[workflow], restrictions);
        let steps = &compiled.manifest.ir.jobs[1].steps;
        assert_eq!(steps[0].working_directory, None);
        assert_eq!(steps[1].working_directory.as_deref(), resolved);
        assert!(!property(&result, "transfer"));
        assert_eq!(property(&result, "privileged_untrusted_use"), !explicit_use);
        if resolved.is_none() {
            assert_eq!(result.status, "completed-with-unknown-coverage");
            assert!(matches!(
                steps[1].operations.as_slice(),
                [workflow_smv::ir::Operation::Opaque { .. }]
            ));
            assert!(
                compiled
                    .manifest
                    .ir
                    .diagnostics
                    .iter()
                    .any(|d| d.code == "working-directory")
            );
        } else {
            assert_eq!(result.status, "completed-within-finite-model");
        }
    }
}

#[test]
fn trusted_push_is_not_pr_origin() {
    let f = Fixture::new();
    let p = f.pair("push", "cat payload/result.txt", true);
    let (_, r) = f.check(&p, fixed("push"));
    assert!(!property(&r, "transfer"));
    assert!(property(&r, "untrusted_use"));
}
#[test]
fn unknown_consumer_is_possible_not_explicit_read() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "python consume.py", true);
    let (_, r) = f.check(&p, fixed("pull_request"));
    assert!(property(&r, "privileged_untrusted_use"));
    assert!(!property(&r, "possible_privileged_untrusted_use"));
}
#[test]
fn unsupported_shell_is_unknown_even_when_transfer_is_unreachable() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "python consume.py", true);
    // 保存側は有限契約に収め，未知なのは名前が一致しない取得の後のShellだけにする．
    let producer = fs::read_to_string(&paths[0])
        .unwrap()
        .replace("python build.py", "echo payload > result.txt");
    fs::write(&paths[0], producer).unwrap();
    let consumer = fs::read_to_string(&paths[1])
        .unwrap()
        .replace("          name: result", "          name: missing");
    fs::write(&paths[1], consumer).unwrap();

    let (compiled, result) = f.check(&paths, fixed("pull_request"));
    assert!(property(&result, "transfer"));
    assert!(property(&result, "possible_privileged_untrusted_use"));
    assert_eq!(compiled.manifest.verdict, "unknown-coverage");
    assert_eq!(result.status, "completed-with-unknown-coverage");
    assert!(compiled.manifest.ir.diagnostics.iter().any(|d| {
        d.code == "shell-contract" && d.source.ends_with("consumer.yml:jobs.use.steps[1]")
    }));
}
#[test]
fn missing_token_blocks_cross_run_download() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "cat payload/result.txt", true);
    let s = fs::read_to_string(&p[1])
        .unwrap()
        .replace("          github-token: ${{ github.token }}\n", "");
    fs::write(&p[1], s).unwrap();
    let (_, r) = f.check(&p, fixed("pull_request"));
    assert!(property(&r, "transfer"));
    assert!(property(&r, "untrusted_use"));
}
#[test]
fn wrong_artifact_name_blocks_transfer() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "cat payload/result.txt", true);
    let s = fs::read_to_string(&p[1])
        .unwrap()
        .replace("name: result", "name: other");
    fs::write(&p[1], s).unwrap();
    let (_, r) = f.check(&p, fixed("pull_request"));
    assert!(property(&r, "transfer"));
}
#[test]
fn workflow_absent_blocks_consumer() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "cat payload/result.txt", true);
    let mut c = fixed("pull_request");
    c.runs[1].workflow_present = Some(false);
    let (_, r) = f.check(&p, c);
    assert!(property(&r, "transfer"));
}
#[test]
fn mixed_events_and_fork_restrictions() {
    for (event, fork, expected) in [
        ("push", false, true),
        ("pull_request", false, false),
        ("pull_request", true, false),
    ] {
        let f = Fixture::new();
        let p = f.pair("[push, pull_request]", "cat payload/result.txt", true);
        let mut c = fixed(event);
        c.runs[0].fork = Some(fork);
        let (_, r) = f.check(&p, c);
        assert_eq!(property(&r, "privileged_untrusted_use"), expected);
    }
}
#[test]
fn automatic_events_include_push_and_pr() {
    let f = Fixture::new();
    let p = f.pair("[push, pull_request]", "cat payload/result.txt", true);
    let (c, r) = f.check(&p, Restrictions::default());
    assert!(!property(&r, "privileged_untrusted_use"));
    assert_eq!(
        c.manifest
            .external_conditions
            .iter()
            .find(|c| c.name == "event" && c.owner == "run0")
            .unwrap()
            .domain
            .len(),
        2
    );
}
#[test]
fn branch_filter_release_can_start() {
    let f = Fixture::new();
    let p=f.put("release.yml","on:\n  push:\n    branches: [release]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo payload > result.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: result.txt\n");
    let (_, r) = f.check(&[p], Restrictions::default());
    assert!(property(&r, "untrusted_saved"));
}
#[test]
fn windows_context_and_needs_are_modeled() {
    let f = Fixture::new();
    let p=f.put("windows.yml","on: pull_request\njobs:\n  first:\n    runs-on: windows-latest\n    steps:\n      - run: echo payload > result.txt\n  second:\n    needs: first\n    if: runner.os == 'Windows'\n    runs-on: windows-latest\n    steps:\n      - run: echo payload > result.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: result.txt\n");
    let (_, r) = f.check(&[p], Restrictions::default());
    assert!(!property(&r, "untrusted_saved"));
}
#[test]
fn false_step_if_prevents_save() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "cat payload/result.txt", true);
    let s = fs::read_to_string(&p[0]).unwrap().replace(
        "      - uses: actions/upload-artifact@v4",
        "      - if: false\n        uses: actions/upload-artifact@v4",
    );
    fs::write(&p[0], s).unwrap();
    let (_, r) = f.check(&p, fixed("pull_request"));
    assert!(property(&r, "transfer"));
}
#[test]
fn conflicting_conditions_and_needs_cycles_are_errors() {
    let f = Fixture::new();
    let p = f.pair("push", "cat payload/result.txt", true);
    let mut c = fixed("push");
    c.runs[0].fork = Some(true);
    assert!(compiler::compile(parser::parse_workflows(&p).unwrap(), c).is_err());
    let p = f.put(
        "cycle.yml",
        "on: push\njobs:\n  a:\n    needs: b\n    steps: []\n  b:\n    needs: a\n    steps: []\n",
    );
    assert!(parser::parse_workflows(&[p]).is_err());
}
#[test]
fn unsupported_action_remains_diagnostic() {
    let f = Fixture::new();
    let p=f.put("unsupported.yml","on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: other/upload@v4\n");
    let (c, _) = f.check(&[p], Restrictions::default());
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "action-contract")
    );
}
#[test]
fn path_normalization_does_not_escape_workspace() {
    assert_eq!(
        parser::workspace_path("./payload/x"),
        parser::workspace_path("/workspace/payload/x")
    );
    for p in ["../x", "/etc/passwd", "/workspace/../x", "$FILE", "a/*"] {
        assert!(parser::workspace_path(p).is_none());
    }
}
#[test]
fn cache_save_restore_and_version_contrast() {
    for reference in ["v4", "v5", "v6"] {
        for (version, expected) in [("v1", false), ("v2", true)] {
            let f = Fixture::new();
            let p=f.put("cache.yml",&format!("on: pull_request\npermissions:\n  contents: write\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo payload > cached.txt\n      - uses: actions/cache/save@{reference}\n        with:\n          key: k\n          path: cached.txt\n          version: v1\n      - run: rm cached.txt\n      - uses: actions/cache/restore@{reference}\n        with:\n          key: k\n          path: cached.txt\n          version: {version}\n      - run: cat cached.txt\n"));
            let c = Restrictions {
                operation_outcome: Some(true),
                send_write_tokens: Some(true),
                ..Default::default()
            };
            let (_, r) = f.check(&[p], c);
            assert_eq!(property(&r, "transfer"), expected);
            assert_eq!(property(&r, "privileged_untrusted_use"), expected);
        }
    }
}
#[test]
fn matrix_cache_path_and_key_resolve_to_objects() {
    // matrix参照を含むcacheのpath/keyを、展開済みinstanceの静的値で解決しobject登録する．
    let f = Fixture::new();
    let producer = f.put(
        "producer.yml",
        r#"
name: Producer
on: pull_request
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        node: [18, 20]
    steps:
      - run: mkdir -p "${{ matrix.node }}-cache/deps" && echo payload > "${{ matrix.node }}-cache/deps/p.txt"
      - uses: actions/cache/save@v4
        with:
          path: ${{ matrix.node }}-cache/deps
          key: deps-${{ matrix.node }}
"#,
    );
    let consumer = f.put(
        "consumer.yml",
        r#"
on:
  workflow_run:
    workflows: [Producer]
    types: [completed]
permissions:
  actions: read
  contents: write
jobs:
  use:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with:
          path: restored/deps
          key: deps-20
      - run: cat restored/deps/p.txt
"#,
    );
    let parsed = parser::parse_workflows(&[producer.clone(), consumer.clone()]).unwrap();
    assert!(
        !parsed
            .diagnostics
            .iter()
            .any(|d| d.code == "workspace-path" || d.code == "dynamic-selector"),
        "matrix解決済みのcache stepにpath/key診断が残っている: {:?}",
        parsed
            .diagnostics
            .iter()
            .map(|d| (&d.code, &d.source))
            .collect::<Vec<_>>()
    );
    let c = Restrictions {
        operation_outcome: Some(true),
        send_write_tokens: Some(true),
        ..Default::default()
    };
    let (compiled, r) = f.check(&[producer, consumer], c);
    let cache_objects: Vec<String> = compiled
        .manifest
        .objects
        .iter()
        .filter(|o| o.cache)
        .map(|o| format!("{}@{}", o.name, o.path))
        .collect();
    assert!(
        cache_objects
            .iter()
            .any(|n| n.starts_with("deps-20@") && n.ends_with("20-cache/deps")),
        "解決済みkey/pathのcache objectが見つからない: {cache_objects:?}"
    );
    assert!(
        property(&r, "transfer"),
        "matrix解決cacheのtransferが到達しなかった"
    );
}
#[test]
fn dynamic_cache_path_still_rejected_with_diagnostic() {
    // matrix外の動的参照（step output）は従来の通りworkspace-path診断でUnsupportedへ戻す．
    let f = Fixture::new();
    let p = f.put(
        "dyn.yml",
        r#"
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo x >> "$GITHUB_OUTPUT"
        id: probe
      - uses: actions/cache/restore@v4
        with:
          path: ${{ steps.probe.outputs.dir }}
          key: k
"#,
    );
    let parsed = parser::parse_workflows(&[p]).unwrap();
    assert!(
        parsed
            .diagnostics
            .iter()
            .any(|d| d.code == "workspace-path"),
        "step output pathがworkspace-path診断にならなかった"
    );
}
#[test]
fn opaque_steps_share_inputs_but_choose_effects_independently() {
    let f = Fixture::new();
    let p = f.put(
        "opaque.yml",
        r#"
on: push
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - run: python prepare.py
      - run: test -f x.txt
      - run: python cleanup.py
      - run: cat x.txt
"#,
    );
    let (compiled, _) = f.check(
        &[p],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    let file = format!("file_j0_{}", workflow_smv::smv::atom("/workspace/x.txt"));
    assert!(
        compiled
            .manifest
            .variables
            .contains_key(&format!("write_{file}"))
    );
    assert_eq!(
        compiled
            .manifest
            .variables
            .keys()
            .filter(|key| key.starts_with("write_"))
            .count(),
        1
    );
    // 最初の未知stepで作成し，中間のtestを通り，次の未知stepで消した経路を確認する．
    let probe =
        format!("\nCTLSPEC NAME independent := AG !((pc_j0 = s3) & !had_failure_j0 & !{file});\n");
    let model = f.put("opaque-probe.smv", &(compiled.smv + &probe));
    let result = verification::verify(&model, &f.root.join("opaque-probe.log"), 40).unwrap();
    assert_eq!(result.exit_code, Some(0));
    assert!(result.properties.iter().any(|p| {
        p.expression.contains("pc_j0 = s3") && p.expression.contains(&file) && !p.value
    }));
}

#[test]
fn failed_opaque_program_can_write_before_always_upload() {
    let f = Fixture::new();
    let p=f.put("always.yml","on: pull_request\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python build.py\n      - if: always()\n        uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: result.txt\n");
    let (_, r) = f.check(&[p], Restrictions::default());
    assert!(!property(&r, "untrusted_saved"));
}
#[test]
fn step_output_cache_restore_key_preserves_exact_and_prefix_hits() {
    for (requested, exact) in [("sample-cache", true), ("missing", false)] {
        let f = Fixture::new();
        let p = f.put(
            "dynamic-cache.yml",
            &format!(
                r#"
on: pull_request
cache-mode: write
permissions:
  contents: write
jobs:
  roundtrip:
    runs-on: ubuntu-latest
    steps:
      - run: echo sample > cache.txt
      - uses: actions/cache/save@v4
        with: {{key: sample-cache, path: cache.txt, version: one}}
      - run: rm cache.txt
      - id: choose
        run: echo 'key={requested}' >> "$GITHUB_OUTPUT"
      - id: restore
        uses: actions/cache/restore@v4
        with:
          key: ${{{{ steps.choose.outputs.key }}}}
          restore-keys: sample-
          path: cache.txt
          version: one
      - if: steps.restore.outputs.cache-hit == 'true'
        run: cat cache.txt
"#
            ),
        );
        let mut restrictions = fixed("pull_request");
        restrictions.runs.truncate(1);
        let (compiled, result) = f.check(&[p], restrictions);
        assert!(
            compiled
                .manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "cache-selector-domain")
        );
        assert!(!property(&result, "transfer"));
        assert_eq!(
            property(&result, "privileged_untrusted_use"),
            !exact,
            "{requested}"
        );
    }
}

#[test]
fn cache_save_reuses_restore_primary_key_on_prefix_hit_and_miss() {
    for (condition, prefix, hit, reaches_consumer) in [
        ("true", "legacy", "false", true),
        ("true", "absent", "", true),
        ("false", "legacy", "", false),
    ] {
        let f = Fixture::new();
        let p = f.put(
            "primary-key.yml",
            &format!(
                r#"
on: pull_request
cache-mode: write
permissions: read-all
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo legacy > cache.txt
      - uses: actions/cache/save@v4
        with: {{key: legacy-cache, path: cache.txt, version: one}}
      - id: restore
        if: {condition}
        uses: actions/cache/restore@v4
        with:
          key: new-cache
          path: cache.txt
          restore-keys: {prefix}
          lookup-only: true
          version: one
      - if: steps.restore.outputs.cache-hit == '{hit}'
        uses: actions/cache/save@v4
        with:
          key: ${{{{ steps.restore.outputs.cache-primary-key }}}}
          path: cache.txt
          version: one
  consume:
    needs: build
    permissions: {{contents: write}}
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {{key: new-cache, path: cache.txt, version: one}}
      - run: cat cache.txt
"#,
            ),
        );
        let mut restrictions = fixed("pull_request");
        restrictions.runs.truncate(1);
        let (compiled, result) = f.check(&[p], restrictions);
        assert!(
            compiled
                .manifest
                .objects
                .iter()
                .any(|o| o.name == "new-cache")
        );
        assert_eq!(
            property(&result, "privileged_untrusted_use"),
            !reaches_consumer
        );
        assert_eq!(property(&result, "transfer"), !reaches_consumer);
    }
}

#[test]
fn cache_primary_key_expands_optional_matrix_scalar() {
    let f = Fixture::new();
    let p = f.put(
        "matrix-cache.yml",
        r#"
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        include:
          - runner: basic
            details: {mode: debug}
          - runner: custom
            profile: one
            details: {mode: debug}
    steps:
      - id: restore
        uses: actions/cache/restore@v4
        with:
          key: cache-${{ matrix.runner }}-profile-${{ matrix.Profile }}
          path: cache.txt
          version: one
      - uses: actions/cache/save@v4
        with:
          key: ${{ steps.restore.outputs.cache-primary-key }}
          path: cache.txt
          version: one
      - uses: actions/cache/restore@v4
        with:
          key: ${{ matrix.details }}
          path: elsewhere.txt
          version: one
      - uses: actions/cache/save@v4
        with:
          key: ${{ matrix.absent }}
          path: elsewhere.txt
          version: one
"#,
    );
    let model = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions::default(),
    )
    .unwrap();
    let names: Vec<&str> = model
        .manifest
        .objects
        .iter()
        .map(|o| o.name.as_str())
        .collect();
    assert_eq!(names, ["cache-basic-profile-", "cache-custom-profile-one"]);
    assert!(
        model
            .manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "cache-key")
    );
    assert_eq!(
        model
            .manifest
            .ir
            .diagnostics
            .iter()
            .filter(|d| d.code == "dynamic-selector")
            .map(|d| d.source.rsplit_once(':').unwrap().1)
            .collect::<Vec<_>>(),
        ["jobs.build.steps[2]"]
    );
}

#[test]
fn combined_cache_saves_only_after_registered_step_and_job_success() {
    for (condition, expected) in [("true", false), ("false", true)] {
        let f = Fixture::new();
        let p=f.put("post.yml",&format!("name: Cache Producer\non: pull_request\njobs:\n  save:\n    runs-on: ubuntu-latest\n    steps:\n      - if: {condition}\n        uses: actions/cache@0400d5f644dc74513175e3cd8d07132dd4860809\n        with:\n          key: ${{{{ runner.os }}}}-${{{{ github.event_name }}}}\n          path: result.txt\n          version: one\n      - run: echo payload > result.txt\n"));
        let q=f.put("restore.yml","on:\n  workflow_run:\n    workflows: [Cache Producer]\n    types: [completed]\npermissions:\n  contents: write\njobs:\n  read:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/restore@v4\n        with:\n          key: Linux-pull_request\n          path: result.txt\n          version: one\n      - run: cat result.txt\n");
        let c = Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        };
        let (compiled, r) = f.check(&[p, q], c);
        assert_eq!(compiled.manifest.objects[0].name, "Linux-pull_request");
        // PR scopeのCacheは後続workflow_runのbranch scopeから不可視である．保存自体は比較できる．
        assert_eq!(property(&r, "untrusted_saved"), expected);
        assert!(property(&r, "transfer"));
    }
}

#[test]
fn post_saved_cache_is_visible_only_to_other_jobs() {
    let f = Fixture::new();
    let p = f.put(
        "post-cache.yml",
        r#"
on: pull_request
cache-mode: write
permissions: read-all
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache@v4
        with: {key: sample, path: cache.txt, version: one}
      - uses: actions/cache/restore@v4
        id: before_post
        with: {key: sample, path: cache.txt, version: one}
      - if: steps.before_post.outputs.cache-hit == ''
        run: echo sample > cache.txt
  consume:
    needs: build
    permissions:
      contents: write
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {key: sample, path: cache.txt, version: one}
      - run: cat cache.txt
"#,
    );
    let mut restrictions = fixed("pull_request");
    restrictions.runs.truncate(1);
    let (model, result) = f.check(&[p], restrictions);
    assert!(!model.manifest.variables.contains_key("choice_j0_s0"));
    assert!(!model.manifest.variables.contains_key("choice_j0_s1"));
    assert!(model.manifest.variables.contains_key("choice_j1_s0"));
    assert!(!property(&result, "privileged_untrusted_use"));
}

#[test]
fn cache_restore_searches_only_earlier_saves_in_the_same_job() {
    let f = Fixture::new();
    let path = f.put(
        "cache-order.yml",
        r#"
on: pull_request
cache-mode: write
permissions:
  contents: write
jobs:
  roundtrip:
    runs-on: ubuntu-latest
    steps:
      - id: before_save
        uses: actions/cache/restore@v4
        with: {key: sample, path: cache.txt, version: one}
      - if: steps.before_save.outputs.cache-hit == ''
        run: echo sample > cache.txt
      - uses: actions/cache/save@v4
        with: {key: sample, path: cache.txt, version: one}
      - run: rm cache.txt
      - uses: actions/cache/restore@v4
        with: {key: sample, path: cache.txt, version: one}
      - run: cat cache.txt
"#,
    );
    let mut restrictions = fixed("pull_request");
    restrictions.runs.truncate(1);
    let (model, result) = f.check(&[path], restrictions);
    assert!(!model.manifest.variables.contains_key("choice_j0_s0"));
    assert!(model.manifest.variables.contains_key("choice_j0_s4"));
    assert!(!property(&result, "privileged_untrusted_use"));
}

#[test]
fn cache_home_path_is_separate_from_workspace() {
    let f = Fixture::new();
    let p = f.put(
        "cache.yml",
        r#"
on: push
jobs:
  cache:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache@0400d5f644dc74513175e3cd8d07132dd4860809
        with:
          path: ~/cache/data
          key: ${{ runner.os }}-data
          restore-keys: |
            ${{ runner.os }}-
            default-
"#,
    );
    let input = parser::parse_workflows(&[p]).unwrap();
    assert!(input.diagnostics.is_empty());
    let workflow_smv::ir::Operation::Cache {
        path,
        key,
        restore_keys,
        ..
    } = &input.jobs[0].steps[0].operations[0]
    else {
        panic!("expected Cache")
    };
    assert_eq!(path, "/runner-home/cache/data");
    assert_eq!(key, "Linux-data");
    assert_eq!(restore_keys, &["Linux-", "default-"]);
}
#[test]
fn cache_fail_on_miss_respects_fallback_and_continue_on_error() {
    for (combined, key, prefix, fail, lookup, allow_error, cache_hit, later) in [
        (false, "old", "absent", "true", "false", false, "true", true),
        (true, "new", "ol", "true", "false", false, "false", true),
        (false, "new", "ol", "true", "TrUE", false, "false", true),
        (false, "new", "absent", "TrUe", "false", false, "", false),
        (true, "new", "absent", "true", "false", true, "", true),
        (false, "new", "absent", "false", "false", false, "", true),
    ] {
        let action = if combined { "cache" } else { "cache/restore" };
        let f = Fixture::new();
        let p = f.put(
            "cache.yml",
            &format!(
                r#"
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo payload > cached.txt
      - uses: actions/cache/save@v4
        with: {{key: old, path: cached.txt, version: one}}
      - uses: actions/{action}@v4
        continue-on-error: {allow_error}
        with:
          key: {key}
          path: cached.txt
          restore-keys: {prefix}
          fail-on-cache-miss: '{fail}'
          lookup-only: '{lookup}'
          version: one
      - run: echo finished > marker.txt
"#,
            ),
        );
        let mut restrictions = fixed("push");
        restrictions.runs.truncate(1);
        let mut compiled =
            compiler::compile(parser::parse_workflows(&[p]).unwrap(), restrictions).unwrap();
        assert!(compiled.manifest.ir.diagnostics.is_empty());

        // Cacheのstep自体の失敗と，continue-on-error後の通常step到達を別々に検査する．
        let miss = cache_hit.is_empty();
        let failure = format!("(outcome_j0_s2 = {})", workflow_smv::smv::atom("failure"));
        let following = format!("(outcome_j0_s3 = {})", workflow_smv::smv::atom("success"));
        let reported_hit = format!("(cache_hit_j0_s2 = {})", workflow_smv::smv::atom(cache_hit));
        compiled.smv.push_str(&format!(
            "\nCTLSPEC NAME restore_failed := AG !{failure};\nCTLSPEC NAME following_step := AG !{following};\nCTLSPEC NAME restore_output := AG !{reported_hit};\n"
        ));
        let model = f.put("cache.smv", &compiled.smv);
        let result = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
        assert_eq!(result.exit_code, Some(0));
        assert_eq!(result.initial_states_nonempty, Some(true));
        assert_eq!(
            property(&result, &failure),
            !(fail.eq_ignore_ascii_case("true") && miss)
        );
        assert_eq!(property(&result, &following), !later);
        assert!(!property(&result, &reported_hit));
        assert_eq!(
            property(&result, "transfer"),
            lookup.eq_ignore_ascii_case("true") || miss
        );
    }
}

#[test]
fn lookup_only_does_not_restore_bytes() {
    let f = Fixture::new();
    let p=f.put("lookup.yml","on: pull_request\npermissions:\n  contents: write\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo payload > cached.txt\n      - uses: actions/cache/save@v4\n        with:\n          key: k\n          path: cached.txt\n          version: one\n      - run: rm cached.txt\n      - uses: actions/cache/restore@v4\n        with:\n          key: k\n          path: cached.txt\n          version: one\n          lookup-only: true\n      - run: cat cached.txt\n");
    let (_, r) = f.check(&[p], Restrictions::default());
    assert!(property(&r, "transfer"));
    assert!(property(&r, "untrusted_use"));
}
#[test]
fn literal_pr_output_is_untrusted_generation() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "cat payload/result.txt", true);
    let s = fs::read_to_string(&p[0])
        .unwrap()
        .replace("python build.py", "echo 'literal' > result.txt");
    fs::write(&p[0], s).unwrap();
    let (_, r) = f.check(&p, fixed("pull_request"));
    assert!(!property(&r, "privileged_untrusted_use"));
}
#[test]
fn duplicate_yaml_keys_and_undefined_needs_are_errors() {
    let f = Fixture::new();
    let p = f.put("duplicate.yml", "on: push\non: pull_request\njobs: {}\n");
    assert!(parser::parse_workflows(&[p]).is_err());
    let p = f.put(
        "missing.yml",
        "on: push\njobs:\n  a:\n    needs: missing\n    steps: []\n",
    );
    assert!(parser::parse_workflows(&[p]).is_err());
}
#[test]
fn contradictory_branch_is_not_reported_as_safe() {
    let f = Fixture::new();
    let p=f.put("branch.yml","on:\n  push:\n    branches: [release]\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps: []\n");
    let c = Restrictions {
        runs: vec![RunRestriction {
            run: "run0".into(),
            base_branch: Some("main".into()),
            ..Default::default()
        }],
        ..Default::default()
    };
    assert!(compiler::compile(parser::parse_workflows(&[p]).unwrap(), c).is_err());
}
#[test]
fn mismatched_runner_condition_blocks_upload() {
    let f = Fixture::new();
    let p=f.put("os.yml","on: pull_request\njobs:\n  build:\n    if: runner.os == 'Windows'\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo payload > result.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: result.txt\n");
    let (_, r) = f.check(&[p], Restrictions::default());
    assert!(property(&r, "untrusted_saved"));
}
#[test]
fn repository_default_branch_is_shared_between_runs() {
    let f = Fixture::new();
    let p = f.pair("push", "cat payload/result.txt", true);
    let c = Restrictions {
        runs: vec![
            RunRestriction {
                run: "run0".into(),
                default_branch: Some("main".into()),
                ..Default::default()
            },
            RunRestriction {
                run: "run1".into(),
                default_branch: Some("release".into()),
                ..Default::default()
            },
        ],
        ..Default::default()
    };
    let input = parser::parse_workflows(&p).unwrap();
    assert!(compiler::compile(input, c).is_err());
}

#[test]
fn object_matrix_fields_select_distinct_artifact_names() {
    let f = Fixture::new();
    let p = f.put(
        "object-matrix.yml",
        r#"
on: pull_request
permissions: read-all
jobs:
  build:
    strategy:
      fail-fast: false
      matrix:
        build:
          - config: {artifact: linux}
          - config: {os: windows-latest, artifact: windows}
    runs-on: ${{ matrix.build.config.os || 'ubuntu-latest' }}
    steps:
      - run: echo data > result.txt
      - if: matrix.build.config.artifact == 'windows'
        uses: actions/upload-artifact@v4
        with:
          name: ${{ matrix.build.config.artifact }}
          path: result.txt
  use:
    needs: build
    permissions:
      contents: write
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: windows
      - run: cat result.txt
"#,
    );
    let mut restrictions = fixed("pull_request");
    restrictions.runs.truncate(1);
    let (compiled, result) = f.check(&[p], restrictions);
    assert_eq!(compiled.manifest.verdict, "finite-model-only");
    assert_eq!(compiled.manifest.ir.jobs[0].runner_os, "Linux");
    assert_eq!(compiled.manifest.ir.jobs[1].runner_os, "Windows");
    assert!(!property(&result, "privileged_untrusted_use"));
}

#[test]
fn static_matrix_and_env_generate_distinct_jobs_and_artifacts() {
    let f = Fixture::new();
    let p = f.put(
        "matrix.yml",
        r#"on: pull_request
permissions:
  contents: write
env:
  FILE: result.txt
jobs:
  build:
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, windows-latest]
    runs-on: ${{ matrix.os }}
    steps:
      - run: echo payload > result.txt
      - uses: actions/upload-artifact@v4
        with:
          name: result-${{ matrix.os }}
          path: ${{ env.FILE }}
  use:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: result-windows-latest
          path: payload
      - run: cat payload/result.txt
"#,
    );
    let (c, r) = f.check(
        &[p],
        Restrictions {
            runs: vec![RunRestriction {
                run: "run0".into(),
                fork: Some(false),
                ..Default::default()
            }],
            ..Default::default()
        },
    );
    assert_eq!(c.manifest.ir.jobs.len(), 3);
    assert_eq!(
        c.manifest
            .ir
            .jobs
            .iter()
            .find(|j| j.id == "use")
            .unwrap()
            .needs
            .len(),
        2
    );
    assert!(!property(&r, "privileged_untrusted_use"));
    assert!(
        !c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| ["job-key", "env", "dynamic-selector"].contains(&d.code.as_str()))
    );
}

#[test]
fn reviewed_pinned_v4_reference_is_resolved_without_guessing() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "cat payload/result.txt", true);
    let text = fs::read_to_string(&p[0]).unwrap().replace(
        "actions/upload-artifact@v4",
        "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02",
    );
    fs::write(&p[0], text).unwrap();
    let (c, r) = f.check(&p, fixed("pull_request"));
    assert!(!property(&r, "privileged_untrusted_use"));
    assert!(
        !c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "action-contract")
    );
}

#[test]
fn reviewed_reference_families_keep_their_operation_kinds() {
    use workflow_smv::ir::Operation;
    let catalog: serde_json::Value =
        serde_json::from_str(include_str!("../assets/action-references.json")).unwrap();
    for reference in catalog["references"].as_object().unwrap().keys() {
        let f = Fixture::new();
        let file = f.put("a.yml", &format!("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {reference}\n        with:\n          path: result.txt\n          name: result\n          key: key\n"));
        let ir = parser::parse_workflows(&[file]).unwrap();
        assert!(
            !ir.diagnostics.iter().any(|d| d.code == "action-contract"),
            "{reference}"
        );
        let op = &ir.jobs[0].steps[0].operations[0];
        let action = reference.split('@').next().unwrap();
        assert!(
            matches!(
                (action, op),
                ("actions/upload-artifact", Operation::Upload { .. })
                    // merge サブAction は候補を1つの Artifact に合成する別操作（download でも upload でもない）。
                    | ("actions/upload-artifact/merge", Operation::MergeArtifacts { .. })
                    | ("actions/download-artifact", Operation::Download { .. })
                    | (
                        "actions/cache" | "actions/cache/save" | "actions/cache/restore",
                        Operation::Cache { .. }
                    )
                    | ("actions/checkout", Operation::Checkout)
            ),
            "{reference}: {op:?}"
        );
    }
}

#[test]
fn unreviewed_and_legacy_references_do_not_gain_storage_effects() {
    for reference in [
        "actions/upload-artifact@v2",
        "actions/upload-artifact@v3",
        "actions/cache@v2",
        "actions/upload-artifact@ffffffffffffffffffffffffffffffffffffffff",
    ] {
        let f = Fixture::new();
        let file = f.put("a.yml", &format!("on: push\njobs:\n  a:\n    steps:\n      - uses: {reference}\n        with:\n          path: result.txt\n          name: result\n          key: key\n"));
        let ir = parser::parse_workflows(&[file]).unwrap();
        assert!(ir.diagnostics.iter().any(|d| d.code == "action-contract"));
        assert!(!ir.jobs[0].steps[0].operations.iter().any(|op| matches!(
            op,
            workflow_smv::ir::Operation::Upload { .. } | workflow_smv::ir::Operation::Cache { .. }
        )));
    }
}

#[test]
fn modern_artifact_contracts_preserve_name_permission_and_use_contrasts() {
    for (name, write, read, expected_use) in [
        ("result", true, "cat payload/result.txt", true),
        ("other", true, "cat payload/result.txt", false),
        ("result", false, "cat payload/result.txt", false),
        ("result", true, "echo downloaded", false),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", read, write);
        for p in &paths {
            let text = fs::read_to_string(p)
                .unwrap()
                .replace("python build.py", "echo value > result.txt")
                .replace("actions/upload-artifact@v4", "actions/upload-artifact@v7")
                .replace(
                    "actions/download-artifact@v4",
                    "actions/download-artifact@v8",
                );
            let text = if p == &paths[1] {
                text.replace("name: result", &format!("name: {name}"))
            } else {
                text
            };
            fs::write(p, text).unwrap();
        }
        let (c, result) = f.check(&paths, fixed("pull_request"));
        assert_eq!(!property(&result, "privileged_untrusted_use"), expected_use);
        assert_eq!(!property(&result, "untrusted_transfer"), name == "result");
        assert!(
            !c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "action-contract")
        );
    }
}

#[test]
fn modern_digest_failure_keeps_downloaded_files_for_explicit_continuation() {
    for (behavior, continued, always, expected_use) in [
        ("error", false, false, false),
        ("error", true, false, true),
        ("error", false, true, true),
        ("warn", false, false, true),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "cat payload/result.txt", true);
        for p in &paths {
            let mut text = fs::read_to_string(p)
                .unwrap()
                .replace("python build.py", "echo value > result.txt")
                .replace("actions/upload-artifact@v4", "actions/upload-artifact@v7")
                .replace(
                    "actions/download-artifact@v4",
                    &format!(
                        "actions/download-artifact@v8\n        continue-on-error: {continued}"
                    ),
                );
            if p == &paths[1] {
                text = text.replace(
                    "          name: result",
                    &format!("          name: result\n          digest-mismatch: {behavior}"),
                );
                if always {
                    text =
                        text.replace("      - run: cat", "      - if: always()\n        run: cat");
                }
            }
            fs::write(p, text).unwrap();
        }
        let mut compiled = compiler::compile(
            parser::parse_workflows(&paths).unwrap(),
            fixed("pull_request"),
        )
        .unwrap();
        if behavior == "error" {
            compiled
                .smv
                .push_str("\nTRANS !artifact_digest_matches_j1_s0;\n");
        }
        let model = f.put("digest.smv", &compiled.smv);
        let result = verification::verify(&model, &f.root.join("digest.log"), 40).unwrap();
        assert_eq!(
            result.exit_code,
            Some(0),
            "{}",
            fs::read_to_string(f.root.join("digest.log")).unwrap()
        );
        assert_eq!(result.initial_states_nonempty, Some(true));
        assert!(!property(&result, "untrusted_transfer"));
        assert_eq!(
            !property(&result, "privileged_untrusted_use"),
            expected_use,
            "{behavior} {continued} {always}"
        );
    }
}

#[test]
fn modern_nonarchive_formats_and_invalid_digest_policy_stay_diagnosed() {
    for (reference, key, value, diagnostic) in [
        (
            "actions/upload-artifact@v7",
            "archive",
            "false",
            "artifact-format",
        ),
        (
            "actions/download-artifact@v8",
            "skip-decompress",
            "true",
            "artifact-format",
        ),
        (
            "actions/download-artifact@v8",
            "digest-mismatch",
            "invalid",
            "artifact-digest-policy",
        ),
    ] {
        let f = Fixture::new();
        let file = f.put("a.yml", &format!("on: push\njobs:\n  a:\n    steps:\n      - uses: {reference}\n        with:\n          path: result.txt\n          name: result\n          {key}: {value}\n"));
        let ir = parser::parse_workflows(&[file]).unwrap();
        assert!(ir.diagnostics.iter().any(|d| d.code == diagnostic));
        assert!(matches!(
            ir.jobs[0].steps[0].operations[0],
            workflow_smv::ir::Operation::Unsupported { .. }
        ));
    }
}

#[test]
fn artifact_boolean_inputs_preserve_core_spellings_and_unknown_values() {
    for (value, expected) in [
        ("'true'", Some(true)),
        ("'True'", Some(true)),
        ("'TRUE'", Some(true)),
        ("'FALSE'", Some(false)),
        ("'${{ inputs.flag }}'", None),
        ("'invalid'", None),
    ] {
        let f = Fixture::new();
        let file = f.put("a.yml", &format!("on: push\njobs:\n  a:\n    steps:\n      - uses: actions/upload-artifact@v7\n        with:\n          path: result.txt\n          include-hidden-files: {value}\n          overwrite: {value}\n"));
        let ir = parser::parse_workflows(&[file]).unwrap();
        match expected {
            Some(expected) => {
                assert!(
                    matches!(ir.jobs[0].steps[0].operations[0], workflow_smv::ir::Operation::Upload { include_hidden_files, overwrite, .. } if include_hidden_files == expected && overwrite == expected)
                );
            }
            None => assert!(
                ir.diagnostics
                    .iter()
                    .any(|d| d.code == "artifact-boolean-input")
            ),
        }
    }
}

#[test]
fn visualization_export_keeps_the_original_model_and_manifest() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "cat payload/result.txt", true);
    let normal = compiler::compile(
        parser::parse_workflows(&paths).unwrap(),
        fixed("pull_request"),
    )
    .unwrap();
    let visual = compiler::compile_with_transitions(
        parser::parse_workflows(&paths).unwrap(),
        fixed("pull_request"),
        Some(32),
    )
    .unwrap();
    assert!(normal.transitions.is_none());
    assert_eq!(
        serde_json::to_value(&normal.manifest).unwrap(),
        serde_json::to_value(&visual.manifest).unwrap()
    );
    let without_observations = visual
        .smv
        .lines()
        .filter(|line| !line.trim_start().starts_with("visual_write_j"))
        .collect::<Vec<_>>()
        .join("\n")
        + "\n";
    assert_eq!(normal.smv, without_observations);
    let rules = visual.transitions.unwrap();
    assert!(rules.updates.contains_key("pc_j0"));
    assert!(rules.job_sources[0].contains("producer.yml:jobs.build"));
    assert!(
        rules.updates["pc_j0"]
            .iter()
            .any(|(guard, _)| guard.contains("pc_j0 = s0"))
    );
}

#[test]
fn nusmv_simulation_produces_labeled_states_and_inputs() {
    let f = Fixture::new();
    let file = f.put(
        "a.yml",
        "on: push\njobs:\n  a:\n    steps:\n      - run: echo payload > data.txt\n",
    );
    let c = compiler::compile_with_transitions(
        parser::parse_workflows(&[file]).unwrap(),
        Restrictions::default(),
        Some(32),
    )
    .unwrap();
    let model = f.put("model.smv", &c.smv);
    f.put(
        "model.smv.map.json",
        &serde_json::to_string(&c.manifest).unwrap(),
    );
    let result =
        workflow_smv::simulation::simulate(&model, &f.root.join("simulation.log"), 5, 20).unwrap();
    assert_eq!(
        result.status,
        "completed-model-simulation",
        "{}",
        fs::read_to_string(f.root.join("simulation.log")).unwrap()
    );
    assert_eq!(result.witnesses.len(), 1);
    let w = &result.witnesses[0];
    assert_eq!(w.property, "model-simulation");
    assert!(!w.states.is_empty() && w.states.len() <= 6);
    assert!(w.states[0].values.contains_key("pc_j0"));
    assert!(w.states[0].values.contains_key("visual_write_j0"));
    assert!(w.states.iter().any(|s| s.inputs.contains_key("actor")));
}

#[test]
fn empty_initial_domain_cannot_be_replayed_as_a_simulation() {
    let f = Fixture::new();
    let model = f.put(
        "empty.smv",
        "MODULE main\nVAR x : boolean;\nINIT FALSE\nASSIGN next(x) := x;\n",
    );
    let result =
        workflow_smv::simulation::simulate(&model, &f.root.join("empty-simulation.log"), 3, 10)
            .unwrap();
    assert_ne!(result.status, "completed-model-simulation");
    assert!(result.witnesses.is_empty());
}

#[test]
fn cache_hit_output_controls_later_steps() {
    for (key, expected) in [("one", false), ("missing", true)] {
        let f = Fixture::new();
        let p = f.put(
            "hit.yml",
            &format!(
                r#"on: pull_request
jobs:
  cache:
    runs-on: ubuntu-latest
    steps:
      - run: echo payload > result.txt
      - uses: actions/cache/save@v4
        with:
          key: one
          path: result.txt
          version: same
      - id: restore
        uses: actions/cache/restore@v4
        with:
          key: {key}
          path: result.txt
          version: same
      - if: steps.restore.outputs.cache-hit == 'true'
        uses: actions/upload-artifact@v4
        with:
          name: result
          path: result.txt
"#
            ),
        );
        let (c, r) = f.check(
            &[p],
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        );
        // untrusted_savedは先行Cache保存で立つため，Artifactの保存状態を追加CTLで区別する．
        let artifact = c.manifest.objects.iter().find(|o| !o.cache).unwrap();
        let model = f.put(
            "extra.smv",
            &format!("{}\nCTLSPEC AG !{};\n", c.smv, artifact.id),
        );
        let result = verification::verify(&model, &f.root.join("extra.log"), 40).unwrap();
        assert_eq!(result.exit_code, Some(0));
        assert_eq!(property(&result, &artifact.id), expected);
        assert!(
            !c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "expression")
        );
        let _ = r;
    }
}

#[test]
fn cache_restore_order_recency_and_immutable_collision() {
    for (second_key, restore_keys, expected) in [
        ("k-new", "k-", true),
        ("k-new", "k-old\n            k-new", false),
        ("k-old", "k-", false),
    ] {
        let f = Fixture::new();
        let p = f.pair("pull_request", "cat payload/result.txt", true);
        // ConsumerはPR由来fileを1つ保存した後，既知の上書きを行って別のCacheを保存する．
        let mut consumer = fs::read_to_string(&p[1])
            .unwrap()
            .replace("permissions:\n", "cache-mode: write\npermissions:\n");
        consumer = consumer.replace(
            "      - run: cat payload/result.txt",
            &format!(
                r#"      - uses: actions/cache/save@v4
        with:
          key: k-old
          path: payload/result.txt
          version: same
      - run: echo safe > payload/result.txt
      - uses: actions/cache/save@v4
        with:
          key: {second_key}
          path: payload/result.txt
          version: same
      - run: rm payload/result.txt
      - uses: actions/cache/restore@v4
        with:
          key: missing
          restore-keys: |
            {restore_keys}
          path: payload/result.txt
          version: same
      - run: cat payload/result.txt"#
            ),
        );
        fs::write(&p[1], consumer).unwrap();
        let (_, r) = f.check(&p, fixed("pull_request"));
        assert_eq!(
            property(&r, "privileged_untrusted_use"),
            expected,
            "key={second_key}, restore={restore_keys}"
        );
    }
}

#[test]
fn cache_mode_and_policy_do_not_silently_allow_writes() {
    for (mode, expected) in [
        ("read", true),
        ("none", true),
        ("write", false),
        ("write-only", false),
    ] {
        let f = Fixture::new();
        let p=f.put("mode.yml",&format!("on: workflow_dispatch\ncache-mode: {mode}\njobs:\n  c:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo payload > result.txt\n      - uses: actions/cache/save@v4\n        with:\n          key: k\n          path: result.txt\n          version: same\n"));
        let (c, _) = f.check(
            &[p],
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        );
        let obj = &c.manifest.objects[0];
        let model = f.put(
            "extra.smv",
            &format!("{}\nCTLSPEC AG !{};\n", c.smv, obj.id),
        );
        let result = verification::verify(&model, &f.root.join("extra.log"), 40).unwrap();
        assert_eq!(result.exit_code, Some(0));
        assert_eq!(property(&result, &obj.id), expected);
    }
}

#[test]
fn step_outcome_and_conclusion_are_distinct_after_continue_on_error() {
    let f = Fixture::new();
    let p = f.put(
        "status.yml",
        r#"on: pull_request
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - id: maybe
        continue-on-error: true
        run: python build.py
      - if: steps.maybe.outcome == 'failure' && steps.maybe.conclusion == 'success'
        uses: actions/upload-artifact@v4
        with:
          name: result
          path: result.txt
"#,
    );
    let (c, r) = f.check(&[p], Restrictions::default());
    assert!(!property(&r, "untrusted_saved"));
    assert!(
        !c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "expression")
    );
}

#[test]
fn step_env_overrides_workflow_env_before_path_resolution() {
    let f = Fixture::new();
    let p = f.put(
        "env.yml",
        r#"on: pull_request
env:
  FILE: wrong.txt
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo payload > result.txt
      - uses: actions/upload-artifact@v4
        env:
          FILE: result.txt
        with:
          name: result
          path: ${{ env.FILE }}
"#,
    );
    let (c, r) = f.check(&[p], Restrictions::default());
    assert!(!property(&r, "untrusted_saved"));
    assert_eq!(c.manifest.objects[0].path, "/workspace/result.txt");
}

#[test]
fn static_env_path_read_is_explicit_not_opaque() {
    let f = Fixture::new();
    let p = f.pair("pull_request", "cat \"$FILE\"", true);
    let text = fs::read_to_string(&p[1]).unwrap().replace(
        "      - run: cat \"$FILE\"",
        "      - run: cat \"$FILE\"\n        env:\n          FILE: payload/result.txt",
    );
    fs::write(&p[1], text).unwrap();
    let (_, r) = f.check(&p, fixed("pull_request"));
    assert!(!property(&r, "privileged_untrusted_use"));
}

#[test]
fn empty_initial_domain_is_not_a_safety_result() {
    let f = Fixture::new();
    let model=f.put("empty.smv","MODULE main\nVAR x : boolean;\nINIT FALSE\nASSIGN init(x) := FALSE; next(x) := x;\nCTLSPEC AG !x;\n");
    let result = verification::verify(&model, &f.root.join("empty.log"), 40).unwrap();
    assert!(!result.status.starts_with("completed-"));
    assert_eq!(result.initial_states_nonempty, Some(false));
}

#[test]
fn condition_recheck_distinguishes_necessary_value_and_both_reachable() {
    let f = Fixture::new();
    let p = f.put(
        "conditional.yml",
        r#"on: pull_request
permissions:
  contents: write
jobs:
  use:
    runs-on: ubuntu-latest
    steps:
      - run: echo payload > result.txt
      - uses: actions/upload-artifact@v4
        with:
          name: result
          path: result.txt
      - uses: actions/download-artifact@v4
        with:
          name: result
          path: payload
      - run: cat payload/result.txt
"#,
    );
    let c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            send_write_tokens: Some(false),
            ..Default::default()
        },
    )
    .unwrap();
    let model = f.put("conditional.smv", &c.smv);
    f.put(
        "conditional.smv.map.json",
        &serde_json::to_string(&c.manifest).unwrap(),
    );
    let report = workflow_smv::conditional::verify_condition(
        &model,
        &f.root.join("conditional.log"),
        40,
        "run0.fork",
    )
    .unwrap();
    let primary = report
        .conclusions
        .iter()
        .find(|c| c.property == "no_possible_privileged_untrusted_use")
        .unwrap();
    assert_eq!(primary.necessary_value, Some(false));
    assert!(
        report
            .checks
            .iter()
            .all(|c| c.result.initial_states_nonempty == Some(true))
    );
    let other = Fixture::new();
    let paths = other.pair("pull_request", "cat payload/result.txt", true);
    // 両側の到達性を比較する対照に未対応Shellが入らないよう，保存fileを明示する．
    let producer = fs::read_to_string(&paths[0])
        .unwrap()
        .replace("python build.py", "echo payload > result.txt");
    fs::write(&paths[0], producer).unwrap();
    let c = compiler::compile(
        parser::parse_workflows(&paths).unwrap(),
        Restrictions::default(),
    )
    .unwrap();
    let model = other.put("both.smv", &c.smv);
    other.put(
        "both.smv.map.json",
        &serde_json::to_string(&c.manifest).unwrap(),
    );
    let report = workflow_smv::conditional::verify_condition(
        &model,
        &other.root.join("both.log"),
        40,
        "run0.fork",
    )
    .unwrap();
    let primary = report
        .conclusions
        .iter()
        .find(|c| c.property == "no_possible_privileged_untrusted_use")
        .unwrap();
    assert_eq!(primary.necessary_value, None);
    assert!(primary.interpretation.contains("both sides"));
}

#[test]
fn witness_conditions_are_decoded_and_not_labeled_necessary() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "cat payload/result.txt", true);
    let (_, result) = f.check(&paths, Restrictions::default());
    let w = result
        .witnesses
        .iter()
        .find(|w| w.property == "AG !privileged_untrusted_use")
        .unwrap();
    assert!(w.observed_conditions.contains_key("run0.fork"));
    assert!(w.states.iter().any(|s| !s.source_locations.is_empty()));
}

#[test]
fn branch_glob_and_later_negative_filter_are_lowered() {
    for (branch, expected) in [("release/public/x", false), ("release/private/x", true)] {
        let f = Fixture::new();
        let paths = f.pair("push", "cat payload/result.txt", true);
        let source = fs::read_to_string(&paths[0]).unwrap().replace(
            "on: push",
            "on:\n  push:\n    branches: ['release/**', '!release/private/**']",
        );
        fs::write(&paths[0], source).unwrap();
        let c = Restrictions {
            runs: vec![RunRestriction {
                run: "run0".into(),
                event: Some("push".into()),
                base_branch: Some(branch.into()),
                ..Default::default()
            }],
            ..Default::default()
        };
        let input = parser::parse_workflows(&paths).unwrap();
        if expected {
            assert!(compiler::compile(input, c).is_err());
        } else {
            let (_, r) = f.check(&paths, c);
            assert!(!property(&r, "transfer"));
        }
    }
}

#[test]
fn initially_started_workflow_run_does_not_wait_for_an_unprovided_past_run() {
    let f = Fixture::new();
    let path=f.put("root.yml","name: Started\non:\n  workflow_run:\n    workflows: [Past]\n    types: [completed]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo payload > result.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: result.txt\n");
    let (_, r) = f.check(&[path], Restrictions::default());
    assert_eq!(r.initial_states_nonempty, Some(true));
}

#[test]
fn conflicting_event_activity_is_an_input_error() {
    let f = Fixture::new();
    let paths = f.pair("[push, pull_request]", "cat payload/result.txt", true);
    let c = Restrictions {
        runs: vec![RunRestriction {
            run: "run0".into(),
            event: Some("push".into()),
            activity: Some("opened".into()),
            ..Default::default()
        }],
        ..Default::default()
    };
    assert!(compiler::compile(parser::parse_workflows(&paths).unwrap(), c).is_err());
}

#[test]
fn unknown_action_can_use_local_artifact_but_cannot_invent_official_transfer() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "echo done", true);
    let source = fs::read_to_string(&paths[1])
        .unwrap()
        .replace("      - run: echo done", "      - uses: other/consume@v1");
    fs::write(&paths[1], source).unwrap();
    let (c, r) = f.check(&paths, fixed("pull_request"));
    assert!(!property(&r, "transfer"));
    assert!(property(&r, "privileged_untrusted_use"));
    assert!(!property(&r, "possible_privileged_untrusted_use"));
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "action-contract")
    );
}

#[test]
fn opposite_empty_domain_never_proves_a_necessary_value() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "cat payload/result.txt", true);
    let c = compiler::compile(
        parser::parse_workflows(&paths).unwrap(),
        fixed("pull_request"),
    )
    .unwrap();
    let model = f.put("restricted.smv", &c.smv);
    f.put(
        "restricted.smv.map.json",
        &serde_json::to_string(&c.manifest).unwrap(),
    );
    let report = workflow_smv::conditional::verify_condition(
        &model,
        &f.root.join("restricted.log"),
        40,
        "run0.fork",
    )
    .unwrap();
    assert_eq!(report.checks[0].result.initial_states_nonempty, Some(false));
    assert!(
        report
            .conclusions
            .iter()
            .all(|c| c.necessary_value.is_none())
    );
}

#[test]
fn current_and_historical_cache_policy_are_exercised_by_real_guards() {
    for (policy, mode, expected) in [
        (None, None, true),
        (None, Some("write"), false),
        (Some("github-historical-2025"), None, false),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let mut source = fs::read_to_string(&paths[1]).unwrap();
        if let Some(mode) = mode {
            source = source.replace(
                "permissions:\n",
                &format!("cache-mode: {mode}\npermissions:\n"),
            );
        }
        source=source.replace("      - run: echo done","      - uses: actions/cache/save@v4\n        with:\n          key: k\n          path: payload/result.txt\n          version: same");
        fs::write(&paths[1], source).unwrap();
        let mut conditions = fixed("pull_request");
        conditions.cache_policy = policy.map(str::to_string);
        let (c, _) = f.check(&paths, conditions);
        let cache = c.manifest.objects.iter().find(|o| o.cache).unwrap();
        let model = f.put(
            "extra.smv",
            &format!("{}\nCTLSPEC AG !{};\n", c.smv, cache.id),
        );
        let result = verification::verify(&model, &f.root.join("extra.log"), 40).unwrap();
        assert_eq!(property(&result, &cache.id), expected);
    }
}

#[test]
fn branch_literal_in_if_is_an_automatic_candidate() {
    let f = Fixture::new();
    let p=f.put("literal-branch.yml","on: pull_request\njobs:\n  build:\n    if: github.base_ref == 'production'\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo payload > result.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: result.txt\n");
    let (c, r) = f.check(&[p], Restrictions::default());
    assert!(!property(&r, "untrusted_saved"));
    assert!(
        c.manifest
            .external_conditions
            .iter()
            .any(|v| v.name == "base_branch" && v.domain.contains(&"production".into()))
    );
}

// 同じProgram内の更新を順番に評価し，最後の書込みだけをnextへ反映する．
#[test]
fn program_sequence_and_local_read_do_not_invent_shared_use() {
    let f = Fixture::new();
    let p=f.put("one.yml","on: pull_request\npermissions: write-all\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          set -eu\n          echo first > x\n          echo second > x\n          cat x\n");
    let (_, r) = f.check(
        &[p],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    assert!(property(&r, "untrusted_use"));
}
fn literal_pair(f: &Fixture, producer: &str, consumer: &str) -> Vec<PathBuf> {
    vec![f.put("p.yml",&format!("name: P\non: pull_request\npermissions: read-all\njobs:\n  p:\n    runs-on: ubuntu-latest\n    steps:\n{producer}")),f.put("c.yml",&format!("on:\n  workflow_run:\n    workflows: [P]\n    types: [completed]\npermissions:\n  actions: read\n  contents: write\njobs:\n  c:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: x\n          path: got\n          run-id: ${{{{ github.event.workflow_run.id }}}}\n          github-token: ${{{{ github.token }}}}\n{consumer}"))]
}
fn auto_success() -> Restrictions {
    Restrictions {
        operation_outcome: Some(true),
        runs: vec![RunRestriction {
            run: "run1".into(),
            workflow_present: Some(true),
            ..Default::default()
        }],
        ..Default::default()
    }
}
const LITERAL_UPLOAD: &str = "      - run: echo hi > x.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: x.txt\n";
#[test]
fn runner_os_artifact_name_and_default_download_path() {
    for (runner, reachable) in [("ubuntu-latest", true), ("windows-latest", false)] {
        let f = Fixture::new();
        let producer = LITERAL_UPLOAD.replace("name: x", "name: result-${{ runner.os }}");
        let paths = literal_pair(&f, &producer, "      - run: cat x.txt\n");
        let consumer = fs::read_to_string(&paths[1])
            .unwrap()
            .replace("ubuntu-latest", runner)
            .replace(
                "name: x\n          path: got",
                "name: result-${{ runner.os }}",
            );
        fs::write(&paths[1], consumer).unwrap();
        let (compiled, result) = f.check(&paths, auto_success());
        assert_eq!(compiled.manifest.verdict, "finite-model-only");
        assert_eq!(property(&result, "transfer"), !reachable);
        assert_eq!(property(&result, "privileged_untrusted_use"), !reachable);
    }
}
#[test]
fn step_output_selects_only_the_named_artifact_from_the_source_run() {
    for (name, transferred, used) in [
        (" x ", true, true),
        ("other", true, false),
        ("X", false, false),
        ("", false, false),
    ] {
        let f = Fixture::new();
        let producer = format!(
            "{LITERAL_UPLOAD}      - run: echo decoy > other.txt\n      - uses: actions/upload-artifact@v4\n        with: {{name: other, path: other.txt}}\n"
        );
        let paths = literal_pair(&f, &producer, "      - run: cat got/x.txt\n");
        let consumer = fs::read_to_string(&paths[1])
            .unwrap()
            .replacen(
                "      - uses: actions/download-artifact@v4",
                &format!(
                    "      - id: choose\n        run: echo 'name={name}' >> \"$GITHUB_OUTPUT\"\n      - uses: actions/download-artifact@v4"
                ),
                1,
            )
            .replace("name: x", "name: ${{ steps.choose.outputs.name }}");
        fs::write(&paths[1], consumer).unwrap();
        let (compiled, result) = f.check(&paths, auto_success());
        assert!(
            compiled
                .manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "artifact-selector-domain")
        );
        assert_eq!(property(&result, "transfer"), !transferred, "{name:?}");
        assert_eq!(
            property(&result, "privileged_untrusted_use"),
            !used,
            "{name:?}"
        );
    }
}

#[test]
fn empty_download_name_does_not_select_an_artifact_named_artifact() {
    let producer = LITERAL_UPLOAD.replace("name: x", "name: artifact");
    for name in ["", "          name: ''\n"] {
        let fixture = Fixture::new();
        let paths = literal_pair(&fixture, &producer, "      - run: cat got/x.txt\n");
        let consumer = fs::read_to_string(&paths[1])
            .unwrap()
            .replace("          name: x\n", name);
        fs::write(&paths[1], consumer).unwrap();
        let (compiled, result) = fixture.check(&paths, auto_success());
        // v4 の空名は既定名への単一取得でなく全件取得．受信はするが got/x.txt 直下には置かない．
        assert!(
            !compiled
                .manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "artifact-download-all")
        );
        assert!(!property(&result, "transfer"));
        assert!(property(&result, "possible_privileged_untrusted_use"));
    }
}
#[test]
fn known_member_inventory_excludes_wrong_file_and_preserves_pr_origin() {
    for (read, safe) in [("cat got/x.txt", false), ("cat got/wrong.txt", true)] {
        let f = Fixture::new();
        let paths = literal_pair(&f, LITERAL_UPLOAD, &format!("      - run: {read}\n"));
        let (c, r) = f.check(&paths, auto_success());
        assert_eq!(property(&r, "privileged_untrusted_use"), safe);
        assert!(!property(&r, "transfer"));
        assert_eq!(c.manifest.members[0].relative_path, "x.txt");
    }
}
#[test]
fn no_file_upload_modes_have_distinct_step_results() {
    for (mode, success) in [("warn", true), ("ignore", true), ("error", false)] {
        let f = Fixture::new();
        let p=f.put("a.yml",&format!("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/upload-artifact@v4\n        with:\n          path: absent\n          if-no-files-found: {mode}\n"));
        let mut c = compiler::compile(
            parser::parse_workflows(&[p]).unwrap(),
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        )
        .unwrap();
        c.smv
            .push_str("\nCTLSPEC NAME reached := AG !(outcome_j0_s0 = v73756363657373);\n");
        let model = f.put("check.smv", &c.smv);
        let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
        assert_eq!(property(&r, "(outcome_j0_s0 = v73756363657373)"), !success);
        assert!(property(&r, "transfer"));
    }
}
#[test]
fn output_slot_keeps_correlation_and_prefix_effect_after_failure() {
    let f = Fixture::new();
    let p=f.put("p.yml","on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - id: build\n        run: |\n          set -eu\n          echo 'flag=true' >> \"$GITHUB_OUTPUT\"\n          exit 1\n      - if: always() && steps.build.outputs.flag == 'true' && steps.build.outputs.flag == 'false'\n        run: echo impossible > bad\n      - if: always() && steps.build.outputs.flag == 'true'\n        run: echo possible > good\n");
    let mut c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    c.smv.push_str("\nCTLSPEC NAME no_bad := AG !file_j0_v2f776f726b73706163652f626164;\nCTLSPEC NAME yes_good := AG !file_j0_v2f776f726b73706163652f676f6f64;\n");
    let model = f.put("model.smv", &c.smv);
    let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
    assert!(property(&r, "file_j0_v2f776f726b73706163652f626164"));
    assert!(!property(&r, "file_j0_v2f776f726b73706163652f676f6f64"));
}
#[test]
fn github_env_is_visible_next_step_but_step_env_overrides_it() {
    let f = Fixture::new();
    let p=f.put("p.yml","on: push\nenv:\n  FLAG: old\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo 'FLAG=new' >> \"$GITHUB_ENV\"\n      - if: env.FLAG == 'new'\n        run: echo visible > yes\n      - env:\n          FLAG: local\n        if: env.FLAG == 'new'\n        run: echo invisible > no\n");
    let mut c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    c.smv.push_str("\nCTLSPEC NAME yes := AG !file_j0_v2f776f726b73706163652f796573;\nCTLSPEC NAME no := AG !file_j0_v2f776f726b73706163652f6e6f;\n");
    let model = f.put("model.smv", &c.smv);
    let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
    assert!(!property(&r, "file_j0_v2f776f726b73706163652f796573"));
    assert!(property(&r, "file_j0_v2f776f726b73706163652f6e6f"));
}
#[test]
fn unrepresented_content_can_pass_a_length_check() {
    for explicit in [false, true] {
        let f = Fixture::new();
        let paths = literal_pair(
            &f,
            &LITERAL_UPLOAD.replace(
                "echo hi > x.txt",
                "echo hi > x.txt\n      - run: python build.py",
            ),
            r#"      - run: |
          set -eu
          value=$(cat got/x.txt)
          test "${#value}" -eq 97
          echo "$value"
"#,
        );
        let mut restrictions = auto_success();
        if explicit {
            restrictions.files.push(workflow_smv::ir::FileRestriction {
                run: "run0".into(),
                path: "x.txt".into(),
                contents: vec!["short".into()],
            });
        }
        let (compiled, result) = f.check(&paths, restrictions);
        let reached = f.put(
            "length.smv",
            &(compiled.smv + "\nCTLSPEC NAME checked := AG !(pc_j1 = done);\n"),
        );
        let check = verification::verify(&reached, &f.root.join("length.log"), 40).unwrap();
        assert_eq!(check.exit_code, Some(0));
        assert!(!property(&result, "transfer"));
        assert_eq!(property(&check, "(pc_j1 = done)"), explicit);
    }
}

#[test]
fn unrepresented_content_length_follows_the_value_within_a_step() {
    for (operation, second, blocked) in [
        ("copy=$value".to_string(), 97, false),
        ("copy=$value".to_string(), 98, true),
        ("copy=$(cat got/x.txt)".to_string(), 98, true),
        (
            format!(
                "echo {} > got/x.txt\n          copy=$(cat got/x.txt)",
                "a".repeat(98)
            ),
            98,
            false,
        ),
    ] {
        let f = Fixture::new();
        let producer = LITERAL_UPLOAD.replace(
            "echo hi > x.txt",
            "echo hi > x.txt\n      - run: python build.py",
        );
        let consumer = format!(
            r#"      - run: |
          set -eu
          value=$(cat got/x.txt)
          test "${{#value}}" -eq 97
          {operation}
          test "${{#copy}}" -eq {second}
"#,
        );
        let paths = literal_pair(&f, &producer, &consumer);
        let mut compiled =
            compiler::compile(parser::parse_workflows(&paths).unwrap(), auto_success()).unwrap();
        assert!(
            compiled
                .manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "content-abstraction")
        );
        compiled
            .smv
            .push_str("\nCTLSPEC NAME checked := AG !(pc_j1 = done);\n");
        let model = f.put("checked.smv", &compiled.smv);
        let result = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
        assert_eq!(result.exit_code, Some(0));
        assert_eq!(result.initial_states_nonempty, Some(true));
        assert!(!property(&result, "transfer"));
        assert_eq!(
            property(&result, "(pc_j1 = done)"),
            blocked,
            "{operation}, {second}"
        );
    }
}

#[test]
fn unrepresented_content_length_is_preserved_across_steps_until_a_write() {
    for (between, second, blocked) in [
        ("".to_string(), 97, false),
        ("".to_string(), 98, true),
        (
            "      - run: |\n          if [ 'no' = 'yes' ]; then\n            echo x > got/x.txt\n          fi\n".into(),
            98,
            true,
        ),
        (format!("      - run: echo {} > got/x.txt\n", "a".repeat(98)), 98, false),
        ("      - run: python rewrite.py\n".into(), 98, false),
    ] {
        let f = Fixture::new();
        let producer = LITERAL_UPLOAD.replace(
            "echo hi > x.txt",
            "echo hi > x.txt\n      - run: python build.py",
        );
        let consumer = format!(
            r#"      - run: |
          set -eu
          value=$(cat got/x.txt)
          test "${{#value}}" -eq 97
{between}      - run: |
          set -eu
          value=$(cat got/x.txt)
          test "${{#value}}" -eq {second}
"#
        );
        let paths = literal_pair(&f, &producer, &consumer);
        let mut compiled =
            compiler::compile(parser::parse_workflows(&paths).unwrap(), auto_success()).unwrap();
        assert!(compiled.manifest.ir.diagnostics.iter().any(|d| d.code == "content-abstraction"));
        compiled.smv.push_str("\nCTLSPEC NAME checked := AG !(pc_j1 = done);\n");
        let model = f.put("checked.smv", &compiled.smv);
        let result = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
        assert_eq!(result.exit_code, Some(0));
        assert_eq!(result.initial_states_nonempty, Some(true));
        assert!(!property(&result, "transfer"));
        assert_eq!(property(&result, "(pc_j1 = done)"), blocked, "{between:?}, {second}");
    }
}

#[test]
fn unrepresented_content_cannot_be_empty_and_pass_the_character_check() {
    let character_check = r#"          case "$value" in
            *[!0-9a-f]*|'')
              exit 1
              ;;
          esac"#;
    for (length, blocked) in [(0, true), (97, false)] {
        for characters_first in [false, true] {
            let f = Fixture::new();
            let length_check = format!(r#"          test "${{#value}}" -eq {length}"#);
            let checks = if characters_first {
                [character_check, &length_check]
            } else {
                [&length_check, character_check]
            };
            let producer = LITERAL_UPLOAD.replace(
                "echo hi > x.txt",
                "echo hi > x.txt\n      - run: python build.py",
            );
            let consumer = format!(
                "      - run: |\n          set -eu\n          value=$(cat got/x.txt)\n{}\n",
                checks.join("\n")
            );
            let paths = literal_pair(&f, &producer, &consumer);
            let mut compiled =
                compiler::compile(parser::parse_workflows(&paths).unwrap(), auto_success())
                    .unwrap();
            assert!(matches!(
                compiled.manifest.ir.jobs[1].steps[1].operations.as_slice(),
                [workflow_smv::ir::Operation::Program { .. }]
            ));
            compiled
                .smv
                .push_str("\nCTLSPEC NAME checked := AG !(pc_j1 = done);\n");
            let model = f.put("checked.smv", &compiled.smv);
            let result = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
            assert_eq!(result.exit_code, Some(0));
            assert_eq!(result.initial_states_nonempty, Some(true));
            assert!(!property(&result, "transfer"));
            assert_eq!(
                property(&result, "(pc_j1 = done)"),
                blocked,
                "{length}, {characters_first}"
            );
        }
    }
}

#[test]
fn digest_verification_blocks_mismatch_without_erasing_matching_origin() {
    use sha2::{Digest, Sha256};
    let expected = format!("{:x}", Sha256::digest(b"hi\n"));
    for (digest, blocked) in [(expected, false), ("0".repeat(64), true)] {
        let f = Fixture::new();
        let consumer = format!(
            "      - id: verify\n        run: |\n          set -eu\n          digest=$(sha256sum got/x.txt | cut -d ' ' -f 1)\n          if [ \"$digest\" = '{digest}' ]; then\n            echo 'verified=true' >> \"$GITHUB_OUTPUT\"\n          else\n            echo 'verified=false' >> \"$GITHUB_OUTPUT\"\n          fi\n      - if: steps.verify.outputs.verified == 'true'\n        run: cat got/x.txt\n"
        );
        let paths = literal_pair(&f, LITERAL_UPLOAD, &consumer);
        let (_, r) = f.check(&paths, auto_success());
        assert_eq!(property(&r, "privileged_untrusted_use"), blocked);
        assert!(!property(&r, "transfer"));
    }
}
#[test]
fn a2_workflow_reaches_use_only_after_matching_digest() {
    let workflows = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(".github/workflows");
    let paths = [
        workflows.join("artifact-a1-pr-producer.yml"),
        workflows.join("artifact-a2-safe-consumer.yml"),
    ];
    // A2の信頼済みdigestはpublish=falseのbyte列に対応する．YAMLは原本を読むだけである．
    for (content, digest_matches) in [("publish=false\n", true), ("publish=true\n", false)] {
        let f = Fixture::new();
        let mut restrictions = fixed("pull_request");
        restrictions.runs[0].fork = Some(true);
        restrictions.files.push(workflow_smv::ir::FileRestriction {
            run: "run0".into(),
            path: ".research-artifact-input/payload.txt".into(),
            contents: vec![content.into()],
        });
        let (_, result) = f.check(&paths, restrictions);
        assert_eq!(result.status, "completed-within-finite-model");
        assert!(!property(&result, "transfer"));
        assert_eq!(property(&result, "untrusted_use"), !digest_matches);
        assert!(property(&result, "privileged_untrusted_use"));
        if digest_matches {
            assert!(result.witnesses.iter().any(|witness| {
                witness.property == "AG !untrusted_use"
                    && witness.states.iter().any(|state| {
                        state.source_locations.iter().any(|source| {
                            source.ends_with(
                                "artifact-a2-safe-consumer.yml:jobs.consume-after-verification.steps[2]",
                            )
                        })
                    })
            }));
        }
    }
}

#[test]
fn job_output_uses_same_completed_step_slot() {
    let f = Fixture::new();
    let p=f.put("p.yml","on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    outputs:\n      flag: ${{ steps.emit.outputs.flag }}\n    steps:\n      - id: emit\n        run: echo 'flag=true' >> \"$GITHUB_OUTPUT\"\n  b:\n    needs: a\n    if: needs.a.outputs.flag == 'true'\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo x > reached\n");
    let c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    assert!(
        !c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "expression"),
        "{:?}",
        c.manifest.ir.diagnostics
    );
    let model = f.put(
        "model.smv",
        &(c.smv + "\nCTLSPEC NAME yes := AG !(pc_j1 = done);\n"),
    );
    let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
    assert!(!property(&r, "(pc_j1 = done)"));
}
#[test]
fn shell_contract_rejects_hidden_commands() {
    for script in [
        "echo okay; curl external",
        "mkdir -p x; rm y",
        "echo $(curl external) > x",
        "cat x | curl external",
        "printf x && curl external",
    ] {
        assert!(workflow_smv::shell::parse(script).is_err(), "{script}");
    }
}

#[test]
fn downloaded_value_keeps_origin_through_shell_assignment_and_write() {
    let f = Fixture::new();
    let paths = literal_pair(
        &f,
        LITERAL_UPLOAD,
        "      - run: |\n          set -eu\n          value=$(cat got/x.txt)\n          echo \"$value\" > derived\n      - uses: actions/upload-artifact@v4\n        with:\n          name: derived\n          path: derived\n",
    );
    let (c, _) = f.check(&paths, auto_success());
    let object = &c.manifest.objects[1].id;
    let text = format!(
        "{}\nCTLSPEC NAME origin := AG !({object} & {object}_untrusted);\n",
        c.smv
    );
    let model = f.put("derived.smv", &text);
    let r = verification::verify(&model, &f.root.join("derived.log"), 40).unwrap();
    assert!(!property(&r, &format!("({object} & {object}_untrusted)")));
}
#[test]
fn immutable_artifact_snapshot_survives_source_overwrite() {
    use sha2::{Digest, Sha256};
    let f = Fixture::new();
    let producer = format!("{LITERAL_UPLOAD}      - run: echo different > x.txt\n");
    let hash = format!("{:x}", Sha256::digest(b"hi\n"));
    let consumer = format!(
        "      - id: verify\n        run: |\n          set -eu\n          digest=$(sha256sum got/x.txt | cut -d ' ' -f 1)\n          if [ \"$digest\" = '{hash}' ]; then\n            echo 'verified=true' >> \"$GITHUB_OUTPUT\"\n          fi\n      - if: steps.verify.outputs.verified == 'true'\n        run: cat got/x.txt\n"
    );
    let paths = literal_pair(&f, &producer, &consumer);
    let (_, r) = f.check(&paths, auto_success());
    assert!(!property(&r, "privileged_untrusted_use"));
}
#[test]
fn duplicate_artifact_name_requires_overwrite() {
    for overwrite in [false, true] {
        let f = Fixture::new();
        let p=f.put("p.yml",&format!("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo first > x\n      - uses: actions/upload-artifact@v4\n        with:\n          name: same\n          path: x\n      - uses: actions/upload-artifact@v4\n        with:\n          name: same\n          path: x\n          overwrite: {overwrite}\n"));
        let c = compiler::compile(
            parser::parse_workflows(&[p]).unwrap(),
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        )
        .unwrap();
        let model = f.put(
            "model.smv",
            &(c.smv + "\nCTLSPEC NAME second := AG !(outcome_j0_s2 = v73756363657373);\n"),
        );
        let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
        assert_eq!(
            property(&r, "(outcome_j0_s2 = v73756363657373)"),
            !overwrite
        );
    }
}
#[test]
fn explicit_file_contents_are_correlated_with_digest() {
    use sha2::{Digest, Sha256};
    use workflow_smv::ir::FileRestriction;
    let expected = format!("{:x}", Sha256::digest(b"yes\n"));
    for text in ["yes\n", "no\n"] {
        let f = Fixture::new();
        let p=f.put("p.yml",&format!("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - id: check\n        run: |\n          set -eu\n          actual=$(sha256sum x | cut -d ' ' -f 1)\n          if [ \"$actual\" = '{expected}' ]; then\n            echo 'match=true' >> \"$GITHUB_OUTPUT\"\n          fi\n      - if: steps.check.outputs.match == 'true'\n        run: echo yes > reached\n"));
        let r = Restrictions {
            operation_outcome: Some(true),
            files: vec![FileRestriction {
                run: "run0".into(),
                path: "x".into(),
                contents: vec![text.into()],
            }],
            ..Default::default()
        };
        let c = compiler::compile(parser::parse_workflows(&[p]).unwrap(), r).unwrap();
        let model = f.put(
            "model.smv",
            &(c.smv + "\nCTLSPEC NAME reached := AG !(outcome_j0_s2 = v73756363657373);\n"),
        );
        let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
        assert_eq!(
            property(&r, "(outcome_j0_s2 = v73756363657373)"),
            text != "yes\n"
        );
    }
}

#[test]
fn cancelled_condition_can_run_cleanup_but_not_normal_steps() {
    let f = Fixture::new();
    let p=f.put("p.yml","on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - if: cancelled()\n        run: echo cleanup > cancelled\n      - run: echo normal > normal\n");
    let c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    let model=f.put("model.smv",&(c.smv+"\nCTLSPEC NAME cleanup := AG !file_j0_v2f776f726b73706163652f63616e63656c6c6564;\nCTLSPEC NAME normal := AG !(cancelled_j0 & outcome_j0_s1 = v73756363657373);\n"));
    let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
    assert!(!property(
        &r,
        "file_j0_v2f776f726b73706163652f63616e63656c6c6564"
    ));
    // 成功した後に取消が届く場合は存在するため，状態の同時成立だけで順序を誤判定しない．
    assert!(!r.properties.is_empty());
    assert_eq!(r.exit_code, Some(0));
}
#[test]
fn matrix_parallel_limit_and_fail_fast_are_real_guards() {
    let f = Fixture::new();
    let p=f.put("p.yml","on: push\njobs:\n  a:\n    strategy:\n      matrix:\n        n: [one, two]\n      max-parallel: 1\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo x > x\n      - run: echo y > y\n");
    let c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions::default(),
    )
    .unwrap();
    let model=f.put("model.smv",&(c.smv+"\nCTLSPEC NAME serial := AG !(pc_j0 = s0 & pc_j1 = s0);\nCTLSPEC NAME fail_fast := AG !(pc_j0 = failed & pc_j1 = s0 & !cancelled_j1);\n"));
    let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
    assert!(property(&r, "(pc_j0 = s0 & pc_j1 = s0)"));
    assert!(property(
        &r,
        "((pc_j0 = failed & pc_j1 = s0) & !cancelled_j1)"
    ));
    assert_eq!(r.exit_code, Some(0));
}
#[test]
fn hidden_members_respect_include_hidden_files() {
    for (include, reachable) in [(false, false), (true, true)] {
        let f = Fixture::new();
        let prod = format!(
            "      - run: |\n          set -eu\n          echo public > bundle/a\n          echo private > bundle/.hidden\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: bundle\n          include-hidden-files: {include}\n"
        );
        let paths = literal_pair(&f, &prod, "      - run: cat got/.hidden\n");
        let (_, r) = f.check(&paths, auto_success());
        assert_eq!(property(&r, "privileged_untrusted_use"), !reachable);
    }
}
#[test]
fn explicit_run_selector_does_not_mix_same_named_objects() {
    let f = Fixture::new();
    let paths = literal_pair(&f, LITERAL_UPLOAD, "      - run: cat got/x.txt\n");
    let consumer = fs::read_to_string(&paths[1])
        .unwrap()
        .replace("${{ github.event.workflow_run.id }}", "run1");
    fs::write(&paths[1], consumer).unwrap();
    let (_, r) = f.check(&paths, auto_success());
    assert!(property(&r, "transfer"));
}

#[test]
fn string_false_output_is_truthy_but_empty_output_is_not() {
    let f = Fixture::new();
    let p=f.put("p.yml","on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - id: emit\n        run: echo 'flag=false' >> \"$GITHUB_OUTPUT\"\n      - if: steps.emit.outputs.flag\n        run: echo yes > truthy\n      - if: '!steps.emit.outputs.flag'\n        run: echo no > falsy\n");
    let c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    let model=f.put("model.smv",&(c.smv+"\nCTLSPEC NAME yes := AG !(outcome_j0_s1 = v73756363657373);\nCTLSPEC NAME no := AG !(outcome_j0_s2 = v73756363657373);\n"));
    let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
    assert!(!property(&r, "(outcome_j0_s1 = v73756363657373)"));
    assert!(property(&r, "(outcome_j0_s2 = v73756363657373)"));
}

#[test]
fn failed_second_write_keeps_successful_prefix_for_always_upload() {
    use sha2::{Digest, Sha256};
    let f = Fixture::new();
    let hash = format!("{:x}", Sha256::digest(b"first\n"));
    let producer = "      - run: |\n          set -eu\n          echo first > x.txt\n          echo second > x.txt\n      - if: always()\n        uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: x.txt\n";
    let consumer = format!(
        "      - id: verify\n        run: |\n          set -eu\n          digest=$(sha256sum got/x.txt | cut -d ' ' -f 1)\n          if [ \"$digest\" = '{hash}' ]; then\n            echo 'verified=true' >> \"$GITHUB_OUTPUT\"\n          fi\n      - if: steps.verify.outputs.verified == 'true'\n        run: cat got/x.txt\n"
    );
    let paths = literal_pair(&f, producer, &consumer);
    let c = compiler::compile(
        parser::parse_workflows(&paths).unwrap(),
        Restrictions {
            runs: vec![RunRestriction {
                run: "run1".into(),
                workflow_present: Some(true),
                ..Default::default()
            }],
            ..Default::default()
        },
    )
    .unwrap();
    let model = f.put(
        "prefix.smv",
        &(c.smv + "\nCTLSPEC NAME prefix := AG !(pc_j0 = failed & privileged_untrusted_use);\n"),
    );
    let r = verification::verify(&model, &f.root.join("prefix.log"), 40).unwrap();
    assert_eq!(r.exit_code, Some(0));
    assert!(!property(&r, "(pc_j0 = failed & privileged_untrusted_use)"));
}

#[test]
fn wrapped_env_condition_is_not_replaced_before_github_env_update() {
    let f = Fixture::new();
    let p=f.put("p.yml","on: push\nenv:\n  FLAG: ''\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo 'FLAG=yes' >> \"$GITHUB_ENV\"\n      - if: ${{ env.FLAG }}\n        run: echo reached > reached\n");
    let c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    let model = f.put(
        "model.smv",
        &(c.smv + "\nCTLSPEC NAME yes := AG !(outcome_j0_s1 = v73756363657373);\n"),
    );
    let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
    assert!(!property(&r, "(outcome_j0_s1 = v73756363657373)"));
}

#[test]
fn repeated_download_uses_one_saved_unknown_member_inventory() {
    let f = Fixture::new();
    let p=f.put("p.yml","name: P\non: pull_request\njobs:\n  p:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python build.py\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: bundle\n");
    let c=f.put("c.yml","on:\n  workflow_run:\n    workflows: [P]\n    types: [completed]\npermissions:\n  actions: read\njobs:\n  c:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: x\n          path: first\n          run-id: ${{ github.event.workflow_run.id }}\n          github-token: ${{ github.token }}\n      - run: test -f first/x\n      - if: always()\n        uses: actions/download-artifact@v4\n        with:\n          name: x\n          path: second\n          run-id: ${{ github.event.workflow_run.id }}\n          github-token: ${{ github.token }}\n      - if: always()\n        run: test -f second/x\n");
    let c = compiler::compile(parser::parse_workflows(&[p, c]).unwrap(), auto_success()).unwrap();
    let model=f.put("model.smv",&(c.smv+"\nCTLSPEC NAME inventory := AG !(outcome_j1_s0 = v73756363657373 & outcome_j1_s1 = v73756363657373 & outcome_j1_s2 = v73756363657373 & outcome_j1_s3 = v6661696c757265);\n"));
    let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
    assert_eq!(r.exit_code, Some(0));
    assert!(
        r.properties
            .iter()
            .find(|p| p.expression.contains("outcome_j1_s3"))
            .unwrap()
            .value
    );
}
#[test]
fn same_artifact_name_in_three_runs_respects_explicit_source_identity() {
    for (source, untrusted) in [("run0", true), ("run1", false)] {
        let f = Fixture::new();
        let p=f.put("p.yml",&format!("name: P\non: pull_request\njobs:\n  p:\n    runs-on: ubuntu-latest\n    steps:\n{LITERAL_UPLOAD}"));
        let second=f.put("q.yml",&format!("name: Q\non:\n  workflow_run:\n    workflows: [P]\n    types: [completed]\njobs:\n  q:\n    runs-on: ubuntu-latest\n    steps:\n{LITERAL_UPLOAD}"));
        let consumer=f.put("c.yml",&format!("on:\n  workflow_run:\n    workflows: [Q]\n    types: [completed]\npermissions:\n  actions: read\n  contents: write\njobs:\n  c:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: x\n          path: got\n          run-id: {source}\n          github-token: ${{{{ github.token }}}}\n      - run: cat got/x.txt\n"));
        let (_, r) = f.check(
            &[p, second, consumer],
            Restrictions {
                operation_outcome: Some(true),
                runs: vec![
                    RunRestriction {
                        run: "run1".into(),
                        workflow_present: Some(true),
                        ..Default::default()
                    },
                    RunRestriction {
                        run: "run2".into(),
                        workflow_present: Some(true),
                        ..Default::default()
                    },
                ],
                ..Default::default()
            },
        );
        assert!(!property(&r, "transfer"));
        assert_eq!(property(&r, "privileged_untrusted_use"), !untrusted);
    }
}

#[test]
fn root_started_paths_and_disjoint_groups_are_bounded_assumptions() {
    let f = Fixture::new();
    let paths = literal_pair(&f, LITERAL_UPLOAD, "      - run: cat got/x.txt\n");
    let p = fs::read_to_string(&paths[0]).unwrap().replace(
        "on: pull_request",
        "on:\n  pull_request:\n    paths: [src/**]",
    );
    fs::write(&paths[0],p+"\nconcurrency:\n  group: producer-${{ github.event.number }}\n  cancel-in-progress: true\n").unwrap();
    let c = fs::read_to_string(&paths[1]).unwrap();
    fs::write(
        &paths[1],
        c + "\nconcurrency:\n  group: consumer-${{ github.event.workflow_run.id }}\n",
    )
    .unwrap();
    let (c, r) = f.check(&paths, auto_success());
    assert!(
        c.manifest.ir.diagnostics.is_empty(),
        "{:?}",
        c.manifest.ir.diagnostics
    );
    assert!(!property(&r, "privileged_untrusted_use"));
    let text = fs::read_to_string(&paths[1]).unwrap().replace(
        "consumer-${{ github.event.workflow_run.id }}",
        "producer-${{ github.event.workflow_run.id }}",
    );
    fs::write(&paths[1], text).unwrap();
    let c = compiler::compile(parser::parse_workflows(&paths).unwrap(), auto_success()).unwrap();
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "concurrency-overlap")
    );
}
#[test]
fn push_consumer_does_not_receive_workflow_run_metadata() {
    let f = Fixture::new();
    let paths = literal_pair(&f, LITERAL_UPLOAD, "      - run: cat got/x.txt\n");
    let text = fs::read_to_string(&paths[1])
        .unwrap()
        .replace(
            "on:\n  workflow_run:\n    workflows: [P]\n    types: [completed]",
            "on:\n  push:\n  workflow_run:\n    workflows: [P]\n    types: [completed]",
        )
        .replace(
            "  c:\n    runs-on:",
            "  c:\n    if: github.event.workflow_run.event == 'pull_request'\n    runs-on:",
        );
    fs::write(&paths[1], text).unwrap();
    for (event, reachable) in [("push", false), ("workflow_run", true)] {
        let variant = Fixture::new();
        let inputs = [
            variant.put("p.yml", &fs::read_to_string(&paths[0]).unwrap()),
            variant.put("c.yml", &fs::read_to_string(&paths[1]).unwrap()),
        ];
        let (_, r) = variant.check(
            &inputs,
            Restrictions {
                operation_outcome: Some(true),
                runs: vec![RunRestriction {
                    run: "run1".into(),
                    event: Some(event.into()),
                    workflow_present: Some(true),
                    ..Default::default()
                }],
                ..Default::default()
            },
        );
        assert_eq!(property(&r, "transfer"), !reachable);
    }
}

#[test]
fn expression_string_equality_ignores_ascii_case() {
    let f = Fixture::new();
    let p=f.put("p.yml","on: pull_request\njobs:\n  a:\n    if: github.event_name == 'PULL_REQUEST' && runner.os == 'linux'\n    runs-on: ubuntu-latest\n    steps:\n      - id: emit\n        run: echo 'flag=YES' >> \"$GITHUB_OUTPUT\"\n      - if: steps.emit.outputs.flag == 'yes'\n        run: echo reached > reached\n");
    let c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    let model = f.put(
        "model.smv",
        &(c.smv + "\nCTLSPEC NAME reached := AG !(outcome_j0_s1 = v73756363657373);\n"),
    );
    let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
    assert_eq!(r.exit_code, Some(0));
    assert!(!property(&r, "(outcome_j0_s1 = v73756363657373)"));
}

#[test]
fn restricted_repository_default_does_not_grant_actions_read() {
    for permissive in [false, true] {
        let f = Fixture::new();
        let paths = literal_pair(&f, LITERAL_UPLOAD, "      - run: cat got/x.txt\n");
        let text = fs::read_to_string(&paths[1])
            .unwrap()
            .replace("permissions:\n  actions: read\n  contents: write\n", "");
        fs::write(&paths[1], text).unwrap();
        let mut restrictions = auto_success();
        restrictions.repository_default_write = Some(permissive);
        let (_, r) = f.check(&paths, restrictions);
        assert_eq!(property(&r, "transfer"), !permissive);
    }
}

#[test]
fn shared_value_used_by_privileged_job_through_needs_output() {
    let f = Fixture::new();
    let p=f.put("p.yml","on: pull_request\njobs:\n  a:\n    permissions:\n      contents: read\n    runs-on: ubuntu-latest\n    outputs:\n      value: ${{ steps.emit.outputs.value }}\n    steps:\n      - run: echo hi > x\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: x\n      - uses: actions/download-artifact@v4\n        with:\n          name: x\n          path: got\n      - id: emit\n        run: |\n          set -eu\n          value=$(cat got/x)\n          printf 'value=%s\\n' \"$value\" >> \"$GITHUB_OUTPUT\"\n  b:\n    needs: a\n    permissions:\n      contents: write\n    runs-on: ubuntu-latest\n    steps:\n      - env:\n          VALUE: ${{ needs.a.outputs.value }}\n        run: echo \"$VALUE\"\n");
    let (_, r) = f.check(
        &[p],
        Restrictions {
            operation_outcome: Some(true),
            runs: vec![RunRestriction {
                run: "run0".into(),
                fork: Some(false),
                ..Default::default()
            }],
            ..Default::default()
        },
    );
    assert!(!property(&r, "privileged_untrusted_use"));
}

#[test]
fn non_pr_ref_context_is_empty_and_activity_is_correlated() {
    let f = Fixture::new();
    let p=f.put("p.yml","on: [push, pull_request]\njobs:\n  a:\n    if: github.event_name == 'push' && github.head_ref == '' && github.base_ref == '' && github.event.action == ''\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi > x\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: x\n");
    let (c, _) = f.check(
        &[p],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    let model = f.put(
        "context.smv",
        &(c.smv.clone() + "\nCTLSPEC NAME ran := AG !(pc_j0 = done);\n"),
    );
    let r = verification::verify(&model, &f.root.join("context.log"), 40).unwrap();
    assert!(!property(&r, "(pc_j0 = done)"));
    assert!(
        !c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "expression")
    );
}
#[test]
fn pr_draft_guards_follow_event_and_activity() {
    let yaml = r#"
on:
  push:
  pull_request:
    types: [opened, converted_to_draft, ready_for_review]
jobs:
  a:
    if: false == github.event.pull_request.draft && !github.event.pull_request.draft && github.event.workflow_run.event != 'pull_request'
    runs-on: ubuntu-latest
    steps:
      - run: echo hi > x
      - uses: actions/upload-artifact@v4
        with:
          name: x
          path: x
"#;
    for (event, activity, can_save) in [
        ("push", "none", true),
        ("pull_request", "opened", true),
        ("pull_request", "ready_for_review", true),
        ("pull_request", "converted_to_draft", false),
    ] {
        let f = Fixture::new();
        let p = f.put("draft.yml", yaml);
        let (c, result) = f.check(
            &[p],
            Restrictions {
                operation_outcome: Some(true),
                runs: vec![RunRestriction {
                    run: "run0".into(),
                    event: Some(event.into()),
                    activity: Some(activity.into()),
                    ..Default::default()
                }],
                ..Default::default()
            },
        );
        assert_eq!(c.manifest.verdict, "finite-model-only");
        assert_eq!(
            property(&result, "untrusted_saved"),
            !can_save || event == "push"
        );
        let model = f.put(
            "job-completion.smv",
            &(c.smv + "\nCTLSPEC NAME ran := AG !(pc_j0 = done);\n"),
        );
        let completion =
            verification::verify(&model, &f.root.join("job-completion.log"), 40).unwrap();
        assert_eq!(completion.exit_code, Some(0));
        assert_eq!(property(&completion, "(pc_j0 = done)"), !can_save);
    }
}
#[test]
fn root_workflow_run_jobs_share_external_event_and_filtered_head_branch() {
    let f = Fixture::new();
    let p = f.put("external-upstream.yml", r#"
on:
  workflow_run:
    workflows: [External]
    types: [completed]
    branches: [topic, other]
jobs:
  first:
    if: github.event.workflow_run.event == 'pull_request' && github.event.workflow_run.head_branch == 'topic'
    runs-on: ubuntu-latest
    steps:
      - run: echo first
  matching:
    needs: first
    if: github.event.workflow_run.event == 'pull_request' && github.event.workflow_run.head_branch == 'topic'
    runs-on: ubuntu-latest
    steps:
      - run: echo matching
  wrong_branch:
    needs: first
    if: github.event.workflow_run.head_branch == 'other'
    runs-on: ubuntu-latest
    steps:
      - run: echo wrong-branch
  wrong_event:
    needs: first
    if: github.event.workflow_run.event == 'push'
    runs-on: ubuntu-latest
    steps:
      - run: echo wrong-event
"#);
    let input = parser::parse_workflows(&[p]).unwrap();
    let mut restrictions = fixed("workflow_run");
    restrictions.runs.truncate(1);
    restrictions.runs[0].base_branch = Some("main".into());
    let compiled = compiler::compile(input.clone(), restrictions.clone()).unwrap();
    assert_eq!(compiled.manifest.verdict, "unknown-coverage");
    let model = f.put("upstream.smv", &(compiled.smv +
        "\nCTLSPEC AG !(pc_j1 = done);\nCTLSPEC AG !(pc_j2 = done);\nCTLSPEC AG !(pc_j3 = done);\n"));
    let result = verification::verify(&model, &f.root.join("upstream.log"), 40).unwrap();
    assert_eq!(result.exit_code, Some(0));
    assert!(!property(&result, "(pc_j1 = done)"));
    assert!(property(&result, "(pc_j2 = done)"));
    assert!(property(&result, "(pc_j3 = done)"));

    restrictions.runs[0].head_branch = Some("elsewhere".into());
    assert!(compiler::compile(input, restrictions).is_err());
}

#[test]
fn root_workflow_run_jobs_share_the_external_conclusion() {
    let f = Fixture::new();
    let p = f.put(
        "external-conclusion.yml",
        r#"
on:
  workflow_run:
    workflows: [External]
    types: [completed]
jobs:
  first:
    if: github.event.workflow_run.conclusion == 'success'
    runs-on: ubuntu-latest
    steps:
      - run: echo first
  matching:
    needs: first
    if: github.event.workflow_run.conclusion == 'success'
    runs-on: ubuntu-latest
    steps:
      - run: echo matching
  opposite:
    needs: first
    if: github.event.workflow_run.conclusion == 'failure'
    runs-on: ubuntu-latest
    steps:
      - run: echo opposite
"#,
    );
    let mut restrictions = fixed("workflow_run");
    restrictions.runs.truncate(1);
    let compiled = compiler::compile(parser::parse_workflows(&[p]).unwrap(), restrictions).unwrap();
    assert_eq!(compiled.manifest.verdict, "unknown-coverage");
    let probe = f.put(
        "external-conclusion.smv",
        &(compiled.smv + "\nCTLSPEC AG !(pc_j1 = done);\nCTLSPEC AG !(pc_j2 = done);\n"),
    );
    let result = verification::verify(&probe, &f.root.join("external-conclusion.log"), 40).unwrap();
    assert_eq!(result.exit_code, Some(0));
    assert!(!property(&result, "(pc_j1 = done)"));
    assert!(property(&result, "(pc_j2 = done)"));
}

#[test]
fn non_completed_workflow_run_is_not_a_safety_proof() {
    let f = Fixture::new();
    let paths = literal_pair(&f, LITERAL_UPLOAD, "      - run: cat got/x.txt\n");
    let text = fs::read_to_string(&paths[1])
        .unwrap()
        .replace("types: [completed]", "types: [in_progress]");
    fs::write(&paths[1], text).unwrap();
    let c = compiler::compile(
        parser::parse_workflows(&paths).unwrap(),
        Restrictions::default(),
    )
    .unwrap();
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "workflow-run-activity")
    );
    assert_eq!(c.manifest.verdict, "unknown-coverage");
}

#[test]
fn upload_name_from_prior_step_output_selects_the_named_artifact() {
    for (name, write, transferred) in [
        (" x ", true, true),
        ("other", true, false),
        ("x", false, false),
    ] {
        let f = Fixture::new();
        let producer = format!(
            "      - run: echo hi > x.txt\n      - id: choose\n        if: {write}\n        run: echo 'name={name}' >> \"$GITHUB_OUTPUT\"\n      - uses: actions/upload-artifact@v4\n        with:\n          name: ${{{{ steps.choose.outputs.name }}}}\n          path: x.txt\n"
        );
        let paths = literal_pair(&f, &producer, "      - run: cat got/x.txt\n");
        let (_, r) = f.check(&paths, auto_success());
        assert_eq!(property(&r, "untrusted_saved"), !write, "{name:?}");
        assert_eq!(property(&r, "transfer"), !transferred, "{name:?}");
        assert_eq!(
            property(&r, "privileged_untrusted_use"),
            !transferred,
            "{name:?}"
        );
    }
}
#[test]
fn branching_step_output_selects_only_the_saved_artifact_name() {
    for (branch, transfers) in [("topic", true), ("other", false)] {
        let f = Fixture::new();
        let producer = format!(
            "      - run: echo content > x.txt\n{BRANCH_SELECTOR}      - uses: actions/upload-artifact@v4\n        with:\n          name: ${{{{ steps.choose.outputs.selected }}}}\n          path: x.txt\n"
        );
        let paths = literal_pair(&f, &producer, "      - run: cat got/x.txt\n");
        let mut restrictions = auto_success();
        restrictions.runs.push(RunRestriction {
            run: "run0".into(),
            head_branch: Some(branch.into()),
            ..Default::default()
        });
        let (compiled, result) = f.check(&paths, restrictions);
        assert!(!property(&result, "untrusted_saved"), "{branch}");
        assert_eq!(property(&result, "transfer"), !transfers, "{branch}");
        let names: Vec<_> = compiled
            .manifest
            .objects
            .iter()
            .map(|o| o.name.as_str())
            .collect();
        assert_eq!(names, ["x", "y"]);
    }
}

const BRANCH_SELECTOR: &str = r#"      - id: choose
        env:
          BRANCH: ${{ github.head_ref }}
        run: |
          set -eu
          if [ "$BRANCH" = 'topic' ]; then
            echo 'selected=x' >> "$GITHUB_OUTPUT"
          else
            echo 'selected=y' >> "$GITHUB_OUTPUT"
          fi
"#;

#[test]
fn branching_step_output_keeps_the_chosen_cache_key_through_save() {
    for action in ["actions/cache/save@v4", "actions/cache@v4"] {
        for (branch, transfers) in [("topic", true), ("other", false)] {
            let f = Fixture::new();
            let path = f.put(
                "branch-cache.yml",
                &format!(
                    r#"
on: pull_request
cache-mode: write
permissions: read-all
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo content > cache.txt
{BRANCH_SELECTOR}      - uses: {action}
        with:
          key: ${{{{ steps.choose.outputs.selected }}}}
          path: cache.txt
          version: one
  consume:
    needs: build
    permissions: {{contents: write}}
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {{key: x, path: cache.txt, version: one}}
      - run: cat cache.txt
"#
                ),
            );
            let mut restrictions = fixed("pull_request");
            restrictions.runs.truncate(1);
            restrictions.runs[0].head_branch = Some(branch.into());
            let (compiled, result) = f.check(&[path], restrictions);
            assert!(!property(&result, "untrusted_saved"), "{action}, {branch}");
            assert_eq!(
                property(&result, "privileged_untrusted_use"),
                !transfers,
                "{action}, {branch}"
            );
            let names: Vec<_> = compiled
                .manifest
                .objects
                .iter()
                .map(|o| o.name.as_str())
                .collect();
            assert_eq!(names, ["x", "y"]);
        }
    }
}

#[test]
fn step_output_cache_save_key_matches_static_restore_key() {
    for (restore_key, write, transferred) in [
        ("sample", true, true),
        ("missing", true, false),
        ("sample", false, false),
    ] {
        let f = Fixture::new();
        let p = f.put(
            "dynamic-save.yml",
            &format!(
                r#"
on: pull_request
cache-mode: write
permissions:
  contents: write
jobs:
  roundtrip:
    runs-on: ubuntu-latest
    steps:
      - run: echo sample > cache.txt
      - id: choose
        if: {write}
        run: echo 'key=sample' >> "$GITHUB_OUTPUT"
      - uses: actions/cache/save@v4
        with:
          key: ${{{{ steps.choose.outputs.key }}}}
          path: cache.txt
          version: one
      - run: rm cache.txt
      - uses: actions/cache/restore@v4
        with:
          key: {restore_key}
          path: cache.txt
          version: one
      - run: cat cache.txt
"#
            ),
        );
        let mut restrictions = fixed("pull_request");
        restrictions.runs.truncate(1);
        let (compiled, r) = f.check(&[p], restrictions);
        assert_eq!(compiled.manifest.objects[0].name, "sample");
        assert_eq!(property(&r, "transfer"), !transferred, "{restore_key}");
        assert_eq!(
            property(&r, "privileged_untrusted_use"),
            !transferred,
            "{restore_key}"
        );
        // 照合が不成立でも保存できるが，先行stepがキーを残さなければ保存しない．
        assert_eq!(property(&r, "untrusted_saved"), !write, "{restore_key}");
    }
}

#[test]
fn combined_cache_post_save_is_skipped_on_dynamic_exact_hit() {
    for (prior_key, save, transferred, rearm) in [
        ("sample", true, true, false),
        ("sample-old", true, true, true),
        ("sample", false, false, true),
    ] {
        let f = Fixture::new();
        let p = f.put(
            "combined-hit.yml",
            &format!(
                r#"
on: pull_request
cache-mode: write
permissions:
  contents: write
jobs:
  roundtrip:
    runs-on: ubuntu-latest
    steps:
      - run: echo sample > cache.txt
      - if: {save}
        uses: actions/cache/save@v4
        with: {{key: {prior_key}, path: cache.txt, version: one}}
      - run: rm cache.txt
      - id: choose
        run: echo 'key=sample' >> "$GITHUB_OUTPUT"
      - uses: actions/cache@v4
        with:
          key: ${{{{ steps.choose.outputs.key }}}}
          path: cache.txt
          version: one
      - run: echo sample > cache.txt
"#
            ),
        );
        let mut restrictions = fixed("pull_request");
        restrictions.runs.truncate(1);
        let (c, r) = f.check(&[p], restrictions);
        assert_eq!(c.manifest.objects[1].name, "sample");
        assert_eq!(
            property(&r, "transfer"),
            !transferred,
            "{prior_key}, if={save}"
        );
        let combined = &c.manifest.objects[1].id;
        let armed = format!("{combined}_armed");
        let model = f.put(
            "extra.smv",
            &format!("{}\nCTLSPEC AG !{combined};\nCTLSPEC AG !{armed};\n", c.smv),
        );
        let probe = verification::verify(&model, &f.root.join("extra.log"), 40).unwrap();
        assert_eq!(probe.exit_code, Some(0));
        // 完全一致ではpostを登録せず，prefix一致とmissでは登録してから保存する．
        assert_eq!(property(&probe, &armed), !rearm, "{prior_key}, if={save}");
        assert_eq!(property(&probe, combined), !rearm, "{prior_key}, if={save}");
    }
}
#[test]
fn matrix_names_and_cache_keys_resolve_like_github() {
    // 実unity-builderの形（axis+独立include行）で，nameの条件式と欠損matrix scalarを
    // GitHubの描画どおりへ解決し，github context参照は原文+診断へ残すことを確認する．
    let f = Fixture::new();
    let yml = f.put(
        "matrix.yml",
        "name: M\non:\n  push:\n    branches: [main]\npermissions:\n  contents: read\njobs:\n  b:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        version: [1]\n        include:\n          - version: 2\n            enableGpu: true\n    steps:\n      - uses: actions/cache/restore@v4\n        with:\n          path: proj-${{ matrix.version }}-lib\n          key: k-${{ matrix.version }}-${{ matrix.buildProfile }}\n      - uses: actions/upload-artifact@v4\n        with:\n          name: Build ${{ matrix.version }}${{ matrix.enableGpu && ' With GPU' || '' }}\n          path: build\n      - uses: actions/upload-artifact@v4\n        with:\n          name: Raw${{ steps.g.outputs.k && ' X' || '' }}\n          path: build\n",
    );
    let c = compiler::compile(
        parser::parse_workflows(&[yml]).unwrap(),
        Restrictions::default(),
    )
    .unwrap();
    let jobs = &c.manifest.ir.jobs;
    assert_eq!(jobs.len(), 2);
    let mut names = vec![];
    let mut keys = vec![];
    let mut paths = vec![];
    for job in jobs {
        for step in &job.steps {
            for operation in &step.operations {
                match operation {
                    workflow_smv::ir::Operation::Upload { name, .. } => names.push(name.clone()),
                    workflow_smv::ir::Operation::Cache { key, path, .. } => {
                        keys.push(key.clone());
                        paths.push(path.clone());
                    }
                    _ => {}
                }
            }
        }
    }
    // enableGpuのinclude行だけGPU文言が付き，欠損buildProfileは空へ展開される。
    // `Raw${{ steps.g.outputs.k && ' X' || '' }}` は公式でも literal ではない（runner は式を展開して
    // 前後の文字列と結ぶので、保存名は `Raw` のような形になる）。モデルは式の結果と文字列を結ぶ
    // 建模をしないので、公式が作らない `Raw${{ … }}` という名前を登録せず呼出しを未対応へ回す
    // （Codex 5 ラウンド目の指摘1）。期待値は runner の展開規則と getInput の前后除去から決めたもので、
    // 実装の green 合わせではない。
    assert_eq!(names, ["Build 1", "Build 2 With GPU"]);
    let unresolved: Vec<_> = c
        .manifest
        .ir
        .diagnostics
        .iter()
        .filter(|d| d.code == "artifact-name-expression-unresolved")
        .map(|d| d.message.clone())
        .collect();
    assert_eq!(
        unresolved.len(),
        1,
        "前后に文字が残る名前の式が診断に残っていない"
    );
    let unsupported = c
        .manifest
        .ir
        .jobs
        .iter()
        .flat_map(|job| job.steps.iter())
        .flat_map(|step| step.operations.iter())
        .filter(|operation| {
            matches!(
                operation,
                workflow_smv::ir::Operation::Unsupported { action }
                    if action.contains("upload-artifact")
            )
        })
        .count();
    assert_eq!(
        unsupported, 2,
        "matrix の2 variant 分の upload が未対応になっていない"
    );
    assert_eq!(keys, ["k-1-", "k-2-"]);
    assert_eq!(paths, ["/workspace/proj-1-lib", "/workspace/proj-2-lib"]);
    // 解決不能なsteps output参照だけdynamic-selector診断が残る（同一sourceの診断は1件にまとまる）．
    let selector: Vec<_> = c
        .manifest
        .ir
        .diagnostics
        .iter()
        .filter(|d| d.code == "dynamic-selector")
        .map(|d| d.message.clone())
        .collect();
    assert_eq!(selector.len(), 1);
    assert!(selector.iter().all(|m| m.contains("name")));
}

#[test]
fn upload_with_resolved_empty_name_is_rejected_not_phantom() {
    // matrix job の単独 `${{ matrix.absent }}` は空文字へ解決する．
    // GitHubではupload-artifactがエラーになりartifactは存在しないので，
    // 空名を転送語彙に載せず診断だけ残すことを確認する．
    let f = Fixture::new();
    let yml = f.put(
        "emptyname.yml",
        "name: E\non:\n  push:\n    branches: [main]\npermissions:\n  contents: read\njobs:\n  b:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        version: [1]\n    steps:\n      - uses: actions/upload-artifact@v4\n        with:\n          name: ${{ matrix.absent }}\n          path: build\n      - uses: actions/upload-artifact@v4\n        with:\n          name: Real-${{ matrix.version }}\n          path: build\n",
    );
    let c = compiler::compile(
        parser::parse_workflows(&[yml]).unwrap(),
        Restrictions::default(),
    )
    .unwrap();
    let uploads: Vec<_> = c
        .manifest
        .ir
        .jobs
        .iter()
        .flat_map(|j| j.steps.iter().flat_map(|s| s.operations.iter()))
        .filter_map(|o| match o {
            workflow_smv::ir::Operation::Upload { name, .. } => Some(name.clone()),
            _ => None,
        })
        .collect();
    assert_eq!(uploads, ["Real-1"]);
    let empty: Vec<_> = c
        .manifest
        .ir
        .diagnostics
        .iter()
        .filter(|d| d.code == "artifact-name-empty")
        .collect();
    assert_eq!(empty.len(), 1);
}

// —— restore点飽和モデル（--saturation opt-in）———————————————————————————————
// 本文定義9.6（C1′〜C5）と付録G7 定義A.19・A.21（変種(i)⁺）の実装検査。
// デフォルトOFFの出力がHEAD 1db682a（--saturation 導入前）とバイト同一であることも
// digestで固定する（タスク要件: OFFの生成SMV/map.jsonは現状と同一）。
mod saturation {
    use super::*;
    use sha2::{Digest, Sha256};
    use std::{
        io::Write,
        process::{Command, Stdio},
    };
    pub(super) fn fixture_yaml(rel: &str) -> PathBuf {
        // digest固定の比較対象は HEAD 1db682a の CLIを package root から相対pathで
        // 実行した実測出力なので、path表記も同じ相対表現で揃える。
        PathBuf::from("benchmarks/corpus-sat").join(rel)
    }
    fn sha256_hex(text: &str) -> String {
        let mut hasher = Sha256::new();
        hasher.update(text.as_bytes());
        hasher
            .finalize()
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect()
    }
    fn sat_restrictions() -> Restrictions {
        Restrictions {
            saturation: true,
            ..Default::default()
        }
    }
    /// ASSIGN内の single update block（case〜esac）を切り出す構造検査補助。
    pub(super) fn update_block<'a>(smv: &'a str, start: &str) -> &'a str {
        let begin = smv
            .find(start)
            .unwrap_or_else(|| panic!("blockなし: {start}"));
        let end = smv[begin..]
            .find("esac;")
            .unwrap_or_else(|| panic!("esacなし: {start}"))
            + begin
            + 5;
        &smv[begin..end]
    }
    /// NuSMVへの read_model 相互運用（tests/ の既存慣習どおり NuSMV 依存の shell 実行）。
    /// flatten_hierarchy + build_flat_model までで止め，状態空間探索（go）は行わない。
    /// 失敗時（parse error等）は NuSMV が "A model must be read before" を出す。
    fn nusmv_read_model(f: &Fixture, smv: &str) {
        let model = f.put("saturation.smv", smv);
        let mut child = Command::new("NuSMV")
            .arg("-int")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .expect("NuSMV起動失敗");
        {
            let stdin = child.stdin.as_mut().unwrap();
            write!(
                stdin,
                "read_model -i \"{}\"\nflatten_hierarchy\nbuild_flat_model\nquit\n",
                model.display()
            )
            .unwrap();
        }
        let out = child.wait_with_output().unwrap();
        let text = format!(
            "{}{}",
            String::from_utf8_lossy(&out.stdout),
            String::from_utf8_lossy(&out.stderr)
        );
        for bad in [
            "cannot open input file",
            "A model must be read before",
            "syntax error",
            "Aborting batch mode",
        ] {
            assert!(!text.contains(bad), "read_model失敗 ({bad}):\n{text}");
        }
    }
    #[test]
    fn saturation_default_off_is_byte_identical_to_pre_saturation_head() {
        // v5: 空相対名のCache領域を保存時に再抽選しない．旧pinと新pinの差分は
        // experiments/provenance/v5/pin_audit.py で更新式と不要IVARの除去だけと確認．
        // digestは HEAD 1db682a（--saturation 導入前）のコンパイラ実測出力から採った。
        // 現状のデフォルト（saturation=false）出力が SMV・map.json 双方で同一であること。
        // 2026-12-04: upload の path を順序付き pattern 列へ変えたので、map.json の digest だけ
        // 更新した。SMV は 3 ケースとも変更前と byte 同一、map.json の差分は IR の
        // Operation::Upload が path → paths になったことと、object へ patterns を追記したことの
        // 2 点だけ（実行条件・member・診断は不変）。差分原本は
        // outputs/upload-path-sets-2026-12-04/evidence/ に保存した。
        // 2026-12-09（CPS-3R）: Cache 保存存在条件が「既知追跡file集合が空か」で未知 member 候補を
        // 落としていた規則を直し、未知 member の保存時選択を常に論理和へ足すようにした。
        // その結果 SMV の digest が3ケースとも変わった（追加は `| object_N_member_v_present_save_choice`
        // の disjunct のみ。追加分を落とすと byte 同一であることを diff で実測し、差分原本は
        // outputs/stage3-cache-path-sets-next-fix2/evidence/model-diff-cps3r/ に保存）。
        // map.json の digest は3ケースとも不変（未知 member 候補自体は前回から出ていた）。
        // 2026-12-12（未知ファイル修正2・レビュー P1-2）: 診断 artifact-region-unexpressed の
        // 「全 job に Download があるときだけ報告」ゲートを外した（保存可能性の観測に Download は
        // 不要）。corpus（unity-builder.yml）は保存単独・未知領域に具体名候補の無い入力なので
        // map.json へ当該診断1件（index 20）が加わり、digest を bdfbdec→51c6f6ae へ更新した。
        // 新 map から当該診断1件だけを除去すると旧期待値 bdfbdec が byte 同一で再現されること
        // （＝差分は診断追加のみ）と SMV digest が3ケースとも不変であることを実測済み。
        // 原本は outputs/artifact-unknown-save-fix2-20261212T011911/evidence/saturation-map-diff/ に保存。
        // 2026-12-12（fix5・Cache 未知 member の保存時結線）: Cache 未知 member の保存存在条件を
        // 選択 IVAR 単体から `and(選択, 未知生成機会の実行)` へ結線した（第5版 D5 で生成元を
        // if:false でスキップしても catch-all member が立ち、生成元のみをスキップする対照実験が
        // 成立していなかった対策）。SMV の digest は Cache 未知 member を論理和に含む3ケースすべてで
        // 変化した（a16 b69a93d→81988cee、a20 1e0e421→977fe9bb、unity 8085fb13→622d7448）。
        // 差分が全ケースで `object_N_member_v_present_save_choice` の実行ゲート and 結線行のみ
        // （save_choice を含まない差分行 0 行）と map.json digest 3ケース不変を fix4/fix5 バイナリ
        // 実測で確認済み。原本は /Users/bob/stage3-fix5-run/fix5-model-diff/（a16.diff・unity.diff・a20.diff）。
        let corpus = PathBuf::from(
            "benchmarks/corpus/oss-unity-windows/.github/workflows/unity-builder.yml",
        );
        let cases = [
            (
                vec![
                    fixture_yaml("a16-w-pr.yml"),
                    fixture_yaml("a16-w-consume.yml"),
                ],
                "aee8359824fe1b777fa7410751a756380445952d9abea668f45d2412af304dc0",
                "b260e00dd50435b81d380c4ff380160d2ac7d6be033af422b33610f8de0342e4",
            ),
            (
                vec![fixture_yaml("a20-combined.yml")],
                "5dde57fed903d74103338087aabf84677ff8a82f95035daa92436b2e1a7ecfa7",
                "18b801e025be69e49e2668c709c2616fa2990d8b55a871726c886e2357722cf5",
            ),
            (
                vec![corpus],
                "d4c48443b6a3c2ffe7aa5456c646c9491806f8a1ff02664b56212ebdde361bcb",
                "a6d8d07fd68007d421ed1e431f829cec65a5632decf40ba21afe9ea63857086a",
            ),
        ];
        for (inputs, smv_digest, map_digest) in cases {
            let compiled = compiler::compile(
                parser::parse_workflows(&inputs).unwrap(),
                Restrictions::default(),
            )
            .unwrap();
            assert_eq!(sha256_hex(&compiled.smv), smv_digest, "SMVが変化");
            let map =
                String::from_utf8(serde_json::to_vec_pretty(&compiled.manifest).unwrap()).unwrap();
            assert_eq!(sha256_hex(&map), map_digest, "map.jsonが変化");
        }
    }
    #[test]
    fn a16_saturation_collision_gate_reads_declared_only() {
        let f = Fixture::new();
        let inputs = vec![
            fixture_yaml("a16-w-pr.yml"),
            fixture_yaml("a16-w-consume.yml"),
        ];
        // --saturation なし: 代表は存在しない（map.json に saturation_rep field 自体出ない）。
        let off = compiler::compile(
            parser::parse_workflows(&inputs).unwrap(),
            Restrictions::default(),
        )
        .unwrap();
        assert!(off.manifest.objects.iter().all(|o| !o.saturation_rep));
        assert!(
            !serde_json::to_string(&off.manifest)
                .unwrap()
                .contains("saturation_rep")
        );
        // --saturation: (σ, pt) 1組 = |SaveSig| 1 × restore点数 1 の代表を登録。
        let (c, r) = f.check(&inputs, sat_restrictions());
        let reps: Vec<_> = c
            .manifest
            .objects
            .iter()
            .filter(|o| o.saturation_rep)
            .collect();
        assert_eq!(reps.len(), 1);
        assert_eq!(reps[0].name, "build-x");
        assert_eq!(
            (reps[0].job, reps[0].step, reps[0].post),
            (Some(0), Some(1), false)
        );
        // C1′: id 初期 TRUE（初期在庫），version DEFINE は宣言操作 (j0,s1) の記号へ字面同一。
        assert!(c.smv.contains("init(object_1) := TRUE;"));
        assert!(c.smv.contains("object_1_version := version_j0_s1;"));
        // C5 変種(i): 宣言 save の衝突 disjunction は宣言 object のみ範囲 → 空式 FALSE。
        // 反例A.16の壊れ（代表 build-x が同一 name/scope/version で衝突し保存を永久遮断）が出ないこと。
        let save = update_block(&c.smv, "next(object_0) := case");
        assert!(save.contains("& !(FALSE) & cache_clock < 1"));
        assert!(!save.contains("object_1"));
        // 代表は r2 の restore 候補として配線される（候補フィルタ通過，choice index 2）。
        assert!(c.smv.contains("object_1 & choice_j1_s0 = 2"));
        // 終端-to-終端: 飽和側で宣言 save が発火し untrusted_saved 到達（A.16 の健全性穴が閉じる）。
        assert!(!property(&r, "untrusted_saved"));
        nusmv_read_model(&f, &c.smv);
    }
    #[test]
    fn saturation_placement_impossible_is_hard_error() {
        // Codex レビュー 2026-11-28: 単一 run・restore=step 0・末尾 save の構成では
        // 代表の候補フィルタ通過割当が存在しない。非可視代表を置いて AG !transfer が
        // 立つと、同一 workflow 2 run（transfer 到達の k=2 相当）への一般化は偽になる。
        // したがって --saturation は Err で生成を拒否する（定義9.6 C2′、系 A.28 の前提）。
        let inputs = vec![fixture_yaml("placement-edge.yml")];
        let result = compiler::compile(
            parser::parse_workflows(&inputs).unwrap(),
            sat_restrictions(),
        );
        let err = match result {
            Ok(_) => panic!("配置不可能 restore 点があるため --saturation は失敗するはず"),
            Err(e) => e,
        };
        assert!(
            err.contains("restore 点"),
            "エラー文言に該当 restore 点が示されない: {err}"
        );
        // OFF 時は同じ入力が普通にコンパイルできる（飽和経路のみ拒否）。
        let off = compiler::compile(
            parser::parse_workflows(&inputs).unwrap(),
            Restrictions::default(),
        )
        .unwrap();
        assert!(off.manifest.objects.iter().all(|o| !o.saturation_rep));
    }
    #[test]
    fn a20_saturation_armed_reads_declared_only_exact() {
        let f = Fixture::new();
        let inputs = vec![fixture_yaml("a20-combined.yml")];
        let (c, r) = f.check(&inputs, sat_restrictions());
        let reps: Vec<_> = c
            .manifest
            .objects
            .iter()
            .filter(|o| o.saturation_rep)
            .collect();
        assert_eq!(reps.len(), 1);
        // C2′: 同一 run（宣言 run 0），配置先 restore 手順 (0,1) より前 step，post=false。
        assert_eq!(reps[0].name, "build-c");
        assert_eq!(
            (reps[0].job, reps[0].step, reps[0].post),
            (Some(0), Some(0), false)
        );
        assert!(c.smv.contains("init(object_1) := TRUE;"));
        assert!(c.smv.contains("object_1_version := version_j0_s1;"));
        // C4(a): 代表へ armed 配線は生えない。
        assert!(!c.smv.contains("object_1_armed"));
        // 定義A.21: armed latch の guard は exact^dec（宣言 object 制限）を読む。
        // 候補は代表だけなので full exact なら guard は恒久 FALSE（反例A.20），
        // exact^dec は空 disjunction FALSE で armed は step 成功で発火する。
        let armed = update_block(&c.smv, "next(object_0_armed) := case");
        assert!(armed.contains("!(FALSE)"));
        assert!(!armed.contains("object_1"));
        // 表示値 cache_hit は full exact（代表を含む）のまま（A.21 末尾）。
        let hit = update_block(&c.smv, "next(cache_hit_j0_s1) := case");
        assert!(hit.contains("object_1"));
        // post-save の保存遷移は armed を guard に読む（代表自身の save 遷移ではない）。
        let epoch = update_block(&c.smv, "next(object_0_epoch) := case");
        assert!(epoch.contains("object_0_armed"));
        // 終端-to-終端: exact hit 下でも post-save が発火し untrusted_saved 到達（A.20 閉）。
        assert!(!property(&r, "untrusted_saved"));
        nusmv_read_model(&f, &c.smv);
    }
    #[test]
    fn corpus_oss_unity_windows_saturation_registration() {
        let inputs = vec![
            PathBuf::from(env!("CARGO_MANIFEST_DIR"))
                .join("benchmarks/corpus/oss-unity-windows/.github/workflows/unity-builder.yml"),
        ];
        let off = compiler::compile(
            parser::parse_workflows(&inputs).unwrap(),
            Restrictions::default(),
        )
        .unwrap();
        let sat = compiler::compile(
            parser::parse_workflows(&inputs).unwrap(),
            sat_restrictions(),
        )
        .unwrap();
        // (i) 代表数 = |SaveSig| × restore点数（宣言 cache 保存 object から静的解決済み署名のみ）。
        let declared: Vec<_> = sat
            .manifest
            .objects
            .iter()
            .filter(|o| o.cache && !o.saturation_rep)
            .collect();
        let signatures: std::collections::BTreeSet<(usize, String, String)> = declared
            .iter()
            .map(|o| {
                (
                    sat.manifest.ir.jobs[o.job.unwrap()].run,
                    o.name.clone(),
                    format!("version_j{}_s{}", o.job.unwrap(), o.step.unwrap()),
                )
            })
            .collect();
        let points = sat
            .manifest
            .ir
            .jobs
            .iter()
            .flat_map(|j| j.steps.iter())
            .flat_map(|s| s.operations.iter())
            .filter(|op| matches!(op, workflow_smv::ir::Operation::Cache { restore: true, .. }))
            .count();
        let reps: Vec<_> = sat
            .manifest
            .objects
            .iter()
            .filter(|o| o.saturation_rep)
            .collect();
        assert_eq!(reps.len(), signatures.len() * points);
        assert!(!reps.is_empty());
        // 代表 id は全て初期 TRUE（初期在庫），post=false。
        for rep in &reps {
            assert!(sat.smv.contains(&format!("init({}) := TRUE;", rep.id)));
            assert!(!rep.post);
        }
        // (ii) cache_clock 宣言幅と宣言 object の epoch 域は不変（cache_save_count は宣言のみ）。
        let clock = |smv: &str| -> Vec<String> {
            smv.lines()
                .map(str::trim)
                .filter(|l| l.starts_with("cache_clock : 0.."))
                .map(str::to_owned)
                .collect()
        };
        assert_eq!(clock(&off.smv), clock(&sat.smv));
        let epoch = |smv: &str, id: &str| -> String {
            smv.lines()
                .map(str::trim)
                .find(|l| l.starts_with(&format!("{id}_epoch : ")))
                .unwrap_or_else(|| panic!("epoch宣言なし: {id}"))
                .to_owned()
        };
        for obj in off.manifest.objects.iter().filter(|o| o.cache) {
            assert_eq!(epoch(&off.smv, &obj.id), epoch(&sat.smv, &obj.id));
        }
        // OFF の map.json には saturation_rep field 自体が現れない。
        assert!(
            !serde_json::to_string(&off.manifest)
                .unwrap()
                .contains("saturation_rep")
        );
        // (iii) NuSMV パーサ互換: read_model + flatten（外部状態探索は行わない）。
        let f = Fixture::new();
        nusmv_read_model(&f, &sat.smv);
    }
}

#[test]
fn interaction_i03_download_after_same_name_replacement_serves_new_save() {
    // I03: 同名保存A→上書き指定の同名保存B→下流runでの取得の順で、取得が新しい保存物に
    // 対応することを確認する。新旧のmember在庫を別名にすることで、取得ファイルの由来が
    // 常に新しい保存物のmember由来旗であることをSMV上の不変条件で固定する。
    let f = Fixture::new();
    let producer = "      - run: echo first > x_old.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: x_old.txt\n      - run: echo second > x_new.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: x_new.txt\n          overwrite: true\n";
    let paths = literal_pair(&f, producer, "      - run: cat got/x_new.txt\n");
    let (c, r) = f.check(&paths, auto_success());
    // 同名の2保存は別objectとして登録され、識別子で区別される。
    let saves: Vec<_> = c
        .manifest
        .objects
        .iter()
        .filter(|o| !o.cache && !o.saturation_rep && o.name == "x")
        .collect();
    assert_eq!(saves.len(), 2);
    assert_ne!(saves[0].id, saves[1].id);
    let members_of = |id: &str| -> Vec<String> {
        c.manifest
            .members
            .iter()
            .filter(|m| m.object == id)
            .map(|m| m.relative_path.clone())
            .collect()
    };
    // 保存時点のmember在庫はobjectごとに分離され、旧はx_old.txtのみ、新はx_new.txtのみ含む。
    assert_eq!(members_of(&saves[0].id), ["x_old.txt"]);
    assert_eq!(members_of(&saves[1].id), ["x_new.txt"]);
    // 取得・利用は到達する（consumerはcontents: write）。AG !Pの値がfalse＝到達。
    assert!(!property(&r, "transfer"));
    assert!(!property(&r, "untrusted_use"));
    assert!(!property(&r, "privileged_untrusted_use"));
    // 2番目stepの同名保存はoverwriteを通って成功し、x_new.txtの利用の由来は
    // 新しい保存物のmember由来旗のみが支える（旧objectの在庫にx_new.txtはない）。
    let new_origin = c
        .manifest
        .members
        .iter()
        .find(|m| m.object == saves[1].id && m.relative_path == "x_new.txt")
        .unwrap()
        .origin
        .clone();
    let model = f.put(
        "order.smv",
        &format!(
            "{}\nCTLSPEC NAME replaced := AG !(outcome_j0_s3 = {});\nCTLSPEC NAME fresh := AG !(untrusted_use & !{new_origin});\n",
            c.smv,
            workflow_smv::smv::atom("success")
        ),
    );
    let r2 = verification::verify(&model, &f.root.join("order.log"), 40).unwrap();
    assert_eq!(r2.exit_code, Some(0));
    let flag = |needle: &str| -> bool {
        r2.properties
            .iter()
            .find(|p| p.expression.contains(needle))
            .unwrap_or_else(|| panic!("propertyなし: {needle}: {:?}", r2.properties))
            .value
    };
    // 置換保存の成功は到達可能（既存のoverwriteゲートの対とは別に、順序込みで成立）。
    assert!(!flag("outcome_j0_s3"));
    // untrusted利用が立つ全経路で、新しい保存物のmember由来旗が同時に成立する。
    assert!(flag(&new_origin));
}

#[test]
fn interaction_i05_same_named_member_in_one_destination_resolves_to_last_download() {
    // I05: 同名member(payload.txt)を2つのArtifactへ入れ、別々の展開先へ展開する対と
    // 同じ展開先へ展開して衝突させる対を比べる。衝突時、展開先の最終内容はstep順で
    // 後から届いた保存物へ確定する（内容状態が後者のmember内容で上書きされ、
    // 先着側のダイジェスト分岐は不達）。実装は保留ではなく最終内容を追跡可能にしている。
    use sha2::{Digest, Sha256};
    let first_hash = format!("{:x}", Sha256::digest(b"aaa\n"));
    let second_hash = format!("{:x}", Sha256::digest(b"bbb\n"));
    for (first_dest, second_dest, first_reachable, second_reachable) in
        [("one", "two", true, true), ("out", "out", false, true)]
    {
        let f = Fixture::new();
        let p = f.put("p.yml", "name: P\non: pull_request\npermissions: read-all\njobs:\n  p:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo aaa > one/payload.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: first\n          path: one/payload.txt\n      - run: echo bbb > two/payload.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: second\n          path: two/payload.txt\n");
        let c=f.put("c.yml",&format!("on:\n  workflow_run:\n    workflows: [P]\n    types: [completed]\npermissions:\n  actions: read\n  contents: write\njobs:\n  c:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: first\n          path: {first_dest}\n          run-id: ${{{{ github.event.workflow_run.id }}}}\n          github-token: ${{{{ github.token }}}}\n      - uses: actions/download-artifact@v4\n        with:\n          name: second\n          path: {second_dest}\n          run-id: ${{{{ github.event.workflow_run.id }}}}\n          github-token: ${{{{ github.token }}}}\n      - id: v1\n        run: |\n          set -eu\n          digest=$(sha256sum {first_dest}/payload.txt | cut -d ' ' -f 1)\n          if [ \"$digest\" = '{first_hash}' ]; then\n            echo 'first=yes' >> \"$GITHUB_OUTPUT\"\n          fi\n      - id: v2\n        run: |\n          set -eu\n          digest=$(sha256sum {second_dest}/payload.txt | cut -d ' ' -f 1)\n          if [ \"$digest\" = '{second_hash}' ]; then\n            echo 'second=yes' >> \"$GITHUB_OUTPUT\"\n          fi\n      - if: steps.v1.outputs.first == 'yes'\n        run: echo reached > reached_first\n      - if: steps.v2.outputs.second == 'yes'\n        run: echo reached > reached_second\n"));
        let (c, r) = f.check(&[p, c], auto_success());
        // memberはobject別の旗で追われ、同じrelative名でも衝突しない。
        let flags: Vec<(String, String)> = c
            .manifest
            .members
            .iter()
            .filter(|m| m.relative_path == "payload.txt")
            .map(|m| (m.object.clone(), m.presence.clone()))
            .collect();
        assert_eq!(flags.len(), 2);
        assert_ne!(flags[0].0, flags[1].0);
        assert_ne!(flags[0].1, flags[1].1);
        // 展開（transfer）は両対で成立する。AG !Pの値がfalse＝到達。
        assert!(!property(&r, "transfer"));
        // 展開先ファイルの内容がどのmemberに対応するかをdigest分岐の到達で固定する。
        // 分離時は両ファイルが個別の保存物へ対応し、衝突時は後から展開した保存物へ対応する。
        let model = f.put(
            "merge.smv",
            &(c.smv
                + "\nCTLSPEC NAME first_use := AG !(outcome_j1_s4 = v73756363657373);\nCTLSPEC NAME second_use := AG !(outcome_j1_s5 = v73756363657373);\n"),
        );
        let r2 = verification::verify(&model, &f.root.join("merge.log"), 40).unwrap();
        assert_eq!(r2.exit_code, Some(0));
        let flag = |needle: &str| -> bool {
            r2.properties
                .iter()
                .find(|p| p.expression.contains(needle))
                .unwrap_or_else(|| panic!("propertyなし: {needle}: {:?}", r2.properties))
                .value
        };
        // 先着Artifactの内容を持つstepの到達は、衝突時のみ不達。
        assert_eq!(flag("outcome_j1_s4"), !first_reachable);
        // 後着Artifactの内容を持つstepの到達は両対で成立し、衝突時の最終内容を確定できる。
        assert_eq!(flag("outcome_j1_s5"), !second_reachable);
    }
}

#[test]
fn unlimited_static_matrix_preserves_all_candidates() {
    let f = Fixture::new();
    let values = (1..=40)
        .map(|n| n.to_string())
        .collect::<Vec<_>>()
        .join(", ");
    let input = f.put("matrix.yml", &format!("on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        version: [{values}]\n    steps:\n      - run: echo done\n"));
    assert!(parser::parse_workflows(&[&input]).is_err());
    let model = parser::parse_workflows_with_job_limit(&[input], None).unwrap();
    assert_eq!(model.jobs.len(), 40);
    assert!(compiler::compile_with_job_limit(model, Restrictions::default(), None).is_ok());
}

#[test]
fn shell_multiple_variables_keep_values_and_origins() {
    let f = Fixture::new();
    let source = f.put("concat.yml", "on: push\nenv:\n  EXPECTED: hello-world\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          FIRST=hello\n          SECOND=world\n          echo \"joined=$FIRST-$SECOND\" >> \"$GITHUB_OUTPUT\"\n      - if: steps.index0.outputs.joined == 'hello-world'\n        run: echo hello-world\n");
    let (compiled, checked) = f.check(&[source], Restrictions::default());
    assert_eq!(checked.initial_states_nonempty, Some(true));
    assert!(
        compiled
            .smv
            .contains(&workflow_smv::smv::atom("hello-world"))
    );
    assert!(!additional_property(
        &f,
        &compiled,
        &format!(
            "AG !(output_j0_s0_{} = {})",
            workflow_smv::smv::atom("joined"),
            workflow_smv::smv::atom("hello-world")
        )
    ));
}

#[test]
fn reusable_workflow_keeps_inputs_outputs_and_caller_context() {
    let f = Fixture::new();
    f.put("reused.yml", "on:\n  workflow_call:\n    inputs:\n      label:\n        type: string\n        required: true\n    outputs:\n      answer:\n        value: ${{ jobs.build.outputs.result }}\njobs:\n  build:\n    runs-on: ubuntu-latest\n    outputs:\n      result: ${{ steps.emit.outputs.value }}\n    steps:\n      - id: emit\n        run: echo 'value=${{ inputs.label }}' >> \"$GITHUB_OUTPUT\"\n");
    let caller = f.put("caller.yml", "on: push\npermissions:\n  contents: write\njobs:\n  invoke:\n    uses: ./.github/workflows/reused.yml\n    with:\n      label: expected\n  later:\n    needs: invoke\n    runs-on: ubuntu-latest\n    if: needs.invoke.outputs.answer == 'expected'\n    steps:\n      - run: echo done\n");
    let (compiled, checked) = f.check(
        &[caller],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    assert_eq!(compiled.manifest.ir.workflows.len(), 1);
    assert_eq!(compiled.manifest.ir.jobs.len(), 4);
    let inner = compiled
        .manifest
        .ir
        .jobs
        .iter()
        .find(|j| j.id == "invoke__build")
        .unwrap();
    assert_eq!(inner.permissions.as_ref().unwrap()["contents"], "write");
    assert!(inner.steps[0].source.contains("reused.yml"));
    assert_eq!(checked.initial_states_nonempty, Some(true));
}

#[test]
fn reusable_workflow_cycle_is_rejected() {
    let f = Fixture::new();
    let caller = f.put(
        "cycle.yml",
        "on: workflow_call\njobs:\n  repeat:\n    uses: ./.github/workflows/cycle.yml\n",
    );
    assert!(
        parser::parse_workflows(&[caller])
            .unwrap_err()
            .contains("循環")
    );
}

// 通常の7性質とは別のモデルで，追加した1命題を同じ初期集合で確認する．
fn additional_property(f: &Fixture, compiled: &compiler::Compiled, expression: &str) -> bool {
    // 同じfixtureで複数の命題を調べても，既存ログを上書きしない．
    let name = format!("additional-{}", NEXT.fetch_add(1, Ordering::Relaxed));
    let model = f.put(
        &format!("{name}.smv"),
        &format!(
            "{}\nCTLSPEC NAME additional := {expression};\n",
            compiled
                .smv
                .lines()
                .filter(|line| !line.starts_with("CTLSPEC "))
                .collect::<Vec<_>>()
                .join("\n")
        ),
    );
    let mut manifest = serde_json::to_value(&compiled.manifest).unwrap();
    manifest["properties"] = serde_json::json!({"additional":expression});
    f.put(&format!("{name}.smv.map.json"), &manifest.to_string());
    let log = f.root.join(format!("{name}.log"));
    let checked = verification::verify(&model, &log, 40).unwrap();
    // 失敗時も検査物・ログを残す（panic 後に fixture temp が消えると原因が追えない）。
    if let Ok(out) = std::env::var("SMV_TEST_OUTPUT") {
        let dest = PathBuf::from(out).join(f.root.file_name().unwrap());
        fs::create_dir_all(&dest).unwrap();
        for path in [
            &model,
            &PathBuf::from(format!("{}.map.json", model.display())),
            &log,
        ] {
            fs::copy(path, dest.join(path.file_name().unwrap())).unwrap();
        }
    }
    assert_eq!(checked.exit_code, Some(0));
    assert_eq!(checked.initial_states_nonempty, Some(true));
    // NuSMVは式表記と検査順を変えるため，追加命題だけを検査して取り違えを防ぐ．
    assert_eq!(checked.properties.len(), 1);
    checked.properties[0].value
}

#[test]
fn runtime_matrix_uses_the_value_written_by_its_dependency() {
    let f = Fixture::new();
    let input = f.put(
        "matrix.yml",
        r#"on: push
jobs:
  prepare:
    runs-on: ubuntu-latest
    outputs:
      matrix: ${{ steps.emit.outputs.matrix }}
    steps:
      - id: emit
        run: |
          echo 'matrix={"os":["ubuntu-latest","windows-latest"]}' >> "$GITHUB_OUTPUT"
  build:
    needs: prepare
    strategy:
      matrix: ${{ fromJSON(needs.prepare.outputs.matrix) }}
    runs-on: ${{ matrix.os }}
    steps:
      - run: echo done
"#,
    );
    let (compiled, _) = f.check(
        &[input],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    assert_eq!(compiled.manifest.ir.jobs.len(), 3);
    assert!(!additional_property(
        &f,
        &compiled,
        "AG !(pc_j0 = done & pc_j1 = done)"
    ));
    assert!(
        compiled
            .manifest
            .ir
            .jobs
            .iter()
            .filter(|j| j.original_id == "build")
            .all(|j| j.matrix_conditions.len() == 1)
    );
}

#[test]
fn workflow_run_multiple_sources_keep_download_selection() {
    let f = Fixture::new();
    let first=f.put("first.yml","name: First\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo alpha > data.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: data.txt\n");
    let second=f.put("second.yml","name: Second\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo beta > data.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: data.txt\n");
    let consumer=f.put("consumer.yml","on:\n  workflow_run:\n    workflows: [First, Second]\n    types: [completed]\npermissions:\n  actions: read\njobs:\n  get:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: result\n          path: got\n          run-id: ${{ github.event.workflow_run.id }}\n          github-token: ${{ github.token }}\n");
    let text = fs::read_to_string(&consumer).unwrap()
        + "      - run: VALUE=$(tr -d '\\r\\n' < got/data.txt)\n";
    fs::write(&consumer, text).unwrap();
    let (compiled, _) = f.check(
        &[first, second, consumer],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    let file = format!(
        "file_j2_{}",
        workflow_smv::smv::atom("/workspace/got/data.txt")
    );
    assert!(additional_property(
        &f,
        &compiled,
        &format!(
            "AG !({file} & ((upstream_r2 = 0 & {file}_content = {}) | (upstream_r2 = 1 & {file}_content = {})))",
            workflow_smv::smv::atom("beta\n"),
            workflow_smv::smv::atom("alpha\n")
        )
    ));
}

#[test]
fn use_sites_distinguish_integrity_checks_and_content_reads() {
    let f = Fixture::new();
    let paths = literal_pair(
        &f,
        "      - run: echo bad > data.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: data.txt\n",
        "      - run: |\n          set -e\n          digest=$(sha256sum got/data.txt | cut -d ' ' -f 1)\n          VALUE=$(tr -d '\\r\\n' < got/data.txt)\n",
    );
    let compiled = compiler::compile(
        parser::parse_workflows(&paths).unwrap(),
        Restrictions {
            trace_uses: true,
            ..auto_success()
        },
    )
    .unwrap();
    assert!(
        compiled
            .manifest
            .use_sites
            .iter()
            .any(|s| s.kind == "integrity-check")
    );
    assert!(
        compiled
            .manifest
            .use_sites
            .iter()
            .any(|s| s.kind == "file-read" && s.file.as_deref() == Some("/workspace/got/data.txt"))
    );
    // manifestに位置があるだけでは足りず，観測用の性質までNuSMVで実行する．
    let model = f.put("use-sites.smv", &compiled.smv);
    f.put(
        "use-sites.smv.map.json",
        &serde_json::to_string(&compiled.manifest).unwrap(),
    );
    let result = verification::verify(&model, &f.root.join("use-sites.log"), 40).unwrap();
    assert_eq!(
        result.exit_code,
        Some(0),
        "{}",
        fs::read_to_string(f.root.join("use-sites.log")).unwrap()
    );
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert_eq!(result.properties.len(), compiled.manifest.properties.len());
}

#[test]
fn reusable_workflow_false_call_cannot_run_always_child() {
    let f = Fixture::new();
    f.put("called.yml","on: workflow_call\njobs:\n  child:\n    if: always()\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hello\n");
    let caller = f.put(
        "caller.yml",
        "on: push\njobs:\n  invoke:\n    if: false\n    uses: ./.github/workflows/called.yml\n",
    );
    let (compiled, _) = f.check(&[caller], Restrictions::default());
    let child = compiled
        .manifest
        .ir
        .jobs
        .iter()
        .position(|j| j.id == "invoke__child")
        .unwrap();
    assert!(additional_property(
        &f,
        &compiled,
        &format!("AG !(pc_j{child} = s0)")
    ));
}

#[test]
fn reusable_workflow_does_not_inherit_caller_env_or_escalate_permissions() {
    let f = Fixture::new();
    f.put("called.yml","on: workflow_call\npermissions:\n  contents: read\nenv:\n  CALLED: own\njobs:\n  child:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: data\n");
    let caller=f.put("caller.yml","on: push\nenv:\n  CALLER_ONLY: hidden\npermissions:\n  contents: write\njobs:\n  invoke:\n    uses: ./.github/workflows/called.yml\n");
    let (compiled, result) = f.check(&[caller], Restrictions::default());
    let child = compiled
        .manifest
        .ir
        .jobs
        .iter()
        .find(|j| j.id == "invoke__child")
        .unwrap();
    assert!(!child.env.contains_key("CALLER_ONLY"));
    assert_eq!(child.env["CALLED"], "own");
    assert!(property(&result, "privileged_untrusted_download"));
}

#[test]
fn input_external_workflow_run_is_marked_incomplete() {
    let f = Fixture::new();
    let paths = f.pair("push", "echo done", false);
    let text = fs::read_to_string(&paths[1])
        .unwrap()
        .replace("workflows: [Producer]", "workflows: [Absent]");
    fs::write(&paths[1], text).unwrap();
    let model = parser::parse_workflows(&paths).unwrap();
    let compiled = compiler::compile(model, Restrictions::default()).unwrap();
    assert!(
        compiled
            .manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "external-workflow-run")
    );
}

#[test]
fn runtime_matrix_rejects_unresolved_generation() {
    let f = Fixture::new();
    let input=f.put("matrix.yml","on: push\njobs:\n  prepare:\n    runs-on: ubuntu-latest\n    outputs:\n      matrix: ${{ steps.emit.outputs.matrix }}\n    steps:\n      - id: emit\n        run: python generate_matrix.py\n  build:\n    needs: prepare\n    runs-on: ubuntu-latest\n    strategy:\n      matrix: ${{ fromJSON(needs.prepare.outputs.matrix) }}\n    steps:\n      - run: echo done\n");
    assert!(
        parser::parse_workflows(&[input])
            .unwrap_err()
            .contains("有限候補")
    );
}

#[test]
fn reusable_workflow_captures_dynamic_string_input() {
    let f = Fixture::new();
    f.put("called.yml","on:\n  workflow_call:\n    inputs:\n      label:\n        type: string\n        required: true\n    outputs:\n      result:\n        value: ${{ jobs.child.outputs.value }}\njobs:\n  child:\n    runs-on: ubuntu-latest\n    outputs:\n      value: ${{ steps.emit.outputs.value }}\n    steps:\n      - id: emit\n        run: echo 'value=${{ inputs.label }}' >> \"$GITHUB_OUTPUT\"\n");
    let input=f.put("caller.yml","on: push\njobs:\n  prepare:\n    runs-on: ubuntu-latest\n    outputs:\n      value: ${{ steps.emit.outputs.value }}\n    steps:\n      - id: emit\n        run: echo 'value=expected' >> \"$GITHUB_OUTPUT\"\n  invoke:\n    needs: prepare\n    uses: ./.github/workflows/called.yml\n    with:\n      label: ${{ needs.prepare.outputs.value }}\n  later:\n    needs: invoke\n    if: needs.invoke.outputs.result == 'expected'\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo done\n");
    let (compiled, _) = f.check(
        &[input],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    let later = compiled
        .manifest
        .ir
        .jobs
        .iter()
        .position(|j| j.id == "later")
        .unwrap();
    assert!(!additional_property(
        &f,
        &compiled,
        &format!("AG !(pc_j{later} = done)")
    ));
}

#[test]
fn reusable_workflow_rejects_permission_elevation() {
    let f = Fixture::new();
    f.put("called.yml","on: workflow_call\npermissions:\n  contents: write\njobs:\n  child:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo done\n");
    let input=f.put("caller.yml","on: push\npermissions:\n  contents: read\njobs:\n  invoke:\n    uses: ./.github/workflows/called.yml\n");
    assert!(
        parser::parse_workflows(&[input])
            .unwrap_err()
            .contains("permissions")
    );
}

#[test]
fn reusable_matrix_input_json_expands_without_running_shell() {
    let f = Fixture::new();
    f.put("called.yml","on:\n  workflow_call:\n    inputs:\n      targets:\n        type: string\n        required: true\njobs:\n  child:\n    strategy:\n      matrix:\n        os: ${{ fromJSON(inputs.targets) }}\n    runs-on: ${{ matrix.os }}\n    steps:\n      - run: echo done\n");
    let input=f.put("caller.yml","on: push\njobs:\n  invoke:\n    uses: ./.github/workflows/called.yml\n    with:\n      targets: '[\"ubuntu-latest\",\"windows-latest\"]'\n");
    let model = parser::parse_workflows(&[input]).unwrap();
    assert_eq!(
        model
            .jobs
            .iter()
            .filter(|j| j.original_id == "invoke__child")
            .count(),
        2
    );
    let compiled = compiler::compile(model, Restrictions::default()).unwrap();
    let wrapper = compiled
        .manifest
        .ir
        .jobs
        .iter()
        .position(|j| j.id == "invoke")
        .unwrap();
    assert!(!additional_property(
        &f,
        &compiled,
        &format!("AG !(pc_j{wrapper} = done)")
    ));
}

#[test]
fn reusable_workflow_external_source_is_explicit() {
    let f = Fixture::new();
    let called=f.put("called.yml","on: workflow_call\njobs:\n  child:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo done\n");
    let input = f.put(
        "caller.yml",
        "on: push\njobs:\n  invoke:\n    uses: example/repo/.github/workflows/called.yml@012345\n",
    );
    assert!(parser::parse_workflows(&[&input]).is_err());
    let sources = std::collections::BTreeMap::from([(
        "example/repo/.github/workflows/called.yml@012345".into(),
        called,
    )]);
    let model = parser::parse_workflows_with_sources(&[input], Some(32), &sources).unwrap();
    assert_eq!(model.jobs.len(), 3);
}

#[test]
fn shared_dependency_graph_is_visited_once_per_job() {
    let f = Fixture::new();
    let mut yaml = "on: push\njobs:\n".to_string();
    for layer in 0..24 {
        for branch in ["a", "b"] {
            let needs = if layer == 0 {
                String::new()
            } else {
                format!("    needs: [a{}, b{}]\n", layer - 1, layer - 1)
            };
            yaml.push_str(&format!("  {branch}{layer}:\n{needs}    runs-on: ubuntu-latest\n    steps:\n      - run: echo done\n"));
        }
    }
    let source = f.put("dag.yml", &yaml);
    let model = parser::parse_workflows_with_job_limit(&[source], None).unwrap();
    assert_eq!(model.jobs.len(), 48);
    assert_eq!(model.jobs.iter().filter(|j| j.needs.len() == 2).count(), 46);
}

#[test]
fn reusable_call_matrix_preserves_each_static_input() {
    let f = Fixture::new();
    f.put("called.yml","on:\n  workflow_call:\n    inputs:\n      label:\n        type: string\n        required: true\njobs:\n  child:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo '${{ inputs.label }}'\n");
    let caller=f.put("caller.yml","on: push\njobs:\n  invoke:\n    strategy:\n      matrix:\n        label: [one, two]\n    uses: ./.github/workflows/called.yml\n    with:\n      label: ${{ matrix.label }}\n");
    let model = parser::parse_workflows(&[caller]).unwrap();
    assert_eq!(
        model
            .jobs
            .iter()
            .filter(|j| j.id.ends_with("__child"))
            .count(),
        2
    );
    assert!(
        model
            .diagnostics
            .iter()
            .any(|d| d.code == "reusable-matrix")
    );
    let compiled = compiler::compile(
        model,
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    let wrapper = compiled
        .manifest
        .ir
        .jobs
        .iter()
        .position(|j| j.id == "invoke")
        .unwrap();
    assert!(!additional_property(
        &f,
        &compiled,
        &format!("AG !(pc_j{wrapper} = done)")
    ));
}

#[test]
fn reusable_boolean_input_preserves_false_as_a_boolean() {
    for enabled in [false, true] {
        let f = Fixture::new();
        f.put("called.yml","on:\n  workflow_call:\n    inputs:\n      enabled:\n        type: boolean\n        required: true\njobs:\n  child:\n    if: inputs.enabled && true\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo done\n");
        let event = if enabled { "push" } else { "workflow_dispatch" };
        let caller=f.put("caller.yml",&format!("on: push\njobs:\n  invoke:\n    uses: ./.github/workflows/called.yml\n    with:\n      enabled: ${{{{ github.event_name == '{event}' }}}}\n"));
        let (compiled, _) = f.check(
            &[caller],
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        );
        let child = compiled
            .manifest
            .ir
            .jobs
            .iter()
            .position(|j| j.id == "invoke__child")
            .unwrap();
        assert_eq!(
            additional_property(&f, &compiled, &format!("AG !(pc_j{child} = s0)")),
            !enabled
        );
    }
}

#[test]
fn boolean_workflow_input_is_shared_by_all_jobs() {
    let f = Fixture::new();
    let source=f.put("inputs.yml","on:\n  workflow_dispatch:\n    inputs:\n      enabled:\n        type: boolean\njobs:\n  yes:\n    if: inputs.enabled\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo yes\n  no:\n    if: '!inputs.enabled'\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo no\n");
    let (compiled, _) = f.check(&[source], Restrictions::default());
    assert!(additional_property(
        &f,
        &compiled,
        "AG !(pc_j0 = s0 & pc_j1 = s0)"
    ));
}

#[test]
fn inactive_runtime_matrix_candidate_does_not_block_downstream_job() {
    let f = Fixture::new();
    let source = f.put(
        "matrix.yml",
        r#"on: push
jobs:
  prepare:
    runs-on: ubuntu-latest
    outputs:
      matrix: ${{ steps.emit.outputs.matrix }}
    steps:
      - id: emit
        run: |
          set -e
          if [ "a" = "a" ]; then
            echo 'matrix={"os":["ubuntu-latest"]}' >> "$GITHUB_OUTPUT"
          else
            echo 'matrix={"os":["windows-latest"]}' >> "$GITHUB_OUTPUT"
          fi
  build:
    needs: prepare
    strategy:
      matrix: ${{ fromJSON(needs.prepare.outputs.matrix) }}
    runs-on: ${{ matrix.os }}
    steps:
      - run: echo done
  after:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - run: echo done
"#,
    );
    let (compiled, _) = f.check(
        &[source],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    let after = compiled
        .manifest
        .ir
        .jobs
        .iter()
        .position(|j| j.id == "after")
        .unwrap();
    assert!(!additional_property(
        &f,
        &compiled,
        &format!("AG !(pc_j{after} = done)")
    ));
}

#[test]
fn mixed_env_template_keeps_the_event_value() {
    let f = Fixture::new();
    let source=f.put("env.yml","on: push\nenv:\n  EXPECTED: release-push\n  LABEL: release-${{ github.event_name }}\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo \"value=$LABEL\" >> \"$GITHUB_OUTPUT\"\n");
    let (compiled, _) = f.check(
        &[source],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    assert!(!additional_property(
        &f,
        &compiled,
        &format!(
            "AG !(output_j0_s0_{} = {})",
            workflow_smv::smv::atom("value"),
            workflow_smv::smv::atom("release-push")
        )
    ));
}

// ===== Artifact upload の複数 path・glob・除外と，成果物内の相対配置 =====
// ここでは実 workflow を実行しない。YAMLから作った有限候補だけを照合して，
// member 集合（保存される file とその配置）と到達性を対で検査する。

/// `dist/**` を upload する producer。exclude は path block の 1 行として差し込む。
fn glob_producer(exclude: &str) -> String {
    format!(
        "      - run: |\n          set -eu\n          mkdir -p dist/generated\n          echo app > dist/app.js\n          echo gen > dist/generated/generated.js\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: |\n            dist/**\n{exclude}"
    )
}

#[test]
fn glob_exclusion_changes_member_set_while_stage_flags_agree() {
    // 単一変更は除外指定だけ。保存・取得の成否（段階集計）は同じだが，
    // generated.js が member かどうかはモデルで違っていなければならない。
    let mut results = Vec::new();
    for (exclude, included) in [("", true), ("            !dist/generated/**\n", false)] {
        let f = Fixture::new();
        let paths = literal_pair(
            &f,
            &glob_producer(exclude),
            "      - run: cat got/generated/generated.js\n",
        );
        let (c, r) = f.check(&paths, auto_success());
        let members: Vec<String> = c
            .manifest
            .members
            .iter()
            .map(|m| m.relative_path.clone())
            .collect();
        assert_eq!(
            c.manifest.objects.len(),
            1,
            "1 回の upload は 1 つの Artifact"
        );
        assert!(members.contains(&"app.js".to_string()), "{members:?}");
        assert_eq!(
            members.contains(&"generated/generated.js".to_string()),
            included,
            "{members:?}"
        );
        // app.js は両者で復元されるので，transfer 自体は成立する（除外で保存自体が消えない）。
        assert!(
            !property(&r, "transfer"),
            "保存と取得は両者で到達可能: {members:?}"
        );
        results.push((members, property(&r, "privileged_untrusted_use"), c.smv));
    }
    // 除外の有無で untrusted な内容利用の到達性が反転し，モデル自体も違う。
    assert!(!results[0].1, "除外なしは generated.js の利用が到達可能");
    assert!(results[1].1, "除外後は到達不能");
    assert_ne!(results[0].2, results[1].2);
}

#[test]
fn multiple_upload_paths_keep_one_artifact_relative_to_the_common_ancestor() {
    let f = Fixture::new();
    let p = f.put(
        "multi.yml",
        r#"
on: pull_request
jobs:
  p:
    runs-on: ubuntu-latest
    steps:
      - run: |
          set -eu
          mkdir -p dist/bin tools/out
          echo app > dist/bin/app
          echo file > tools/out/file
      - uses: actions/upload-artifact@v4
        with:
          name: x
          path: |
            dist/bin/
            tools/out/file
"#,
    );
    let c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    // 2 つの検索 path でも Artifact は 1 つ。root は共通祖先で，配置はそこから相対になる。
    assert_eq!(c.manifest.objects.len(), 1);
    assert_eq!(c.manifest.objects[0].path, "/workspace");
    let mut members: Vec<&str> = c
        .manifest
        .members
        .iter()
        .map(|m| m.relative_path.as_str())
        .collect();
    members.sort_unstable();
    assert_eq!(members, ["dist/bin/app", "tools/out/file"]);
}

#[test]
fn overlapping_upload_paths_do_not_duplicate_members_and_keep_directory_layout() {
    let f = Fixture::new();
    let p = f.put(
        "overlap.yml",
        r#"
on: pull_request
jobs:
  p:
    runs-on: ubuntu-latest
    steps:
      - run: |
          set -eu
          mkdir -p dist/nested
          echo a > dist/a
          echo b > dist/nested/b
      - uses: actions/upload-artifact@v4
        with:
          name: x
          path: |
            dist
            dist/nested
"#,
    );
    let c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    // 重複する指定でも member は 1 度ずつ。単一 directory 指定では root を外した相対名になる。
    assert_eq!(c.manifest.objects.len(), 1);
    assert_eq!(c.manifest.objects[0].path, "/workspace/dist");
    let mut members: Vec<&str> = c
        .manifest
        .members
        .iter()
        .map(|m| m.relative_path.as_str())
        .collect();
    members.sort_unstable();
    assert_eq!(members, ["a", "nested/b"]);
}

#[test]
fn glob_upload_still_honours_include_hidden_files() {
    for (include, listed) in [(false, false), (true, true)] {
        let f = Fixture::new();
        let p = f.put(
            "hidden.yml",
            &format!(
                r#"
on: pull_request
jobs:
  p:
    runs-on: ubuntu-latest
    steps:
      - run: |
          set -eu
          mkdir -p dist
          echo app > dist/app.js
          echo secret > dist/.secret
      - uses: actions/upload-artifact@v4
        with:
          name: x
          path: dist/**
          include-hidden-files: {include}
"#
            ),
        );
        let c = compiler::compile(
            parser::parse_workflows(&[p]).unwrap(),
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        )
        .unwrap();
        let members: Vec<&str> = c
            .manifest
            .members
            .iter()
            .map(|m| m.relative_path.as_str())
            .collect();
        assert!(members.contains(&"app.js"), "{members:?}");
        assert_eq!(members.contains(&".secret"), listed, "{members:?}");
    }
}

#[test]
fn zero_match_glob_upload_only_fails_in_error_mode() {
    for (mode, success) in [("warn", true), ("ignore", true), ("error", false)] {
        let f = Fixture::new();
        let p = f.put(
            "zero.yml",
            &format!(
                "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/upload-artifact@v4\n        with:\n          path: absent/**\n          if-no-files-found: {mode}\n"
            ),
        );
        let mut c = compiler::compile(
            parser::parse_workflows(&[p]).unwrap(),
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        )
        .unwrap();
        c.smv
            .push_str("\nCTLSPEC NAME reached := AG !(outcome_j0_s0 = v73756363657373);\n");
        let model = f.put("check.smv", &c.smv);
        let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
        // 0件のとき保存は成立しない。error だけ step 失敗になり，warn/ignore は成功し得る。
        assert_eq!(property(&r, "(outcome_j0_s0 = v73756363657373)"), !success);
        assert!(
            property(&r, "transfer"),
            "{mode} で0件の保存は transfer を作らない"
        );
    }
}

#[test]
fn open_region_glob_keeps_diagnostic_and_does_not_claim_absence() {
    // 未知プログラムが dist/ を作る領域では，候補に揃った一致を「無し」と断定しない。
    let f = Fixture::new();
    let paths = literal_pair(
        &f,
        "      - run: python build.py\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: dist/**\n",
        "      - run: cat got/generated/generated.js\n",
    );
    let (c, r) = f.check(&paths, auto_success());
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "artifact-path-region"),
        "{:?}",
        c.manifest.ir.diagnostics
    );
    // 候補 member として存在を選び得るので，利用は到達可能のまま残る。
    assert!(
        !property(&r, "privileged_untrusted_use"),
        "objects={:?} members={:?}",
        c.manifest
            .objects
            .iter()
            .map(|o| (&o.name, &o.path))
            .collect::<Vec<_>>(),
        c.manifest
            .members
            .iter()
            .map(|m| (&m.relative_path, m.source_file.is_some()))
            .collect::<Vec<_>>()
    );
}

#[test]
fn unsupported_upload_path_specifications_keep_diagnostics() {
    for path in [
        "dist/{a,b}/**",
        "${{ env.DIST }}/**",
        "~other/new/**",
        "!dist/**",
    ] {
        let f = Fixture::new();
        let p = f.put(
            "bad.yml",
            &format!("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/upload-artifact@v4\n        with:\n          name: x\n          path: '{path}'\n"),
        );
        let parsed = parser::parse_workflows(&[p]).unwrap();
        assert!(
            parsed
                .diagnostics
                .iter()
                .any(|d| d.code == "workspace-path" && d.message.contains("upload path")),
            "{path}: {:?}",
            parsed.diagnostics
        );
    }
}

// 以下4件は Codex review (outputs/upload-path-sets-2026-12-04/codex-review.json) の
// upload_path_review_probes.rs を恒久的な回帰テストへ取り込んだもの。名前は probe と対応させる。

/// 1 workflow を model へ変換して member 在庫を取り出す（review の probe と同じ組み立て）。
fn upload_members(label: &str, steps: &str) -> Vec<(String, bool)> {
    let f = Fixture::new();
    let p = f.put(
        &format!("{label}.yml"),
        &format!(
            "on: pull_request\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n{steps}"
        ),
    );
    let c = compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions::default(),
    )
    .unwrap();
    c.manifest
        .members
        .iter()
        .map(|m| (m.relative_path.clone(), m.source_file.is_some()))
        .collect::<Vec<_>>()
}

#[test]
fn wildcard_matched_directory_includes_its_file_descendants() {
    // P1-1: `dist/*` が directory `dist/sub` を選ぶなら、その子の file も member になる。
    // @actions/glob 0.6.1 の internal-globber.js L75-83 が末尾 `**` を implicit に足す。
    let members = upload_members(
        "implicit-descendants",
        "      - run: echo payload > dist/sub/a.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: dist/*\n",
    );
    assert!(
        members
            .iter()
            .any(|(name, known)| name == "sub/a.txt" && *known),
        "既知 file sub/a.txt が member に無い: {members:?}"
    );
}

#[test]
fn trailing_slash_does_not_select_a_regular_file() {
    // P1-2: 末尾 `/` は directory 限定。regular file `dist` は選ばれない
    // （internal-pattern.js L42-46 で保存し L90-91 で Directory しか返さない）。
    let members = upload_members(
        "trailing-slash",
        "      - run: echo payload > dist\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: dist/\n",
    );
    assert!(
        !members.iter().any(|(name, known)| name == "dist" && *known),
        "directory 限定の pattern が既知 regular file を member にした: {members:?}"
    );
}

#[test]
fn cross_root_upload_preserves_both_known_members() {
    // P1-3: workspace と runner.temp を混ぜると検索 root が "/"。
    // 既知 file 2 件とも "/" からの相対 member として残す。
    let members = upload_members(
        "cross-root",
        "      - run: echo a > /workspace/a.txt\n      - run: echo b > /tmp/runner/b.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: |\n            a.txt\n            ${{ runner.temp }}/b.txt\n",
    );
    for name in ["workspace/a.txt", "tmp/runner/b.txt"] {
        assert!(
            members
                .iter()
                .any(|(member, known)| member == name && *known),
            "既知 file {name} が member に無い: {members:?}"
        );
    }
}

#[test]
fn double_leading_negation_reincludes_an_excluded_subtree() {
    // P1-4: 3 行目の `!!` は除外の打ち消し。公式は行頭 `!` を反転回数で数える
    // （internal-pattern.js L34-37）ので、secret 配下は再包含される。
    let members = upload_members(
        "double-negation",
        "      - run: echo a > dist/secret/a.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: |\n            dist/**\n            !dist/secret/**\n            !!dist/secret/**\n",
    );
    assert!(
        members
            .iter()
            .any(|(name, known)| name == "secret/a.txt" && *known),
        "二重否定で再包含された file が member に無い: {members:?}"
    );
}

#[path = "regression/upload_kind.rs"]
mod upload_kind;

#[path = "regression/path_more.rs"]
mod path_more;

#[path = "regression/step_limit.rs"]
mod step_limit;

#[path = "regression/symbolic_paths.rs"]
mod symbolic_paths;

#[path = "regression/path_equivalence.rs"]
mod path_equivalence;

#[path = "regression/scheduling.rs"]
mod scheduling;

#[path = "regression/job_result.rs"]
mod job_result;

#[path = "regression/step_owner.rs"]
mod step_owner;
