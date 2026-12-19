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
fn consumer(steps: &str, permission: &str) -> String {
    format!(
        "on: push\njobs:\n  reader:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: {permission}\n    steps:\n      - uses: actions/cache/restore@v4\n        with: {{key: k, path: store, version: v1}}\n{steps}\n"
    )
}
fn build(
    f: &Fixture,
    steps: &str,
    permission: &str,
    opts: Restrictions,
) -> (compiler::Compiled, verification::CheckResult) {
    let text = consumer(steps, permission);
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

fn tracked(trust: bool, disabled: bool) -> Restrictions {
    let mut r = options(!trust, disabled);
    r.trace_lineage = Some("object_0:item.txt".into());
    r.track_received_paths = true;
    r
}

#[test]
fn implicit_path_is_not_a_negative_observation() {
    let f = Fixture::new();
    let mut opts = tracked(false, false);
    opts.track_received_paths = false;
    opts.trace_received_reads = true;
    let (c, r) = build(&f, UNKNOWN, "write", opts);
    let study = c.manifest.received_reads.as_ref().unwrap();
    assert!(
        study
            .missing
            .contains(&(0, "/workspace/store/item.txt".into()))
    );
    assert!(!c.smv.contains("received_opaque_member_read"));
    assert!(possible(&r, "received_opaque_shared_read"));
}

#[test]
fn materialized_member_is_present_before_the_choice() {
    for disabled in [false, true] {
        let f = Fixture::new();
        let (c, r) = build(&f, UNKNOWN, "write", tracked(false, disabled));
        let study = c.manifest.received_reads.as_ref().unwrap();
        assert!(
            study
                .added
                .contains(&(0, "/workspace/store/item.txt".into()))
        );
        assert!(study.missing.is_empty());
        assert_eq!(possible(&r, "received_opaque_member_read"), !disabled);
        assert_eq!(
            possible(&r, "received_opaque_member_privileged_untrusted_read"),
            !disabled
        );
        assert!(possible(&r, "received_opaque_member_not_read"));
        assert!(!additional_property(
            &f,
            &c,
            "EF (received_opaque_member_not_read & received_opaque_member_read)"
        ));
    }
}

#[test]
fn region_is_insufficient_after_replacement_even_if_bytes_match() {
    for action in ["echo example > store/item.txt", "rm store/item.txt"] {
        let f = Fixture::new();
        let (_, r) = build(
            &f,
            &format!("      - run: {action}\n{UNKNOWN}"),
            "write",
            tracked(false, false),
        );
        assert!(possible(&r, "received_opaque_shared_read"));
        assert!(!possible(&r, "received_opaque_member_read"));
        assert!(!possible(&r, "received_opaque_member_not_read"));
        assert!(!possible(
            &r,
            "received_opaque_member_privileged_untrusted_read"
        ));
    }
}

#[test]
fn trusted_member_is_not_combined_with_unrelated_untrusted_input() {
    let f = Fixture::new();
    let (c, r) = f.check(&[two_input_yaml(&f)], two_input_opts(false, false));
    assert!(possible(&r, "privileged_opaque_may_read"));
    assert!(possible(&r, "received_opaque_member_read"));
    assert!(!possible(
        &r,
        "received_opaque_member_privileged_untrusted_read"
    ));
    assert!(additional_property(
        &f,
        &c,
        "EF (privileged_opaque_may_read & received_opaque_member_read)"
    ));
}

#[test]
fn explicit_shared_read_is_distinct_from_privilege_and_matches_shell_frame() {
    for (trust, permission, replace) in [
        (true, "write", false),
        (false, "read", false),
        (false, "write", false),
        (false, "write", true),
    ] {
        let f = Fixture::new();
        let command = if replace {
            "      - run: |\n          echo example > store/item.txt\n          cat store/item.txt"
        } else {
            READ
        };
        let (_, r) = build(&f, command, permission, tracked(trust, false));
        assert_eq!(possible(&r, "received_explicit_shared_read"), !replace);
        assert_eq!(possible(&r, "received_explicit_member_read"), !replace);
        assert_eq!(
            possible(&r, "received_explicit_member_privileged_untrusted_read"),
            !replace && !trust && permission == "write"
        );
    }
}

#[test]
fn materialization_never_creates_a_receipt_for_skipped_restore() {
    let f = Fixture::new();
    let opts = tracked(false, false);
    let input=f.put("reader.yml","on: push\njobs:\n  reader:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/restore@v4\n        if: false\n        with: {key: k, path: store, version: v1}\n      - run: make install\n");
    let (c, r) = f.check(&[input], opts);
    assert!(!c.manifest.received_reads.as_ref().unwrap().added.is_empty());
    for name in [
        "received_opaque_member_read",
        "received_opaque_member_not_read",
        "received_opaque_shared_read",
        "received_opaque_shared_not_read",
    ] {
        assert!(!possible(&r, name), "{name}");
    }
}

fn two_input_opts(by_path: bool, disabled: bool) -> Restrictions {
    let mut opts = tracked(true, disabled);
    opts.per_path_opaque_reads = by_path;
    let mut value = serde_json::to_value(opts).unwrap();
    let mut other = value["cache_inventory"][0].clone();
    other["untrusted"] = true.into();
    other["id"] = "other".into();
    other["created_order"] = 2.into();
    other["path"] = "/workspace/other".into();
    other["key"] = "other".into();
    value["cache_inventory"].as_array_mut().unwrap().push(other);
    serde_json::from_value(value).unwrap()
}
fn two_input_yaml(f: &Fixture) -> PathBuf {
    let steps = format!(
        "      - uses: actions/cache/restore@v4\n        with: {{key: other, path: other, version: v1}}\n{UNKNOWN}"
    );
    f.put("reader.yml", &consumer(&steps, "write"))
}

fn two_inputs(f: &Fixture, by_path: bool, disabled: bool) -> compiler::Compiled {
    let mut c = compiler::compile(
        parser::parse_workflows(&[two_input_yaml(f)]).unwrap(),
        two_input_opts(by_path, disabled),
    )
    .unwrap();
    // 最終stepの読取り直前だけを調べる．そのstepの書込みは保持に固定する．
    for name in c
        .manifest
        .variables
        .keys()
        .filter(|k| k.starts_with("write_file_j0_"))
    {
        c.smv += &format!("\nTRANS {name} = keep_file\n");
    }
    c
}

#[test]
fn separate_selection_can_skip_the_member_and_read_another() {
    for (by_path, disabled) in [(false, false), (true, false), (true, true)] {
        let f = Fixture::new();
        let c = two_inputs(&f, by_path, disabled);
        let obs = c.manifest.opaque_reads.as_ref().unwrap();
        assert_eq!(obs.path_choices.is_some(), by_path);
        let s = &obs.sites[0];
        for q in [
            "EF (received_opaque_member_not_read & privileged_opaque_may_read)".into(),
            format!(
                "EF (received_opaque_member_read & {})",
                s.untrusted_not_read
            ),
        ] {
            assert_eq!(additional_property(&f, &c, &q), by_path && !disabled, "{q}");
        }
        assert!(!additional_property(
            &f,
            &c,
            "EF (received_opaque_member_read & received_opaque_member_not_read)"
        ));
    }
}

#[test]
fn selected_abstract_paths_use_their_own_trust_bit() {
    for (a, b) in [(true, false), (false, true), (true, true), (false, false)] {
        let f = Fixture::new();
        let mut c = two_inputs(&f, true, false);
        let s = c.manifest.opaque_reads.as_ref().unwrap();
        let masks = s.path_choices.as_ref().unwrap();
        assert_eq!(masks.len(), 4);
        // 具体名のあるファイル2本だけを選択する．ディレクトリの読取りは選ばない．
        for (file, mask) in masks {
            let take = match c.manifest.variables[file].source.as_str() {
                "/workspace/store/item.txt" => a,
                "/workspace/other/item.txt" => b,
                _ => false,
            };
            c.smv += &format!("\nTRANS {}{mask}\n", if take { "" } else { "!" });
        }
        c.smv += "TRANS may_read_j0\n";
        let expected = [
            ("received_opaque_member_read", a),
            ("received_opaque_member_not_read", !a),
            ("received_opaque_shared_read", a || b),
            ("privileged_opaque_may_read", b),
            ("received_opaque_member_privileged_untrusted_read", false),
        ];
        let terms = expected
            .into_iter()
            .map(|(s, v)| format!("{}{s}", if v { "" } else { "!" }))
            .collect::<Vec<_>>()
            .join(" & ");
        assert!(additional_property(&f, &c, "EF (pc_j0 = done)"));
        assert!(
            additional_property(&f, &c, &format!("AG (pc_j0 = done -> ({terms}))")),
            "{a} {b}"
        );
    }
}

#[test]
fn path_choices_do_not_create_a_receipt_or_override_explicit_read() {
    for disabled in [true, false] {
        let f = Fixture::new();
        let mut opts = tracked(false, disabled);
        opts.per_path_opaque_reads = true;
        let (_, r) = build(
            &f,
            &format!("{READ}\n      - run: echo other > store/item.txt\n{UNKNOWN}"),
            "write",
            opts,
        );
        assert!(possible(
            &r,
            "received_explicit_member_privileged_untrusted_read"
        ));
        assert_eq!(possible(&r, "received_opaque_shared_read"), !disabled);
        assert!(!possible(&r, "received_opaque_member_read"));
        assert!(!possible(&r, "received_opaque_member_not_read"));
    }
}

fn flow_example(
    rule: Option<workflow_smv::ir::OpaqueFlow>,
    disabled: bool,
    tracked_input: &str,
) -> (Fixture, compiler::Compiled) {
    let f = Fixture::new();
    let mut r = two_input_opts(true, disabled);
    r.opaque_flow = rule;
    r.trace_lineage = Some(format!("{tracked_input}:item.txt"));
    let steps = "      - uses: actions/cache/restore@v4\n        with: {key: other, path: other, version: v1}\n      - run: make\n      - run: cat x.txt\n      - run: cat y.txt";
    let path = f.put("reader.yml", &consumer(steps, "write"));
    let mut c = compiler::compile(parser::parse_workflows(&[path]).unwrap(), r).unwrap();
    let options = c.manifest.opaque_reads.as_ref().unwrap();
    assert_eq!(options.flow, rule);
    if !disabled {
        c.smv += "\nTRANS may_read_j0\n";
    }
    for (file, mask) in options.path_choices.as_ref().unwrap() {
        let is_output = matches!(
            c.manifest.variables[file].source.as_str(),
            "/workspace/x.txt" | "/workspace/y.txt"
        );
        let is_input = c.manifest.variables[file].source.ends_with("/item.txt");
        c.smv += &format!(
            "TRANS {}{mask}\nTRANS write_{file} = {}\n",
            if is_input { "" } else { "!" },
            if is_output {
                "create_file"
            } else {
                "keep_file"
            }
        );
    }
    (f, c)
}

#[test]
fn two_read_inputs_can_have_different_destinations() {
    use workflow_smv::ir::OpaqueFlow::*;
    for rule in [None, Some(All), Some(PerOutput), Some(PerEdge)] {
        let (f, c) = flow_example(rule, false, "object_0");
        let [x, y] = c
            .manifest
            .received_reads
            .as_ref()
            .unwrap()
            .explicit
            .as_slice()
        else {
            panic!("two outputs")
        };
        let independent = format!(
            "EF (pc_j0 = done & {} & !{} & !{} & {})",
            x.member_read.as_ref().unwrap(),
            y.member_read.as_ref().unwrap(),
            c.manifest
                .use_sites
                .iter()
                .find(|s| s.symbol == x.site)
                .unwrap()
                .privileged_symbol,
            c.manifest
                .use_sites
                .iter()
                .find(|s| s.symbol == y.site)
                .unwrap()
                .privileged_symbol
        );
        assert_eq!(
            additional_property(&f, &c, &independent),
            rule == Some(PerEdge),
            "{rule:?}"
        );
    }
}

#[test]
fn dependency_cannot_recreate_a_disabled_input() {
    use workflow_smv::ir::OpaqueFlow::*;
    for rule in [All, PerOutput, PerEdge] {
        let (f, c) = flow_example(Some(rule), true, "object_1");
        assert!(additional_property(&f, &c, "EF (pc_j0 = done)"));
        assert!(!additional_property(
            &f,
            &c,
            "EF (received_explicit_shared_read | received_explicit_member_read | privileged_explicit_file_read)"
        ));
    }
}

#[test]
fn selecting_a_source_for_output_and_retaining_local_data_are_distinct() {
    use workflow_smv::ir::OpaqueFlow::*;
    for rule in [All, PerOutput, PerEdge] {
        let (f, c) = flow_example(Some(rule), false, "object_1");
        assert!(additional_property(
            &f,
            &c,
            "EF (pc_j0 = done & received_opaque_member_read & received_explicit_member_privileged_untrusted_read)"
        ));
        assert_eq!(
            additional_property(
                &f,
                &c,
                "EF (pc_j0 = done & received_opaque_member_read & !received_explicit_shared_read)"
            ),
            rule != All
        );
    }
}

#[test]
fn bad_flow_spelling_and_competing_sources_are_rejected() {
    let f = Fixture::new();
    let yaml = two_input_yaml(&f);
    let json = f.put("config.json", r#"{"opaque_flow":"per-edge"}"#);
    assert!(serde_json::from_str::<Restrictions>(r#"{"opaque_flow":"per_edge"}"#).is_err());
    for args in [
        vec!["--opaque-flow", "all", "--opaque-flow", "all"],
        vec!["--opaque-flow", "bogus"],
        vec!["--scenario", json.to_str().unwrap(), "--opaque-flow", "all"],
    ] {
        let out = std::process::Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("compile")
            .arg(&yaml)
            .args(args)
            .arg("--output")
            .arg(f.root.join("test.smv"))
            .output()
            .unwrap();
        assert!(!out.status.success());
        assert!(String::from_utf8_lossy(&out.stderr).contains("opaque"));
        assert!(!f.root.join("test.smv").exists());
    }
}

#[test]
fn untrusted_seed_prevents_retroactive_attribution_to_trusted_member() {
    use workflow_smv::ir::OpaqueFlow;
    for (seed, required, expected) in [
        ("object_0", false, true),
        ("object_0", true, false),
        ("object_1", true, true),
    ] {
        let f = Fixture::new();
        let mut r = two_input_opts(true, false);
        r.opaque_flow = Some(OpaqueFlow::All);
        r.trace_lineage = Some(format!("{seed}:item.txt"));
        r.lineage_require_untrusted = required;
        let steps = "      - uses: actions/cache/restore@v4\n        with: {key: other, path: other, version: v1}\n      - run: make\n      - run: cat x.txt";
        let path = f.put("reader.yml", &consumer(steps, "write"));
        let mut c = compiler::compile(parser::parse_workflows(&[path]).unwrap(), r).unwrap();
        assert_eq!(
            c.manifest.lineage.as_ref().unwrap().require_untrusted,
            required
        );
        c.smv += "\nTRANS may_read_j0\n";
        for (field, mask) in c
            .manifest
            .opaque_reads
            .as_ref()
            .unwrap()
            .path_choices
            .as_ref()
            .unwrap()
        {
            let p = &c.manifest.variables[field].source;
            c.smv += &format!(
                "TRANS {}{mask}\nTRANS write_{field} = {}\n",
                if p.ends_with("/item.txt") { "" } else { "!" },
                if p == "/workspace/x.txt" {
                    "create_file"
                } else {
                    "keep_file"
                }
            );
        }
        // 同じモデルで必ず完了例があり，完了した全経路で同じ印になることを確認する．
        let sign = if expected { "" } else { "!" };
        let query = format!(
            "(EF (pc_j0 = done)) & (AG (pc_j0 = done -> (privileged_explicit_file_read & {sign}received_explicit_member_privileged_untrusted_read & {sign}received_opaque_member_read)))"
        );
        assert!(additional_property(&f, &c, &query), "{seed} {required}");
    }
}

#[test]
fn seed_policy_without_source_is_invalid() {
    let f = Fixture::new();
    let mut opts = options(true, false);
    opts.lineage_require_untrusted = true;
    let path = f.put("reader.yml", &consumer(READ, "write"));
    let result = compiler::compile(parser::parse_workflows(&[path]).unwrap(), opts);
    assert!(result.err().unwrap().contains("trace-lineage"));
}

#[test]
fn untrusted_marker_is_also_checked_at_artifact_save() {
    for (event, expected) in [("push", false), ("pull_request", true)] {
        let f = Fixture::new();
        let paths = f.pair(event, "cat payload/result.txt", true);
        let text = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            text.replace("python build.py", "echo item > result.txt"),
        )
        .unwrap();
        let opts = Restrictions {
            trace_lineage: Some("object_0:result.txt".into()),
            lineage_require_untrusted: true,
            track_received_paths: true,
            ..fixed(event)
        };
        let (_, r) = f.check(&paths, opts);
        assert!(possible(&r, "received_explicit_shared_read"));
        assert_eq!(possible(&r, "received_explicit_member_read"), expected);
    }
}

#[test]
fn receipt_window_follows_the_previous_executed_step_in_the_same_job() {
    for (prior, direct, through_skips) in [
        ("", true, true),
        ("      - run: echo unused\n        if: false\n", false, true),
        (
            "      - run: echo unused\n        if: false\n      - run: echo again\n        if: false\n",
            false,
            true,
        ),
        ("      - run: echo ok\n", false, false),
        (
            "      - run: exit 1\n        continue-on-error: true\n",
            false,
            false,
        ),
    ] {
        let f = Fixture::new();
        let mut opt = options(true, false);
        opt.trace_receipt_windows = true;
        let (c, r) = build(&f, &format!("{prior}{UNKNOWN}"), "read", opt);
        let sites = c.manifest.receipt_windows.as_ref().unwrap();
        assert_eq!(sites.len(), 1, "{prior}");
        assert_eq!(sites[0].adjacent.is_some(), direct);
        assert!(possible(
            &r,
            &c.manifest.opaque_reads.as_ref().unwrap().sites[0].shared_read
        ));
        for side in ["allow", "deny"] {
            let a = format!("receipt_window_adjacent_{side}");
            assert_eq!(c.manifest.variables.contains_key(&a), direct);
            if direct {
                assert!(possible(&r, &a));
            }
            assert_eq!(
                possible(&r, &format!("receipt_window_skip_only_{side}")),
                through_skips,
                "{prior}"
            );
        }
        assert!(!additional_property(
            &f,
            &c,
            "EF (receipt_window_skip_only_allow & receipt_window_skip_only_deny)"
        ));
    }
}

#[test]
fn receipt_window_does_not_count_miss_or_skipped_use() {
    for (miss, skip, disabled) in [
        (true, false, false),
        (false, true, false),
        (false, false, true),
    ] {
        let f = Fixture::new();
        let mut opt = options(false, disabled);
        opt.trace_receipt_windows = true;
        if miss {
            opt.cache_inventory.clear();
        }
        let suffix = if skip { "\n        if: false" } else { "" };
        let (c, r) = build(&f, &format!("{UNKNOWN}{suffix}"), "write", opt);
        for mode in ["adjacent", "skip_only"] {
            for (side, expected) in [("allow", false), ("deny", disabled)] {
                let flag = format!("receipt_window_{mode}_{side}");
                assert_eq!(
                    c.manifest.variables.contains_key(&flag) && possible(&r, &flag),
                    expected
                );
            }
        }
        assert!(!possible(&r, "possible_privileged_untrusted_use"));
    }
}

#[test]
fn receipt_window_never_crosses_jobs() {
    let f = Fixture::new();
    let mut opt = options(true, false);
    opt.trace_receipt_windows = true;
    let text = consumer(
        "  other:\n    runs-on: ubuntu-latest\n    needs: reader\n    steps:\n      - run: make install",
        "read",
    );
    let (c, r) = f.check(&[f.put("cross.yml", &text)], opt);
    assert!(possible(&r, "transfer"));
    assert_eq!(c.manifest.opaque_reads.as_ref().unwrap().sites.len(), 1);
    assert!(c.manifest.receipt_windows.as_ref().unwrap().is_empty());
    assert!(!c.smv.contains("receipt_window_"));
}

fn residual_case(
    f: &Fixture,
    before: &str,
    restore: &str,
    gap: &str,
    disabled: bool,
) -> (compiler::Compiled, verification::CheckResult) {
    let text = format!(
        r#"on: push
jobs:
  producer:
    runs-on: ubuntu-latest
    steps:
{before}
      - uses: actions/cache/save@v4
        with:
          key: pkg
          path: |
            dist/a
            dist/b
          version: v1
  reader:
    needs: producer
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with:
          key: {restore}
          path: |
            dist/a
            dist/b
          version: v1
{gap}
      - run: make install
"#
    );
    let mut opt = options(false, disabled);
    opt.trace_cache_residuals = true;
    f.check(&[f.put("residual.yml", &text)], opt)
}

#[test]
fn anonymous_cache_needs_save_and_matching_restore() {
    for (before, restore, gap, disabled, allow, deny) in [
        (UNKNOWN, "pkg", "", false, true, true),
        (UNKNOWN, "pkg", "", true, false, true),
        (
            UNKNOWN,
            "pkg",
            "      - run: echo intervening",
            false,
            false,
            false,
        ),
        (
            UNKNOWN,
            "pkg",
            "      - run: echo intervening\n        if: false",
            false,
            true,
            true,
        ),
        (
            "      - run: make install\n        if: false",
            "pkg",
            "",
            false,
            false,
            false,
        ),
        (UNKNOWN, "k", "", false, false, false),
    ] {
        let f = Fixture::new();
        let (c, r) = residual_case(&f, before, restore, gap, disabled);
        assert_eq!(r.initial_states_nonempty, Some(true));
        assert!(c.manifest.cache_residual_windows.is_some());
        let flag = "cache_residual_receipt_window_skip_only_";
        for (name, expect) in [("allow", allow), ("deny", deny)] {
            let key = format!("{flag}{name}");
            assert_eq!(
                c.manifest.variables.contains_key(&key) && possible(&r, &key),
                expect,
                "{before} {restore} {gap} {name}"
            );
        }
        if restore == "k" {
            assert!(additional_property(
                &f,
                &c,
                "EF (cache_residual_saved_object_0 & transfer)"
            ));
        }
    }
}

#[test]
fn saving_a_named_cache_alone_does_not_invent_an_anonymous_member() {
    let f = Fixture::new();
    let (c, r) = residual_case(
        &f,
        "      - run: make install\n        if: false\n      - run: echo ok > dist/a/result.txt",
        "pkg",
        "",
        false,
    );
    assert!(possible(&r, "transfer"));
    assert!(!possible(
        &r,
        "cache_residual_receipt_window_skip_only_allow"
    ));
    assert!(!additional_property(
        &f,
        &c,
        "EF cache_residual_saved_object_0"
    ));
}

#[test]
fn cache_snapshot_cannot_be_rewritten_by_later_generation() {
    let f = Fixture::new();
    let (c, _) = residual_case(&f, UNKNOWN, "pkg", "", false);
    let anon = c
        .manifest
        .variables
        .keys()
        .find(|s| s.starts_with("cache_other_j0_"))
        .unwrap();
    let raw = std::fs::read_to_string(f.root.join("residual.yml")).unwrap();
    let text = raw.replace("  reader:\n", "      - run: make again\n  reader:\n");
    let mut opt = options(false, false);
    opt.trace_cache_residuals = true;
    let f = Fixture::new();
    let (new, _) = f.check(&[f.put("after.yml", &text)], opt);
    assert!(additional_property(
        &f,
        &new,
        &format!("EF (pc_j0 = done & !{anon} & cache_residual_receipt_window_skip_only_allow)")
    ));
    assert!(additional_property(
        &f,
        &new,
        &format!("EF (pc_j0 = done & {anon} & !object_0)")
    ));
    assert!(!additional_property(
        &f,
        &new,
        "EF (!object_0 & cache_residual_saved_object_0)"
    ));
}

#[test]
fn lineage_receipt_observes_only_the_selected_delivery_at_read_time() {
    let again =
        "      - uses: actions/cache/restore@v4\n        with: {key: k, path: store, version: v1}";
    for early in [true, false] {
        let steps = if early {
            format!("{READ}\n{again}")
        } else {
            format!("{again}\n{READ}")
        };
        let last = if early { 2 } else { 1 };
        for index in [None, Some(0), Some(last)] {
            let f = Fixture::new();
            let mut opts = tracked(false, false);
            opts.lineage_require_untrusted = true;
            opts.lineage_receipt = index.map(|step| [0, step]);
            let (c, _) = build(&f, &steps, "write", opts);
            let via = &c.manifest.lineage.as_ref().unwrap().via_receipt;
            assert_eq!(via.as_ref().map(|r| r.step), index);
            let [a, b] = c.manifest.member_receipts.as_slice() else {
                panic!("two deliveries")
            };
            let [read] = c
                .manifest
                .received_reads
                .as_ref()
                .unwrap()
                .explicit
                .as_slice()
            else {
                panic!("one read")
            };
            let base = format!("{} & {} & pc_j0 = done", a.received, b.received);
            assert!(additional_property(&f, &c, &format!("EF ({base})")));
            let prop = read.member_privileged_untrusted_read.as_deref().unwrap();
            assert_eq!(
                additional_property(&f, &c, &format!("EF ({base} & {prop})")),
                index.is_none() || index == Some(if early { 0 } else { last })
            );
        }
    }
}

#[test]
fn lineage_receipt_rejects_missing_source_or_wrong_site() {
    let f = Fixture::new();
    let file = f.put("source.yml", &consumer(READ, "write"));
    let ir = parser::parse_workflows(&[file]).unwrap();
    for (source, site) in [(false, [0, 0]), (true, [0, 1]), (true, [1, 0])] {
        let mut opts = tracked(false, false);
        if !source {
            opts.trace_lineage = None;
        }
        opts.lineage_receipt = Some(site);
        let err = compiler::compile(ir.clone(), opts).err().unwrap();
        assert!(err.contains("lineage-receipt"), "{err}");
    }
}

#[test]
fn lineage_receipt_defers_the_path_check_until_after_expansion() {
    let f = Fixture::new();
    let mut opts = tracked(false, false);
    opts.lineage_receipt = Some([0, 0]);
    let (c, r) = build(&f, UNKNOWN, "write", opts.clone());
    let trace = c.manifest.lineage.as_ref().unwrap();
    let via = trace.via_receipt.as_ref().unwrap();
    assert_eq!(via.destination, "/workspace/store/item.txt");
    assert!(possible(&r, "received_opaque_member_read"));

    opts.track_received_paths = false;
    opts.trace_received_reads = true;
    let file = f.put("untracked.yml", &consumer(UNKNOWN, "write"));
    let err = compiler::compile(parser::parse_workflows(&[file]).unwrap(), opts)
        .err()
        .unwrap();
    assert!(err.contains("lineage-receipt"), "{err}");
}

#[test]
fn grouped_edges_require_per_edge_and_retain_the_observed_properties() {
    use workflow_smv::ir::OpaqueFlow::PerEdge;
    let f = Fixture::new();
    let path = f.put(
        "member.yml",
        &consumer(
            "      - run: make\n      - run: cat x.txt\n      - run: cat y.txt",
            "write",
        ),
    );
    let input = parser::parse_workflows(&[path]).unwrap();
    let mut opts = two_input_opts(true, false);
    opts.group_opaque_edges = true;
    opts.opaque_flow = None;
    let err = compiler::compile(input.clone(), opts.clone())
        .err()
        .unwrap();
    assert!(err.contains("group-opaque-edges"));
    for tagged in [false, true] {
        opts.trace_lineage = tagged.then(|| "object_0:item.txt".to_string());
        opts.opaque_flow = Some(PerEdge);
        opts.group_opaque_edges = false;
        let before = compiler::compile(input.clone(), opts.clone()).unwrap();
        opts.group_opaque_edges = true;
        let after = compiler::compile(input.clone(), opts.clone()).unwrap();
        assert_eq!(before.manifest.properties, after.manifest.properties);
        let n = after
            .manifest
            .opaque_reads
            .as_ref()
            .unwrap()
            .path_choices
            .as_ref()
            .unwrap()
            .len();
        let count = |c: &compiler::Compiled| {
            c.manifest
                .variables
                .keys()
                .filter(|k| k.starts_with("depends_"))
                .count()
        };
        assert!(n >= 3);
        assert_eq!(count(&before), n * n);
        assert_eq!(count(&after), n * if tagged { 5 } else { 2 });
        assert_eq!(after.smv.contains("depends_class1_to_"), tagged);
        assert!(!after.smv.contains("lineage_flow_j0_s1_in_0_class_"));
    }
}
