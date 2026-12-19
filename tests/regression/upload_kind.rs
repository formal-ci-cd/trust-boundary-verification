use super::*;

const YAML: &str = r#"on: pull_request
jobs:
  produce:
    runs-on: ubuntu-latest
    steps:
      - run: make
      - uses: actions/upload-artifact@v4
        with:
          name: example
          path: out/pkg
  receive:
    needs: produce
    permissions:
      contents: write
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: example
          path: dest
      - run: make
      - run: cat answer.txt
"#;

fn options() -> Restrictions {
    Restrictions {
        branch_upload_kind: true,
        trace_object_receipts: true,
        trace_member_receipts: true,
        ..Default::default()
    }
}
fn compile(f: &Fixture, text: &str, settings: Restrictions) -> compiler::Compiled {
    compiler::compile(
        parser::parse_workflows(&[f.put("a.yml", text)]).unwrap(),
        settings,
    )
    .unwrap()
}
fn reaches(f: &Fixture, c: &compiler::Compiled, expr: &str) -> bool {
    !additional_property(f, c, &format!("AG !({expr})"))
}

#[test]
fn typed_member_needs_the_regular_case_but_receiving_the_object_does_not() {
    let f = Fixture::new();
    let model = compile(&f, YAML, options());
    let map = &model.manifest;
    let kind = &map.upload_kind_conditions.as_ref().unwrap()["object_0"];
    let member = &map.member_receipts[0];
    let any = &map.object_receipts[0];
    assert_eq!(member.key.relative_path, "pkg");
    assert_eq!(member.key.destination, "/workspace/dest/pkg");
    let has = &member.received;
    let obj = &any.received;
    assert!(reaches(&f, &model, &format!("{has} & {kind} & {obj}")));
    assert!(reaches(&f, &model, &format!("!{kind} & {obj} & !{has}")));
    assert!(!reaches(&f, &model, &format!("{has} xor ({kind} & {obj})")));
    assert!(reaches(
        &f,
        &model,
        &format!("{kind} & pc_j0 = done & !object_0")
    ));
}

#[test]
fn a_shape_cannot_generate_files_nor_rescue_a_skipped_transfer() {
    for (index, what) in [
        "run: make",
        "uses: actions/upload-artifact@v4",
        "uses: actions/download-artifact@v4",
    ]
    .iter()
    .enumerate()
    {
        let f = Fixture::new();
        let case = YAML.replacen(what, &format!("if: false\n        {what}"), 1);
        let model = compile(&f, &case, options());
        let has = &model.manifest.member_receipts[0].received;
        assert!(!reaches(&f, &model, has));
        assert_eq!(reaches(&f, &model, "object_0"), index == 2);
        assert!(reaches(&f, &model, "pc_j0 = done"));
    }
}

#[test]
fn one_kind_input_is_shared_across_two_saves_but_not_two_paths() {
    let yaml = YAML.replace(
        "  receive:",
        r#"      - uses: actions/upload-artifact@v4
        with: {name: second, path: out/pkg}
      - uses: actions/upload-artifact@v4
        with: {name: separate, path: other/pkg}
  receive:"#,
    );
    let f = Fixture::new();
    let model = compile(&f, &yaml, options());
    let map = model.manifest.upload_kind_conditions.as_ref().unwrap();
    assert_eq!(map.len(), 3);
    assert_eq!(map["object_0"], map["object_1"]);
    assert_ne!(map["object_0"], map["object_2"]);
    let [a, b, _] = model.manifest.members.as_slice() else {
        panic!()
    };
    assert!(reaches(
        &f,
        &model,
        &format!("{} & {}", a.presence, b.presence)
    ));
    assert!(!reaches(
        &f,
        &model,
        &format!("object_0 & object_1 & ({} xor {})", a.presence, b.presence)
    ));
}

