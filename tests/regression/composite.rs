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
        "        id: outer\n        with: {path: x}\n      - if: steps.outer.outcome == 'success'\n        run: echo ok\n",
        "        id: outer\n        with: {path: x}\n      - run: echo ${{ steps.outer.outputs.result }}\n",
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

#[test]
fn composite_private_condition_uses_the_local_step_of_each_call() {
    let f = Fixture::new();
    let inner = r#"    - id: Emit
      shell: bash
      run: echo ready > result.txt
    - if: ${{ steps.emit.outcome == 'success' }}
      uses: actions/upload-artifact@v4
      with: {name: bundle, path: result.txt}
"#;
    let cfg = spec(&f, inner);
    let src = f.put(
        "calls.yml",
        r#"on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - id: emit
        if: false
        run: echo outer
      - uses: lab/example@v1
        if: false
      - uses: lab/example@v1
"#,
    );
    let manifest = f.put("calls.json", &cfg.to_string());
    let input =
        parser::parse_workflows_with_actions(&[src], Some(4), &Default::default(), Some(&manifest))
            .unwrap();
    let steps = &input.jobs[0].steps;
    assert!(steps[2].condition.contains("steps.index1.outcome"));
    assert!(steps[4].condition.contains("steps.index3.outcome"));
    assert!(!steps[1].explicit_id && !steps[3].explicit_id);
    let c = compiler::compile(input, Restrictions::default()).unwrap();
    assert_eq!(c.manifest.objects.len(), 2);
    assert!(additional_property(&f, &c, "AG !object_0"));
    assert!(!additional_property(&f, &c, "AG !object_1"));
}

#[test]
fn composite_private_skipped_condition_respects_the_outer_guard() {
    let f = Fixture::new();
    let inner = r#"    - id: first
      if: runner.os == 'Windows'
      shell: bash
      run: echo windows
    - shell: bash
      run: echo ready > result.txt
    - if: steps.first.conclusion == 'skipped'
      uses: actions/upload-artifact@v4
      with: {name: bundle, path: result.txt}
"#;
    let cfg = spec(&f, inner);
    for (caller, expected) in [("", true), ("        if: ${{ false }}\n", false)] {
        let input = parse(&f, &cfg, caller).unwrap();
        let c = compiler::compile(input, Restrictions::default()).unwrap();
        assert_eq!(!additional_property(&f, &c, "AG !object_0"), expected);
        // Even with no file, executing the upload would expose a lost caller guard.
        let skipped = workflow_smv::smv::atom("skipped");
        assert_eq!(
            additional_property(
                &f,
                &c,
                &format!("AG !(pc_j0 = done & outcome_j0_s3 != {skipped})")
            ),
            !expected
        );
    }
}

#[test]
fn composite_cache_hit_condition_matches_direct_steps_on_a_miss() {
    for (test, expected) in [
        ("== 'true'", false),
        ("!= 'true'", true),
        ("== 'false'", false),
        ("== ''", true),
    ] {
        let f = Fixture::new();
        let inner = format!(
            "    - id: cached\n      uses: actions/cache/restore@v4\n      with: {{key: fixed, path: store}}\n    - shell: bash\n      run: echo ready > result.txt\n    - if: steps.cached.outputs.cache-hit {test}\n      uses: actions/upload-artifact@v4\n      with: {{name: bundle, path: result.txt}}\n"
        );
        let input = parse(&f, &spec(&f, &inner), "").unwrap();
        let plain = f.put("plain.yml",&format!("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo before\n{}      - run: echo after\n",inner.lines().map(|l|format!("  {l}\n")).collect::<String>()));
        let opts = Restrictions {
            operation_outcome: Some(true),
            disable_cancel_input: true,
            cache_inventory_complete: true,
            ..Default::default()
        };
        let c = compiler::compile(input, opts.clone()).unwrap();
        let direct = compiler::compile(parser::parse_workflows(&[plain]).unwrap(), opts).unwrap();
        assert_eq!(c.smv, direct.smv, "{test}");
        assert!(
            !c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|r| r.code.contains("expression"))
        );
        assert_eq!(
            !additional_property(&f, &c, "AG !object_0"),
            expected,
            "{test}"
        );
    }
}

#[test]
fn composite_private_condition_rejects_unbound_or_ambiguous_steps() {
    let f = Fixture::new();
    let body = "    - id: first\n      shell: bash\n      run: echo ready\n    - if: steps.first.outcome == 'success'\n      id: second\n      shell: bash\n      run: echo next\n    - id: third\n      shell: bash\n      run: echo done\n";
    for expr in [
        "steps.second.outcome",
        "steps.third.outcome",
        "steps.unknown.outcome",
        "steps.first.outputs.cache-hit",
        "steps.first.outputs.other",
        "steps['first'].outcome",
        "steps[env.Which].outcome",
    ] {
        let src = body.replace("steps.first.outcome", expr);
        assert!(parse(&f, &spec(&f, &src), "").is_err(), "{expr}");
    }
    let cfg = spec(&f, body);
    for caller in [
        "      - id: index1\n        run: echo clash\n",
        "      - id: Index1\n        run: echo clash\n",
        "      - id: ${{ matrix.label }}\n        run: echo unresolved\n",
        "      - if: steps.index1.outcome == 'success'\n        run: echo clash\n",
        "      - if: steps.index2.outcome == 'success'\n        run: echo private_reader\n",
        "      - if: steps['index3'].conclusion == 'success'\n        run: echo private_tail\n",
    ] {
        assert!(parse(&f, &cfg, caller).is_err());
    }
    assert!(parse(&f, &cfg, "      - run: echo ok > index1.txt\n").is_ok());
    let anonymous = body
        .replace("id: first\n      ", "")
        .replace("steps.first", "steps.index0");
    assert!(parse(&f, &spec(&f, &anonymous), "").is_err());
}

