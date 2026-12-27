use super::*;
use PathModel::{External, Producer};
use workflow_smv::{
    ir::Operation,
    parser::{PathModel, PathOptions},
    smv::atom,
};

const INPUT: &str = r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - id: pack
        run: echo "label=$(generate)" >> "$GITHUB_OUTPUT"
      - uses: actions/upload-artifact@v4
        with:
          name: package-${{ steps.pack.outputs.label }}
          path: dist/${{ steps.pack.outputs.label }}.zip
"#;
fn compile(f: &Fixture, text: &str, mode: Option<PathModel>) -> compiler::Compiled {
    let ir = parser::parse_with_path_options(
        &[f.put("source.yml", text)],
        Some(16),
        &Default::default(),
        None,
        false,
        None,
        PathOptions {
            abstract_cache_dirs: true,
            path_model: mode,
        },
    )
    .unwrap();
    compiler::compile(
        ir,
        Restrictions {
            assume_upload_input: true,
            trace_object_receipts: true,
            ..Default::default()
        },
    )
    .unwrap()
}
fn reaches(f: &Fixture, c: &compiler::Compiled, expr: &str) -> bool {
    !additional_property(f, c, &format!("AG !({expr})"))
}
#[test]
fn optional_token_is_shared_by_path_and_name() {
    let f = Fixture::new();
    assert!(compile(&f, INPUT, None).manifest.objects.is_empty());
    let c = compile(&f, INPUT, Some(Producer));
    let step = &c.manifest.ir.jobs[0].steps[1];
    let [arg] = step.path_inputs.as_slice() else {
        panic!("{:?}", step.operations)
    };
    let [o] = c.manifest.objects.as_slice() else {
        panic!()
    };
    assert_eq!(o.name, format!("package-{}", arg.value));
    assert!(
        matches!(&step.operations[0],Operation::Upload{paths,..} if paths==&[format!("/workspace/dist/{}.zip",arg.value)])
    );
    assert!(reaches(&f, &c, &o.id));
    assert!(!reaches(
        &f,
        &c,
        &format!(
            "{} & (!path_available_{} | outcome_j0_s0 != {})",
            o.id,
            arg.value,
            atom("success")
        )
    ));
    assert!(reaches(
        &f,
        &c,
        &format!(
            "outcome_j0_s0 = {} & !path_available_{}",
            atom("success"),
            arg.value
        )
    ));
}

#[test]
fn skipped_and_failed_generator_are_not_sources() {
    for (guard, outcome) in [("false", "skipped"), ("true", "failure")] {
        let f = Fixture::new();
        let text = INPUT
            .replace("id: pack", &format!("id: pack\n        if: {guard}"))
            .replace("        with:", "        if: always()\n        with:");
        let c = compile(&f, &text, Some(Producer));
        let state = format!("outcome_j0_s0 = {}", atom(outcome));
        assert!(reaches(&f, &c, &state));
        assert!(!reaches(&f, &c, &format!("{state} & object_0")));
    }
}

#[test]
fn repeated_reference_is_stable_and_different_steps_are_distinct() {
    let f = Fixture::new();
    let text = format!(
        "{INPUT}{}",
        INPUT
            .split_once("    steps:\n")
            .unwrap()
            .1
            .replace("id: pack", "id: other")
            .replace("steps.pack", "steps.other")
    );
    let c = compile(&f, &text, Some(Producer));
    assert_ne!(c.manifest.objects[0].name, c.manifest.objects[1].name);
    let text = format!(
        "{INPUT}      - uses:{}",
        INPUT
            .split_once("      - uses:")
            .unwrap()
            .1
            .replace("package-", "other-")
    );
    let c = compile(&f, &text, Some(Producer));
    assert!(reaches(&f, &c, "path_ready_j0_s1 & path_ready_j0_s2"));
    assert!(!reaches(&f, &c, "path_ready_j0_s1 != path_ready_j0_s2"));
}

