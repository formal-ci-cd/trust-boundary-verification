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
        berry_managed: None,
        additional: Vec::new(),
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

/// 新規4 Action と v7 の契約が、Actionごとに違う形でしか効果を飛ばさないことを確かめる対。
/// 期待値は cases/contracts.json（実装前に固定した仕様表）から書き、実装出力からは逆算していない。
#[test]
fn new_setup_action_contracts_dispatch_per_action() {
    let hex = |digit: char| digit.to_string().repeat(64);
    let cases: Vec<(&str, &str, &str, String, String)> = vec![
        // (reference, cache入力, revision, 主キー, 期待: enabled|disabled|unsupported)
        (
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
            "cache: pip",
            "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
            format!("setup-python-Linux-x64-python-3.12.0-pip-{}", hex('a')),
            "python".into(),
        ),
        (
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
            "",
            "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
            String::new(),
            "disabled".into(),
        ),
        (
            "actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5",
            "",
            "d8cbb8045d7f43706b9177cceb36c1f91a6644d5",
            format!("setup-go-Linux-x64-ubuntu24.04-go-1.23.0-{}", hex('b')),
            "go".into(),
        ),
        (
            "actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5",
            "cache: false",
            "d8cbb8045d7f43706b9177cceb36c1f91a6644d5",
            String::new(),
            "disabled".into(),
        ),
        (
            "actions/setup-dotnet@0f4a354dd5547a28c70b7853dbd95d5b67886e73",
            "",
            "0f4a354dd5547a28c70b7853dbd95d5b67886e73",
            String::new(),
            "disabled".into(),
        ),
        (
            "actions/setup-dotnet@0f4a354dd5547a28c70b7853dbd95d5b67886e73",
            "cache: true",
            "0f4a354dd5547a28c70b7853dbd95d5b67886e73",
            format!("dotnet-cache-Linux-{}", hex('c')),
            "dotnet".into(),
        ),
        (
            "actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880",
            "cache: maven",
            "d1374f8ac74474200d16ef8ecee22c7ae7a51880",
            format!("setup-java-Linux-x64-maven-{}", hex('d')),
            "maven".into(),
        ),
        (
            "actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880",
            "cache: sbt",
            "d1374f8ac74474200d16ef8ecee22c7ae7a51880",
            format!("setup-java-Linux-x64-sbt-{}", hex('e')),
            "sbt".into(),
        ),
        (
            "actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880",
            "cache: cargo",
            "d1374f8ac74474200d16ef8ecee22c7ae7a51880",
            String::new(),
            "unsupported".into(),
        ),
        (
            "actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce",
            "",
            "8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce",
            format!("node-cache-Linux-x64-npm-{}", hex('f')),
            "node7".into(),
        ),
    ];
    for (reference, with, revision, primary, expected) in cases {
        let f = Fixture::new();
        let source = f.put(
            "actions.yml",
            &format!(
                "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {reference}\n        with:\n          {with}\n"
            ),
        );
        let binding = || Binding {
            run: "run0".into(),
            job: "test".into(),
            source: format!("{}:jobs.test.steps[0]", source.display()),
            workflow_sha256: format!("{:x}", Sha256::digest(fs::read(&source).unwrap())),
            action_revision: revision.into(),
            path: "/runner-home/cache".into(),
            primary_key: primary.clone(),
            version: Some("fixture-version".into()),
            berry_managed: None,
            additional: Vec::new(),
            evidence: "合成対照の明示仮定．実repositoryの観測ではない".into(),
        };
        let compiled = compiler::compile(
            parser::parse_workflows(&[&source]).unwrap(),
            Restrictions {
                setup_cache_bindings: if expected == "disabled" || expected == "unsupported" {
                    vec![]
                } else {
                    vec![binding()]
                },
                ..Default::default()
            },
        )
        .unwrap();
        let codes: Vec<&str> = compiled
            .manifest
            .ir
            .diagnostics
            .iter()
            .map(|d| d.code.as_str())
            .collect();
        let cache = compiled
            .manifest
            .ir
            .jobs
            .iter()
            .flat_map(|j| j.steps.iter())
            .find_map(|s| {
                s.operations.iter().find_map(|op| match op {
                    workflow_smv::ir::Operation::Cache {
                        key,
                        path,
                        cache_paths,
                        restore_keys,
                        save,
                        hit_on_any,
                        ..
                    } => Some((
                        key.clone(),
                        path.clone(),
                        cache_paths.clone(),
                        restore_keys.clone(),
                        *save,
                        *hit_on_any,
                    )),
                    _ => None,
                })
            });
        match expected.as_str() {
            // 公式に既定無効・既定true・manager 指定の三通りを、Cache操作の有無で分ける。
            "disabled" => {
                assert!(cache.is_none(), "{reference} {with}");
                assert!(!codes.contains(&"setup-cache-unresolved"), "{reference}");
                assert!(codes.contains(&"setup-runtime"), "{reference}");
            }
            "unsupported" => {
                assert!(cache.is_none(), "{reference}");
                assert!(
                    codes.contains(&"setup-cache-manager-unsupported"),
                    "{reference}"
                );
            }
            _ => {
                let (key, path, cache_paths, restore_keys, save, hit_on_any) =
                    cache.unwrap_or_else(|| panic!("{reference} {with}: Cache操作が無い"));
                assert_eq!(key, primary);
                assert_eq!(compiled.manifest.objects.len(), 1, "{reference}");
                match expected.as_str() {
                    // python: 公式は restore-keys を渡す（pip-cache.ts:71＝主キーから `-{hash}` を
                    // 除いた接頭辞、末尾ハイフなし）／cache-hit は主key完全一致のみ true。
                    "python" => {
                        assert_eq!(
                            restore_keys,
                            vec![primary[..primary.len() - 65].to_string()]
                        );
                        assert!(!hit_on_any);
                        assert_eq!(path, "/runner-home/cache");
                    }
                    // go: 既定有効・restore-keys 無し・復元成否で true。binding の複数 path を1本のCacheに保つ。
                    "go" => {
                        assert!(restore_keys.is_empty());
                        assert!(hit_on_any);
                        assert_eq!(path, "/runner-home/cache");
                    }
                    // dotnet: 主キーに architecture を含まない（契約表が arch 位置を持たない）。
                    "dotnet" => {
                        assert!(restore_keys.is_empty());
                        assert!(hit_on_any);
                    }
                    // java: path が公式から静的に決まる／cache-hit は完全一致のみ／post 保存あり。
                    "maven" => {
                        assert_eq!(path, "/runner-home/.m2/repository");
                        assert!(cache_paths.is_empty());
                        assert!(!hit_on_any);
                        assert!(save);
                    }
                    "sbt" => {
                        // 3 path + 除外2件を1本のCacheの pattern 列として保持し、root は共通祖先。
                        assert_eq!(cache_paths.len(), 5, "{cache_paths:?}");
                        assert_eq!(path, "/runner-home");
                        assert!(cache_paths.iter().filter(|p| p.starts_with('!')).count() == 2);
                    }
                    // v7 も npm 自動有効化の候補を立てる（明示 cache 無し）。
                    "node7" => {
                        assert_eq!(path, "/runner-home/cache");
                        assert!(hit_on_any);
                    }
                    other => unreachable!("{other}"),
                }
                assert!(codes.contains(&"setup-runtime"), "{reference}");
            }
        }
    }
}

