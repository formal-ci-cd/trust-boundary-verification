use super::*;
use workflow_smv::ir::Operation;

#[test]
fn root_bindings_are_scoped_to_official_paths() {
    for (scope, env, expected) in [
        (
            "env:\n  BASE: ${{ github.workspace }}/out\n",
            "",
            Some("/workspace/out/x"),
        ),
        ("env:\n  BASE: ${{ runner.temp }}/out\n", "", None),
        (
            "",
            "        env:\n          BASE: ${{ runner.temp }}/out\n",
            Some("/tmp/runner/out/x"),
        ),
        (
            "env:\n  BASE: ${{ github.workspace }}/${{ inputs.other }}\n",
            "",
            None,
        ),
        (
            "env:\n  BASE: ${{ github.workspace }}/out\n",
            "        env:\n          BASE: ${{ github.workspace }}/step\n",
            Some("/workspace/step/x"),
        ),
    ] {
        let t = Fixture::new();
        let yaml = format!(
            "on: push\n{scope}jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/save@v4\n{env}        with:\n          key: trial\n          path: ${{{{ env.BASE }}}}/x\n"
        );
        let m = parser::parse_workflows(&[t.put("case.yml", &yaml)]).unwrap();
        let path = m.jobs[0].steps[0].operations.iter().find_map(|o| match o {
            Operation::Cache { path, .. } => Some(path.as_str()),
            _ => None,
        });
        assert_eq!(path, expected, "{yaml}");
    }
}

#[test]
fn only_success_dependent_literal_step_outputs_define_paths() {
    for (extra, value, guard, ok) in [
        ("", "out", "", true),
        ("        if: false\n", "out", "", false),
        ("        continue-on-error: true\n", "out", "", false),
        ("", "out", "        if: always()\n", false),
        ("", "../out", "", false),
        ("", "$UNKNOWN", "", false),
    ] {
        let t = Fixture::new();
        let yaml = format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - id: make\n{extra}        run: echo \"folder={value}\" >> \"$GITHUB_OUTPUT\"\n      - uses: actions/upload-artifact@v4\n{guard}        with:\n          path: ${{{{ steps.make.outputs.folder }}}}\n"
        );
        let m = parser::parse_workflows(&[t.put("case.yml", &yaml)]).unwrap();
        assert_eq!(
            m.jobs[0].steps[1]
                .operations
                .iter()
                .any(|o| matches!(o,Operation::Upload{paths,..} if paths==&["/workspace/out"])),
            ok,
            "{yaml}"
        );
    }
}

#[test]
fn tilde_rooted_glob_keeps_home_and_exclusions() {
    let t = Fixture::new();
    let f=t.put("case.yml","on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/upload-artifact@v4\n        with:\n          path: |\n            ~/new/**\n            !~/new/log.txt\n");
    let m = parser::parse_workflows(&[f]).unwrap();
    assert!(
        matches!(&m.jobs[0].steps[0].operations[0],Operation::Upload{paths,..} if paths==&["/runner-home/new/**","!/runner-home/new/log.txt"])
    );
}
