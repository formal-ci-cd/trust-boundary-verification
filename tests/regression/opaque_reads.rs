//! 未知処理の実行と読取りの選択を分ける．モデル上のローカルな操作だけを扱う．
use super::*;

fn options(untrusted: bool, disabled: bool) -> Restrictions {
    serde_json::from_value(serde_json::json!({
        "trace_opaque_reads":true, "no_opaque_reads":disabled,
        "operation_outcome":true,"cache_inventory_complete":true,
        "runs":[{"run":"run0","event":"push","base_branch":"main","default_branch":"main"}],
        "cache_inventory":[{
            "id":"example","key":"k","version":"v1","created_order":1,
            "scope":{"branch":"main"},"path":"/workspace/store","untrusted":untrusted,
            "members":[{"relative_path":"item.txt","contents":["example\n"]}]
        }]
    }))
    .unwrap()
}
fn build(
    f: &Fixture,
    steps: &str,
    permission: &str,
    opts: Restrictions,
) -> (compiler::Compiled, verification::CheckResult) {
    let text = format!(
        "on: push\njobs:\n  reader:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: {permission}\n    steps:\n      - uses: actions/cache/restore@v4\n        with: {{key: k, path: store, version: v1}}\n{steps}\n"
    );
    let (c, r) = f.check(&[f.put("reader.yml", &text)], opts);
    assert_eq!(r.initial_states_nonempty, Some(true));
    assert_eq!(r.properties.len(), c.manifest.properties.len());
    (c, r)
}
const UNKNOWN: &str = "      - run: make install";
const READ: &str = "      - run: cat store/item.txt";
fn possible(r: &verification::CheckResult, name: &str) -> bool {
    !property(r, name)
}

#[test]
fn same_restore_allows_both_decisions_but_never_both_in_one_step() {
    let f = Fixture::new();
    let (c, r) = build(&f, UNKNOWN, "write", options(true, false));
    let study = c.manifest.opaque_reads.as_ref().unwrap();
    assert!(!study.disabled);
    let [s] = study.sites.as_slice() else {
        panic!("one opaque step")
    };
    assert_eq!((s.job, s.step), (0, 1));
    assert!(possible(&r, &s.untrusted_read) && possible(&r, &s.untrusted_not_read));
    assert!(possible(&r, "privileged_opaque_may_read"));
    assert!(!possible(&r, "privileged_explicit_file_read"));
    for flag in [&s.untrusted_read, &s.untrusted_not_read] {
        assert!(additional_property(
            &f,
            &c,
            &format!("EF (untrusted_transfer & pc_j0 = done & {flag})")
        ));
    }
    assert!(!additional_property(
        &f,
        &c,
        &format!("EF ({} & {})", s.untrusted_read, s.untrusted_not_read)
    ));
}

#[test]
fn disabled_control_changes_only_choice_and_preserves_control_flow() {
    let f = Fixture::new();
    let (c, r) = build(&f, UNKNOWN, "write", options(true, true));
    let s = &c.manifest.opaque_reads.as_ref().unwrap().sites[0];
    assert!(possible(&r, "untrusted_transfer") && possible(&r, &s.untrusted_not_read));
    assert!(!possible(&r, &s.shared_read) && !possible(&r, "possible_privileged_untrusted_use"));
    let b = compiler::compile(
        parser::parse_workflows(&[f.root.join("reader.yml")]).unwrap(),
        options(true, false),
    )
    .unwrap();
    assert_eq!(c.smv.matches("TRANS !may_read_j0\n").count(), 1);
    assert_eq!(c.smv.replace("TRANS !may_read_j0\n", ""), b.smv);
}

#[test]
fn trusted_restore_can_be_read_but_is_not_untrusted() {
    let f = Fixture::new();
    let (c, r) = build(&f, UNKNOWN, "write", options(false, false));
    let s = &c.manifest.opaque_reads.as_ref().unwrap().sites[0];
    assert!(possible(&r, &s.shared_read) && possible(&r, &s.shared_not_read));
    assert!(!possible(&r, &s.untrusted_read) && !possible(&r, &s.untrusted_not_read));
    assert!(!possible(&r, "privileged_opaque_may_read"));
}

#[test]
fn skip_or_miss_is_neither_branch() {
    for skip in [true, false] {
        let f = Fixture::new();
        let mut opts = options(true, false);
        let mut body = UNKNOWN.to_owned();
        if skip {
            body.push_str("\n        if: false")
        } else {
            opts.cache_inventory.clear()
        }
        let (c, r) = build(&f, &body, "write", opts);
        let s = &c.manifest.opaque_reads.as_ref().unwrap().sites[0];
        assert_eq!(possible(&r, "transfer"), skip);
        assert!(!possible(&r, &s.shared_read) && !possible(&r, &s.shared_not_read));
        assert!(!possible(&r, &s.untrusted_read) && !possible(&r, &s.untrusted_not_read));
    }
}