#[test]
fn same_origin_through_needs_can_transfer_but_other_key_cannot() {
    let f = Fixture::new();
    let text = INPUT.replace(
        "    steps:",
        "    outputs:\n      id: ${{ steps.pack.outputs.label }}\n    steps:",
    ) + r#"  use:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: package-${{ needs.build.outputs.id }}
          path: target/${{ needs.build.outputs.id }}
"#;
    let c = compile(&f, &text, Some(Producer));
    let [r] = c.manifest.object_receipts.as_slice() else {
        panic!("{:?}", c.manifest.ir.diagnostics)
    };
    assert!(reaches(&f, &c, &r.received));
    assert!(!reaches(&f, &c, &format!("{} & pc_j0 != done", r.received)));
    for bad in [
        text.replace(
            "      name: package-${{ needs.",
            "      name: other-${{ needs.",
        ),
        text.replace("    needs: build", ""),
        text.replace("needs.build.outputs.id", "needs.build.outputs.wrong"),
    ] {
        assert!(
            compile(&f, &bad, Some(External))
                .manifest
                .object_receipts
                .is_empty()
        );
    }
}
#[test]
fn unsupported_source_boundaries_are_not_silently_filled() {
    let f = Fixture::new();
    let opaque = INPUT.replace(
        "run: echo \"label=$(generate)\" >> \"$GITHUB_OUTPUT\"",
        "uses: lab/opaque@v1",
    );
    let env = INPUT.replace("steps.pack.outputs.label", "env.OUTPUT_DIR");
    for text in [&opaque, &env] {
        assert!(
            compile(&f, text, Some(Producer))
                .manifest
                .objects
                .is_empty()
        );
        let c = compile(&f, text, Some(External));
        assert_eq!(c.manifest.objects.len(), 1);
        assert!(
            c.manifest
                .ir
                .diagnostics
                .iter()
                .any(|d| d.code == "external-path-assumption")
        );
    }
    for text in [
        INPUT.replace("steps.pack.", "steps.other."),
        INPUT.replace("steps.pack.outputs.label", "secrets.NAME"),
        INPUT.replace("steps.pack.outputs.label", "steps.pack.outputs.0"),
        INPUT.replace("dist/", "../../dist/"),
        INPUT.replace(
            "run: echo \"label=$(generate)\" >> \"$GITHUB_OUTPUT\"",
            "run: echo ok",
        ),
        INPUT.replace("id: pack", "id: other"),
    ] {
        assert!(
            compile(&f, &text, Some(External))
                .manifest
                .objects
                .is_empty(),
            "{text}"
        );
    }
}
#[test]
fn opaque_env_write_requires_success_and_is_not_a_constant() {
    let f = Fixture::new();
    let text = INPUT
        .replace("GITHUB_OUTPUT", "GITHUB_ENV")
        .replace("steps.pack.outputs.label", "env.label");
    let c = compile(&f, &text, Some(Producer));
    assert!(reaches(&f, &c, "object_0"));
    assert!(!reaches(
        &f,
        &c,
        &format!("object_0 & outcome_j0_s0 != {}", atom("success"))
    ));
}
#[test]
fn temp_glob_requires_a_fixed_prefix() {
    for (raw, ok) in [
        ("/tmp/test-*", true),
        ("/tmp/*", false),
        ("/tmp/*secret", false),
        ("/tmp/../escape", false),
    ] {
        let f = Fixture::new();
        let text = format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/upload-artifact@v4\n        with:\n          path: {raw}\n"
        );
        let c = compile(&f, &text, None);
        assert_eq!(c.manifest.objects.len(), usize::from(ok), "{raw}");
    }
}