/// 契約が restore-keys を渡さない manager への key 不一致と、追加Cache未接続の診断。
#[test]
fn new_setup_action_bindings_refuse_officially_absent_paths() {
    let hex = "a".repeat(64);
    for (reference, revision, primary, note) in [
        // 公式の prefix は setup-python-…。python-cache-… という key は別Actionのもので通さない。
        (
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
            "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
            format!("python-cache-Linux-x64-python-3.12.0-pip-{hex}"),
            "prefix",
        ),
        // java の manager 語を含まない key（maven でも gradle でもない）。
        (
            "actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880",
            "d1374f8ac74474200d16ef8ecee22c7ae7a51880",
            format!("setup-java-Linux-x64-{hex}"),
            "manager語",
        ),
    ] {
        let f = Fixture::new();
        let source = f.put(
            "bad.yml",
            &format!(
                "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {reference}\n        with:\n          cache: {}\n",
                if note == "prefix" { "pip" } else { "maven" }
            ),
        );
        let restrictions = Restrictions {
            setup_cache_bindings: vec![Binding {
                run: "run0".into(),
                job: "test".into(),
                source: format!("{}:jobs.test.steps[0]", source.display()),
                workflow_sha256: format!("{:x}", Sha256::digest(fs::read(&source).unwrap())),
                action_revision: revision.into(),
                path: "/runner-home/cache".into(),
                primary_key: primary,
                version: Some("fixture-version".into()),
                berry_managed: None,
                additional: Vec::new(),
                evidence: "合成対照の明示仮定．実repositoryの観測ではない".into(),
            }],
            ..Default::default()
        };
        assert!(
            compiler::compile(parser::parse_workflows(&[&source]).unwrap(), restrictions).is_err(),
            "{note} を受け入れた"
        );
    }
    // setup-java の wrapper / JDK 追加Cacheは未接続。依存Cacheは立てつつ診断を残す。
    let f = Fixture::new();
    let source = f.put(
        "jdk.yml",
        "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880\n        with:\n          cache: maven\n          cache-jdk: true\n",
    );
    let compiled = compiler::compile(
        parser::parse_workflows(&[&source]).unwrap(),
        Restrictions {
            setup_cache_bindings: vec![Binding {
                run: "run0".into(),
                job: "test".into(),
                source: format!("{}:jobs.test.steps[0]", source.display()),
                workflow_sha256: format!("{:x}", Sha256::digest(fs::read(source).unwrap())),
                action_revision: "d1374f8ac74474200d16ef8ecee22c7ae7a51880".into(),
                path: "/runner-home/cache".into(),
                primary_key: format!("setup-java-Linux-x64-maven-{}", "b".repeat(64)),
                version: Some("fixture-version".into()),
                berry_managed: None,
                additional: Vec::new(),
                evidence: "合成対照の明示仮定．実repositoryの観測ではない".into(),
            }],
            ..Default::default()
        },
    )
    .unwrap();
    assert!(
        compiled
            .manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "setup-cache-additional-unsupported")
    );
    assert_eq!(compiled.manifest.objects.len(), 1);
}

