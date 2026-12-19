use super::*;

#[test]
fn double_quoted_env_and_output_are_in_domain_without_a_literal_consumer() {
    use workflow_smv::smv::atom;
    let f = Fixture::new();
    let source = f.put(
        "quoted.yml",
        r#"on: push
jobs:
  pack:
    runs-on: ubuntu-latest
    steps:
      - id: define
        run: |
          echo "ITEM=packages/entry.txt" >> "$GITHUB_ENV"
          echo "label=release data" >> "$GITHUB_OUTPUT"
      - run: echo ready
"#,
    );
    let (c, _) = f.check(&[source], Restrictions::default());
    let values = format!(
        "env_j0_{} = {} & output_j0_s0_{} = {}",
        atom("ITEM"),
        atom("packages/entry.txt"),
        atom("label"),
        atom("release data")
    );
    let after = format!("pc_j0 = s1 & outcome_j0_s0 = {}", atom("success"));
    assert!(!additional_property(&f, &c, &format!("AG !({after})")));
    assert!(additional_property(
        &f,
        &c,
        &format!("AG (({after}) -> ({values}))")
    ));
}

#[test]
fn literal_job_output_flows_into_a_step_output_without_changing_its_value() {
    for value in ["release data", "true", "steps.missing.outputs.value"] {
        let f = Fixture::new();
        let source=f.put("output.yml",&format!("on: push\njobs:\n  source:\n    runs-on: ubuntu-latest\n    outputs:\n      payload: '{value}'\n    steps:\n      - run: echo ready\n  use:\n    needs: source\n    runs-on: ubuntu-latest\n    steps:\n      - id: copy\n        env:\n          PAYLOAD: ${{{{ needs.source.outputs.payload }}}}\n        run: echo \"value=$PAYLOAD\" >> \"$GITHUB_OUTPUT\"\n      - if: steps.copy.outputs.value == '{value}'\n        run: echo matched\n"));
        let (c, _) = f.check(
            &[source],
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        );
        let use_job = c
            .manifest
            .ir
            .jobs
            .iter()
            .position(|j| j.id == "use")
            .unwrap();
        assert!(!additional_property(
            &f,
            &c,
            &format!(
                "AG !(outcome_j{use_job}_s1 = {})",
                workflow_smv::smv::atom("success")
            )
        ));
        assert!(
            !c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "expression")
        );
    }
}

#[test]
fn skipped_jobs_do_not_publish_declared_literal_outputs() {
    for state in ["success", "skipped", "failed"] {
        let f = Fixture::new();
        let source=f.put("lifecycle.yml",&format!("on: push\njobs:\n  source:\n    if: {}\n    runs-on: ubuntu-latest\n    outputs:\n      payload: ready\n    steps:\n      - run: {}\n  use:\n    if: always()\n    needs: source\n    runs-on: ubuntu-latest\n    steps:\n      - if: needs.source.outputs.payload == 'ready'\n        run: echo present\n      - if: needs.source.outputs.payload == ''\n        run: echo absent\n",state!="skipped",if state=="failed" {"exit 1"} else {"echo ready"}));
        let (c, _) = f.check(
            &[source],
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        );
        let j = c
            .manifest
            .ir
            .jobs
            .iter()
            .position(|j| j.id == "use")
            .unwrap();
        let owner = c
            .manifest
            .ir
            .jobs
            .iter()
            .position(|j| j.id == "source")
            .unwrap();
        let terminal = match state {
            "success" => "done",
            "skipped" => "skipped",
            _ => "failed",
        };
        assert!(!additional_property(
            &f,
            &c,
            &format!("AG !(pc_j{owner} = {terminal})")
        ));
        for (step, present) in [(0, state != "skipped"), (1, state == "skipped")] {
            assert_eq!(
                additional_property(
                    &f,
                    &c,
                    &format!(
                        "AG !(pc_j{owner} = {terminal} & outcome_j{j}_s{step} = {})",
                        workflow_smv::smv::atom("success")
                    )
                ),
                !present,
                "{state}/{step}"
            );
        }
        assert!(additional_property(
            &f,
            &c,
            &format!(
                "AG !(pc_j{owner} = cancelled & !literal_output_started_j{owner} & outcome_j{j}_s0 = {})",
                workflow_smv::smv::atom("success")
            )
        ));
    }
}

