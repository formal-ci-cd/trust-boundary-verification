use super::*;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use workflow_smv::ir::Operation;

fn spec(f: &Fixture, inner: &str) -> Value {
    let action = format!(
        "name: Example\ndescription: fixture\nruns:\n  using: composite\n  steps:\n{inner}"
    );
    let path = f.put("action.yml", &action);
    json!({"lab/example@v1":{"path":path,"sha256":format!("{:x}", Sha256::digest(action.as_bytes()))}})
}

fn parse(f: &Fixture, spec: &Value, extra: &str) -> Result<workflow_smv::ir::ModelInput, String> {
    let workflow=f.put("pipeline.yml",&format!("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo before\n      - uses: lab/example@v1\n{extra}      - run: echo after\n"));
    let path = f.put("manifest.json", &spec.to_string());
    parser::parse_workflows_with_actions(&[workflow], Some(4), &Default::default(), Some(&path))
}

const STATIC: &str = "    - uses: actions/cache@v5.0.4\n      with:\n        path: store\n        key: fixed\n    - shell: bash\n      run: echo ok\n";

#[test]
fn inlines_once_preserving_caller_order_source_and_post() {
    let f = Fixture::new();
    let input = parse(&f, &spec(&f, STATIC), "").unwrap();
    let steps = &input.jobs[0].steps;
    assert_eq!(steps.len(), 4);
    assert!(steps[1].source.contains(".steps[1] -> lab/example@v1#"));
    assert!(steps[2].source.ends_with(".runs.steps[1]"));
    assert!(steps[3].source.ends_with(".steps[2]"));
    assert!(matches!(&steps[1].operations[0],Operation::Cache{key,..} if key=="fixed"));
    let result = compiler::compile(input, Restrictions::default()).unwrap();
    assert!(result.manifest.objects[0].post);
    let plain = parser::parse_workflows(&[f.root.join("pipeline.yml")]).unwrap();
    assert_eq!(plain.jobs[0].steps.len(), 3);
    assert!(matches!(
        plain.jobs[0].steps[1].operations[0],
        Operation::Unsupported { .. }
    ));
}

#[test]
fn mismatched_bytes_and_unsupported_boundary_fail_closed() {
    let f = Fixture::new();
    let mut config = spec(&f, STATIC);
    assert!(parse(&f, &config, "        if: false\n").is_err());
    assert!(parse(&f, &config, "        continue-on-error: true\n").is_err());
    config["lab/example@v1"]["sha256"] = json!("0".repeat(64));
    assert!(parse(&f, &config, "").unwrap_err().contains("SHA-256"));
    for steps in [
        "    - uses: lab/example@v1\n",
        "    - run: echo x\n",
        "    - id: inner\n      shell: bash\n      run: echo x\n",
    ] {
        assert!(parse(&f, &spec(&f, steps), "").is_err());
    }
}

#[test]
fn cache_assumption_is_site_and_expression_specific() {
    let f = Fixture::new();
    let mut cfg = spec(
        &f,
        "    - uses: actions/cache@v5.0.4\n      with:\n        path: ${{ env.DATA }}\n        key: prefix-${{ hashFiles('lock') }}\n",
    );
    let plain = parse(&f, &cfg, "").unwrap();
    assert!(plain.diagnostics.iter().any(|d| d.code == "workspace-path"));
    let a = json!({"step":0,"path_expression":"${{ env.DATA }}","representative":"~/item","hash_expression":"hashFiles('lock')","digest":"a".repeat(64)});
    cfg["lab/example@v1"]["cache_assumptions"] = json!([a]);
    let ir = parse(&f, &cfg, "").unwrap();
    assert!(
        ir.diagnostics
            .iter()
            .any(|d| d.code == "composite-cache-assumption")
    );
    assert!(
        matches!(&ir.jobs[0].steps[1].operations[0], Operation::Cache{key,path,..}
        if *key==format!("prefix-{}","a".repeat(64)) && path=="/runner-home/item")
    );
    for (k, v) in [
        ("step", json!(8)),
        ("path_expression", json!("${{ env.OTHER }}")),
        ("representative", json!("~/../x")),
        ("hash_expression", json!("hashFiles('other')")),
        ("digest", json!("bad")),
    ] {
        let mut bad = cfg.clone();
        bad["lab/example@v1"]["cache_assumptions"][0][k] = v;
        assert!(parse(&f, &bad, "").is_err(), "{k}");
    }
}

#[test]
fn pr_merge_influence_requires_opt_in_fork_and_successful_checkout() {
    for (opt, fork, execute, expected) in [
        (false, true, true, false),
        (true, false, true, false),
        (true, true, false, false),
        (true, true, true, true),
    ] {
        let f = Fixture::new();
        let src=f.put("x.yml",&format!("on: pull_request_target\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n        if: {execute}\n        with:\n          ref: refs/pull/${{{{ github.event.pull_request.number }}}}/merge\n      - run: echo x > file.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          path: file.txt\n          name: sample\n"));
        let mut options = fixed("pull_request_target");
        options.runs.truncate(1);
        options.runs[0].fork = Some(fork);
        options.assume_pr_merge_checkout = opt;
        let (_, result) = f.check(&[src], options);
        assert_eq!(result.initial_states_nonempty, Some(true));
        assert_eq!(!property(&result, "untrusted_saved"), expected);
    }
}