/// 審査 SC-1 の恒久対（修正前に失敗し、修正後に成功する）。
/// 1) 公式 Poetry 主キー `...-poetry-v2-<64hex>`（隣接1区切り、poetry-cache.ts:51）を受理する。
/// 2) pipenv/poetry は公式 restoreKey=undefined（pipenv-cache.ts:38, poetry-cache.ts:52）なので
///    restore-keys を導出しない（過剰復元経路を作らない）。
/// 3) pip の公式接頭辞は末尾ハイフなし `...-pip`（pip-cache.ts:71）。公式接頭辞のみの在庫
///    `...-pipOTHER` が候補になる（見逃しない）。
#[test]
fn sc1_official_poetry_key_and_manager_restore_prefixes() {
    let hex = "a".repeat(64);
    let compile_python = |manager: &str, primary: String| {
        let f = Fixture::new();
        let source = f.put(
            "python.yml",
            &format!(
                "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0\n        with:\n          python-version: '3.12.0'\n          cache: {manager}\n      - run: echo after\n"
            ),
        );
        let binding = Binding {
            run: "run0".into(),
            job: "test".into(),
            source: format!("{}:jobs.test.steps[0]", source.display()),
            workflow_sha256: format!("{:x}", Sha256::digest(fs::read(&source).unwrap())),
            action_revision: "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0".into(),
            path: "/runner-home/cache".into(),
            primary_key: primary,
            version: Some("fixture-version".into()),
            berry_managed: None,
            additional: Vec::new(),
            evidence: "合成対照の明示仮定．実repositoryの観測ではない".into(),
        };
        compiler::compile(
            parser::parse_workflows(&[source]).unwrap(),
            Restrictions {
                setup_cache_bindings: vec![binding],
                ..Default::default()
            },
        )
        .unwrap_or_else(|e| panic!("SC-1: {manager} の公式キーが拒否された: {e}"))
    };
    let restore_keys_of = |compiled: &compiler::Compiled| -> Vec<String> {
        compiled
            .manifest
            .ir
            .jobs
            .iter()
            .flat_map(|j| j.steps.iter())
            .flat_map(|s| s.operations.iter())
            .find_map(|op| match op {
                workflow_smv::ir::Operation::Cache { restore_keys, .. } => {
                    Some(restore_keys.clone())
                }
                _ => None,
            })
            .expect("Cache操作が無い")
    };

    // 1) Poetry: 公式の隣接形 `-poetry-v2-` を受理し、restore-keys は無い（undefined）。
    let poetry_key = format!("setup-python-Linux-x64-python-3.12.0-poetry-v2-{hex}");
    let compiled = compile_python("poetry", poetry_key);
    assert!(
        restore_keys_of(&compiled).is_empty(),
        "SC-1: poetry は restoreKey=undefined なのに接頭辞がある"
    );

    // 2) pipenv: 同上（修正前は `...-pipenv-` 接頭辞を導出して過剰復元経路があった）。
    let pipenv_key = format!("setup-python-Linux-x64-python-3.12.0-pipenv-{hex}");
    let compiled = compile_python("pipenv", pipenv_key);
    assert!(
        restore_keys_of(&compiled).is_empty(),
        "SC-1: pipenv は restoreKey=undefined なのに接頭辞がある"
    );

    // 3) pip: 接頭辞は末尾ハイフなしの公式形そのもの。
    let pip_primary = format!("setup-python-Linux-x64-python-3.12.0-pip-{hex}");
    let compiled = compile_python("pip", pip_primary.clone());
    let restore = restore_keys_of(&compiled);
    assert_eq!(
        restore,
        vec![pip_primary[..pip_primary.len() - 65].to_string()],
        "SC-1: pip の公式接頭辞（末尾ハイフなし）と違う"
    );
    // 公式接頭辞だけ一致する在庫（`...-pipOTHER`）が候補になる。修正前は `...-pip-`
    // で照合して `...-pipOTHER` を見逃していた。
    assert_eq!(
        workflow_smv::cache::key_rank(
            "setup-python-Linux-x64-python-3.12.0-pipOTHER",
            &pip_primary,
            &restore
        ),
        Some(3),
        "SC-1: 公式接頭辞のみの在庫が候補にならない"
    );
}

