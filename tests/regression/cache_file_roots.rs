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

fn with_kind(f: &Fixture, yaml: &str, trace: bool) -> compiler::Compiled {
    let input = parser::parse_workflows(&[f.put("cache.yml", yaml)]).unwrap();
    let mut settings = Restrictions {
        branch_cache_kind: true,
        ..Default::default()
    };
    if trace {
        settings.trace_lineage = Some("object_0:.".into());
        settings.lineage_receipt = Some([1, 0]);
        settings.l2_site = Some([1, 1]);
        settings.trace_write_scopes = vec!["contents".into()];
    }
    compiler::compile(input, settings).unwrap()
}

fn possible(f: &Fixture, c: &compiler::Compiled, q: &str) -> bool {
    !additional_property(f, c, &format!("AG !({q})"))
}

fn revision() -> String {
    source("make", "item")
        .replace("on: push", "on: pull_request")
        .replace(
            "    needs: build",
            "    needs: build\n    permissions: {contents: write}",
        )
}

#[test]
fn cache_observation_is_conditional_even_when_the_whole_object_is_received() {
    let f = Fixture::new();
    let c = with_kind(&f, &revision(), true);
    let a = &c.manifest.cache_kind_conditions.as_ref().unwrap()["object_0"];
    let receipt = &c.manifest.member_receipts[0];
    assert!(receipt.key.root_file);
    let r = &receipt.received;
    let o = &c.manifest.object_receipts[0].received;
    assert!(possible(&f, &c, &format!("{o} & !{a} & !{r}")));
    assert!(possible(&f, &c, &format!("{a} & {o} & {r} & l2_target")));
    assert!(!possible(
        &f,
        &c,
        &format!("({r} | {} | l2_target) & !{a}", receipt.untrusted)
    ));
    assert!(!possible(&f, &c, &format!("{r} & !{o}")));
    assert!(possible(&f, &c, &format!("{a} & pc_j0 = done & !object_0")));
}

#[test]
fn cache_observation_does_not_turn_save_or_privilege_on() {
    for (yaml, receipt) in [
        (
            revision().replace("contents: write", "contents: read"),
            true,
        ),
        (
            revision().replace(
                "uses: actions/cache/save@v4",
                "uses: actions/cache/save@v4\n        if: false",
            ),
            false,
        ),
        (
            revision().replace(
                "run: cat item",
                "run: |\n          echo blue > item\n          cat item",
            ),
            true,
        ),
    ] {
        let f = Fixture::new();
        let c = with_kind(&f, &yaml, true);
        let m = &c.manifest.member_receipts[0];
        assert_eq!(possible(&f, &c, &m.received), receipt, "{yaml}");
        assert!(!possible(&f, &c, "l2_target"), "{yaml}");
    }
}

#[test]
fn cache_kind_is_neither_a_directory_nor_an_explicit_file() {
    for (cmd, path) in [
        ("echo data > item", "item"),
        ("make", "item/"),
        ("make", "item/**"),
        ("mkdir -p item", "item"),
        ("echo data > item/sub", "item"),
        ("make", "~/.cache/"),
        ("make", "./"),
    ] {
        let f = Fixture::new();
        let y = source(cmd, path);
        let c = with_kind(&f, &y, false);
        assert!(c.manifest.cache_kind_conditions.unwrap().is_empty(), "{y}");
    }
}

#[test]
fn cache_kind_uses_one_parameter_for_the_same_path_in_one_job() {
    let f = Fixture::new();
    let first = source("make", "item");
    let twice = first.replace(
        "  read:\n",
        "      - uses: actions/cache/save@v4\n        with: {key: another, path: item}\n  read:\n",
    );
    let c = with_kind(&f, &twice, false);
    let map = c.manifest.cache_kind_conditions.unwrap();
    assert_eq!(map.len(), 2);
    assert_eq!(map["object_0"], map["object_1"]);
}

#[test]
fn conditional_cache_receipts_identify_the_assumption_and_exclude_existing_roots() {
    for (script, conditional) in [("echo amber > item", false), ("make", true)] {
        let f = Fixture::new();
        let c = with_kind(&f, &source(script, "item"), false);
        let m = &c.manifest.member_receipts[0].key;
        assert_eq!(m.cache_kind_condition.is_some(), conditional);
        assert_eq!(
            m.cache_kind_condition.as_ref(),
            c.manifest
                .cache_kind_conditions
                .as_ref()
                .unwrap()
                .get(&m.object)
        );
    }
}

#[test]
fn cache_kind_rejects_multiple_paths_and_directory_evidence_in_the_saving_job() {
    let f = Fixture::new();
    let y = source("make", "item");
    for text in [
        y.replace("path: item", "path: |\n            item\n            other"),
        y.replace("run: make", "run: mkdir -p item\n      - run: make"),
        y.replace("run: make", "run: make\n        working-directory: item"),
        y.replace(
            "run: make",
            "run: make\n      - run: echo hello > item/child",
        ),
    ] {
        let c = with_kind(&f, &text, false);
        assert!(!c.manifest.objects.is_empty());
        assert!(
            c.manifest.cache_kind_conditions.unwrap().is_empty(),
            "{text}"
        );
    }
}
