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
    for guard in [
        "false &&",
        "env.ENABLED",
        "always()",
        "steps.a.outputs.ok",
        "null",
        "' '",
        "'${{ }}'",
        "false == true",
    ] {
        assert!(
            parse(&f, &config, &format!("        if: {guard}\n")).is_err(),
            "{guard}"
        );
    }
    assert!(parse(&f, &config, "        continue-on-error: true\n").is_err());
    config["lab/example@v1"]["sha256"] = json!("0".repeat(64));
    assert!(parse(&f, &config, "").unwrap_err().contains("SHA-256"));
    for steps in [
        "    - uses: lab/example@v1\n",
        "    - run: echo x\n",
        "    - id: inner\n      shell: bash\n      run: echo x\n    - id: INNER\n      shell: bash\n      run: echo y\n",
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

#[test]
fn call_condition_guards_the_entire_composite_and_the_cache_post() {
    for (raw, activity, enabled) in [
        ("false", "opened", false),
        ("true", "opened", true),
        ("${{ false }}", "opened", false),
        (
            "github.event.pull_request.draft == false",
            "converted_to_draft",
            false,
        ),
        (
            "github.event.pull_request.draft == false",
            "ready_for_review",
            true,
        ),
        (
            "${{ !github.event.pull_request.draft }}",
            "converted_to_draft",
            false,
        ),
        (
            "false != github.event.pull_request.draft",
            "converted_to_draft",
            true,
        ),
    ] {
        let f = Fixture::new();
        let cfg = spec(
            &f,
            "    - run: echo x > store\n      shell: bash\n    - uses: actions/cache@v5.0.4\n      with: {key: fixed, path: store}\n    - run: echo y > last\n      shell: bash\n",
        );
        let caller=f.put("caller.yml",&format!("on:\n  pull_request:\n    types: [opened, converted_to_draft, ready_for_review]\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: lab/example@v1\n        if: {raw}\n      - run: echo after\n"));
        let catalog = f.put("catalog.json", &cfg.to_string());
        let ir = parser::parse_workflows_with_actions(
            &[caller],
            Some(4),
            &Default::default(),
            Some(&catalog),
        )
        .unwrap();
        let mut options = fixed("pull_request");
        options.runs.truncate(1);
        options.runs[0].activity = Some(activity.into());
        let compiled = compiler::compile(ir, options).unwrap();
        let mut model = compiled.smv;
        // The successful successor is a liveness control even when the call was skipped.
        let status = workflow_smv::smv::atom(if enabled { "success" } else { "skipped" });
        let after = workflow_smv::smv::atom("success");
        model.push_str(&format!("DEFINE
  call_finished := pc_j0 = done & outcome_j0_s3 = {after};
  inconsistent := pc_j0 = done & !(outcome_j0_s0 = {status} & outcome_j0_s1 = {status} & outcome_j0_s2 = {status});
CTLSPEC AG !call_finished;
CTLSPEC AG !inconsistent;
"));
        let result = verification::verify(
            &f.put("conditional.smv", &model),
            &f.root.join("check.log"),
            40,
        )
        .unwrap();
        assert_eq!(
            result.initial_states_nonempty,
            Some(true),
            "{raw}: {activity}"
        );
        assert_eq!(
            !property(&result, "untrusted_saved"),
            enabled,
            "{raw}: {activity}"
        );
        assert_eq!(result.exit_code, Some(0));
        assert!(!property(&result, "call_finished"), "{raw}: {activity}");
        assert!(property(&result, "inconsistent"), "{raw}: {activity}");
    }
}

#[test]
fn legacy_boolean_spellings_remain_names_in_composites_and_reusable_workflows() {
    let f = Fixture::new();
    let inner = "    - uses: actions/upload-artifact@v4\n      with: {name: yes, path: y}\n";
    let ir = parse(&f, &spec(&f, inner), "").unwrap();
    assert!(
        matches!(&ir.jobs[0].steps[1].operations[0],Operation::Upload{name,paths,..}
        if name=="yes" && paths==&["/workspace/y"])
    );
    f.put("copy.yml","on: workflow_call\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/upload-artifact@v4\n        with: {name: off, path: n}\n");
    let caller = f.put(
        "caller.yml",
        "on: push\njobs:\n  invoke:\n    uses: ./.github/workflows/copy.yml\n",
    );
    let ir = parser::parse_workflows(&[caller]).unwrap();
    assert!(ir.jobs.iter().flat_map(|j|&j.steps).flat_map(|s|&s.operations).any(|o|
        matches!(o,Operation::Upload{name,paths,..} if name=="off" && paths==&["/workspace/n"])));
}

#[test]
fn unquoted_y_is_a_path_and_true_false_keep_boolean_semantics() {
    for (name, path) in [("on", "y"), ("off", "N"), ("YES", "no")] {
        let f = Fixture::new();
        let caller=f.put("caller.yml",&format!("on: pull_request\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - if: true\n        run: echo test > {path}\n      - if: false\n        run: rm {path}\n      - uses: actions/upload-artifact@v4\n        with: {{name: {name}, path: {path}}}\n"));
        let mut r = fixed("pull_request");
        r.runs.truncate(1);
        let (c, result) = f.check(&[caller], r);
        assert_eq!(c.manifest.objects[0].name, name);
        assert_eq!(c.manifest.objects[0].path, format!("/workspace/{path}"));
        assert!(!property(&result, "untrusted_saved"));
    }
}

const WRAPPER: &str = r#"name: example
description: synthetic
inputs:
  name: {description: label, default: base}
  path: {description: file, required: true}
outputs:
  result:
    description: saved
    value: ${{ steps.put.outputs.artifact-id }}
runs:
  using: composite
  steps:
    - if: runner.os == 'Windows'
      shell: bash
      run: echo win > unused
    - if: runner.os == 'Linux'
      shell: bash
      run: echo data > package.txt
      env:
        ITEM: ${{ inputs.path }}
    - id: put
      uses: actions/upload-artifact@v4
      with:
        name: ${{ inputs.name }}
        path: ${{ inputs.path }}
"#;
fn wrapper(f: &Fixture, src: &str) -> Value {
    let path = f.put("action.yml", src);
    json!({"lab/example@v1":{"path":path,"sha256":format!("{:x}",Sha256::digest(src.as_bytes()))}})
}

#[test]
fn composite_private_output_and_os_guards_preserve_upload() {
    let f = Fixture::new();
    let spec = wrapper(&f, WRAPPER);
    for (caller, name, enabled) in [
        ("        with: {path: package.txt}\n", "base", true),
        (
            "        with: {path: package.txt, name: selected}\n",
            "selected",
            true,
        ),
        (
            "        if: false\n        with: {path: package.txt}\n",
            "base",
            false,
        ),
    ] {
        let ir = parse(&f, &spec, caller).unwrap();
        let steps = &ir.jobs[0].steps;
        assert_eq!(steps[1].condition, "false");
        assert_eq!(steps[2].env["ITEM"], "package.txt");
        assert!(!steps[3].explicit_id);
        assert!(steps[3].source.ends_with(".runs.steps[2]"));
        assert!(steps[4].source.ends_with(".steps[2]"));
        let c = compiler::compile(ir, Restrictions::default()).unwrap();
        assert_eq!(c.manifest.objects[0].name, name);
        let id = &c.manifest.objects[0].id;
        let skipped = workflow_smv::smv::atom("skipped");
        let success = workflow_smv::smv::atom("success");
        assert_eq!(
            !additional_property(
                &f,
                &c,
                &format!("AG !({id} & outcome_j0_s1 = {skipped} & outcome_j0_s2 = {success})")
            ),
            enabled
        );
        if !enabled {
            assert!(additional_property(&f, &c, &format!("AG !{id}")))
        }
    }
}

#[test]
fn composite_refuses_unresolved_inputs_and_visible_ids() {
    let f = Fixture::new();
    let spec = wrapper(&f, WRAPPER);
    for caller in [
        "",
        "        with: {unknown: x, path: x}\n",
        "        with:\n          path: ${{ env.FILE }}\n",
        "        id: outer\n        with: {path: x}\n",
    ] {
        assert!(parse(&f, &spec, caller).is_err());
    }
    for raw in [
        WRAPPER.replace("runner.os == 'Linux'", "always()"),
        WRAPPER.replace("echo data", "echo ${{ inputs.path }}"),
        WRAPPER.replace("inputs.name", "steps.put.outputs.artifact-id"),
    ] {
        assert!(parse(&f, &wrapper(&f, &raw), "        with: {path: x}\n").is_err());
    }
}

#[test]
fn composite_unused_private_ids_do_not_escape_or_change_storage() {
    for inner in [
        "    - shell: bash\n      run: echo x\n",
        STATIC,
        "    - uses: actions/upload-artifact@v4\n      with: {name: parcel, path: file.txt}\n",
        "    - uses: actions/download-artifact@v4\n      with: {name: parcel}\n",
    ] {
        let f = Fixture::new();
        let base = parse(&f, &spec(&f, inner), "").unwrap();
        let with_id = inner.replacen("    - ", "    - id: private_name-0\n      ", 1);
        let named = parse(&f, &spec(&f, &with_id), "").unwrap();
        let step = &named.jobs[0].steps[1];
        assert!(!step.explicit_id);
        assert_ne!(step.id, "private_name-0");
        assert!(step.source.ends_with(".runs.steps[0]"));
        assert_eq!(
            serde_json::to_value(&base.jobs[0].steps[1].operations).unwrap(),
            serde_json::to_value(&step.operations).unwrap()
        );
        let plain = compiler::compile(base, Restrictions::default()).unwrap();
        let tagged = compiler::compile(named, Restrictions::default()).unwrap();
        assert_eq!(plain.smv, tagged.smv);
    }
}

#[test]
fn composite_private_id_observations_are_not_bound_to_the_caller() {
    let f = Fixture::new();
    for value in [
        "${{ steps.inner.outputs.value }}",
        "${{ STEPS['inner'].outcome }}",
        "${{ toJSON(steps) }}",
        "${{ github.action }}",
        "${{ github['action'] }}",
        "$GITHUB_ACTION",
    ] {
        let body = format!(
            "    - id: inner\n      shell: bash\n      run: echo x\n    - shell: bash\n      run: echo {value}\n"
        );
        assert!(parse(&f, &spec(&f, &body), "").is_err(), "{value}");
    }
    for id in ["9bad", "not valid", "bad.id", "-test"] {
        let body = format!("    - id: '{id}'\n      shell: bash\n      run: echo x\n");
        assert!(parse(&f, &spec(&f, &body), "").is_err(), "{id}");
    }
    let body = WRAPPER.replace(
        "    - if: runner.os == 'Windows'",
        "    - id: ignored\n      if: runner.os == 'Windows'",
    );
    assert!(parse(&f, &wrapper(&f, &body), "        with: {path: x}\n").is_ok());
}
