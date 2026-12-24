use super::*;

fn pipeline(step: &str) -> String {
    format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo test > note.txt\n      - {step}\n"
    )
}

#[test]
fn do_not_assume_background_upload_finishes_before_successor() {
    for input in ["true", "'${{ matrix.bg }}'", "null", "'false'"] {
        let f = Fixture::new();
        let p=f.put("input.yml",&pipeline(&format!(
            "uses: actions/upload-artifact@v4\n        with: {{name: report, path: note.txt}}\n        background: {input}\n      - run: echo done")));
        let msg = parser::parse_workflows(&[p]).err().unwrap();
        assert!(
            msg.contains("unsupported-step-scheduling")
                && msg.contains("jobs.build.steps[1].background"),
            "{msg}"
        );
    }
}

#[test]
fn asynchronous_controls_are_not_empty_steps() {
    for block in [
        "wait: other",
        "wait-all:",
        "cancel: other",
        "parallel: [{run: echo ok}, {run: echo more}]",
        "Background: true\n        run: echo ok",
    ] {
        let f = Fixture::new();
        let p = f.put("flow.yml", &pipeline(block));
        let msg = parser::parse_workflows(&[p]).err().unwrap();
        let key = block.split_once(':').unwrap().0;
        assert!(
            msg.contains("unsupported-step-scheduling") && msg.contains(&format!("steps[1].{key}")),
            "{msg}"
        );
    }
}

#[test]
fn false_background_keeps_the_sequential_model_and_nested_names_are_not_controls() {
    let f = Fixture::new();
    let action = "name: parallel\n        env: {wait: ready, cancel: off}\n        run: echo background parallel";
    let a = f.put("a.yml", &pipeline(action));
    let b = f.put(
        "b.yml",
        &pipeline(&format!("{action}\n        background: false")),
    );
    let render = |p| {
        let ir = parser::parse_workflows(&[p]).unwrap();
        assert!(!ir.diagnostics.iter().any(|d| d.code == "step-key"));
        compiler::compile(ir, Restrictions::default()).unwrap().smv
    };
    assert_eq!(render(a), render(b));
}

#[test]
fn reusable_workflow_cannot_hide_a_background_step() {
    let f = Fixture::new();
    let path = "lab/repo/.github/workflows/build.yml@v1";
    let callee = f.put(
        "build.yml",
        &pipeline("run: echo start\n        background: true")
            .replace("on: push", "on: workflow_call"),
    );
    let caller = f.put(
        "caller.yml",
        &format!("on: push\njobs:\n  call:\n    uses: {path}\n"),
    );
    let sources = std::collections::BTreeMap::from([(path.to_owned(), callee)]);
    let msg = parser::parse_workflows_with_sources(&[caller], Some(32), &sources)
        .err()
        .unwrap();
    assert!(
        msg.contains("unsupported-step-scheduling") && msg.contains("steps[1].background"),
        "{msg}"
    );
}
