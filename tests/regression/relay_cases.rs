//! 復元先の子を他の命令が名指ししなくても，再保存時の在庫に結び付ける．
use super::*;
use workflow_smv::smv::atom;

const SOURCE: &str = r#"on: push
jobs:
  bridge:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with:
          key: upstream
          path: basket
          version: v1
      - uses: actions/upload-artifact@v4
        with:
          name: parcel
          path: basket
  forward:
    needs: bridge
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: parcel
          path: unpack
      - uses: actions/cache/save@v4
        with:
          key: downstream
          path: unpack
          version: v2
  reader:
    needs: forward
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: actions/cache/restore@v4
        with:
          key: downstream
          path: unpack
          version: v2
      - run: cat unpack/sub/sample.txt
"#;

fn scenario() -> Restrictions {
    serde_json::from_value(serde_json::json!({
        "trace_uses":true, "repository_default_write":false, "operation_outcome":true,
        "runs":[{"run":"run0","event":"push","base_branch":"main","default_branch":"main"}],
        "cache_inventory_complete":true,
        "cache_inventory":[{
            "id":"stock","key":"upstream","version":"v1","created_order":1,
            "scope":{"branch":"main"},"path":"/workspace/basket","untrusted":true,
            "members":[{"relative_path":"sub/sample.txt","contents":["violet\n"]}]
        }]
    }))
    .unwrap()
}

fn check_relay(text: &str, reaches: bool) {
    let f = Fixture::new();
    let p = f.put("relay.yml", text);
    let (c, _) = f.check(&[p], scenario());
    let site = c
        .manifest
        .use_sites
        .iter()
        .find(|u| {
            u.kind == "file-read" && u.file.as_deref() == Some("/workspace/unpack/sub/sample.txt")
        })
        .unwrap();
    let joint = format!(
        "{} & {} & {} = {}",
        site.privileged_symbol,
        site.content_flag.as_ref().unwrap(),
        site.content_value.as_ref().unwrap(),
        atom("violet\n")
    );
    assert_eq!(
        !additional_property(&f, &c, &format!("AG !({joint})")),
        reaches
    );
    if reaches {
        assert!(
            !c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "cache-inventory-layout")
        );
        for (j, root) in ["basket", "unpack"].iter().enumerate() {
            let file = format!(
                "file_j{j}_{}",
                atom(&format!("/workspace/{root}/sub/sample.txt"))
            );
            assert!(
                c.manifest
                    .members
                    .iter()
                    .any(|m| m.source_file.as_ref() == Some(&file)
                        && m.relative_path == "sub/sample.txt")
            );
        }
    }
}

#[test]
fn two_relays_preserve_member_value_and_origin_without_local_reads() {
    check_relay(SOURCE, true);
}

#[test]
fn skipped_reference_after_save_does_not_change_either_relay() {
    for path in ["basket/sub/sample.txt", "basket/unrelated.txt"] {
        let extra = format!("      - run: cat {path}\n        if: false\n  forward:");
        check_relay(&SOURCE.replace("  forward:", &extra), true);
    }
}

#[test]
fn relay_never_materializes_a_skipped_or_unselected_source() {
    for text in [
        SOURCE.replacen("        with:", "        if: false\n        with:", 1),
        SOURCE.replace("key: upstream", "key: missing"),
        SOURCE.replace("version: v1", "version: other"),
        SOURCE.replace("version: v1", "version: v1\n          lookup-only: true"),
        SOURCE.replace(
            "name: parcel\n          path: unpack",
            "name: absent\n          path: unpack",
        ),
        SOURCE.replace(
            "path: basket\n  forward:",
            "path: |\n            basket\n            !basket/sub/sample.txt\n  forward:",
        ),
    ] {
        check_relay(&text, false);
    }
}

