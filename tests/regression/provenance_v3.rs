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