#[test]
fn repeated_diagnostic_does_not_suppress_matrix_instances() {
    let f = Fixture::new();
    let text=INPUT.replace("runs-on: ubuntu-latest","strategy:\n      matrix:\n        os: [ubuntu-latest, windows-latest, macos-latest]\n    runs-on: ${{ matrix.os }}");
    let c = compile(&f, &text, Some(Producer));
    assert_eq!(c.manifest.objects.len(), 3);
    assert_eq!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .filter(|d| d.code == "workspace-path")
            .count(),
        1
    );
    assert!(
        c.manifest
            .ir
            .jobs
            .iter()
            .all(|j| j.steps[1].path_inputs.len() == 1)
    );
}
#[test]
fn isolated_roots_are_opt_in_and_confined() {
    let f = Fixture::new();
    for (raw, root) in [
        ("../tools/files", "/run-sibling/tools/files"),
        (
            "/github/workspace/out/test",
            "/container-workspace/out/test",
        ),
    ] {
        let text = format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/save@v4\n        with:\n          key: demo\n          path: {raw}\n"
        );
        assert!(
            compile(&f, &text, Some(Producer))
                .manifest
                .objects
                .is_empty()
        );
        let c = compile(&f, &text, Some(External));
        assert_eq!(c.manifest.objects[0].path, root);
        assert_eq!(c.manifest.objects[0].cache_version_paths, &[raw]);
        assert!(
            compile(&f, &text.replace(raw, "../dir/../escape"), Some(External))
                .manifest
                .objects
                .is_empty()
        );
    }
}
#[test]
fn join_is_only_a_labelled_single_element_hypothesis() {
    let f = Fixture::new();
    let text = INPUT
        .replace("package-${{ steps.pack.outputs.label }}", "package")
        .replace(
            "dist/${{ steps.pack.outputs.label }}.zip",
            r#""${{ join(fromJSON(steps.pack.outputs.label), '\n') }}""#,
        );
    assert!(
        compile(&f, &text, Some(Producer))
            .manifest
            .objects
            .is_empty()
    );
    let c = compile(&f, &text, Some(External));
    assert_eq!(c.manifest.objects.len(), 1);
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "external-path-assumption")
    );
}

#[test]
fn paired_name_keeps_a_literal_download_destination() {
    let f = Fixture::new();
    let text = INPUT.to_owned()
        + r#"      - uses: actions/download-artifact@v4
        with:
          name: package-${{ steps.pack.outputs.label }}
          path: out
"#;
    let c = compile(&f, &text, Some(Producer));
    let [r] = c.manifest.object_receipts.as_slice() else {
        panic!("{:?}", c.manifest.ir.diagnostics)
    };
    assert_eq!(r.key.destination, "/workspace/out");
    assert!(reaches(&f, &c, &r.received));
    assert!(!reaches(&f, &c, "path_ready_j0_s1 != path_ready_j0_s2"));
}
#[test]
fn post_environment_stability_requires_the_stronger_mode() {
    let f = Fixture::new();
    let text = INPUT
        .replace("upload-artifact", "cache")
        .replace("name: package-${{ steps.pack.outputs.label }}", "key: key")
        .replace("GITHUB_OUTPUT", "GITHUB_ENV")
        .replace("steps.pack.outputs.label", "env.label")
        + "      - run: echo \"other=$(tool)\" >> $GITHUB_ENV\n";
    assert!(
        compile(&f, &text, Some(Producer))
            .manifest
            .objects
            .is_empty()
    );
    let c = compile(&f, &text, Some(External));
    assert_eq!(c.manifest.objects.len(), 1);
    assert!(
        c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "post-env-assumption")
    );
    assert!(
        compile(&f, &text.replace("other=", "label="), Some(External))
            .manifest
            .objects
            .is_empty()
    );
}
#[test]
fn comments_and_suffixes_are_not_emission_evidence() {
    let f = Fixture::new();
    for raw in [
        "echo \"notlabel=$(generate)\" >> \"$GITHUB_OUTPUT\"",
        "python build.py\n          # echo \"label=value\" >> \"$GITHUB_OUTPUT\"",
    ] {
        let text = INPUT.replace(
            "run: echo \"label=$(generate)\" >> \"$GITHUB_OUTPUT\"",
            &format!("run: |\n          {raw}"),
        );
        assert!(
            compile(&f, &text, Some(Producer))
                .manifest
                .objects
                .is_empty()
        );
    }
}

const PIN: &str = "actions/download-artifact@3e5f45b2cfb9172054b4087a40e8e0b5a5461e7c";