// The only concrete filename is used at the end, after the unnamed relay.
const LATE_NAME: &str = r#"on: push
jobs:
  start:
    runs-on: ubuntu-latest
    steps:
      - run: make all
      - uses: actions/upload-artifact@v4
        with:
          name: input
          path: staging/
  middle:
    needs: start
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: input
          path: box
      - uses: actions/cache/save@v4
        with:
          key: parcel
          path: box/
  end:
    needs: middle
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with:
          key: parcel
          path: box/
      - run: cat box/sub/item.txt
"#;

fn late_name_model(f: &Fixture, text: &str, trace: bool) -> compiler::Compiled {
    let path = f.put("input.yml", text);
    let ir = parser::parse_workflows(&[path]).unwrap();
    let mut opts = scenario();
    opts.cache_inventory.clear();
    opts.trace_member_receipts = true;
    let base = compiler::compile(ir.clone(), opts.clone()).unwrap();
    if !trace {
        return base;
    }
    let src = base
        .manifest
        .objects
        .iter()
        .find(|o| o.name == "input")
        .unwrap();
    opts.trace_lineage = Some(format!("{}:sub/item.txt", src.id));
    compiler::compile(ir, opts).unwrap()
}

#[test]
fn late_member_is_demanded_across_an_unnamed_relay() {
    for (text, ok) in [
        (LATE_NAME.to_string(), true),
        (
            LATE_NAME.replace("make all", "make all\n        if: false"),
            false,
        ),
        (LATE_NAME.replace("make all", "echo nothing"), false),
        (
            LATE_NAME.replace(
                "cat box/sub/item.txt",
                "echo amber > box/sub/item.txt\n      - run: cat box/sub/item.txt",
            ),
            false,
        ),
    ] {
        let f = Fixture::new();
        let c = late_name_model(&f, &text, true);
        let manifest = &c.manifest;
        let site = manifest
            .use_sites
            .iter()
            .find(|s| s.kind == "file-read")
            .unwrap();
        let tag = &manifest.lineage.as_ref().unwrap().reads[&site.symbol];
        let receipts = manifest
            .member_receipts
            .iter()
            .filter(|r| r.key.relative_path == "sub/item.txt")
            .map(|r| r.received.as_str())
            .collect::<Vec<_>>();
        assert_eq!(receipts.len(), 2);
        let joint = format!(
            "({} & {tag} & {})",
            receipts.join(" & "),
            site.content_flag.as_ref().unwrap()
        );
        // version が一致しない初期状態を含む．EF が全初期状態で成り立つことと，
        // いずれかの初期状態に成立例があることは異なる．
        assert_eq!(!additional_property(&f, &c, &format!("AG !{joint}")), ok);
        if ok {
            assert!(!additional_property(&f, &c, &format!("EF {joint}")));
        }
    }
}

#[test]
fn missing_or_excluded_routes_do_not_seed_upstream_files() {
    for text in [
        LATE_NAME.replace(
            "name: input\n          path: box",
            "name: another\n          path: box",
        ),
        LATE_NAME.replace(
            "path: staging/",
            "path: |\n            staging/\n            !staging/sub/item.txt",
        ),
        LATE_NAME.replace("sub/item.txt", ".hidden/item.txt"),
        LATE_NAME.replace("cat box/sub/item.txt", "echo unused"),
        LATE_NAME.replace(
            "key: parcel\n          path: box/\n      - run:",
            "key: parcel\n          path: box/\n          lookup-only: true\n      - run:",
        ),
    ] {
        let f = Fixture::new();
        let c = late_name_model(&f, &text, false);
        let src = c
            .manifest
            .objects
            .iter()
            .find(|o| o.name == "input")
            .unwrap();
        assert!(
            !c.manifest
                .members
                .iter()
                .any(|m| m.object == src.id && m.relative_path.ends_with("item.txt")),
            "{text}"
        );
    }
}