#[test]
fn composite_private_condition_keeps_offsets_in_each_matrix_job() {
    let f = Fixture::new();
    let cfg = spec(
        &f,
        r#"    - id: local
      shell: bash
      run: echo ready
    - if: steps.local.outcome == 'success'
      shell: bash
      run: echo checked
"#,
    );
    let caller = f.put(
        "matrix.yml",
        r#"on: push
jobs:
  a:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        build: [alpha, beta]
    steps:
      - uses: lab/example@v1
        if: false
      - uses: lab/example@v1
"#,
    );
    let path = f.put("manifest.json", &cfg.to_string());
    let input =
        parser::parse_workflows_with_actions(&[caller], Some(4), &Default::default(), Some(&path))
            .unwrap();
    assert_eq!(input.jobs.len(), 2);
    for job in &input.jobs {
        assert_eq!(job.steps.len(), 4);
        assert_eq!(job.steps[3].condition, "steps.index2.outcome == 'success'");
    }
    let c = compiler::compile(input, Restrictions::default()).unwrap();
    let ok = workflow_smv::smv::atom("success");
    for (j, other) in [(0, 1), (1, 0)] {
        assert!(!additional_property(
            &f,
            &c,
            &format!("AG !(pc_j{j} = done & pc_j{other} = waiting & outcome_j{j}_s3 = {ok})")
        ));
    }
}

#[test]
fn composite_private_failure_check_preserves_implicit_success() {
    let f = Fixture::new();
    let cfg = spec(
        &f,
        r#"    - id: first
      shell: bash
      run: exit 1
    - if: steps.first.outcome == 'failure'
      shell: bash
      run: echo skipped
"#,
    );
    let c = compiler::compile(parse(&f, &cfg, "").unwrap(), Restrictions::default()).unwrap();
    let failure = workflow_smv::smv::atom("failure");
    let skipped = workflow_smv::smv::atom("skipped");
    assert!(!additional_property(
        &f,
        &c,
        &format!("AG !(pc_j0 = failed & outcome_j0_s1 = {failure} & outcome_j0_s2 = {skipped})")
    ));
    assert!(additional_property(
        &f,
        &c,
        &format!("AG !(pc_j0 = failed & outcome_j0_s1 = {failure} & outcome_j0_s2 != {skipped})")
    ));
}

#[test]
fn composite_cache_hit_can_enable_the_successor() {
    let f = Fixture::new();
    let cfg = spec(
        &f,
        r#"    - shell: bash
      run: echo data > store
    - uses: actions/cache/save@v4
      with: {key: fixed, path: store, version: one}
    - id: restored
      uses: actions/cache/restore@v4
      with: {key: fixed, path: store, version: one}
    - if: steps.restored.outputs.cache-hit == 'true'
      shell: bash
      run: echo exact
"#,
    );
    let opts = Restrictions {
        operation_outcome: Some(true),
        disable_cancel_input: true,
        cache_inventory_complete: true,
        ..Default::default()
    };
    let c = compiler::compile(parse(&f, &cfg, "").unwrap(), opts).unwrap();
    let hit = workflow_smv::smv::atom("true");
    let ok = workflow_smv::smv::atom("success");
    assert!(!additional_property(
        &f,
        &c,
        &format!("AG !(pc_j0 = done & cache_hit_j0_s3 = {hit} & outcome_j0_s4 = {ok})")
    ));
}

const PRIVATE_NAME: &str = r#"    - id: emit
      shell: bash
      run: echo "kind=blue" >> "$GITHUB_OUTPUT"
    - shell: bash
      run: echo ready > note.txt
    - uses: actions/upload-artifact@v4
      with:
        name: SAVE
        path: note.txt
    - uses: actions/download-artifact@v4
      with:
        name: FETCH
        path: inbox
"#;

fn equivalent_transfer(f: &Fixture, body: &str) -> compiler::Compiled {
    let input = parse(f, &spec(f, body), "").unwrap();
    let direct=f.put("direct.yml",&format!(
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo before\n{}      - run: echo after\n",
        body.lines().map(|l|format!("  {l}\n")).collect::<String>()
    ));
    let options = Restrictions {
        operation_outcome: Some(true),
        disable_cancel_input: true,
        require_artifact_selection: true,
        trace_object_receipts: true,
        trace_member_receipts: true,
        ..Default::default()
    };
    let c = compiler::compile(input, options.clone()).unwrap();
    let plain = compiler::compile(parser::parse_workflows(&[direct]).unwrap(), options).unwrap();
    assert_eq!(c.smv, plain.smv, "{body}");
    c
}

#[test]
fn composite_private_name_matches_direct_delivery() {
    let bare = "${{ steps.emit.outputs.kind }}";
    let full = "pkg-${{ steps.emit.outputs.kind }}-out";
    for (save, fetch, expected) in [
        (bare, "blue", true),
        ("blue", bare, true),
        (bare, bare, true),
        (full, "pkg-blue-out", true),
        ("pkg-blue-out", full, true),
        (full, full, true),
        (full, "pkg--out", false),
        ("pkg--out", full, false),
    ] {
        let f = Fixture::new();
        let body = PRIVATE_NAME.replace("SAVE", save).replace("FETCH", fetch);
        let c = equivalent_transfer(&f, &body);
        let receipts = c
            .manifest
            .object_receipts
            .iter()
            .map(|r| r.received.as_str())
            .collect::<Vec<_>>();
        assert!(!receipts.is_empty());
        assert_eq!(
            !additional_property(&f, &c, &format!("AG !({})", receipts.join(" | "))),
            expected,
            "{save} -> {fetch}"
        );
    }
}

#[test]
fn composite_private_name_keeps_call_and_guard_ownership() {
    let f = Fixture::new();
    let body = PRIVATE_NAME
        .replace("SAVE", "${{ steps.EMIT.outputs.kind }}")
        .replace("FETCH", "blue")
        .replace(
            "- uses: actions/upload",
            "- if: steps.emit.outcome == 'success'\n      uses: actions/upload",
        );
    let config = spec(&f, &body);
    let caller = f.put(
        "calls.yml",
        r#"on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - id: emit
        run: echo "kind=outer" >> "$GITHUB_OUTPUT"
      - uses: lab/example@v1
        if: false
      - uses: lab/example@v1
"#,
    );
    let specfile = f.put("calls.json", &config.to_string());
    let input = parser::parse_workflows_with_actions(
        &[caller],
        Some(4),
        &Default::default(),
        Some(&specfile),
    )
    .unwrap();
    let steps = &input.jobs[0].steps;
    for start in [1, 5] {
        assert!(
            steps[start + 2]
                .condition
                .contains(&format!("steps.index{start}.outcome"))
        );
        assert!(
            matches!(&steps[start+2].operations[0],Operation::Upload{name,..} if name.contains(&format!("steps.index{start}.outputs.kind")))
        );
    }
    let c = compiler::compile(input, Restrictions::default()).unwrap();
    assert_eq!(c.manifest.objects.len(), 2);
    assert!(c.manifest.objects.iter().all(|o| o.name == "blue"));
    assert!(additional_property(&f, &c, "AG !object_0"));
    assert!(!additional_property(&f, &c, "AG !object_1"));
}

