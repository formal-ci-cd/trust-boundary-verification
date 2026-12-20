use super::*;
use workflow_smv::parser::{PathModel, PathOptions};

const ALIAS: &str = include_str!("../../experiments/provenance/v75/examples/two-sym.yml");
const FIXED: &str = include_str!("../../experiments/provenance/v75/examples/name-sym.yml");
const DISJOINT: &str = include_str!("../../experiments/provenance/v75/examples/cache-sym.yml");
const INDIRECT: &str = include_str!("../../experiments/provenance/v75/examples/read-base.yml");

fn model(f: &Fixture, y: &str, mut r: Restrictions) -> Result<compiler::Compiled, String> {
    let ir = parser::parse_with_path_options(
        &[f.put("input.yml", y)],
        Some(20),
        &Default::default(),
        None,
        false,
        None,
        PathOptions {
            abstract_cache_dirs: true,
            path_model: Some(PathModel::Producer),
        },
    )?;
    r.trace_object_receipts = true;
    r.trace_member_receipts = true;
    compiler::compile(ir, r)
}
fn l2(f: &Fixture, y: &str, read: usize, off: bool) -> compiler::Compiled {
    model(
        f,
        y,
        Restrictions {
            assume_upload_input: true,
            operation_outcome: Some(true),
            opaque_flow: Some(workflow_smv::ir::OpaqueFlow::PerOutput),
            runs: vec![RunRestriction {
                run: "run0".into(),
                fork: Some(false),
                ..Default::default()
            }],
            trace_lineage: Some("object_0:item.txt".into()),
            lineage_receipt: Some([0, 0]),
            l2_site: Some([0, read]),
            no_opaque_reads: off,
            trace_write_scopes: vec!["contents".into()],
            ..Default::default()
        },
    )
    .unwrap()
}
fn reach(f: &Fixture, c: &compiler::Compiled, q: &str) -> bool {
    super::cache_file_roots::check_relay(f, c, q)
}
#[test]
fn literal_and_distinct_outputs_can_coincide_or_differ() {
    for y in [ALIAS, FIXED] {
        let f = Fixture::new();
        let c = l2(&f, y, 2, false);
        assert!(reach(&f, &c, "l2_target"));
        let different = if y == ALIAS {
            "path_class_0 != path_class_1"
        } else {
            "path_class_0 != 0"
        };
        assert!(reach(&f, &c, &format!("object_0 & ({different})")));
        assert!(!reach(&f, &c, &format!("transfer & ({different})")));
    }
}
#[test]
fn observation_is_not_an_instruction_or_proof_of_use() {
    for y in [
        INDIRECT,
        include_str!("../../experiments/provenance/v75/examples/read-extra.yml"),
    ] {
        let f = Fixture::new();
        for off in [false, true] {
            let c = l2(&f, y, 3, off);
            assert!(reach(&f, &c, "transfer"));
            assert_eq!(reach(&f, &c, "l2_target"), !off);
            assert!(!reach(&f, &c, "l2_target & !member_receipt_0_untrusted"));
        }
    }
}
#[test]
fn cache_fixed_component_and_finite_values_constrain_version() {
    for (dst, closed, expected) in [
        ("other/blue", false, false),
        ("store/blue", false, true),
        ("store/blue-extra", false, true),
        ("store/blue-extra", true, false),
        ("store/blue", true, true),
        ("store/blue/more", false, false),
    ] {
        let f = Fixture::new();
        let y = DISJOINT.replace("other/blue", dst);
        let mut r = Restrictions::default();
        if closed {
            r.path_values = ["blue".into(), "red".into()].into()
        }
        let c = model(&f, &y, r).unwrap();
        assert!(reach(&f, &c, "object_0"));
        assert_eq!(reach(&f, &c, "transfer"), expected, "{dst} {closed}");
    }
}
#[test]
fn observer_never_implies_existence_or_bypasses_exclusions() {
    let f = Fixture::new();
    for (file, expected) in [("ok", true), (".hidden", false), ("excluded", false)] {
        let y = r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: make
      - uses: actions/upload-artifact@v4
        with:
          path: |
            out/
            !out/excluded
"#;
        let c = model(
            &f,
            y,
            Restrictions {
                observe_members: vec![format!("object_0:{file}")],
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(
            c.manifest.members.iter().any(|m| m.relative_path == file),
            expected
        );
        assert!(reach(&f, &c, "pc_j0 = done & !object_0"));
        if expected {
            assert!(reach(&f, &c, "object_0"));
        }
        for bad in [
            "object_0:../x",
            "object_0:/abs",
            "object_0:*",
            "object_2:foo",
        ] {
            assert!(
                model(
                    &f,
                    y,
                    Restrictions {
                        observe_members: vec![bad.into()],
                        ..Default::default()
                    }
                )
                .is_err()
            );
        }
    }
}

#[test]
fn name_collisions_and_overwrite_share_the_download_equality() {
    let f = Fixture::new();
    let y = FIXED.replace(
        "  consume:",
        r#"      - uses: actions/upload-artifact@v4
        with:
          name: pkg-blue
          path: other/item.txt
  consume:"#,
    );
    let settings = || Restrictions {
        assume_upload_input: true,
        operation_outcome: Some(true),
        ..Default::default()
    };
    let c = model(&f, &y, settings()).unwrap();
    assert!(reach(&f, &c, "object_0 & object_1"));
    assert!(!reach(&f, &c, "object_0 & object_1 & path_class_0 = 0"));
    let c = model(
        &f,
        &y.replace(
            "          name: pkg-blue\n          path: other",
            "          name: pkg-blue\n          overwrite: true\n          path: other",
        ),
        settings(),
    )
    .unwrap();
    assert!(reach(&f, &c, "!object_0 & object_1 & path_class_0 = 0"));
    assert!(!reach(&f, &c, "!object_0 & object_1 & path_class_0 != 0"));
}
#[test]
fn finite_concatenation_requires_compatible_class_assignments() {
    let f = Fixture::new();
    let text = ALIAS
        .replace("name: pkg-", "name: ")
        .replace(
            "steps.make.outputs.x }}\n          path:",
            "steps.make.outputs.x }}-b\n          path:",
        )
        .replace(
            "name: ${{ needs.produce.outputs.y }}",
            "name: a-${{ needs.produce.outputs.y }}",
        );
    for (values, expected) in [(["a", "b"], true), (["a", "c"], false)] {
        let c = model(
            &f,
            &text,
            Restrictions {
                path_values: values.into_iter().map(String::from).collect(),
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(reach(&f, &c, "transfer"), expected);
    }
}
