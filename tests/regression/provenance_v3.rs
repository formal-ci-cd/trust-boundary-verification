use super::*;
use workflow_smv::{expansion, shell, smv::atom};

fn parse_single(f: &Fixture, text: &str) -> compiler::Compiled {
    let p = f.put("single.yml", text);
    compiler::compile(
        parser::parse_workflows(&[p]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            trace_uses: true,
            ..Default::default()
        },
    )
    .unwrap()
}

#[test]
fn reusable_workflow_array_requires_the_exact_trigger() {
    for (events, ok) in [
        ("[push, workflow_call]", true),
        ("[push, workflow_call_other]", false),
        ("[workflow_call, {push: {}}]", false),
    ] {
        let f = Fixture::new();
        f.put("sub.yml",&format!("on: {events}\njobs:\n  child:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo done\n"));
        let p = f.put(
            "call.yml",
            "on: push\njobs:\n  parent:\n    uses: ./.github/workflows/sub.yml\n",
        );
        let model = parser::parse_workflows(&[p]);
        assert_eq!(model.is_ok(), ok);
        if ok {
            let c = compiler::compile(model.unwrap(), Default::default()).unwrap();
            let j = c
                .manifest
                .ir
                .jobs
                .iter()
                .position(|job| job.id == "parent__child")
                .unwrap();
            assert!(additional_property(
                &f,
                &c,
                &format!(
                    "EF (pc_j{j} = done & outcome_j{j}_s0 = {})",
                    atom("success")
                )
            ));
        }
    }
}

#[test]
fn indexed_matrix_candidates_preserve_correlations_and_types() {
    let data = serde_json::json!({"pair":[["aa",false],["bb","false"]],"os":["x","y"]});
    let rows = expansion::matrix(&data).unwrap();
    assert_eq!(rows.len(), 4);
    for r in rows {
        assert_eq!(r["pair[1]"].falsy, r["pair[0]"] == "aa");
    }
    for bad in [
        serde_json::json!({"x":[[]]}),
        serde_json::json!({"x":[[[1]]]}),
        serde_json::json!({"x[0]":["shadow"],"x":[[1]]}),
    ] {
        assert!(expansion::matrix(&bad).is_err());
    }
    let f = Fixture::new();
    let c = parse_single(
        &f,
        r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        pair: [[aa, xx], [bb, yy]]
    steps:
      - run: echo ok > p
      - uses: actions/upload-artifact@v4
        with:
          name: item-${{ matrix.pair[0] }}-${{ matrix.pair[1] }}
          path: p
"#,
    );
    let mut names: Vec<_> = c.manifest.objects.iter().map(|x| x.name.as_str()).collect();
    names.sort_unstable();
    assert_eq!(names, ["item-aa-xx", "item-bb-yy"]);
    assert!(additional_property(&f, &c, "EF (object_0 & object_1)"));
}

#[test]
fn temporary_env_and_command_are_never_silent_local_assignments() {
    for script in [
        "X=tmp worker",
        "X=$PWD worker -c text",
        "X=abc&&other",
        "X='a b' worker",
        "X=\"${{ env.V }}\" worker",
    ] {
        assert!(
            shell::parse_with(script, shell::FailFast::Enabled).is_err(),
            "{script}"
        );
    }
    for script in ["X='a b'", "X=\"a b\"", "X=\nY=a", "X=\"${{ env.V }}\""] {
        assert!(
            shell::parse_with(script, shell::FailFast::Enabled).is_ok(),
            "{script}"
        );
    }
}

#[test]
fn mixed_template_observes_the_actual_newline_and_quoted_end() {
    let f = Fixture::new();
    let c = parse_single(
        &f,
        r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    env:
      WORD: hello
    steps:
      - run: |
          echo "hello-}}-ok" > expected
          x="ok"
          echo "${{ env.WORD }}-${{ '}}' }}-$x" > observed
          cat observed
"#,
    );
    let site = c
        .manifest
        .use_sites
        .iter()
        .find(|x| x.kind == "file-read")
        .unwrap();
    let flag = site.content_flag.as_ref().unwrap();
    let read = site.content_value.as_ref().unwrap();
    let target = atom("hello-}}-ok\n");
    assert!(additional_property(
        &f,
        &c,
        &format!("EF ({flag} & {read} = {target})")
    ));
    assert!(additional_property(
        &f,
        &c,
        &format!("AG ({flag} -> {read} = {target})")
    ));
}