#[test]
fn composite_private_name_skips_the_unpublished_value() {
    let f = Fixture::new();
    let body = PRIVATE_NAME
        .replace("id: emit", "id: emit\n      if: runner.os == 'Windows'")
        .replace("SAVE", "pkg-${{ steps.emit.outputs.kind }}-out")
        .replace("FETCH", "pkg--out");
    let input = parse(&f, &spec(&f, &body), "").unwrap();
    let c = compiler::compile(
        input,
        Restrictions {
            trace_object_receipts: true,
            ..Default::default()
        },
    )
    .unwrap();
    let [rec] = c.manifest.object_receipts.as_slice() else {
        panic!("one matching delivery")
    };
    assert!(!additional_property(
        &f,
        &c,
        &format!("AG !{}", rec.received)
    ));
    let omitted = c
        .manifest
        .objects
        .iter()
        .find(|o| o.name == "pkg-blue-out")
        .unwrap();
    assert!(additional_property(&f, &c, &format!("AG !{}", omitted.id)));
}

#[test]
fn composite_private_name_refuses_unknown_or_out_of_scope_producers() {
    let f = Fixture::new();
    let body = PRIVATE_NAME
        .replace("FETCH", "blue")
        .replace("SAVE", "${{ steps.emit.outputs.kind }}");
    for rejected in [
        body.replace("steps.emit", "steps.outside"),
        body.replace("steps.emit", "steps['emit']"),
        body.replace("name: ${{", "name: ${{ steps.emit.outputs.kind }}-${{"),
        body.replace("name: ${{", "other: ${{"),
        body.replace("actions/upload-artifact", "lab/third-party"),
        body.replace("id: emit", "id: other").replace(
            "- uses: actions/upload",
            "- id: emit\n      uses: actions/upload",
        ),
        body.replace("id: emit", "id: other").replace(
            "- uses: actions/download",
            "- id: emit\n      uses: actions/download",
        ),
        body.replace("    - shell: bash", "    - id: EMIT\n      shell: bash"),
        body.replace("id: emit", "id: other").replace(
            "- uses: actions/upload",
            "- id: emit\n      uses: lab/another@v1\n    - uses: actions/upload",
        ),
    ] {
        assert!(parse(&f, &spec(&f, &rejected), "").is_err(), "{rejected}");
    }
    let cfg = spec(&f, &body);
    for extra in [
        "      - id: index1\n        run: echo clash\n",
        "      - run: echo ${{ steps.index1.outputs.kind }}\n",
    ] {
        assert!(parse(&f, &cfg, extra).is_err(), "{extra}");
    }
}

#[test]
fn composite_private_paths_keep_the_output_owner_and_destination() {
    let body = r#"    - id: label
      shell: bash
      run: echo "value=blue" >> "$GITHUB_OUTPUT"
    - id: dirs
      shell: bash
      run: |
        mkdir -p store
        echo ready > store/note.txt
        echo "value=old" >> "$GITHUB_OUTPUT"
        echo "value=store" >> "$GITHUB_OUTPUT"
        echo "target=inbox" >> "$GITHUB_OUTPUT"
    - uses: actions/upload-artifact@v4
      with:
        name: ${{ steps.label.outputs.value }}
        path: SAVE/note.txt
    - uses: actions/download-artifact@v4
      with:
        name: blue
        path: FETCH
"#;
    let save = "${{ steps.dirs.outputs.value }}";
    let load = "${{ steps.dirs.outputs.target }}";
    for (src, dst) in [(save, "inbox"), ("store", load), (save, load)] {
        let f = Fixture::new();
        let c = equivalent_transfer(&f, &body.replace("SAVE", src).replace("FETCH", dst));
        assert_eq!(
            c.manifest.objects[0].patterns,
            ["/workspace/store/note.txt"]
        );
        let [rec] = c.manifest.member_receipts.as_slice() else {
            panic!("one file receipt")
        };
        assert_eq!(rec.key.destination, "/workspace/inbox/note.txt");
        assert!(!additional_property(
            &f,
            &c,
            &format!("AG !{}", rec.received)
        ));
    }
    let f = Fixture::new();
    for bad in [
        "${{ steps.unknown.outputs.value }}",
        "${{ steps.dirs.outputs.value }}-${{ steps.label.outputs.value }}",
    ] {
        let invalid = body.replace("SAVE", bad).replace("FETCH", "inbox");
        assert!(parse(&f, &spec(&f, &invalid), "").is_err());
    }
    let parent = body
        .replace("SAVE", save)
        .replace("FETCH", "inbox")
        .replace("value=store", "value=../store");
    let input = parse(&f, &spec(&f, &parent), "").unwrap();
    assert!(input.diagnostics.iter().any(|d| d.code == "workspace-path"));
    assert!(input.jobs[0].steps[3].path_inputs.is_empty());
}

