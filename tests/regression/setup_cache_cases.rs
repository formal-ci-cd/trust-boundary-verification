use super::*;
use sha2::{Digest, Sha256};
use std::path::Path;
use workflow_smv::setup_cache::Binding;

fn key(digit: char) -> String {
    format!("node-cache-Linux-x64-npm-{}", digit.to_string().repeat(64))
}
fn binding(path: &Path, run: &str, job: &str, step: usize, key: String) -> Binding {
    let catalog: serde_json::Value =
        serde_json::from_str(include_str!("../../assets/setup-node-references.json")).unwrap();
    Binding {
        run: run.into(),
        job: job.into(),
        source: format!("{}:jobs.{job}.steps[{step}]", path.display()),
        workflow_sha256: format!("{:x}", Sha256::digest(fs::read(path).unwrap())),
        action_revision: catalog["references"]["actions/setup-node@v4"]["revision"]
            .as_str()
            .unwrap()
            .into(),
        path: "/workspace/cache".into(),
        primary_key: key,
        version: Some("fixture-version".into()),
        evidence: "合成対照の明示仮定．実repositoryの観測ではない".into(),
    }
}

#[test]
fn setup_contracts_keep_missing_runtime_facts_unknown() {
    for (reference, with, unresolved) in [
        ("actions/setup-node@v4", "cache: npm", true),
        ("actions/setup-node@v4", "", false),
        ("actions/setup-node@v3", "", false),
        ("actions/setup-node@v5", "", true),
        ("actions/setup-node@v6", "", true),
        (
            "actions/setup-node@v6",
            "package-manager-cache: invalid",
            false,
        ),
        ("actions/setup-node@v6", "package-manager-cache: TrUe", true),
        (
            "actions/setup-node@v6",
            "package-manager-cache: false",
            false,
        ),
    ] {
        let f = Fixture::new();
        let source=f.put("setup.yml",&format!("on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {reference}\n        with:\n          {with}\n"));
        let c = compiler::compile(
            parser::parse_workflows(&[source]).unwrap(),
            Restrictions::default(),
        )
        .unwrap();
        assert!(c.manifest.objects.is_empty());
        assert_eq!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "setup-cache-unresolved"),
            unresolved
        );
        assert!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "setup-runtime")
        );
    }
}