/// 審査 SC-1: yarn は berry 管理依存のときだけ接頭辞を取得する（cache-restore.ts:50-61）。
/// 契約の restore_keys_condition と binding の berry_managed 観測で表現する。
/// 未観測・false なら公式に存在しない経路を作らず、true のときだけ keyPrefix（末尾ハイフなし）。
#[test]
fn sc1_yarn_restore_prefix_requires_berry_condition() {
    let compile_yarn = |berry: Option<bool>| {
        let f = Fixture::new();
        let source = f.put(
            "yarn.yml",
            "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-node@v7\n        with:\n          cache: yarn\n      - run: echo after\n",
        );
        let binding = Binding {
            run: "run0".into(),
            job: "test".into(),
            source: format!("{}:jobs.test.steps[0]", source.display()),
            workflow_sha256: format!("{:x}", Sha256::digest(fs::read(&source).unwrap())),
            action_revision: "8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce".into(),
            path: "/runner-home/cache".into(),
            primary_key: format!("node-cache-Linux-x64-yarn-{}", "d".repeat(64)),
            version: Some("fixture-version".into()),
            berry_managed: berry,
            evidence: "合成対照の明示仮定．実repositoryの観測ではない".into(),
            additional: Vec::new(),
        };
        compiler::compile(
            parser::parse_workflows(&[source]).unwrap(),
            Restrictions {
                setup_cache_bindings: vec![binding],
                ..Default::default()
            },
        )
        .unwrap()
    };
    let restore_keys_of = |compiled: &compiler::Compiled| -> Vec<String> {
        compiled
            .manifest
            .ir
            .jobs
            .iter()
            .flat_map(|j| j.steps.iter())
            .flat_map(|s| s.operations.iter())
            .find_map(|op| match op {
                workflow_smv::ir::Operation::Cache { restore_keys, .. } => {
                    Some(restore_keys.clone())
                }
                _ => None,
            })
            .expect("Cache操作が無い")
    };
    for berry in [None, Some(false)] {
        let compiled = compile_yarn(berry);
        assert!(
            restore_keys_of(&compiled).is_empty(),
            "SC-1: berry 条件不成立（{berry:?}）なのに接頭辞がある"
        );
    }
    let compiled = compile_yarn(Some(true));
    assert_eq!(
        restore_keys_of(&compiled),
        vec!["node-cache-Linux-x64-yarn".to_string()],
        "SC-1: yarn berry の keyPrefix（末尾ハイフなし）と違う"
    );
}