#[test]
fn composite_private_output_delivers_only_the_selected_generation_across_runs() {
    let inner = r#"    - id: emit
      shell: bash
      run: |
        mkdir -p store
        echo note > store/note.txt
        echo "folder=store" >> "$GITHUB_OUTPUT"
        echo "kind=blue" >> "$GITHUB_OUTPUT"
    - uses: actions/upload-artifact@v4
      with:
        name: pkg-${{ steps.emit.outputs.kind }}
        path: DIRECTORY/note.txt
"#;
    for (enabled, name, write, delivered) in [
        (true, "pkg-blue", true, true),
        (true, "pkg-blue", false, true),
        (true, "pkg-", true, false),
        (false, "pkg-blue", true, false),
    ] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", write);
        let directory = if enabled {
            "${{ steps.emit.outputs.folder }}"
        } else {
            "store"
        };
        let cfg = spec(&f, &inner.replace("DIRECTORY", directory));
        let manifest = f.put("composite.json", &cfg.to_string());
        let src = fs::read_to_string(&paths[0]).unwrap();
        let (header, _) = src.split_once("      - run:").unwrap();
        let caller = if enabled { "" } else { "        if: false\n" };
        fs::write(
            &paths[0],
            format!("{header}      - uses: lab/example@v1\n{caller}"),
        )
        .unwrap();
        fs::write(
            &paths[1],
            fs::read_to_string(&paths[1])
                .unwrap()
                .replace("name: result", &format!("name: {name}")),
        )
        .unwrap();
        let model = parser::parse_workflows_with_actions(
            &paths,
            Some(4),
            &Default::default(),
            Some(&manifest),
        )
        .unwrap();
        let mut r = fixed("pull_request");
        r.runs[0].fork = Some(true);
        r.runs[1].event = Some("workflow_run".into());
        r.trace_run_pair = Some([0, 1]);
        r.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Boundary);
        r.disable_cancel_input = true;
        r.require_artifact_selection = true;
        let c = compiler::compile(model, r).unwrap();
        assert_eq!(c.manifest.primary_property, "no_pr_artifact_boundary");
        assert_eq!(
            !additional_property(&f, &c, "AG !pr_object_restored"),
            delivered
        );
        assert_eq!(
            !additional_property(&f, &c, "AG !pr_artifact_boundary"),
            delivered && write
        );
    }
}

#[test]
fn composite_run_does_not_inherit_caller_directories() {
    let f = Fixture::new();
    let body = "    - shell: bash\n      run: echo memo > note.txt\n    - uses: actions/upload-artifact@v4\n      with: {name: memo, path: note.txt}\n";
    let actions = f.put("defs.json", &spec(&f, body).to_string());
    let src = f.put(
        "workflow.yml",
        "on: push
defaults:
  run:
    working-directory: caller
jobs:
  make:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: parent
    steps:
      - run: echo before
      - uses: lab/example@v1
      - run: echo after
",
    );
    let ir =
        parser::parse_workflows_with_actions(&[src], Some(4), &Default::default(), Some(&actions))
            .unwrap();
    let steps = &ir.jobs[0].steps;
    assert_eq!(
        steps[0].working_directory.as_deref(),
        Some("/workspace/parent")
    );
    assert_eq!(steps[1].working_directory, None);
    assert_eq!(steps[2].working_directory, None);
    assert_eq!(
        steps[3].working_directory.as_deref(),
        Some("/workspace/parent")
    );
    let mut r = fixed("push");
    r.runs.truncate(1);
    let c = compiler::compile(ir, r).unwrap();
    assert!(!additional_property(&f, &c, "AG !object_0"));
}

#[test]
fn composite_working_directory_binds_per_call_and_never_to_uses() {
    let f = Fixture::new();
    let body = "inputs:\n  dir:\n    required: true\nruns:\n  using: composite\n  steps:\n    - shell: bash\n      working-directory: ${{ inputs.dir }}\n      run: echo note > note.txt\n";
    let cfg = wrapper(&f, body);
    let x = parse(
        &f,
        &cfg,
        "        with: {dir: left}\n      - uses: lab/example@v1\n        with: {dir: right}\n",
    )
    .unwrap();
    let s = &x.jobs[0].steps;
    assert_eq!(s[1].working_directory.as_deref(), Some("/workspace/left"));
    assert_eq!(s[2].working_directory.as_deref(), Some("/workspace/right"));
    for v in [
        "../outside",
        "/root",
        "tmp:dir",
        "dir/*",
        "${{ env.DIR }}",
        "tmp/../x",
        " ",
    ] {
        assert!(
            parse(&f, &cfg, &format!("        with: {{dir: '{v}'}}\n")).is_err(),
            "{v}"
        );
    }
    let bad = "    - uses: actions/upload-artifact@v4\n      working-directory: tmp\n      with: {name: note, path: note.txt}\n";
    assert!(parse(&f, &spec(&f, bad), "").is_err());
}

fn chained(f: &Fixture, inner: &str, depth: usize, cycle: bool) -> Value {
    let names: Vec<_> = (0..depth)
        .map(|i| {
            if i == 0 {
                "lab/example@v1".to_owned()
            } else {
                format!("lab/wrapper{i}@v1")
            }
        })
        .collect();
    let mut result = json!({});
    for (i, name) in names.iter().enumerate() {
        let child = if let Some(next) = names.get(i + 1) {
            format!("    - uses: {next}\n")
        } else if cycle {
            "    - uses: lab/example@v1\n".into()
        } else {
            inner.into()
        };
        let text =
            format!("name: Test\ndescription: memo\nruns:\n  using: composite\n  steps:\n{child}");
        let path = f.put(&format!("wrapped{i}.yml"), &text);
        result[name] =
            json!({"path":path,"sha256":format!("{:x}",Sha256::digest(text.as_bytes()))});
    }
    result
}

#[test]
fn nested_definitions_preserve_source_and_check_depth_hash_and_cycles() {
    let body = "    - shell: bash\n      run: echo created > note.txt\n    - uses: actions/upload-artifact@v4\n      with: {name: note, path: note.txt}\n";
    let f = Fixture::new();
    for depth in [1, 2, 3, 9] {
        let cfg = chained(&f, body, depth, false);
        let ir = parse(&f, &cfg, "").unwrap();
        let steps = &ir.jobs[0].steps;
        assert_eq!(steps.len(), 4);
        assert_eq!(steps[2].source.matches(" -> lab/").count(), depth);
        assert!(steps[2].source.ends_with(".runs.steps[1]"));
        assert!(steps[3].source.ends_with(".steps[2]"));
        assert!(
            cfg.as_object()
                .unwrap()
                .values()
                .all(|v| steps[2].source.contains(v["sha256"].as_str().unwrap()))
        );
        let mut r = fixed("push");
        r.runs.truncate(1);
        let c = compiler::compile(ir, r).unwrap();
        assert!(!additional_property(&f, &c, "AG !object_0"));
    }
    assert!(
        parse(&f, &chained(&f, body, 10, false), "")
            .unwrap_err()
            .contains("9階層")
    );
    assert!(
        parse(&f, &chained(&f, body, 3, true), "")
            .unwrap_err()
            .contains("循環")
    );
    let mut cfg = chained(&f, body, 2, false);
    cfg["lab/wrapper1@v1"]["sha256"] = json!("0".repeat(64));
    assert!(parse(&f, &cfg, "").unwrap_err().contains("SHA-256"));
    cfg.as_object_mut().unwrap().remove("lab/wrapper1@v1");
    let absent = parse(&f, &cfg, "").unwrap();
    assert!(matches!(
        &absent.jobs[0].steps[1].operations[0],
        Operation::Unsupported { .. }
    ));
}

