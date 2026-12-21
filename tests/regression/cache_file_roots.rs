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
        ("echo amber > item", "item/**", true),
        ("echo amber > item", "item/**/**", true),
        ("echo amber > item", "item/**/", false),
        (
            "echo amber > item",
            "|\n            item/**\n            !item/tmp/",
            true,
        ),
        (
            "echo amber > item",
            "|\n            item/**\n            !item",
            false,
        ),
        (
            "echo amber > item",
            "|\n            item/**\n            !item/**",
            false,
        ),
        ("make all", "item/**", false),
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
fn cache_globstar_root_updates_the_reader_even_with_exclusions() {
    let atom = workflow_smv::smv::atom("/workspace/item");
    for (last, selected) in [("!item/sub/", true), ("!item/**", false)] {
        for trace in [true, false] {
            let f = Fixture::new();
            let patterns = format!("|\n            item/**\n            {last}");
            let text = source("echo amber > item", &patterns);
            let ir = parser::parse_workflows(&[f.put("main.yml", &text)]).unwrap();
            let c = compiler::compile(
                ir,
                Restrictions {
                    cache_inventory_complete: true,
                    trace_member_receipts: trace,
                    operation_outcome: Some(true),
                    ..Default::default()
                },
            )
            .unwrap();
            let query = format!("file_j1_{atom} & file_j1_{atom}_shared");
            assert_eq!(possible(&f, &c, &query), selected, "{last} {trace}");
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
    compile_kind(f, yaml, trace, false)
}
fn compile_kind(f: &Fixture, yaml: &str, trace: bool, matching: bool) -> compiler::Compiled {
    let input = parser::parse_workflows(&[f.put("cache.yml", yaml)]).unwrap();
    let mut settings = Restrictions {
        match_cache_demands: matching,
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

fn closed_directory_cache(f: &Fixture, text: &str) -> compiler::Compiled {
    let ir = parser::parse_workflows(&[f.put("directory.yml", text)]).unwrap();
    compiler::compile(
        ir,
        Restrictions {
            cache_inventory_complete: true,
            trace_member_receipts: true,
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap()
}

#[test]
fn selector_parent_file_is_a_warning_only_for_a_separate_search_root() {
    for (script, path, warn) in [
        ("echo text > item", "item/missing", true),
        ("echo text > item", "item/missing/**", true),
        ("echo text > item", "items/missing", false),
        ("cat item", "item/missing", false),
        ("echo text > item", "item/**", false),
        (
            "echo text > item",
            "|\n            item/**\n            !item/missing",
            false,
        ),
        (
            "echo text > item",
            "|\n            item/missing\n            item/**",
            false,
        ),
    ] {
        let f = Fixture::new();
        let c = closed_directory_cache(&f, &source(script, path));
        let found = c
            .manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "selector-parent-file");
        assert_eq!(found, warn, "{script} {path}");
    }
}

#[test]
fn directory_entry_requires_execution_and_never_becomes_a_regular_file() {
    for (mkdir, path, saves) in [
        ("mkdir -p item", "item/", true),
        ("mkdir -p item", "item/**", true),
        ("mkdir -p item", "item", true),
        ("mkdir -p item/sub", "item/*", true),
        ("mkdir -p item", "item/*", false),
        ("mkdir -p item", "item/a.txt", false),
        ("mkdir -p other", "item", false),
        ("mkdir -p item\n        if: false", "item", false),
        (
            "mkdir -p item",
            "|\n            item/**\n            !item/",
            false,
        ),
    ] {
        let f = Fixture::new();
        let c = closed_directory_cache(&f, &source(mkdir, path));
        assert_eq!(possible(&f, &c, "object_0"), saves, "{mkdir} {path}");
        let root = workflow_smv::smv::atom("/workspace/item");
        assert!(
            !possible(&f, &c, &format!("file_j1_{root}_shared")),
            "{mkdir} {path}"
        );
        assert!(c.manifest.member_receipts.iter().all(|r| !r.key.root_file));
    }
}

#[test]
fn directory_in_a_completed_prefix_can_fill_a_cache_but_late_creation_cannot() {
    let plain = source("mkdir -p item", "item/");
    let failed = plain.replace(
        "run: mkdir -p item",
        "run: |\n          mkdir -p item\n          exit 1\n        continue-on-error: true",
    );
    let late = plain
        .replace("      - run: mkdir -p item\n", "")
        .replace("  read:\n", "      - run: mkdir -p item\n  read:\n");
    for (y, expected) in [(failed, true), (late, false)] {
        let f = Fixture::new();
        let c = closed_directory_cache(&f, &y);
        assert_eq!(possible(&f, &c, "object_0"), expected, "{y}");
    }
}

#[test]
fn directory_only_cache_competes_with_a_later_file_at_the_same_key() {
    let plain = source("mkdir -p item", "item/").replace(
        "  read:\n",
        concat!(
            "      - run: echo blue > item/data\n",
            "      - uses: actions/cache/save@v4\n",
            "        with: {key: trial, path: item/}\n  read:\n"
        ),
    );
    for (skipped, second) in [(false, false), (true, true)] {
        let f = Fixture::new();
        let y = if skipped {
            plain.replacen("      - uses:", "      - if: false\n        uses:", 1)
        } else {
            plain.clone()
        };
        let c = closed_directory_cache(&f, &y);
        // 保存先の version は既定では独立．等しい場合に限って競合する．
        let at_same_version = |q: &str| {
            possible(
                &f,
                &c,
                &format!("object_0_version = object_1_version & ({q})"),
            )
        };
        assert_eq!(at_same_version("object_0"), !skipped);
        assert_eq!(at_same_version("object_1"), second);
        assert!(!at_same_version("object_0 & object_1"));
        if !skipped {
            assert!(possible(
                &f,
                &c,
                "object_0_version != object_1_version & object_0 & object_1"
            ));
        }
    }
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
    // もう一方を選べない取得だけでは，2個目のメンバーは列挙されない．
    let single = compile_kind(&f, &twice, false, true);
    let one = single.manifest.cache_kind_conditions.as_ref().unwrap();
    assert_eq!(one.len(), 1);
    assert!(one.contains_key("object_0"));
    let both = twice
        + "      - uses: actions/cache/restore@v4\n        with: {key: another, path: item}\n";
    let c = compile_kind(&f, &both, false, true);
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

#[test]
fn unrelated_cache_lookups_cannot_introduce_unreachable_children() {
    for extra in [
        "{key: other, path: other, lookup-only: true}",
        "{key: other, path: other}",
        "{key: trial, path: other, lookup-only: true}",
        "{key: trial, path: other}",
    ] {
        let f = Fixture::new();
        let y = source("make", "item")
            + &format!(
                "      - uses: actions/cache/restore@v4\n        with: {extra}\n      - run: cat other/child\n"
            );
        let c = compile_kind(&f, &y, false, true);
        assert!(
            c.manifest
                .cache_kind_conditions
                .as_ref()
                .unwrap()
                .contains_key("object_0"),
            "{extra}: {:?}",
            c.manifest
                .members
                .iter()
                .map(|m| m.relative_path.clone())
                .collect::<Vec<_>>()
        );
        assert_eq!(c.manifest.member_receipts.len(), 1);
    }
}

#[test]
fn cache_directory_evidence_does_not_gain_a_regular_file_hypothesis() {
    for (cmd, path) in [
        ("mkdir -p ~/.cache", "~/.cache"),
        ("make", "item/."),
        ("make", "item/./."),
        ("mkdir -p ~/dir/sub", "~/dir"),
    ] {
        let f = Fixture::new();
        let c = with_kind(&f, &source(cmd, path), false);
        assert_eq!(c.manifest.objects.len(), 1);
        assert!(
            c.manifest.cache_kind_conditions.unwrap().is_empty(),
            "{cmd} {path}"
        );
    }
}

const CACHE_RELAY: &str = r#"on: pull_request
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: make
      - uses: actions/cache/save@v4
        with: {key: first, path: item}
  b:
    needs: a
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {key: first, path: item}
      - uses: actions/cache/save@v4
        with: {key: second, path: item}
  c:
    needs: b
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {key: second, path: item}
      - run: cat item
"#;
fn cache_relay(f: &Fixture, y: &str) -> compiler::Compiled {
    let model = parser::parse_workflows(&[f.put("relay.yml", y)]).unwrap();
    compiler::compile(
        model,
        Restrictions {
            branch_cache_kind: true,
            trace_lineage: Some("object_0:.".into()),
            lineage_receipt: Some([1, 0]),
            operation_outcome: Some(true),
            ..Default::default()
        },
    )
    .unwrap()
}

pub(super) fn check_relay(f: &Fixture, c: &compiler::Compiled, q: &str) -> bool {
    let body = c.smv.split("\nCTLSPEC ").next().unwrap();
    let p = f.put(
        "check.smv",
        &format!("{body}\nDEFINE relay_check := {q};\nCTLSPEC NAME path := AG !relay_check;\n"),
    );
    f.put(
        "check.smv.map.json",
        r#"{"primary_property":"path","properties":{"path":"AG !relay_check"}}"#,
    );
    let log = f.root.join(format!(
        "check-{}.log",
        NEXT.fetch_add(1, Ordering::Relaxed)
    ));
    let r = verification::safety::verify(&p, &log, 30, "sat").unwrap();
    assert_eq!(r["status"], "completed-safety-only", "{r}");
    r["reachability"] == "reachable"
}

#[test]
fn cache_kind_survives_resave_only_under_both_assumptions() {
    let f = Fixture::new();
    let c = cache_relay(&f, CACHE_RELAY);
    let map = &c.manifest;
    let kind = map.cache_kind_conditions.as_ref().unwrap();
    let chain = map.lineage.as_ref().unwrap();
    let a = &kind["object_0"];
    let b = &kind["object_1"];
    assert_ne!(a, b);
    let site = map
        .use_sites
        .iter()
        .find(|s| s.job == 2 && s.file.as_deref() == Some("/workspace/item"))
        .unwrap();
    let flag = &chain.reads[&site.symbol];
    assert!(
        check_relay(&f, &c, &format!("{flag} & {a} & {b} & pc_j2 = done")),
        "{:?}",
        chain.limits
    );
    assert!(!check_relay(&f, &c, &format!("{flag} & !({a} & {b})")));
}

#[test]
fn cache_kind_overwrite_before_relay_preserves_receipt_but_not_the_original_tag() {
    let f = Fixture::new();
    let y=CACHE_RELAY.replace("      - uses: actions/cache/save@v4\n        with: {key: second","      - run: echo local > item\n      - uses: actions/cache/save@v4\n        with: {key: second");
    let c = cache_relay(&f, &y);
    let map = &c.manifest;
    let last = map.member_receipts.iter().find(|r| r.key.job == 2).unwrap();
    let kind = map.cache_kind_conditions.as_ref().unwrap();
    let a = &kind["object_0"];
    let b = &kind["object_1"];
    let site = map
        .use_sites
        .iter()
        .find(|s| s.job == 2 && s.file.as_deref() == Some("/workspace/item"))
        .unwrap();
    let flag = &map.lineage.as_ref().unwrap().reads[&site.symbol];
    assert!(check_relay(
        &f,
        &c,
        &format!("{a} & {b} & {} & pc_j2 = done", last.received)
    ));
    assert!(!check_relay(&f, &c, flag));
}

#[test]
fn cache_child_observation_keeps_matching_prefix_and_fallback() {
    for selector in ["key: tri", "key: other\n          restore-keys: tri"] {
        let f = Fixture::new();
        let y = source("make", "item")
            .replace("      - run: cat item\n", "      - run: cat item/child\n");
        let (first, _) = y.rsplit_once("key: trial").unwrap();
        let y = format!("{first}{selector}\n          path: item\n      - run: cat item/child\n");
        let c = compile_kind(&f, &y, false, true);
        let child = c
            .manifest
            .member_receipts
            .iter()
            .find(|r| r.key.relative_path == "child")
            .unwrap();
        assert!(check_relay(&f, &c, &child.received));
    }
}
