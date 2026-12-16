use super::*;
use workflow_smv::{artifact_path, ir::Operation};

#[test]
fn scoped_temp_and_context_roots() {
    for (entry, path) in [
        ("${{github.workspace}}/dist/x", "/workspace/dist/x"),
        ("${{   Runner.Temp\t}}/x", "/tmp/runner/x"),
        ("/tmp/dist//./x", "/tmp/dist/x"),
        ("tmp/dist/x", "/workspace/tmp/dist/x"),
    ] {
        assert_eq!(parser::workspace_path(entry).as_deref(), Some(path));
        assert_eq!(artifact_path::resolve(entry).as_deref(), Some(path));
    }
    assert_eq!(
        artifact_path::resolve("!/tmp/dist/*.log").as_deref(),
        Some("!/tmp/dist/*.log")
    );
    for p in [
        "/tmp",
        "/tmp/",
        "/tmp/*",
        "/tmp/../file",
        "/tmpx/file",
        "/var/tmp/build",
        "${{ runner.temp.x }}/out",
        "${{ env.LATER }}/x",
        "/tmp/[ab]/x",
    ] {
        assert!(parser::workspace_path(p).is_none(), "{p}");
        assert!(artifact_path::resolve(p).is_none(), "{p}");
    }
}

fn parse(action: &str, path: &str) -> workflow_smv::ir::ModelInput {
    let t = Fixture::new();
    let f=t.put("demo.yml",&format!("on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {action}\n        with:\n          key: k\n          path: |\n            {path}\n"));
    parser::parse_workflows(&[f]).unwrap()
}

#[test]
fn cache_home_exclusion_and_version_context() {
    let paths = |raw| {
        let m = parse("actions/cache@v4.2.0", raw);
        let Operation::Cache {
            cache_paths,
            cache_version_paths,
            ..
        } = &m.jobs[0].steps[0].operations[0]
        else {
            panic!("expected cache")
        };
        (cache_paths.clone(), cache_version_paths.clone())
    };
    let p = paths("~/dist\n            ! ~/dist/b.txt");
    assert_eq!(p.0, ["/runner-home/dist", "!/runner-home/dist/b.txt"]);
    assert_eq!(p.1, ["~/dist", "!~/dist/b.txt"]);
    assert_eq!(
        paths("${{github.workspace}}/a"),
        paths("${{ github.workspace }}/a")
    );
    assert_ne!(paths("./a"), paths("a"));
}

#[test]
fn compatible_refs_do_not_authorize_similar_names() {
    for (action, known) in [
        ("actions/cache@v4.2.3", true),
        ("actions/cache@v4.2.30", false),
        ("actions/cache/restore@v4.2.3", false),
        (
            "actions/cache/save@668228422ae6a00e4ad889ee87cd7109ec5666a7",
            true,
        ),
        ("actions/cache@6682284", false),
        ("other/cache@v4.2.3", false),
        ("actions/upload-artifact@main", false),
    ] {
        let m = parse(action, "out");
        assert_eq!(
            !m.diagnostics.iter().any(|d| d.code == "action-contract"),
            known,
            "{action}"
        );
    }
}

#[test]
fn audited_cache_subactions_preserve_the_direction_of_transfer() {
    for revision in [
        "1bd1e32a3bdc45362d1e726936510720a7c30a57",
        "5a3ec84eff668545956fd18022155c47e93e2684",
        "9255dc7a253b0ccc959486e2bca901246202afeb",
        "cdf6c1fa76f9f475f3d7449005a359c84ca0f306",
    ] {
        for action in ["save", "restore"] {
            let reference = format!("actions/cache/{action}@{revision}");
            let model = parse(&reference, "out");
            let [Operation::Cache { save, restore, .. }] =
                model.jobs[0].steps[0].operations.as_slice()
            else {
                panic!("unrecognized {reference}")
            };
            assert_eq!((*save, *restore), (action == "save", action == "restore"));
            for other in [
                format!("actions/cache/{action}@{}", &revision[..12]),
                format!("actions/cache/{action}@{revision}0"),
                format!("actions/cache/{action}-copy@{revision}"),
            ] {
                assert!(
                    parse(&other, "out")
                        .diagnostics
                        .iter()
                        .any(|d| d.code == "action-contract"),
                    "{other}"
                );
            }
        }
    }
}
