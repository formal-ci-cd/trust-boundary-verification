use super::*;

fn compile_alias(name: &str, reference: &str, key: &str) -> (Fixture, compiler::Compiled) {
    let f = Fixture::new();
    let source = f.put(
        "status.yml",
        &format!(
            r#"on: push
jobs:
  save:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/upload-artifact@v4
        with: {{name: missing, path: none, if-no-files-found: error}}
        continue-on-error: true
      - id: {name}
        run: echo 'label=checked' >> "$GITHUB_OUTPUT"
      - if: steps.{reference}.{key}
        run: echo ok > check.txt
      - uses: actions/upload-artifact@v4
        with:
          name: ${{{{ steps.{reference}.outputs.label }}}}
          path: check.txt
"#
        ),
    );
    let mut opts = fixed("push");
    opts.runs.truncate(1);
    opts.disable_cancel_input = true;
    let c = compiler::compile(parser::parse_workflows(&[source]).unwrap(), opts).unwrap();
    (f, c)
}

#[test]
fn explicit_id_wins_over_anonymous_name_for_outcome_outputs_and_selector() {
    for (name, reference) in [
        ("marker", "marker"),
        ("index0", "index0"),
        ("INDEX0", "index0"),
    ] {
        for guard in ["outcome == 'success'", "outputs.label == 'checked'"] {
            let (f, c) = compile_alias(name, reference, guard);
            assert!(
                !c.manifest
                    .ir
                    .diagnostics
                    .iter()
                    .any(|d| d.code == "expression")
            );
            let obj = c
                .manifest
                .objects
                .iter()
                .find(|o| o.name == "checked")
                .unwrap();
            assert!(
                additional_property(&f, &c, &format!("EF {}", obj.id)),
                "{name}, {guard}"
            );
        }
    }
}

#[test]
fn unbound_or_ambiguous_steps_are_not_the_first_position() {
    for second in ["other", "INDEX0"] {
        let f = Fixture::new();
        let id = if second == "other" {
            String::new()
        } else {
            "        id: index0\n".into()
        };
        let p=f.put("unknown.yml",&format!("on: push\njobs:\n  demo:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo x\n{id}      - run: echo y\n        id: {second}\n      - if: steps.index0.outcome == 'failure'\n        run: echo ok\n"));
        let c = compiler::compile(
            parser::parse_workflows(&[p]).unwrap(),
            Restrictions::default(),
        )
        .unwrap();
        let ds = &c.manifest.ir.diagnostics;
        assert_eq!(
            ds.iter().any(|d| d.code == "duplicate-step-id"),
            second == "INDEX0"
        );
        assert!(ds.iter().any(|d| d.code == "expression"));
    }
}