#[test]
fn pattern_contract_matches_pinned_metadata_and_the_reviewed_source() {
    let catalog: serde_json::Value =
        serde_json::from_str(include_str!("../../assets/action-references.json")).unwrap();
    let pin = &catalog["references"][PIN];
    let other = &catalog["references"]["actions/download-artifact@v8"];
    for k in ["metadataSha256", "defaults", "major", "runtime"] {
        assert!(!pin[k].is_null());
        assert_eq!(pin[k], other[k]);
    }
    for k in ["src/download-artifact.ts", "src/constants.ts"] {
        assert!(pin["sourceFiles"][k].is_string());
        assert_eq!(pin["sourceFiles"][k], other["sourceFiles"][k]);
    }
    let f = Fixture::new();
    for reference in [PIN, "actions/download-artifact@v8"] {
        let yaml = format!(
            r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo value > item.txt
      - uses: actions/upload-artifact@v4
        with: {{name: pkg-first, path: item.txt}}
      - uses: {reference}
        with: {{pattern: 'pkg-*', path: out}}
"#
        );
        let c = compile(&f, &yaml, None);
        let [r] = c.manifest.object_receipts.as_slice() else {
            panic!("{:?}", c.manifest.ir.diagnostics)
        };
        assert!(reaches(&f, &c, &r.received));
        let miss = compile(&f, &yaml.replace("pkg-*", "different-*"), None);
        assert!(miss.manifest.object_receipts.is_empty());
        if reference == PIN {
            let unsupported = compile(
                &f,
                &yaml.replace("pattern: 'pkg-*'", "artifact-ids: '123'"),
                None,
            );
            assert!(unsupported.manifest.object_receipts.is_empty());
        }
    }
}

#[test]
fn download_uses_independent_output_bindings_for_pattern_and_folder() {
    let f = Fixture::new();
    let yaml = format!(
        r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - id: info
        uses: lab/metadata@v1
      - id: folder
        run: echo "path=$(generate)" >> "$GITHUB_OUTPUT"
      - uses: {PIN}
        with:
          path: ${{{{ steps.folder.outputs.path }}}}
          pattern: ${{{{ steps.info.outputs.prefix }}}}-*
          merge-multiple: true
"#
    );
    let c = compile(&f, &yaml, Some(External));
    let step = &c.manifest.ir.jobs[0].steps[2];
    assert_eq!(step.path_inputs.len(), 2, "{step:?}");
    assert!(matches!(
        step.operations.as_slice(),
        [Operation::Download { .. }]
    ));
    assert!(reaches(&f, &c, "path_ready_j0_s2"));
    for arg in &step.path_inputs {
        assert!(!reaches(
            &f,
            &c,
            &format!("path_ready_j0_s2 & !path_available_{}", arg.value)
        ));
    }
}

#[test]
fn unsupported_spellings_have_separate_reasons() {
    for (path, reason) in [
        ("$GITHUB_WORKSPACE/report", "path-shell-token"),
        ("'${{ github.workspace }}/**/*.log'", "path-quoted-pattern"),
        ("${{ matrix.absent }}", "path-matrix-empty"),
        ("${{ env.GITHUB_REF_NAME }}", "path-reserved-env"),
    ] {
        let f = Fixture::new();
        let yaml = format!(
            "on: push\njobs:\n  build:\n    strategy:\n      matrix:\n        x: [a,b]\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/upload-artifact@v4\n        with:\n          path: |\n            {path}\n"
        );
        let c = compile(&f, &yaml, Some(External));
        assert!(c.manifest.objects.is_empty(), "{path}");
        assert!(
            c.manifest.ir.diagnostics.iter().any(|d| d.code == reason),
            "{path} {:?}",
            c.manifest.ir.diagnostics
        );
    }
}

#[test]
fn output_bound_by_known_program_gets_all_matrix_instances_without_assumptions() {
    let f = Fixture::new();
    let text = INPUT
        .replace(
            "runs-on: ubuntu-latest",
            "strategy:\n      matrix:\n        x: [a,b]\n    runs-on: ubuntu-latest",
        )
        .replace(
            "run: echo \"label=$(generate)\" >> \"$GITHUB_OUTPUT\"",
            "run: echo 'label=file' >> \"$GITHUB_OUTPUT\"",
        )
        .replace(
            "package-${{ steps.pack.outputs.label }}",
            "package-${{ matrix.x }}",
        );
    let c = compile(&f, &text, None);
    assert_eq!(c.manifest.objects.len(), 2);
    assert!(
        c.manifest
            .ir
            .jobs
            .iter()
            .all(|j| j.steps[1].path_inputs.len() == 1)
    );
}

#[test]
fn deduplicated_warnings_do_not_drop_deferred_needs_paths() {
    let f = Fixture::new();
    let text = r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        x: [a,b]
    needs: prepare
    steps:
      - uses: actions/upload-artifact@v4
        with:
          name: pkg-${{ matrix.x }}
          path: ${{ needs.prepare.outputs.folder }}/payload.txt
  prepare:
    runs-on: ubuntu-latest
    outputs:
      folder: dist
    steps:
      - run: echo ready
"#;
    let c = compile(&f, text, None);
    assert_eq!(c.manifest.objects.len(), 2);
    assert!(
        c.manifest
            .ir
            .jobs
            .iter()
            .filter(|j| j.original_id == "build")
            .all(|j| matches!(j.steps[0].path_inputs.as_slice(),[a] if a.value=="dist"))
    );
    assert!(
        !c.manifest
            .ir
            .diagnostics
            .iter()
            .any(|d| d.code == "workspace-path")
    );
}