#[test]
fn read_only_is_separate_from_choice() {
    let f = Fixture::new();
    let (c, r) = build(&f, UNKNOWN, "read", options(true, false));
    let s = &c.manifest.opaque_reads.as_ref().unwrap().sites[0];
    assert!(possible(&r, &s.untrusted_read) && possible(&r, &s.untrusted_not_read));
    assert!(!possible(&r, &s.privileged_untrusted_read));
    assert!(!possible(&r, "possible_privileged_untrusted_use"));
}

#[test]
fn two_steps_can_choose_differently_on_one_path() {
    let f = Fixture::new();
    let (c, _) = build(
        &f,
        &format!("{UNKNOWN}\n{UNKNOWN}"),
        "write",
        options(true, false),
    );
    let [a, b] = c.manifest.opaque_reads.as_ref().unwrap().sites.as_slice() else {
        panic!("two steps")
    };
    assert_eq!(a.choice, b.choice);
    for (first, last) in [
        (&a.untrusted_read, &b.untrusted_not_read),
        (&a.untrusted_not_read, &b.untrusted_read),
    ] {
        assert!(additional_property(
            &f,
            &c,
            &format!("EF ({first} & {last})")
        ));
    }
}

#[test]
fn explicit_read_and_overwrite_in_both_models() {
    for disabled in [true, false] {
        for replace in [true, false] {
            let f = Fixture::new();
            let body = if replace {
                format!("      - run: echo other > store/item.txt\n{READ}")
            } else {
                READ.to_owned()
            };
            let mut opts = options(true, disabled);
            opts.trace_lineage = Some("object_0:item.txt".into());
            let (c, r) = build(&f, &body, "write", opts);
            assert_eq!(possible(&r, "privileged_explicit_file_read"), !replace);
            assert!(!possible(&r, "privileged_opaque_may_read"));
            let site = c
                .manifest
                .use_sites
                .iter()
                .find(|s| s.kind == "file-read")
                .unwrap();
            let from = &c.manifest.lineage.as_ref().unwrap().reads[&site.symbol];
            assert_eq!(
                additional_property(&f, &c, &format!("EF ({} & {from})", site.privileged_symbol)),
                !replace
            );
        }
    }
}

#[test]
fn fixed_artifact_consumer_tests_both_choices_without_changing_its_yaml() {
    let f = Fixture::new();
    let paths = f.pair("pull_request", "make install", true);
    let receiver = fs::read(&paths[1]).unwrap();
    for disabled in [false, true] {
        let mut opts = fixed("pull_request");
        opts.trace_opaque_reads = !disabled;
        opts.no_opaque_reads = disabled;
        opts.assume_upload_input = true;
        let g = Fixture::new();
        let (c, r) = g.check(&paths, opts);
        let s = c
            .manifest
            .opaque_reads
            .as_ref()
            .unwrap()
            .sites
            .iter()
            .find(|x| x.job == 1)
            .unwrap();
        assert!(possible(&r, "untrusted_transfer"));
        assert_eq!(possible(&r, &s.privileged_untrusted_read), !disabled);
        assert!(possible(&r, &s.untrusted_not_read));
        assert!(!possible(&r, "privileged_explicit_file_read"));
        for flag in [&s.privileged_untrusted_read, &s.untrusted_not_read] {
            let joint =
                format!("EF (untrusted_saved & untrusted_transfer & pc_j1 = done & {flag})");
            assert_eq!(
                additional_property(&g, &c, &joint),
                !disabled || flag == &s.untrusted_not_read
            );
        }
    }
    assert_eq!(fs::read(&paths[1]).unwrap(), receiver);
}

#[test]
fn turning_off_unknown_reads_does_not_disable_explicit_ones_in_the_same_job() {
    for disabled in [false, true] {
        let f = Fixture::new();
        let (c, r) = build(
            &f,
            &format!("{READ}\n{UNKNOWN}"),
            "write",
            options(true, disabled),
        );
        assert!(possible(&r, "privileged_explicit_file_read"));
        assert_eq!(possible(&r, "privileged_opaque_may_read"), !disabled);
        let s = &c.manifest.opaque_reads.as_ref().unwrap().sites[0];
        assert!(additional_property(
            &f,
            &c,
            &format!(
                "EF (privileged_explicit_file_read & {})",
                s.untrusted_not_read
            )
        ));
    }
}

#[test]
fn trace_alone_does_not_change_the_original_properties() {
    let f = Fixture::new();
    let script = format!("{UNKNOWN}\n{READ}");
    let (c, r) = build(&f, &script, "write", options(true, false));
    let mut old = options(true, false);
    old.trace_opaque_reads = false;
    old.trace_uses = true;
    let g = Fixture::new();
    let (base, plain) = build(&g, &script, "write", old);
    assert!(base.manifest.opaque_reads.is_none());
    for (name, expr) in &base.manifest.properties {
        assert_eq!(c.manifest.properties.get(name), Some(expr));
        let outcome = |check: &verification::CheckResult| {
            check
                .properties
                .iter()
                .find(|x| x.expression == *expr)
                .unwrap()
                .value
        };
        assert_eq!(outcome(&plain), outcome(&r), "{name}");
    }
}