#[test]
fn setup_in_reusable_workflow_is_bound_to_child_source() {
    let f = Fixture::new();
    let child=f.put("called.yml","on: workflow_call\njobs:\n  child:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-node@v4\n        with:\n          cache: npm\n");
    let caller = f.put(
        "caller.yml",
        "on: push\njobs:\n  invoke:\n    uses: ./.github/workflows/called.yml\n",
    );
    let input = parser::parse_workflows(&[&caller]).unwrap();
    let job = input
        .jobs
        .iter()
        .find(|j| j.original_id == "invoke__child")
        .unwrap();
    let mut b = binding(&child, "run0", &job.id, 0, key('a'));
    b.source = job.steps[0].source.clone();
    let c = compiler::compile(
        input.clone(),
        Restrictions {
            setup_cache_bindings: vec![b.clone()],
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(c.manifest.objects.len(), 1);
    // callerのhashを渡す誤りは，子workflowの入力と一致しないため拒否する．
    b.workflow_sha256 = format!("{:x}", Sha256::digest(fs::read(caller).unwrap()));
    assert!(
        compiler::compile(
            input,
            Restrictions {
                setup_cache_bindings: vec![b],
                ..Default::default()
            }
        )
        .is_err()
    );
}

#[test]
fn setup_bindings_reject_stale_ambiguous_or_inconsistent_facts() {
    let catalog: serde_json::Value =
        serde_json::from_str(include_str!("../../assets/setup-node-references.json")).unwrap();
    for (reference, contract) in catalog["references"].as_object().unwrap() {
        let f = Fixture::new();
        let source=f.put("version.yml",&format!("on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {reference}\n        with:\n          cache: npm\n"));
        let primary = if contract["major"] == 3 {
            format!("node-cache-Linux-npm-{}", "a".repeat(64))
        } else {
            key('a')
        };
        let mut b = binding(&source, "run0", "test", 0, primary);
        b.action_revision = contract["revision"].as_str().unwrap().into();
        let c = compiler::compile(
            parser::parse_workflows(&[source]).unwrap(),
            Restrictions {
                setup_cache_bindings: vec![b],
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(c.manifest.objects.len(), 1, "{reference}");
    }
    let f = Fixture::new();
    let source=f.put("setup.yml","on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-node@v4\n        with:\n          cache: npm\n");
    let original = binding(&source, "run0", "test", 0, key('a'));
    for mutation in 0..9 {
        let mut b = original.clone();
        match mutation {
            0 => b.workflow_sha256 = "wrong".into(),
            1 => b.action_revision = "wrong".into(),
            2 => b.path = "../../escape".into(),
            3 => b.primary_key = "node-cache-Windows-x64-npm-abc".into(),
            4 => b.source.push_str("wrong"),
            5 => b.job = "missing".into(),
            6 => b.evidence.clear(),
            7 => b.version = Some(String::new()),
            _ => b.run = "run9".into(),
        }
        let restrictions = Restrictions {
            setup_cache_bindings: vec![b],
            ..Default::default()
        };
        assert!(
            compiler::compile(parser::parse_workflows(&[&source]).unwrap(), restrictions).is_err(),
            "mutation {mutation}"
        );
    }
    let restrictions = Restrictions {
        setup_cache_bindings: vec![original.clone(), original],
        ..Default::default()
    };
    assert!(compiler::compile(parser::parse_workflows(&[source]).unwrap(), restrictions).is_err());
}

#[test]
fn setup_prefix_hit_output_and_post_save_differ_from_combined_cache_output() {
    for (setup, exact_hit) in [(false, false), (true, false), (true, true)] {
        let f = Fixture::new();
        let primary = key('a');
        let action = if setup {
            "uses: actions/setup-node@v4\n        with:\n          cache: npm".to_string()
        } else {
            format!(
                "uses: actions/cache@v4\n        with:\n          path: cache\n          key: {primary}\n          version: fixture-version"
            )
        };
        let saved_key = if exact_hit {
            primary.clone()
        } else {
            format!("{primary}-older")
        };
        let source=f.put("prefix.yml",&format!("on: push\njobs:\n  save:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo value > cache/data.txt\n      - uses: actions/cache/save@v4\n        with:\n          path: cache\n          key: {saved_key}\n          version: fixture-version\n  load:\n    needs: save\n    runs-on: ubuntu-latest\n    steps:\n      - id: cache\n        {action}\n      - if: steps.cache.outputs.cache-hit == 'true'\n        run: echo reached\n"));
        let restrictions = Restrictions {
            operation_outcome: Some(true),
            setup_cache_bindings: if setup {
                vec![binding(&source, "run0", "load", 0, primary)]
            } else {
                vec![]
            },
            ..Default::default()
        };
        let c =
            compiler::compile(parser::parse_workflows(&[source]).unwrap(), restrictions).unwrap();
        let load = c
            .manifest
            .ir
            .jobs
            .iter()
            .position(|j| j.id == "load")
            .unwrap();
        // prefix hitは両者で復元するが，setup-nodeだけが出力trueで後続stepへ進む．
        assert_eq!(
            additional_property(
                &f,
                &c,
                &format!(
                    "AG !(outcome_j{load}_s1 = {})",
                    workflow_smv::smv::atom("success")
                )
            ),
            !setup
        );
        if setup {
            let object = &c
                .manifest
                .objects
                .iter()
                .find(|o| o.job == Some(load) && o.step == Some(0))
                .unwrap()
                .id;
            let target = f.put(
                "post.smv",
                &(c.smv + &format!("\nCTLSPEC NAME setup_post := AG !{object};\n")),
            );
            let r = verification::verify(&target, &f.root.join("post.log"), 30).unwrap();
            assert_eq!(r.initial_states_nonempty, Some(true));
            assert_eq!(property(&r, object), exact_hit);
        }
    }
}

#[test]
fn setup_miss_reports_false_instead_of_empty_output() {
    for setup in [false, true] {
        let f = Fixture::new();
        let primary = key('a');
        let action = if setup {
            "uses: actions/setup-node@v4\n        with:\n          cache: npm".into()
        } else {
            format!(
                "uses: actions/cache@v4\n        with:\n          path: cache\n          key: {primary}\n          version: fixture-version"
            )
        };
        let source=f.put("miss.yml",&format!("on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - id: cache\n        {action}\n      - if: steps.cache.outputs.cache-hit == 'false'\n        run: echo reached\n"));
        let restrictions = Restrictions {
            operation_outcome: Some(true),
            setup_cache_bindings: if setup {
                vec![binding(&source, "run0", "test", 0, primary)]
            } else {
                vec![]
            },
            ..Default::default()
        };
        let c =
            compiler::compile(parser::parse_workflows(&[source]).unwrap(), restrictions).unwrap();
        assert_eq!(
            additional_property(
                &f,
                &c,
                &format!(
                    "AG !(outcome_j0_s1 = {})",
                    workflow_smv::smv::atom("success")
                )
            ),
            !setup
        );
    }
}

#[test]
fn setup_cache_boundary_controls_use_exact_flags_and_keep_assumptions_visible() {
    // 期待値は保存・キー・実効権限・利用の各条件から決め，コンパイラの判定から生成しない．
    for (label, matching, write, use_content, save_enabled, expected) in [
        ("positive", true, true, true, true, true),
        ("key-mismatch", false, true, true, true, false),
        ("read-only", true, false, true, true, false),
        ("restore-only", true, true, false, true, false),
        ("save-blocked", true, true, true, false, false),
    ] {
        let f = Fixture::new();
        let producer=f.put("producer.yml","name: Producer\non: pull_request\npermissions:\n  contents: read\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo payload > data.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: data\n          path: data.txt\n");
        let relay=f.put("relay.yml",&format!("name: Relay\non:\n  workflow_run:\n    workflows: [Producer]\n    types: [completed]\npermissions:\n  actions: read\n  contents: read\njobs:\n  relay:\n    runs-on: ubuntu-latest\n    cache-mode: {}\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: data\n          path: cache\n          run-id: ${{{{ github.event.workflow_run.id }}}}\n          github-token: ${{{{ github.token }}}}\n      - uses: actions/setup-node@v4\n        with:\n          cache: npm\n      - run: echo ready\n",if save_enabled {"write"} else {"read"}));
        let reader=f.put("reader.yml",&format!("name: Reader\non:\n  workflow_run:\n    workflows: [Relay]\n    types: [completed]\npermissions:\n  contents: {}\njobs:\n  read:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-node@v4\n        with:\n          cache: npm\n      - run: {}\n",if write {"write"} else {"read"},if use_content {"cat cache/data.txt"} else {"echo unused"}));
        let mut restrictions = fixed("pull_request");
        restrictions.runs[0].fork = Some(true);
        for r in &mut restrictions.runs {
            r.base_branch = Some("main".into());
            r.default_branch = Some("main".into());
        }
        restrictions.runs.push(RunRestriction {
            run: "run2".into(),
            workflow_present: Some(true),
            base_branch: Some("main".into()),
            default_branch: Some("main".into()),
            ..Default::default()
        });
        restrictions.setup_cache_bindings = vec![
            binding(&relay, "run1", "relay", 1, key('a')),
            binding(
                &reader,
                "run2",
                "read",
                0,
                key(if matching { 'a' } else { 'b' }),
            ),
        ];
        let (c, r) = f.check(&[producer, relay, reader], restrictions);
        assert!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "setup-cache-binding")
        );
        assert_eq!(r.initial_states_nonempty, Some(true), "{label}");
        assert_eq!(r.exit_code, Some(0), "{label}");
        assert_eq!(
            !property(&r, "privileged_untrusted_use"),
            expected,
            "{label}"
        );
        assert_eq!(
            r.status, "completed-with-unknown-coverage",
            "{label}: 条件付き結果を安全扱いしない"
        );
    }
}

#[test]
fn setup_observations_pass_through_cli_scenario() {
    let f = Fixture::new();
    let source=f.put("setup.yml","on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-node@v4\n        with:\n          cache: npm\n");
    let restrictions = Restrictions {
        setup_cache_bindings: vec![binding(&source, "run0", "test", 0, key('a'))],
        ..Default::default()
    };
    let scenario = f.put(
        "scenario.json",
        &serde_json::to_string(&restrictions).unwrap(),
    );
    let model = f.root.join("cli.smv");
    let result = std::process::Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
        .arg("compile")
        .arg(&source)
        .arg("--scenario")
        .arg(scenario)
        .arg("--output")
        .arg(&model)
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let map: serde_json::Value =
        serde_json::from_str(&fs::read_to_string(f.root.join("cli.smv.map.json")).unwrap())
            .unwrap();
    assert_eq!(map["objects"].as_array().unwrap().len(), 1);
    assert_eq!(
        map["setup_cache_bindings"],
        serde_json::to_value(&restrictions.setup_cache_bindings).unwrap()
    );
    assert!(
        map["ir"]["diagnostics"]
            .as_array()
            .unwrap()
            .iter()
            .any(|d| d["code"] == "setup-cache-binding")
    );
}