#[test]
fn the_hypothesis_excludes_existing_members_directory_evidence_and_cache() {
    for yaml in [
        YAML.replace("out/pkg", "out/pkg/"),
        YAML.replace("out/pkg", "out/*"),
        YAML.replace("out/pkg", "out/.pkg"),
        YAML.replace("out/pkg", "/workspace"),
        YAML.replacen("run: make", "run: echo blue > out/pkg", 1),
        YAML.replacen("run: make", "run: echo blue > out/pkg/item.txt", 1),
        YAML.replacen(
            "run: make",
            "run: |\n          mkdir -p out/pkg\n          make",
            1,
        ),
        YAML.replacen(
            "run: make",
            "run: make\n        working-directory: out/pkg",
            1,
        ),
        YAML.replace("upload-artifact@v4", "cache/save@v4")
            .replace("name: example", "key: example"),
    ] {
        let f = Fixture::new();
        let model = compile(&f, &yaml, options());
        assert_eq!(model.manifest.objects.len(), 1, "{yaml}");
        assert!(
            model.manifest.upload_kind_conditions.unwrap().is_empty(),
            "{yaml}"
        );
    }
}

#[test]
fn derived_read_stays_conditional_on_source_shape_and_opaque_read() {
    for forbid in [false, true] {
        let f = Fixture::new();
        let model = compile(
            &f,
            YAML,
            Restrictions {
                trace_lineage: Some("object_0:pkg".into()),
                lineage_receipt: Some([1, 0]),
                l2_site: Some([1, 2]),
                trace_write_scopes: vec!["contents".into()],
                opaque_flow: Some(workflow_smv::ir::OpaqueFlow::PerOutput),
                no_opaque_reads: forbid,
                ..options()
            },
        );
        let kind = &model.manifest.upload_kind_conditions.as_ref().unwrap()["object_0"];
        use std::process::{Command, Stdio};
        // check_fsm の全域性検査と切り離し，同一初期条件で安全性の3式を照合する．
        let code = model.smv.split("\nCTLSPEC ").next().unwrap();
        f.put("questions.smv", &format!("{code}\nDEFINE\n  q_start := TRUE;\n  q_leak := (l2_target & !{kind});\n  q_answer := l2_target;\n"));
        let questions = ["q_start", "q_leak", "q_answer"];
        let mut commands = String::from(
            "set cone_of_influence\nread_model -i questions.smv\ngo\ndynamic_var_ordering -e sift\n",
        );
        for q in questions {
            commands.push_str(&format!("check_invar -s backward -p \"!{q}\"\n"));
        }
        commands.push_str("quit -x\n");
        let input = f.put("requests", &commands);
        let output = Command::new("NuSMV")
            .current_dir(&f.root)
            .arg("-int")
            .stdin(Stdio::from(fs::File::open(input).unwrap()))
            .output()
            .unwrap();
        let log = String::from_utf8(output.stdout).unwrap();
        let err = String::from_utf8_lossy(&output.stderr);
        assert!(
            output.status.success()
                && !err.to_lowercase().contains("error")
                && !log.to_lowercase().contains("error"),
            "{err} {log}"
        );
        let rows: Vec<_> = log
            .lines()
            .filter_map(|s| {
                s.split_once("-- invariant ")
                    .map(|(_, result)| result.split_whitespace().collect::<Vec<_>>().join(" "))
            })
            .collect();
        assert_eq!(
            rows,
            [
                "!q_start is false",
                "!q_leak is true",
                if forbid {
                    "!q_answer is true"
                } else {
                    "!q_answer is false"
                }
            ]
        );
    }
}

