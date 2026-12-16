//! 空の相対名を持つCacheのうち，書込み根拠がある単一ファイルを区別する．
use super::*;

fn source(script: &str, path: &str) -> String {
    format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: {script}\n      - uses: actions/cache/save@v4\n        with:\n          path: {path}\n          key: trial\n  read:\n    needs: build\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/restore@v4\n        with:\n          key: trial\n          path: {path}\n      - run: cat item\n"
    )
}

#[test]
fn observation_requires_a_closed_regular_file_writer() {
    for (script, path, accepted) in [
        ("echo amber > item", "item", true),
        ("echo amber > item", "item/", false),
        ("cat item", "item", false),
        ("make all", "item", false),
        ("echo hello > item/child", "item", false),
        ("echo hello > item\n      - run: make all", "item", false),
    ] {
        let f = Fixture::new();
        let main = f.put("main.yml", &source(script, path));
        let ir = parser::parse_workflows(&[main]).unwrap();
        let result = compiler::compile(
            ir,
            Restrictions {
                trace_lineage: Some("object_0:.".into()),
                ..Default::default()
            },
        );
        if accepted {
            let c = result.unwrap();
            let [r] = &c.manifest.member_receipts[..] else {
                panic!("one receipt")
            };
            assert!(r.key.root_file);
            assert!(r.key.relative_path.is_empty());
            assert_eq!(r.key.destination, "/workspace/item");
        } else {
            assert!(result.err().unwrap().contains("trace-lineage"), "{script}");
        }
    }
}

#[test]
fn directory_suffix_cannot_select_a_regular_cache_file() {
    for (path, transfers) in [("item", true), ("item/", false)] {
        let f = Fixture::new();
        let main = f.put("main.yml", &source("echo amber > item", path));
        let (_, result) = f.check(
            &[main],
            Restrictions {
                operation_outcome: Some(true),
                cache_inventory_complete: true,
                ..Default::default()
            },
        );
        assert_eq!(!property(&result, "transfer"), transfers, "{path}");
    }
}