const COMPOSED: &str = r#"on: push
jobs:
  package:
    runs-on: ubuntu-latest
    steps:
      - run: echo demo > note.txt
      - id: label
        run: echo "flavor=blue" >> "$GITHUB_OUTPUT"
      - uses: actions/upload-artifact@v4
        with:
          name: pkg-${{ steps.label.outputs.flavor }}-x
          path: note.txt
      - uses: actions/download-artifact@v4
        with:
          name: pkg-${{ steps.label.outputs.flavor }}-x
          path: out
"#;
#[test]
fn composed_name_keeps_the_step_value_in_both_directions() {
    let full = "pkg-${{ steps.label.outputs.flavor }}-x";
    for (source, reader, expected) in [
        (full, full, true),
        ("pkg-blue-x", full, true),
        (full, "pkg-blue-x", true),
        (full, "pkg--x", false),
        (full, "blue", false),
        ("blue", full, false),
        (full, "other-blue-x", false),
        ("pkg--x", full, false),
    ] {
        let f = Fixture::new();
        let text = COMPOSED
            .split_once("      - uses: actions/download-artifact")
            .unwrap();
        let text = format!(
            "{}      - uses: actions/download-artifact{}",
            text.0.replace(full, source),
            text.1.replace(full, reader)
        );
        let c = compile(&f, &text, None);
        let receipts = c
            .manifest
            .object_receipts
            .iter()
            .map(|r| r.received.clone())
            .collect::<Vec<_>>();
        assert_eq!(
            !receipts.is_empty() && reaches(&f, &c, &receipts.join(" | ")),
            expected,
            "{source} -> {reader}"
        );
        assert!(c.manifest.objects.iter().all(|o| !o.name.contains("${{")));
    }
}
#[test]
fn composed_name_keeps_empty_and_whitespace_distinct() {
    let raw = "pkg-${{ steps.label.outputs.flavor }}-x";
    for (value, name) in [("skipped", "pkg--x"), ("spaces", "pkg- blue -x")] {
        let f = Fixture::new();
        let text = if value == "skipped" {
            COMPOSED.replace("id: label", "id: label\n        if: false")
        } else {
            COMPOSED.replace("flavor=blue", "flavor= blue ")
        };
        let c = compile(&f, &text, None);
        let obj = c
            .manifest
            .objects
            .iter()
            .find(|o| o.name == name)
            .unwrap_or_else(|| panic!("missing {name}"));
        let r = c
            .manifest
            .object_receipts
            .iter()
            .find(|r| r.key.object == obj.id)
            .unwrap();
        assert!(reaches(&f, &c, &r.received));
        assert!(!c.smv.contains(raw));
    }
}
#[test]
fn composed_name_only_opaque_assumption_is_not_a_literal() {
    let text = INPUT.replace("dist/${{ steps.pack.outputs.label }}.zip", "note.txt");
    let f = Fixture::new();
    assert!(compile(&f, &text, None).manifest.objects.is_empty());
    let c = compile(&f, &text, Some(Producer));
    assert_eq!(c.manifest.objects.len(), 1);
    assert!(c.manifest.objects[0].name.starts_with("package-__tbv_"));
    assert!(reaches(&f, &c, "object_0"));
    let g = Fixture::new();
    let skip = compile(
        &g,
        &text.replace("id: pack", "id: pack\n        if: false"),
        Some(Producer),
    );
    assert!(!reaches(&g, &skip, "object_0"));
}