fn combine(f: &Fixture, outer: &str, inner: &str) -> Value {
    let mut cfg = spec(f, outer);
    let path = f.put("inner.yml", inner);
    cfg["lab/inner@v1"] =
        json!({"path":path,"sha256":format!("{:x}",Sha256::digest(inner.as_bytes()))});
    cfg
}

#[test]
fn nested_outputs_keep_their_owner_even_after_non_unit_expansion() {
    let f = Fixture::new();
    let child = "name: Internal\nruns:\n  using: composite\n  steps:\n    - shell: bash\n      run: echo one\n    - shell: bash\n      run: echo two\n";
    let outer = r#"    - uses: lab/inner@v1
    - id: label
      shell: bash
      run: |
        echo value=note >> "$GITHUB_OUTPUT"
        echo created > note.txt
    - uses: actions/upload-artifact@v4
      if: steps.label.outcome == 'success'
      with:
        name: ${{ steps.label.outputs.value }}
        path: note.txt
"#;
    let cfg = combine(&f, outer, child);
    let ir = parse(&f, &cfg, "      - uses: lab/example@v1\n").unwrap();
    let steps = &ir.jobs[0].steps;
    for s in [4, 8] {
        assert_eq!(steps[s].private_guard_owner, Some(s - 1));
        assert!(
            matches!(&steps[s].operations[0],Operation::Upload{name,..} if name.contains(&format!("steps.index{}.outputs.value",s-1)))
        );
        assert!(steps[s].source.ends_with(".runs.steps[2]"));
    }
    let mut r = fixed("push");
    r.runs.truncate(1);
    let c = compiler::compile(ir, r).unwrap();
    assert_eq!(c.manifest.objects.len(), 2);
    assert!(c.manifest.objects.iter().all(|o| o.name == "note"));
    assert!(!additional_property(
        &f,
        &c,
        "AG !(pc_j0 = failed & object_0 & !object_1)"
    ));
    let cfg = combine(&f, outer, child);
    assert!(parse(&f, &cfg, "      - id: index3\n        run: echo conflict\n").is_err());
}

#[test]
fn nested_wrapper_does_not_expose_inner_termination_as_call_result() {
    let f = Fixture::new();
    let child = "name: Internal\nruns:\n  using: composite\n  steps:\n    - shell: bash\n      run: echo one\n    - shell: bash\n      run: echo two\n";
    for body in [
        "    - id: wrap\n      uses: lab/inner@v1\n    - if: steps.wrap.outcome == 'success'\n      shell: bash\n      run: echo misuse\n",
        "    - shell: bash\n      id: condition\n      run: echo ok\n    - if: steps.condition.conclusion == 'success'\n      uses: lab/inner@v1\n",
    ] {
        assert!(parse(&f, &combine(&f, body, child), "").is_err());
    }
}

fn local_cfg(f: &Fixture, name: &str, assume: bool) -> Value {
    let body = "name: Local\nruns:\n  using: composite\n  steps:\n    - shell: bash\n      run: echo ready > note.txt\n    - uses: actions/upload-artifact@v4\n      with: {name: memo, path: note.txt}\n";
    let path = f.put("snapshot.yml", body);
    let mut v = json!({});
    v[name] = json!({"path":path,"sha256":format!("{:x}",Sha256::digest(body.as_bytes()))});
    if assume {
        v[name]["assume_workspace_snapshot"] = json!(true);
    }
    v
}

#[test]
fn local_definition_is_explicit_and_never_discovered_from_checkout() {
    let f = Fixture::new();
    let caller=f.put("caller.yml","on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: ./.github/actions/store\n      - uses: ./.github/actions/store\n        if: false\n");
    let def = "./.github/actions/store";
    let manifest = f.put("pinned.json", &local_cfg(&f, def, true).to_string());
    let ir = parser::parse_workflows_with_actions(
        std::slice::from_ref(&caller),
        Some(8),
        &Default::default(),
        Some(&manifest),
    )
    .unwrap();
    let diag = ir
        .diagnostics
        .iter()
        .filter(|d| d.code == "composite-workspace-snapshot")
        .count();
    assert_eq!(diag, 2);
    assert!(
        ir.jobs[0].steps[1]
            .source
            .contains("./.github/actions/store#")
    );
    let mut r = fixed("push");
    r.runs.truncate(1);
    let c = compiler::compile(ir, r).unwrap();
    assert_eq!(c.manifest.objects.len(), 2);
    assert!(!additional_property(&f, &c, "AG !object_0"));
    assert!(additional_property(&f, &c, "AG !object_1"));
    let normal = parser::parse_workflows(&[caller]).unwrap();
    assert!(matches!(
        &normal.jobs[0].steps[0].operations[0],
        Operation::Unsupported { .. }
    ));
}

#[test]
fn snapshot_flag_is_specific_to_a_workspace_reference() {
    let f = Fixture::new();
    for id in [
        "lab/example@v1",
        "..",
        "../src",
        "./",
        "./.",
        "./a/../b",
        "./a//b",
        "./a/",
        "./a@ref",
        "./${{ inputs.action }}",
        "./sub\\dir",
    ] {
        let err = parse(&f, &local_cfg(&f, id, true), "").unwrap_err();
        assert!(err.contains("assume_workspace_snapshot"), "{id} {err}");
    }
    let err = parse(&f, &local_cfg(&f, "./pkg", false), "").unwrap_err();
    assert!(err.contains("assume_workspace_snapshot"));
    let mut bad = local_cfg(&f, "./pkg", true);
    bad["./pkg"]["sha256"] = json!("0".repeat(64));
    assert!(parse(&f, &bad, "").unwrap_err().contains("SHA-256"));
}