#[test]
fn image_is_one_external_value_per_job_unless_overridden() {
    for (setting, count) in [("", 1), ("    env: { ImageVersion: pinned }\n", 0)] {
        let f = Fixture::new();
        let c = parse_single(
            &f,
            &format!(
                "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n{setting}    steps:\n      - run: |\n          x=$ImageVersion\n          y=$ImageVersion\n          if [ \"$x\" = \"$y\" ]; then\n            echo ok > record\n          fi\n          cat record\n"
            ),
        );
        let vars: Vec<_> = c
            .manifest
            .external_conditions
            .iter()
            .filter(|x| x.name == "ImageVersion")
            .collect();
        assert_eq!(vars.len(), count);
        assert!(vars.iter().all(|x| !x.complete));
        assert_eq!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .filter(|x| x.code == "runner-image-value")
                .count(),
            count
        );
        assert!(additional_property(
            &f,
            &c,
            &format!("EF (outcome_j0_s0 = {})", atom("success"))
        ));
    }
}

#[test]
fn unknown_external_call_is_explicit_and_control_only() {
    for skip in [false, true] {
        let f = Fixture::new();
        let input=f.put("in.yml",&format!("on: push\njobs:\n  a:\n    if: {}\n    uses: sample/project/.github/workflows/called.yml@main\n  b:\n    needs: a\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo done\n",!skip));
        assert!(parser::parse_workflows(&[&input]).is_err());
        let m = parser::parse_workflows_with_call_policy(
            &[&input],
            Some(32),
            &Default::default(),
            None,
            true,
        )
        .unwrap();
        let c = compiler::compile(
            m,
            Restrictions {
                operation_outcome: Some(true),
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(c.manifest.analysis_mode, "external-call-control-only");
        assert_eq!(c.manifest.verdict, "unknown-coverage");
        assert_eq!(c.manifest.properties.len(), 3);
        assert!(
            c.manifest
                .properties
                .contains_key(&c.manifest.primary_property)
        );
        assert!(
            c.manifest
                .properties
                .keys()
                .all(|k| k.starts_with("no_call_") || k == "no_external_call_completion")
        );
        assert!(c.manifest.objects.is_empty());
        assert_eq!(
            additional_property(&f, &c, "AG !(pc_j0 = done & pc_j1 = done)"),
            skip
        );
        assert_eq!(
            additional_property(&f, &c, "AG !(pc_j0 = failed & pc_j1 = skipped)"),
            skip
        );
        assert!(additional_property(
            &f,
            &c,
            "AG !(pc_j0 = failed & pc_j1 = done)"
        ));
        assert_eq!(
            additional_property(&f, &c, "AG !(pc_j0 = skipped & pc_j1 = skipped)"),
            !skip
        );
    }
}

#[test]
fn control_only_never_supersedes_source_files_or_invalid_calls() {
    let f = Fixture::new();
    let real = "sample/repo/.github/workflows/a.yml@v1";
    let supplied=f.put("a.yml","on: [workflow_call]\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n");
    let policy = |path: &PathBuf, src| {
        parser::parse_workflows_with_call_policy(&[path], Some(32), &src, None, true)
    };
    let p = f.put(
        "root.yml",
        &format!("on: push\njobs:\n  a:\n    uses: {real}\n"),
    );
    let m = policy(
        &p,
        std::collections::BTreeMap::from([(real.into(), supplied)]),
    )
    .unwrap();
    assert_eq!(m.jobs.len(), 3);
    assert!(m.jobs.iter().all(|j| j.unresolved_call.is_none()));
    let malformed = f.put("bad.yml", "on: push\n");
    assert!(
        policy(
            &p,
            std::collections::BTreeMap::from([(real.into(), malformed)])
        )
        .is_err()
    );
    for (i, key) in [
        "./.github/workflows/missing.yml",
        "sample/repo/.github/workflows/a.yml",
        "sample/repo/.github/workflows/a.yml@${{ inputs.ref }}",
    ]
    .iter()
    .enumerate()
    {
        let p = f.put(
            &format!("case{i}.yml"),
            &format!("on: push\njobs:\n  a:\n    uses: {key}\n"),
        );
        assert!(policy(&p, Default::default()).is_err());
    }
}

#[test]
fn nested_control_does_not_insert_a_missing_steps_property() {
    for extra in ["", "    steps: []\n", "    runs-on: ubuntu-latest\n"] {
        let f = Fixture::new();
        f.put("callee.yml",&format!("on: workflow_call\njobs:\n  nested:\n{extra}    uses: sample/project/.github/workflows/job.yml@ref\n"));
        let root = f.put(
            "root.yml",
            "on: push\njobs:\n  call:\n    uses: ./.github/workflows/callee.yml\n",
        );
        let model = parser::parse_workflows_with_call_policy(
            &[root],
            Some(32),
            &Default::default(),
            None,
            true,
        );
        assert_eq!(model.is_ok(), extra.is_empty());
        if let Ok(m) = model {
            assert_eq!(
                m.jobs
                    .iter()
                    .filter(|j| j.unresolved_call.is_some())
                    .count(),
                1
            );
            let c = compiler::compile(m, Default::default()).unwrap();
            assert_eq!(c.manifest.analysis_mode, "external-call-control-only");
            assert_eq!(c.manifest.properties.len(), 3);
            assert!(
                c.manifest
                    .properties
                    .contains_key(&c.manifest.primary_property)
            );
        }
    }
}

#[test]
fn control_only_summary_has_no_duplicate_queries() {
    let f = Fixture::new();
    let p=f.put("calls.yml","on: push\njobs:\n  first:\n    uses: sample/repo/.github/workflows/a.yml@main\n  other:\n    uses: sample/repo/.github/workflows/b.yml@main\n");
    let m =
        parser::parse_workflows_with_call_policy(&[p], Some(32), &Default::default(), None, true)
            .unwrap();
    let c = compiler::compile(m, Default::default()).unwrap();
    assert_eq!(c.manifest.primary_property, "no_external_call_completion");
    assert_eq!(c.manifest.properties.len(), 7);
    assert_eq!(
        c.manifest
            .properties
            .values()
            .collect::<std::collections::BTreeSet<_>>()
            .len(),
        7
    );
    assert!(!additional_property(
        &f,
        &c,
        &c.manifest.properties[&c.manifest.primary_property]
    ));
}

#[test]
fn conflicting_cache_priority_encodings_are_not_combined() {
    let f = Fixture::new();
    let p = f.put(
        "root.yml",
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo local\n",
    );
    let m = parser::parse_workflows(&[p]).unwrap();
    let r = Restrictions {
        compact_cache_priority: true,
        constrain_cache_priority: true,
        ..Default::default()
    };
    let error = compiler::compile(m, r).err().unwrap();
    assert!(error.contains("最大時刻"));
}

#[test]
fn generated_matrix_tuple_identity_survives_axis_order_and_literal_types() {
    for n in 1..=5 {
        for width in 1..=4 {
            let names = (0..width).map(|i| format!("os{i}")).collect::<Vec<_>>();
            let mut pairs = (0..n)
                .map(|i| {
                    if i % 2 == 0 {
                        serde_json::json!([format!("x{i}"), false])
                    } else {
                        serde_json::json!([format!("x{i}"), "false"])
                    }
                })
                .collect::<Vec<_>>();
            for _ in 0..2 {
                let data = serde_json::json!({"pair":pairs,"os":names});
                let rows = expansion::matrix(&data).unwrap();
                assert_eq!(rows.len(), n * width);
                for pair in &pairs {
                    let id = pair[0].as_str().unwrap();
                    let filtered = rows
                        .iter()
                        .filter(|r| r["pair[0]"] == id)
                        .collect::<Vec<_>>();
                    assert_eq!(filtered.len(), width);
                    assert!(
                        filtered
                            .iter()
                            .all(|r| r["pair[1]"].falsy == pair[1].is_boolean())
                    );
                }
                pairs.reverse();
            }
        }
    }
    for name in ["X", "a_2", "_tmp"] {
        for rhs in ["'a b'", "test", "$PWD"] {
            assert!(
                shell::parse_with(&format!("{name}={rhs} worker"), shell::FailFast::Enabled)
                    .is_err()
            );
        }
    }
}