#[test]
fn literal_json_job_outputs_expand_only_after_the_producer_runs() {
    for wrapped in [false, true] {
        for enabled in [false, true] {
            let f = Fixture::new();
            let json = r#"{"include":[{"platform":"linux"},{"platform":"windows"}]}"#;
            let literal = if wrapped {
                format!("${{{{ '{json}' }}}}")
            } else {
                json.into()
            };
            let source=f.put("matrix.yml",&format!("on: push\njobs:\n  source:\n    if: {enabled}\n    runs-on: ubuntu-latest\n    outputs:\n      matrix: >-\n        {literal}\n    steps:\n      - run: echo ready\n  build:\n    if: always()\n    needs: source\n    strategy:\n      matrix: ${{{{ fromJSON(needs.source.outputs.matrix) }}}}\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo selected\n"));
            let (c, _) = f.check(
                &[source],
                Restrictions {
                    operation_outcome: Some(true),
                    ..Default::default()
                },
            );
            let builds: Vec<_> = c
                .manifest
                .ir
                .jobs
                .iter()
                .enumerate()
                .filter(|(_, j)| j.original_id == "build")
                .collect();
            assert_eq!(builds.len(), 2);
            for (j, _) in builds {
                assert_eq!(
                    additional_property(
                        &f,
                        &c,
                        &format!(
                            "AG !(outcome_j{j}_s0 = {})",
                            workflow_smv::smv::atom("success")
                        )
                    ),
                    !enabled
                );
            }
            // skipped時のfromJSON失敗全体は再現せず，既存のruntime-matrix診断を保持する．
            assert!(
                c.manifest
                    .ir
                    .diagnostics
                    .iter()
                    .any(|d| d.code == "runtime-matrix")
            );
        }
    }
}

#[test]
fn reference_looking_literal_output_does_not_inherit_artifact_provenance() {
    let f = Fixture::new();
    let producer=f.put("producer.yml","name: Producer\non: pull_request\npermissions:\n  contents: read\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo data > result.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: result.txt\n");
    let consumer = f.put(
        "consumer.yml",
        r#"name: Consumer
on:
  workflow_run:
    workflows: [Producer]
    types: [completed]
permissions:
  contents: read
  actions: read
jobs:
  ingest:
    runs-on: ubuntu-latest
    outputs:
      text: steps.capture.outputs.value
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: result
          path: payload
          run-id: ${{ github.event.workflow_run.id }}
          github-token: ${{ github.token }}
      - id: capture
        run: |
          value=$(cat payload/result.txt)
          echo "value=$value" >> "$GITHUB_OUTPUT"
      - run: cat payload/result.txt
  publish:
    needs: ingest
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - env:
          VALUE: ${{ needs.ingest.outputs.text }}
        run: echo "$VALUE"
"#,
    );
    let mut restrictions = fixed("pull_request");
    restrictions.runs[0].fork = Some(true);
    let (_, r) = f.check(&[producer, consumer], restrictions);
    assert!(!property(&r, "untrusted_use"));
    assert!(property(&r, "privileged_untrusted_use"));
}

#[test]
fn needed_literal_json_fragments_bind_reusable_matrix_without_losing_the_dependency() {
    let f = Fixture::new();
    f.put(
        "called.yml",
        r#"on:
  workflow_call:
    inputs:
      versions:
        type: string
        required: true
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        version: ${{ fromJSON(inputs.versions) }}
    steps:
      - run: echo selected
"#,
    );
    let caller = f.put(
        "caller.yml",
        r#"on: push
jobs:
  params:
    runs-on: ubuntu-latest
    outputs:
      first: '{"id":"first"}'
      second: '{"id":"second"}'
    steps:
      - run: echo ready
  invoke:
    needs: params
    uses: ./.github/workflows/called.yml
    with:
      versions: >-
        [${{ needs.params.outputs.first }},${{ needs.params.outputs.second }}]
"#,
    );
    let (c, _) = f.check(
        &[caller],
        Restrictions {
            operation_outcome: Some(true),
            ..Default::default()
        },
    );
    let params = c
        .manifest
        .ir
        .jobs
        .iter()
        .position(|j| j.id == "params")
        .unwrap();
    let mut names = std::collections::BTreeSet::new();
    for (j, job) in c
        .manifest
        .ir
        .jobs
        .iter()
        .enumerate()
        .filter(|(_, j)| j.original_id == "invoke__build")
    {
        names.insert(job.matrix["version.id"].clone());
        let success = format!("outcome_j{j}_s0 = {}", workflow_smv::smv::atom("success"));
        assert!(!additional_property(&f, &c, &format!("AG !({success})")));
        assert!(additional_property(
            &f,
            &c,
            &format!("AG !(pc_j{params} != done & {success})")
        ));
    }
    assert_eq!(
        names,
        std::collections::BTreeSet::from(["first".into(), "second".into()])
    );
}