#[test]
fn node_three_to_six_observed_manager_variants_and_yarn_berry() {
    use workflow_smv::ir::Operation;
    let catalog: serde_json::Value =
        serde_json::from_str(include_str!("../../assets/setup-node-references.json")).unwrap();
    for v in 3..=6 {
        let name = format!("actions/setup-node@v{v}");
        let revision = catalog["references"][&name]["revision"].as_str().unwrap();
        for selector in [name.clone(), format!("actions/setup-node@{revision}")] {
            for manager in ["yarn", "pnpm"] {
                let f = Fixture::new();
                let p=f.put("node.yml",&format!("on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {selector}\n        with:\n          cache: {manager}\n      - run: echo blue > cache/file.txt\n"));
                let ir = parser::parse_workflows(std::slice::from_ref(&p)).unwrap();
                let unbound = compiler::compile(ir.clone(), Restrictions::default()).unwrap();
                assert!(unbound.manifest.objects.is_empty());
                assert!(
                    unbound
                        .manifest
                        .ir
                        .diagnostics
                        .iter()
                        .any(|d| d.code == "setup-cache-unresolved"),
                    "{manager} v{v}"
                );
                let prefix = if v == 3 {
                    format!("node-cache-Linux-{manager}")
                } else {
                    format!("node-cache-Linux-x64-{manager}")
                };
                for berry in [None, Some(false), Some(true)] {
                    let mut b = binding(
                        &p,
                        "run0",
                        "test",
                        0,
                        format!("{prefix}-{}", "a".repeat(64)),
                    );
                    b.action_revision = revision.into();
                    b.berry_managed = berry;
                    if manager == "yarn" {
                        b.path = "/workspace/cache\n/workspace/second".into();
                    }
                    let c = compiler::compile(
                        ir.clone(),
                        Restrictions {
                            setup_cache_bindings: vec![b],
                            ..Default::default()
                        },
                    )
                    .unwrap();
                    let [o] = c.manifest.objects.as_slice() else {
                        panic!("missing {manager} v{v}")
                    };
                    assert!(o.cache && o.post);
                    assert_eq!(o.patterns.len(), if manager == "yarn" { 2 } else { 1 });
                    let restore = c.manifest.ir.jobs[0].steps[0]
                        .operations
                        .iter()
                        .find_map(|op| match op {
                            Operation::Cache {
                                restore_keys,
                                hit_on_any: true,
                                ..
                            } => Some(restore_keys.clone()),
                            _ => None,
                        })
                        .unwrap();
                    let want = if manager == "yarn" && berry == Some(true) {
                        vec![prefix.clone()]
                    } else {
                        vec![]
                    };
                    assert_eq!(restore, want);
                    if berry.is_none() && selector == name {
                        assert!(
                            !additional_property(&f, &c, "AG !(pc_j0 = done & object_0)"),
                            "{selector} {manager}"
                        );
                    }
                }
            }
        }
    }
}

#[test]
fn npm_does_not_accept_a_pnpm_observation_on_node_three() {
    let f = Fixture::new();
    let p=f.put("bad.yml","on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-node@v3\n        with:\n          cache: npm\n");
    let mut b = binding(
        &p,
        "run0",
        "test",
        0,
        format!("node-cache-Linux-pnpm-{}", "a".repeat(64)),
    );
    b.action_revision = "3235b876344d2a9aa001b8d1453c930bba69e610".into();
    let ir = parser::parse_workflows(&[p]).unwrap();
    let err = compiler::compile(
        ir,
        Restrictions {
            setup_cache_bindings: vec![b],
            ..Default::default()
        },
    )
    .err()
    .unwrap();
    assert!(err.contains("manager"), "{err}");
}