#[test]
fn reviewed_artifact_tags_and_commits_choose_same_operation() {
    let f = Fixture::new();
    let aliases: Vec<serde_json::Value> =
        serde_json::from_str(include_str!("../../assets/official-compatibility.json")).unwrap();
    let variants: Vec<serde_json::Value> =
        serde_json::from_str(include_str!("../../assets/artifact-variants-reviewed.json")).unwrap();
    let extended: Vec<serde_json::Value> =
        serde_json::from_str(include_str!("../../assets/artifact-variants-extended.json")).unwrap();
    let parse = |reference: &str| {
        let body = format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {reference}\n        with:\n          path: note.txt\n"
        );
        let ir = parser::parse_workflows(&[f.put("pair.yml", &body)]).unwrap();
        assert!(
            !ir.diagnostics.iter().any(|d| d.code == "action-contract"),
            "{reference}"
        );
        let op = &ir.jobs[0].steps[0].operations[0];
        assert!(
            matches!(op, Operation::Upload { .. } | Operation::Download { .. }),
            "{reference}"
        );
        serde_json::to_value(op).unwrap()
    };
    for details in aliases.iter().chain(&variants).chain(&extended) {
        let tag = details["reference"].as_str().unwrap();
        let (action, _) = tag.split_once('@').unwrap();
        if !matches!(
            action,
            "actions/upload-artifact" | "actions/download-artifact"
        ) {
            continue;
        }
        let pinned = format!("{action}@{}", details["revision"].as_str().unwrap());
        let op = parse(tag);
        assert_eq!(op, parse(&pinned), "{tag}");
        if action == "actions/upload-artifact" {
            assert_eq!(
                op["include_hidden_files"],
                matches!(
                    tag.split_once('@').unwrap().1,
                    "v4.3.0" | "v4.3.3" | "v4.3.4"
                ),
                "{tag}"
            );
            assert_eq!(
                op["absent_artifact_digest"].as_bool().unwrap_or_default(),
                matches!(
                    tag.split_once('@').unwrap().1,
                    "v4.3.0" | "v4.3.3" | "v4.3.4" | "v4.4.0" | "v4.4.3"
                ),
                "{tag}"
            );
        } else {
            assert_eq!(
                op["nested_single"].as_bool().unwrap_or_default(),
                tag.contains("@v4."),
                "{tag}"
            );
        }
    }
}

#[test]
fn reviewed_artifact_variants_preserve_visibility_and_collection_layout() {
    let f = Fixture::new();
    for (upload, download, hidden, path) in [
        ("v4.3.0", "v4.1.1", true, "out/note/.note"),
        ("v4.3.3", "v4.1.6", true, "out/note/.note"),
        ("v4.3.3", "v4.1.9", true, "out/note/.note"),
        ("v4.3.4", "v4.2.1", true, "out/note/.note"),
        ("v4.4.0", "v4.2.1", false, "out/note/.note"),
        ("v4.4.3", "v4.3.0", false, "out/note/.note"),
        ("v4.6.1", "v8.0.0", true, "out/.note"),
        ("v4.6.2", "v5.0.0", true, "out/.note"),
    ] {
        let extra = if matches!(upload, "v4.6.1" | "v4.6.2") {
            "\n          include-hidden-files: true"
        } else {
            ""
        };
        let c = compile(
            &f,
            &format!(
                "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo value > .note\n      - uses: actions/upload-artifact@{upload}\n        with:\n          name: note\n          path: .note{extra}\n      - uses: actions/download-artifact@{download}\n        with:\n          path: out\n      - run: cat {path}\n"
            ),
            None,
        );
        let name = format!("file_j0_{}", atom(&format!("/workspace/{path}")));
        assert_eq!(reaches(&f, &c, &name), hidden, "{upload} {download}");
    }
}

