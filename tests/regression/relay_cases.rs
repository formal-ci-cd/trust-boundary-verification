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