#[test]
fn constant_input_folding_requires_a_scalar_producer_and_success_dependency() {
    for mode in [
        "always",
        "missing-needs",
        "producer-matrix",
        "unknown-fragment",
    ] {
        let f = Fixture::new();
        f.put("called.yml","on:\n  workflow_call:\n    inputs:\n      versions:\n        type: string\n        required: true\njobs:\n  build:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        version: ${{ fromJSON(inputs.versions) }}\n    steps:\n      - run: echo selected\n");
        let source=f.put("caller.yml",&format!("on: push\njobs:\n  params:\n    runs-on: ubuntu-latest\n{}    outputs:\n      value: '[1,2]'\n    steps:\n      - run: echo ready\n  invoke:\n{}    uses: ./.github/workflows/called.yml\n    with:\n      versions: {}\n",
            if mode=="producer-matrix" {"    strategy:\n      matrix:\n        variant: [a,b]\n"} else {""},
            if mode=="always" {"    needs: params\n    if: always()\n"} else if mode=="missing-needs" {""} else {"    needs: params\n"},
            if mode=="unknown-fragment" {"'[${{ needs.params.outputs.value }},${{ vars.UNKNOWN }}]'"} else {"${{ needs.params.outputs.value }}"}));
        assert!(
            parser::parse_workflows(&[source]).is_err(),
            "{mode}: 未確定値を定数で埋めない"
        );
    }
}
fn environment_path_model(
    write: &str,
    flags: &str,
    action: &str,
    overrides: &str,
) -> compiler::Compiled {
    let f = Fixture::new();
    let y = format!(
        r#"on: push
jobs:
  pack:
    runs-on: ubuntu-latest
    steps:
      - run: echo "sample" > trace.txt
      - run: {write}
{flags}      - uses: actions/{action}@v4
{overrides}        with:
          path: ${{{{ env.ITEM }}}}
          {selector}
"#,
        selector = if action.starts_with("cache") {
            "key: pack"
        } else {
            "name: pack"
        }
    );
    let p = f.put("path.yml", &y);
    compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions::default(),
    )
    .unwrap()
}

#[test]
fn adjacent_environment_path_is_resolved_for_artifacts_and_cache() {
    for action in [
        "upload-artifact",
        "cache/save",
        "download-artifact",
        "cache/restore",
    ] {
        let model =
            environment_path_model(r#"echo "ITEM=trace.txt" >> "$GITHUB_ENV""#, "", action, "");
        assert!(
            !model
                .manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "workspace-path"),
            "{action}"
        );
        let op = &model.manifest.ir.jobs[0].steps[2].operations[0];
        match op {
            workflow_smv::ir::Operation::Upload { paths, .. } => {
                assert_eq!(paths, &["/workspace/trace.txt"])
            }
            workflow_smv::ir::Operation::Download { path, .. }
            | workflow_smv::ir::Operation::Cache { path, .. } => {
                assert_eq!(path, "/workspace/trace.txt")
            }
            _ => panic!("{action}: {op:?}"),
        }
    }
}

#[test]
fn intervening_echo_keeps_the_environment_path_and_its_runtime_guard() {
    // 第47回で，値を上書きしない閉じたstepを越えた参照に対応した．
    let model = environment_path_model(
        r#"echo "ITEM=trace.txt" >> "$GITHUB_ENV""#,
        "      - run: echo gap\n",
        "upload-artifact",
        "",
    );
    assert_eq!(model.manifest.objects[0].path, "/workspace/trace.txt");
    let args = &model.manifest.ir.jobs[0].steps[3].path_inputs;
    assert_eq!(args.len(), 1);
    assert!(
        matches!(&args[0].source,workflow_smv::ir::PathSource::Environment{step:1,key} if key=="ITEM")
    );
    assert!(model.smv.contains("path_ready_j0_s3"));
}

#[test]
fn uncertain_environment_paths_are_not_promoted_to_literals() {
    let literal = r#"echo "ITEM=trace.txt" >> "$GITHUB_ENV""#;
    for (write, flags, overrides) in [
        (literal, "        if: false\n", ""),
        (literal, "        continue-on-error: true\n", ""),
        (literal, "", "        if: always()\n"),
        (literal, "      - run: make\n", ""),
        (
            r#"echo "ITEM=$NAME" >> "$GITHUB_ENV""#,
            "        env:\n          NAME: trace.txt\n",
            "",
        ),
        (r#"echo "ITEM=../trace.txt" >> "$GITHUB_ENV""#, "", ""),
        (r#"echo "ITEM=trace.txt" >> "$GITHUB_OUTPUT""#, "", ""),
    ] {
        let model = environment_path_model(write, flags, "upload-artifact", overrides);
        assert!(
            model
                .manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "workspace-path"),
            "{write} {flags} {overrides}"
        );
        assert!(model.manifest.objects.is_empty());
    }
    let model = environment_path_model(
        literal,
        "",
        "upload-artifact",
        "        env:\n          ITEM: override.txt\n",
    );
    assert_eq!(model.manifest.objects[0].path, "/workspace/override.txt");
}