#[test]
fn inner_tolerance_allows_following_steps_without_inventing_the_missing_upload() {
    for (soft, guard, hit) in [
        (true, "steps.err.outcome == 'failure'", true),
        (true, "steps.err.conclusion == 'success'", true),
        (true, "steps.err.outcome == 'success'", false),
        (true, "steps.err.conclusion == 'failure'", false),
        (false, "steps.err.outcome == 'failure'", false),
    ] {
        let f = Fixture::new();
        let body = format!(
            "    - id: err
      uses: actions/upload-artifact@v4
      continue-on-error: {soft}
      with: {{name: empty, path: missing.txt, if-no-files-found: error}}
    - shell: bash
      run: echo written > note.txt
    - uses: actions/upload-artifact@v4
      if: {guard}
      with: {{name: report, path: note.txt}}
"
        );
        let ir = parse(&f, &spec(&f, &body), "").unwrap();
        assert_eq!(ir.jobs[0].steps[1].continue_on_error, soft);
        let mut r = fixed("push");
        r.runs.truncate(1);
        let c = compiler::compile(ir, r).unwrap();
        let v = workflow_smv::smv::atom;
        let conclusion = if soft { "success" } else { "failure" };
        let end = if soft { "done" } else { "failed" };
        assert!(!additional_property(
            &f,
            &c,
            &format!(
                "AG !(pc_j0 = {end} & outcome_j0_s1 = {} & conclusion_j0_s1 = {})",
                v("failure"),
                v(conclusion)
            )
        ));
        assert!(additional_property(&f, &c, "AG !object_0"));
        assert_eq!(
            !additional_property(&f, &c, "AG !object_1"),
            hit,
            "{soft} {guard}"
        );
    }
}

#[test]
fn only_literal_leaf_tolerance_is_transferred() {
    let f = Fixture::new();
    for flag in ["false", "true"] {
        let inner = format!(
            "    - shell: bash\n      continue-on-error: {flag}\n      run: echo message\n"
        );
        let c = parse(&f, &chained(&f, &inner, 3, false), "").unwrap();
        assert_eq!(c.jobs[0].steps[1].continue_on_error, flag == "true");
    }
    for flag in ["null", "'true'", "${{ github.event.pull_request.draft }}"] {
        let inner = format!(
            "    - shell: bash\n      continue-on-error: {flag}\n      run: echo message\n"
        );
        assert!(parse(&f, &spec(&f, &inner), "").is_err());
    }
    let outer = "    - uses: lab/inner@v1\n      continue-on-error: true\n";
    let child = "name: Inner\nruns:\n  using: composite\n  steps:\n    - shell: bash\n      run: echo done\n";
    assert!(parse(&f, &combine(&f, outer, child), "").is_err());
}

#[test]
fn composite_static_templates_preserve_values_across_fields() {
    let f = Fixture::new();
    let src = WRAPPER
        .replace(
            "ITEM: ${{ inputs.path }}",
            "ITEM: '  a-${{ inputs.path }}  '",
        )
        .replace(
            "name: ${{ inputs.name }}",
            "name: report-${{ INPUTS['NAME'] }}",
        )
        .replace(
            "path: ${{ inputs.path }}",
            "path: ${{ inputs.path }}.${{ inputs['name'] }}",
        );
    let input = parse(
        &f,
        &wrapper(&f, &src),
        "        with: {path: package, name: txt}\n",
    )
    .unwrap();
    assert_eq!(input.jobs[0].steps[2].env["ITEM"], "  a-package  ");
    let result = compiler::compile(input, Restrictions::default()).unwrap();
    assert_eq!(result.manifest.objects[0].name, "report-txt");
    assert_eq!(result.manifest.objects[0].path, "/workspace/package.txt");
    let id = &result.manifest.objects[0].id;
    assert!(!additional_property(&f, &result, &format!("AG !{id}")));
}

#[test]
fn composite_arguments_cannot_rebuild_expressions_or_hide_unresolved_values() {
    let f = Fixture::new();
    for bad in [
        "${{ inputs.name }}{{ env.FILE }}",
        "a-${{ inputs['missing'] }}",
        "a-${{ inputs[env.SELECT] }}",
        "a-${{ inputs.name }}-${{ env.TAG }}",
        "${{ inputs.name }}-${{ inputs.name",
        "${{ toJSON(inputs) }}",
    ] {
        let raw = WRAPPER.replace("${{ inputs.name }}", bad);
        assert!(
            parse(
                &f,
                &wrapper(&f, &raw),
                "        with: {path: x, name: '$'}\n"
            )
            .is_err(),
            "{bad}"
        );
    }
    let raw = WRAPPER.replace("${{ inputs.name }}", "${{ inputs.name }}${{ inputs.name }}");
    assert!(
        parse(
            &f,
            &wrapper(&f, &raw),
            &format!("        with: {{path: x, name: '{}'}}\n", "a".repeat(2049))
        )
        .is_err()
    );
}

#[test]
fn composite_can_ignore_only_an_unobserved_direct_environment_argument() {
    let f = Fixture::new();
    let src = WRAPPER.replace(
        "inputs:\n",
        "inputs:\n  description: {description: text, default: old}\n",
    );
    let call = "        with:\n          path: x\n          description: ${{ env.TEXT }}\n";
    let ir = parse(&f, &wrapper(&f, &src), call).unwrap();
    assert!(
        ir.diagnostics
            .iter()
            .any(|d| d.code == "composite-unused-input")
    );
    for expr in [
        "inputs.Description",
        "inputs['description']",
        "inputs[env.VALUE]",
        "toJSON(inputs)",
        "format('{0}', inputs)",
    ] {
        let raw = src.replace("inputs.name", expr);
        assert!(
            parse(&f, &wrapper(&f, &raw), call)
                .unwrap_err()
                .contains("動的・長大"),
            "{expr}"
        );
    }
    for expr in [
        "fromJSON(env.TEXT)",
        "env.TEXT || 'unused'",
        "env.TEXT }}${{ env.NEXT",
    ] {
        assert!(
            parse(&f, &wrapper(&f, &src), &call.replace("env.TEXT", expr)).is_err(),
            "{expr}"
        );
    }
}