#[test]
fn relay_demand_changes_root_by_path_components() {
    for (layout, archive, read, relative) in [
        ("box", "box/sub/", "box/sub/item.txt", "item.txt"),
        (
            "box/sub",
            "box/",
            "box/sub/sub/item.txt",
            "sub/sub/item.txt",
        ),
    ] {
        let text = LATE_NAME
            .replace("path: box/", &format!("path: {archive}"))
            .replace("path: box\n", &format!("path: {layout}\n"))
            .replace("cat box/sub/item.txt", &format!("cat {read}"));
        let f = Fixture::new();
        let c = late_name_model(&f, &text, true);
        let m = &c.manifest;
        let middle = m.objects.iter().find(|o| o.name == "parcel").unwrap();
        let record = m
            .member_receipts
            .iter()
            .find(|r| r.key.object == middle.id && r.key.relative_path == relative)
            .unwrap();
        assert_eq!(record.key.destination, format!("/workspace/{read}"));
        let site = m.use_sites.iter().find(|s| s.kind == "file-read").unwrap();
        let origin = &m.lineage.as_ref().unwrap().reads[&site.symbol];
        assert!(!additional_property(
            &f,
            &c,
            &format!("AG !({} & {origin})", record.received)
        ));
    }
    let f = Fixture::new();
    let c = late_name_model(
        &f,
        &LATE_NAME.replacen("path: box\n", "path: boxes\n", 1),
        false,
    );
    let start = c
        .manifest
        .objects
        .iter()
        .find(|o| o.name == "input")
        .unwrap();
    assert!(
        !c.manifest
            .members
            .iter()
            .any(|m| m.object == start.id && m.relative_path == "sub/item.txt")
    );
}

#[test]
fn a_restored_file_reuploaded_by_name_has_no_invented_child() {
    let template = r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: |
          mkdir -p store
          echo amber > store/item.txt
      - uses: actions/cache/save@v4
        with:
          path: store
          key: source
  pass:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with:
          path: store
          key: source
      - uses: actions/upload-artifact@v4
        with:
          path: store/item.txt
          name: piece
  end:
    needs: pass
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          path: target
          name: piece
      - run: cat target/item.txt
"#;
    for nested in [false, true] {
        let text = if nested {
            template.replace(
                "mkdir -p store\n          echo amber > store/item.txt",
                "mkdir -p store/item.txt\n          echo amber > store/item.txt/item.txt",
            )
        } else {
            template.to_owned()
        };
        let f = Fixture::new();
        let c = late_name_model(&f, &text, false);
        let m = &c.manifest;
        let object = m.objects.iter().find(|x| x.name == "piece").unwrap();
        let child = format!(
            "file_j{}_{}",
            object.job.unwrap(),
            atom("/workspace/store/item.txt/item.txt")
        );
        assert_eq!(m.variables.contains_key(&child), nested);
        let flag = m
            .member_receipts
            .iter()
            .find(|t| t.key.object == object.id && t.key.relative_path == "item.txt")
            .unwrap();
        assert!(!additional_property(
            &f,
            &c,
            &format!("AG !{}", flag.received)
        ));
    }
}

#[test]
fn lineage_receipt_preserves_resaved_member_through_both_relays() {
    let f = Fixture::new();
    let p = f.put("relay.yml", SOURCE);
    let ir = parser::parse_workflows(&[p]).unwrap();
    let mut opts = scenario();
    opts.trace_member_receipts = true;
    let plain = compiler::compile(ir.clone(), opts.clone()).unwrap();
    let source = plain
        .manifest
        .member_receipts
        .iter()
        .find(|e| e.key.job == 0 && e.key.relative_path == "sub/sample.txt")
        .unwrap();
    opts.trace_lineage = Some(format!("{}:sub/sample.txt", source.key.object));
    opts.lineage_receipt = Some([0, 0]);
    opts.lineage_require_untrusted = true;
    opts.track_received_paths = true;
    let c = compiler::compile(ir, opts).unwrap();
    let r = &c.manifest.received_reads.as_ref().unwrap().explicit;
    let [read] = r.as_slice() else {
        panic!("one read")
    };
    let prop = read.member_privileged_untrusted_read.as_deref().unwrap();
    assert!(additional_property(
        &f,
        &c,
        &format!("EF ({prop} & pc_j2 = done)")
    ));
}