#[test]
fn posix_temp_directory_is_only_a_download_destination() {
    let f = Fixture::new();
    for (runner, dir, accepted) in [
        ("ubuntu-latest", "/tmp", true),
        ("macos-latest", "/tmp/", true),
        ("windows-latest", "/tmp/", false),
        ("self-hosted", "/tmp", false),
        ("ubuntu-latest", "//tmp/", false),
        ("ubuntu-latest", "/tmp/*", false),
        ("ubuntu-latest", "/tmp/..", false),
    ] {
        let c = compile(
            &f,
            &format!(
                "on: push\njobs:\n  build:\n    runs-on: {runner}\n    steps:\n      - run: echo value > note.txt\n      - uses: actions/upload-artifact@v4\n        with: {{name: note, path: note.txt}}\n      - uses: actions/download-artifact@v4\n        with: {{name: note, path: '{dir}'}}\n      - run: cat /tmp/note.txt\n"
            ),
            None,
        );
        let actual = &c.manifest.ir.jobs[0].steps[2].operations;
        let valid = matches!(actual.as_slice(),[Operation::Download{path,..}] if path=="/tmp");
        assert_eq!(valid, accepted, "{runner} {dir}");
        if accepted {
            let [r] = c.manifest.object_receipts.as_slice() else {
                panic!("expected one receipt")
            };
            assert_eq!(r.key.destination, "/tmp");
            assert!(reaches(
                &f,
                &c,
                &format!("{} & file_j0_{}_shared", r.received, atom("/tmp/note.txt"))
            ));
        } else {
            assert!(c.manifest.object_receipts.is_empty());
        }
    }
    for reference in ["actions/upload-artifact@v4", "actions/cache@v4"] {
        let file=f.put("bad.yml",&format!("on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {reference}\n        with: {{name: note, path: /tmp/}}\n"));
        let ir = parser::parse_workflows(&[file]).unwrap();
        assert!(matches!(
            ir.jobs[0].steps[0].operations.as_slice(),
            [Operation::Unsupported { .. }]
        ));
    }
}

#[test]
fn unnamed_early_v4_and_wrong_artifact_action_sha_remain_unresolved() {
    let f = Fixture::new();
    for reference in [
        "actions/upload-artifact@v4.0.0",
        "actions/download-artifact@v4.0.0",
        "actions/download-artifact@b4b15b8c7c6ac21ea08fcf65892d2ee8f75cf882",
        "actions/download-artifact@70fc10c",
        "actions/download-artifact@v8.0.00",
    ] {
        let body = format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {reference}\n        with:\n          path: note.txt\n"
        );
        let ir = parser::parse_workflows(&[f.put("unreviewed.yml", &body)]).unwrap();
        assert!(
            ir.diagnostics.iter().any(|d| d.code == "action-contract"),
            "{reference}"
        );
        assert!(
            !ir.jobs[0].steps[0]
                .operations
                .iter()
                .any(|op| matches!(op, Operation::Upload { .. } | Operation::Download { .. }))
        );
    }
}

#[test]
fn initial_v4_uses_named_transfer_and_the_historical_hidden_default() {
    for (up, down) in [
        ("v4.0.0", "v4.0.0"),
        (
            "c7d193f32edcb7bfad88892161225aeda64e9392",
            "7a1cd3216ca9260cd8022db641d960b1db4d1be4",
        ),
    ] {
        let f = Fixture::new();
        let text = format!(
            "on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo note > .note
      - uses: actions/upload-artifact@{up}
        with: {{name: package, path: .note}}
      - uses: actions/download-artifact@{down}
        with: {{name: package, path: received}}
      - run: cat received/.note
"
        );
        let c = compile(&f, &text, None);
        assert!(matches!(
            &c.manifest.ir.jobs[0].steps[1].operations[0],
            Operation::Upload {
                include_hidden_files: true,
                overwrite: false,
                absent_artifact_digest: true,
                absent_artifact_url: true,
                ..
            }
        ));
        assert_eq!(c.manifest.object_receipts.len(), 1);
        assert!(reaches(&f, &c, "object_receipt_0 & pc_j0 = done"));
        let other = compile(
            &f,
            &text.replace("package, path: received", "different, path: received"),
            None,
        );
        assert!(!reaches(&f, &other, "pc_j0 = done"));
        assert!(reaches(&f, &other, "pc_j0 = failed & object_0"));
    }
}

#[test]
fn initial_v4_never_inherits_later_collection_or_overwrite_inputs() {
    let f = Fixture::new();
    for (action, extra) in [
        ("download", "pattern: 'x*'"),
        ("download", "merge-multiple: true"),
        ("download", "artifact-ids: '1'"),
        ("upload", "overwrite: true"),
        ("upload", "include-hidden-files: false"),
    ] {
        let text = format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/{action}-artifact@v4.0.0\n        with: {{name: package, path: note.txt, {extra}}}\n"
        );
        let ir = parser::parse_workflows(&[f.put("initial.yml", &text)]).unwrap();
        assert!(
            ir.diagnostics.iter().any(|d| d.code == "action-contract"),
            "{extra}"
        );
        assert!(matches!(
            ir.jobs[0].steps[0].operations.first(),
            Some(Operation::Unsupported { .. })
        ));
    }
}