fn matrix_call(
    f: &Fixture,
    rows: &str,
    body: &str,
    extra: &str,
) -> Result<workflow_smv::ir::ModelInput, String> {
    let cfg = wrapper(f, body);
    let path = f.put("matrix-actions.json", &cfg.to_string());
    let src = f.put(
        "matrix-call.yml",
        &format!(
            r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        include: {rows}
    steps:
      - uses: lab/example@v1
        with:
          name: ${{{{ matrix.tag }}}}
          path: ${{{{ matrix.file }}}}
{extra}"#
        ),
    );
    parser::parse_workflows_with_actions(&[src], Some(4), &Default::default(), Some(&path))
}

#[test]
fn matrix_call_uses_the_same_row_for_the_name_file_and_internal_owner() {
    let f = Fixture::new();
    let body = WRAPPER
        .replace("if: runner.os == 'Linux'", "id: producer")
        .replace(
            "id: put",
            "id: put\n      if: steps.producer.outcome == 'success'",
        );
    let input = matrix_call(
        &f,
        "[{tag: report, file: package.txt}, {tag: other, file: absent.txt}]",
        &body,
        "",
    )
    .unwrap();
    assert_eq!(input.jobs.len(), 2);
    for (job, name) in input.jobs.iter().zip(["package.txt", "absent.txt"]) {
        assert_eq!(job.steps[1].env["ITEM"], name);
        assert_eq!(job.steps[2].private_guard_owner, Some(1));
        assert!(job.steps[2].source.ends_with("runs.steps[2]"));
    }
    let c = compiler::compile(input, Restrictions::default()).unwrap();
    let objects = &c.manifest.objects;
    assert_eq!(objects.len(), 2);
    for (item, name) in objects.iter().zip(["report", "other"]) {
        assert_eq!(item.name, name);
        assert_eq!(
            additional_property(&f, &c, &format!("AG !{}", item.id)),
            name == "other"
        );
    }
}

#[test]
fn matrix_call_rejects_missing_ambiguous_or_nonliteral_values() {
    let f = Fixture::new();
    for rows in [
        "[{tag: a, file: ok}, {tag: b}]",
        "[{tag: a, TAG: b, file: ok}]",
        "[{tag: a, file: null}]",
        "[{tag: a, file: {x: y}}]",
        "[{tag: a, file: '${{ env.FILE }}'}]",
        "[{tag: 9007199254740993, file: ok}]",
    ] {
        assert!(matrix_call(&f, rows, WRAPPER, "").is_err(), "{rows}");
    }
    assert!(
        matrix_call(
            &f,
            "[{tag: a, file: ok}]",
            WRAPPER,
            "      - wait-all: true\n"
        )
        .is_err()
    );
}

#[test]
fn matrix_call_converts_booleans_and_small_integers_to_input_text() {
    let f = Fixture::new();
    let input = matrix_call(
        &f,
        "[{tag: false, file: 0}, {tag: 8, file: true}]",
        WRAPPER,
        "",
    )
    .unwrap();
    assert_eq!(input.jobs[0].steps[1].env["ITEM"], "0");
    assert_eq!(input.jobs[1].steps[1].env["ITEM"], "true");
    let c = compiler::compile(input, Restrictions::default()).unwrap();
    assert_eq!(c.manifest.objects[0].name, "false");
    assert_eq!(c.manifest.objects[1].name, "8");
}

#[test]
fn composite_input_conditions_are_strings_and_cannot_override_the_caller() {
    let f = Fixture::new();
    for (test, value, enabled) in [
        ("inputs.name", "false", true),
        ("inputs.name", "0", true),
        ("inputs.name", "", false),
        ("inputs.name == 'yes'", "YES", true),
        ("inputs.name == 'true'", "false", false),
        ("${{ !inputs.name || inputs.name == 'ok' }}", "ok", true),
        ("inputs.name == 'a''b'", "a''b", true),
        ("inputs.name && inputs.name != 'false'", "false", false),
    ] {
        let raw = WRAPPER
            .replace("id: put", &format!("id: put\n      if: {test}"))
            .replace("name: ${{ inputs.name }}", "name: report");
        let spec = wrapper(&f, &raw);
        for active in [false, true] {
            let input = parse(
                &f,
                &spec,
                &format!(
                    "        if: {active}\n        with: {{name: '{value}', path: package.txt}}\n"
                ),
            )
            .unwrap();
            assert_eq!(
                input.jobs[0].steps[3].condition,
                (enabled && active).to_string(),
                "{test}"
            );
        }
    }
}

#[test]
fn composite_input_guard_keeps_an_unknown_operand_unresolved() {
    let f = Fixture::new();
    for test in [
        "inputs.unknown",
        "inputs.name == 'a' || env.TEST",
        "true || inputs.missing",
        "inputs.name && matrix.test",
        "inputs.name == 'x' )",
        "inputs.name && success()",
        "${{ inputs.name }}${{ inputs.path }}",
        "inputs.name == '不明'",
    ] {
        let src = WRAPPER.replace("id: put", &format!("id: put\n      if: {test}"));
        assert!(
            parse(&f, &wrapper(&f, &src), "        with: {path: x}\n").is_err(),
            "{test}"
        );
    }
}

#[test]
fn composite_input_guard_keeps_implicit_success_after_failure() {
    let f = Fixture::new();
    let src=WRAPPER.replace("    - id: put","    - uses: actions/upload-artifact@v4\n      with: {name: missing, path: absent, if-no-files-found: error}\n    - id: put\n      if: inputs.name != ''");
    let ir = parse(
        &f,
        &wrapper(&f, &src),
        "        with: {path: package.txt}\n",
    )
    .unwrap();
    let c = compiler::compile(ir, Restrictions::default()).unwrap();
    let id = &c.manifest.objects[1].id;
    assert!(additional_property(&f, &c, &format!("AG !{id}")));
    let skipped = workflow_smv::smv::atom("skipped");
    assert!(!additional_property(
        &f,
        &c,
        &format!("AG !(pc_j0 = failed & outcome_j0_s4 = {skipped})")
    ));
}