#[test]
fn optional_file_kind_must_not_erase_the_original_collection_receipts() {
    for merge in [true, false] {
        let yaml = YAML
            .replace(
                "  receive:",
                r#"      - uses: actions/upload-artifact@v4
        with: {name: second, path: other/pkg}
  receive:"#,
            )
            .replace(
                "          name: example\n          path: dest",
                &format!("          merge-multiple: {merge}\n          path: dest"),
            );
        let f = Fixture::new();
        let c = compile(&f, &yaml, options());
        let old = compile(
            &f,
            &yaml,
            Restrictions {
                branch_upload_kind: false,
                ..options()
            },
        );
        let keys = |m: &compiler::Manifest| {
            m.object_receipts
                .iter()
                .map(|x| x.key.clone())
                .collect::<Vec<_>>()
        };
        assert!(!old.manifest.object_receipts.is_empty());
        assert_eq!(keys(&c.manifest), keys(&old.manifest));
        assert_eq!(c.manifest.upload_kind_conditions.unwrap().is_empty(), merge);
        assert_eq!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "upload-kind-overlap"),
            merge
        );
    }
}

#[test]
fn mkdir_hints_distinguish_quotes_separators_and_comments() {
    for (command, path, directory) in [
        ("mkdir -p out/pkg; make", "out/pkg", true),
        ("mkdir -p \"out/pkg data\"", "out/pkg data", true),
        (
            "mkdir -p '${{ github.workspace }}/out/pkg'",
            "out/pkg",
            true,
        ),
        ("mkdir -p out/pkg/child", "out/pkg", true),
        ("mkdir -p \"$GITHUB_WORKSPACE/out/pkg\"", "out/pkg", true),
        ("mkdir -p ${GITHUB_WORKSPACE}/out/pkg", "out/pkg", true),
        ("mkdir -p '$GITHUB_WORKSPACE/out/pkg'", "out/pkg", false),
        ("mkdir -p \\$GITHUB_WORKSPACE/out/pkg", "out/pkg", false),
        ("mkdir -p other # out/pkg", "out/pkg", false),
        ("mkdir -p other; mkdir -p out/pkg", "out/pkg", true),
        ("mkdir -p 'other # out/pkg'", "out/pkg", false),
    ] {
        let f = Fixture::new();
        let text = YAML
            .replace("path: out/pkg", &format!("path: '{path}'"))
            .replacen(
                "run: make",
                &format!("run: |\n          {command}\n          make"),
                1,
            );
        let auto = compile(&f, &text, options());
        assert_eq!(
            auto.manifest.upload_kind_conditions.unwrap().is_empty(),
            directory,
            "{command}"
        );
        let explicit = compiler::compile(
            parser::parse_workflows(&[f.put("b.yml", &text)]).unwrap(),
            Restrictions {
                branch_upload_kind: false,
                upload_file_roots: vec![workflow_smv::ir::UploadFileRoot {
                    job: 0,
                    step: 1,
                    path: format!("/workspace/{path}"),
                }],
                ..options()
            },
        );
        assert_eq!(explicit.is_err(), directory, "{command}");
        if let Err(e) = explicit {
            assert!(e.contains("upload_file_roots"), "{e}");
        }
    }
}

#[test]
fn typed_member_propagates_across_a_relay_without_observation_side_effects() {
    let yaml = YAML.replace(
        "      - run: make\n      - run: cat answer.txt",
        r#"      - uses: actions/upload-artifact@v4
        with: {name: again, path: dest/}
  third:
    needs: receive
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with: {name: again, path: final}"#,
    );
    for tracking in [false, true] {
        let f = Fixture::new();
        let c = compile(
            &f,
            &yaml,
            Restrictions {
                track_received_paths: tracking,
                ..options()
            },
        );
        let kind = &c.manifest.upload_kind_conditions.as_ref().unwrap()["object_0"];
        let member = c
            .manifest
            .member_receipts
            .iter()
            .find(|m| m.key.object == "object_1")
            .unwrap();
        assert_eq!(member.key.destination, "/workspace/final/pkg");
        assert!(reaches(&f, &c, &member.received));
        assert!(!reaches(&f, &c, &format!("{} & !{kind}", member.received)));
    }
}