#[test]
fn composite_numeric_inputs_share_the_same_precision_limit() {
    let f = Fixture::new();
    for (literal, allowed) in [
        ("0", true),
        ("true", true),
        ("9007199254740991", true),
        ("9007199254740992", false),
        ("-9007199254740993", false),
        ("'9007199254740993'", true),
        ("1.5", false),
        ("'1.5'", true),
    ] {
        let raw = WRAPPER.replace("default: base", &format!("default: {literal}"));
        let with_default = parse(&f, &wrapper(&f, &raw), "        with: {path: x}\n").is_ok();
        let caller = parse(
            &f,
            &wrapper(&f, WRAPPER),
            &format!("        with: {{name: {literal}, path: x}}\n"),
        )
        .is_ok();
        let matrix =
            matrix_call(&f, &format!("[{{tag: {literal}, file: x}}]"), WRAPPER, "").is_ok();
        assert_eq!([with_default, caller, matrix], [allowed; 3], "{literal}");
    }
}

#[test]
fn composite_keeps_the_matrix_context_distinct_from_named_inputs() {
    let f = Fixture::new();
    let body = WRAPPER
        .replace("name: ${{ inputs.name }}", "name: ${{ matrix.other }}")
        .replace("ITEM: ${{ inputs.path }}", "ITEM: ${{ inputs.name }}");
    let ir = matrix_call(
        &f,
        "[{tag: first, file: a, other: north}, {tag: second, file: b, other: south}]",
        &body,
        "",
    )
    .unwrap();
    for (job, label) in ir.jobs.iter().zip(["first", "second"]) {
        assert_eq!(job.steps[1].env["ITEM"], label);
    }
    let c = compiler::compile(ir, Restrictions::default()).unwrap();
    assert_eq!(c.manifest.objects[0].name, "north");
    assert_eq!(c.manifest.objects[1].name, "south");
}

#[test]
fn unused_outer_label_belongs_to_no_inner_step() {
    let f = Fixture::new();
    let cfg = wrapper(&f, WRAPPER);
    let a = parse(&f, &cfg, "        with: {path: package.txt}\n").unwrap();
    let b = parse(
        &f,
        &cfg,
        "        id: outer\n        with: {path: package.txt}\n",
    )
    .unwrap();
    assert!(b.jobs[0].steps.iter().all(|s| s.id != "outer"));
    assert_eq!(
        b.diagnostics
            .iter()
            .filter(|d| d.code == "composite-unobserved-id")
            .count(),
        1
    );
    let baseline = compiler::compile(a, Restrictions::default()).unwrap();
    let c = compiler::compile(b, Restrictions::default()).unwrap();
    assert_eq!(baseline.smv, c.smv);
}

#[test]
fn observed_or_ambiguous_composite_labels_remain_unsupported() {
    let f = Fixture::new();
    let cfg = wrapper(&f, WRAPPER);
    let call = "        id: outer\n        with: {path: x}\n";
    for tail in [
        "      - run: echo ${{ steps['outer'].conclusion }}\n",
        "      - run: echo ${{ steps[env.KEY].outcome }}\n",
        "      - run: echo ${{ toJSON(steps) }}\n",
        "      - run: echo ${{ toJSON(github) }}\n",
        "      - id: OUTER\n        run: echo ok\n",
        "      - run: echo $GITHUB_ACTION\n",
    ] {
        assert!(parse(&f, &cfg, &format!("{call}{tail}")).is_err(), "{tail}");
    }
    for id in ["index2", "0illegal", "${{ env.KEY }}"] {
        assert!(parse(&f, &cfg, &call.replace("outer", id)).is_err());
    }
    let body = WRAPPER.replace("echo data", "echo $GITHUB_ACTION");
    assert!(parse(&f, &wrapper(&f, &body), call).is_err());
}

#[test]
fn composite_branch_guard_shares_the_fixed_run_ref() {
    let f = Fixture::new();
    let cfg = wrapper(&f, WRAPPER);
    for (expr, branch, can_save) in [
        (
            "github.ref == 'refs/heads/feature/red'",
            Some("Feature/Red"),
            true,
        ),
        ("'refs/heads/feature/red' == github.ref", None, true),
        (
            "github.ref != 'refs/heads/FEATURE/RED'",
            Some("feature/red"),
            false,
        ),
        (
            "github.ref == 'refs/heads/feature/red'",
            Some("main"),
            false,
        ),
    ] {
        let ir = parse(
            &f,
            &cfg,
            &format!("        with: {{path: package.txt}}\n        if: {expr:?}\n"),
        )
        .unwrap();
        let c = compiler::compile(
            ir,
            Restrictions {
                operation_outcome: Some(true),
                disable_cancel_input: true,
                runs: vec![RunRestriction {
                    run: "run0".into(),
                    base_branch: branch.map(String::from),
                    ..Default::default()
                }],
                ..Default::default()
            },
        )
        .unwrap();
        let id = &c.manifest.objects[0].id;
        assert_eq!(
            !additional_property(&f, &c, &format!("AG !{id}")),
            can_save,
            "{expr}"
        );
        let success = workflow_smv::smv::atom("success");
        assert!(additional_property(
            &f,
            &c,
            &format!("AG !(pc_j0 = done & ((outcome_j0_s2 = {success}) xor {id}))")
        ));
    }
}

#[test]
fn composite_branch_guard_rejects_other_ref_forms() {
    let f = Fixture::new();
    let cfg = wrapper(&f, WRAPPER);
    for expr in [
        "github.ref == 'refs/pull/1/merge'",
        "github.ref == 'refs/tags/v1'",
        "github.ref == 'refs/heads/foo..bar'",
        "github.ref == 'refs/heads/a*'",
        "github.ref == env.BRANCH",
        "github.ref == 'refs/heads/main' || always()",
    ] {
        assert!(
            parse(
                &f,
                &cfg,
                &format!("        with: {{path: x}}\n        if: {expr:?}\n")
            )
            .is_err(),
            "{expr}"
        );
    }
}
