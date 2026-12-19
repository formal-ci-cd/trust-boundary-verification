use super::*;
use workflow_smv::{ir::PathSource, smv::atom};

const START: &str = r#"on: pull_request
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - id: first
        run: |
          mkdir -p blue
          mkdir -p red
          echo first > blue/item
          echo last > red/item
          echo 'FOLDER=blue' >> "$GITHUB_ENV"
          echo 'p=blue' >> "$GITHUB_OUTPUT"
"#;
const USE: &str = r#"      - uses: actions/upload-artifact@v4
        with: {name: example, path: '${{ env.FOLDER }}'}
"#;
const GAP: &str = "      - run: echo 'OTHER=red' >> \"$GITHUB_ENV\"\n";
const AGAIN: &str = "      - run: echo 'FOLDER=red' >> \"$GITHUB_ENV\"\n";
const CONDITION: &str = "        if: github.head_ref == 'topic'\n";

fn compile(f: &Fixture, yaml: &str) -> compiler::Compiled {
    let input = parser::parse_workflows(&[f.put("example.yml", yaml)]).unwrap();
    compiler::compile(
        input,
        Restrictions {
            trace_member_receipts: true,
            ..Default::default()
        },
    )
    .unwrap()
}

fn reaches(f: &Fixture, c: &compiler::Compiled, q: &str) -> bool {
    !additional_property(f, c, &format!("AG !({q})"))
}

#[test]
fn nonadjacent_env_uses_the_last_guaranteed_writer() {
    for (middle, owner, expected) in [(GAP, 0, "blue"), (AGAIN, 1, "red")] {
        let f = Fixture::new();
        let c = compile(&f, &format!("{START}{middle}{GAP}{USE}"));
        let path = &c.manifest.ir.jobs[0].steps[3].path_inputs[0];
        assert_eq!(path.value, expected);
        assert_eq!(
            path.source,
            PathSource::Environment {
                step: owner,
                key: "FOLDER".into()
            }
        );
        assert!(reaches(
            &f,
            &c,
            "pc_j0 = done & object_0 & path_ready_j0_s3"
        ));
        assert!(!reaches(
            &f,
            &c,
            &format!("object_0 & outcome_j0_s{owner} = {}", atom("failure"))
        ));
    }
}

#[test]
fn conditionally_rewritten_env_tracks_the_last_executed_assignment() {
    let f = Fixture::new();
    let c = compile(&f, &format!("{START}{AGAIN}{CONDITION}{GAP}{USE}"));
    let [blue, red] = c.manifest.objects.as_slice() else {
        panic!("expected two branches")
    };
    assert_eq!(blue.path, "/workspace/blue");
    assert_eq!(red.path, "/workspace/red");
    for (obj, status) in [(blue, "skipped"), (red, "success")] {
        let fact = format!("outcome_j0_s1 = {}", atom(status));
        assert!(reaches(
            &f,
            &c,
            &format!("{} & pc_j0 = done & {fact}", obj.id)
        ));
        assert!(!reaches(&f, &c, &format!("{} & !({fact})", obj.id)));
    }
    assert!(!reaches(&f, &c, "object_0 & object_1"));
}

#[test]
fn branch_without_an_assignment_keeps_the_previous_environment_value() {
    let f = Fixture::new();
    let middle = r#"      - env:
          TOPIC: ${{ github.head_ref }}
        run: |
          if [ "$TOPIC" = 'topic' ]; then
            echo 'FOLDER=red' >> "$GITHUB_ENV"
          else
            echo keep
          fi
"#;
    let c = compile(&f, &format!("{START}{middle}{USE}"));
    assert_eq!(c.manifest.objects.len(), 2);
    for i in 0..=1 {
        assert!(reaches(
            &f,
            &c,
            &format!("object_{i} & pc_j0 = done & path_case_j0_s2_{i}")
        ));
        assert!(!reaches(
            &f,
            &c,
            &format!("object_{i} & !path_case_j0_s2_{i}")
        ));
    }
}

#[test]
fn gated_use_needs_both_the_prior_value_and_an_enabled_action() {
    let gated = USE.replace("        with:", &format!("{CONDITION}        with:"));
    for reference in ["env.FOLDER", "steps.first.outputs.p"] {
        let f = Fixture::new();
        let c = compile(
            &f,
            &format!("{START}{GAP}{gated}").replace("env.FOLDER", reference),
        );
        assert_eq!(c.manifest.objects.len(), 1);
        assert!(reaches(&f, &c, "object_0 & pc_j0 = done"));
        let skip = format!("outcome_j0_s2 = {}", atom("skipped"));
        assert!(reaches(
            &f,
            &c,
            &format!("!object_0 & pc_j0 = done & {skip}")
        ));
        assert!(!reaches(&f, &c, &format!("object_0 & {skip}")));
    }
}

#[test]
fn missing_value_unknown_side_effect_and_failure_override_stay_unresolved() {
    for text in [
        format!(
            "{}{GAP}{USE}",
            START.replace("      - id: first", "      - id: first\n        if: false")
        ),
        format!("{START}      - run: make\n{USE}"),
        format!("{START}      - run: echo 'FOLDER=' >> \"$GITHUB_ENV\"\n{USE}"),
        format!("{START}{AGAIN}        continue-on-error: true\n{GAP}{USE}"),
        format!(
            "{START}{}",
            USE.replace("        with:", "        if: always()\n        with:")
        ),
        format!(
            "{START}{}",
            USE.replace(
                "        with:",
                "        if: failure() || success()\n        with:"
            )
        ),
    ] {
        let f = Fixture::new();
        let ir = parser::parse_workflows(&[f.put("example.yml", &text)]).unwrap();
        let step = ir.jobs[0].steps.last().unwrap();
        assert!(
            step.path_cases.is_empty() && step.path_inputs.is_empty(),
            "{text}"
        );
        assert!(
            ir.diagnostics.iter().any(|x| x.code == "workspace-path"),
            "{text}"
        );
    }
}

#[test]
fn nonadjacent_paths_at_both_ends_keep_the_same_member() {
    for (save, restore, selector) in [
        ("upload-artifact", "download-artifact", "name"),
        ("cache/save", "cache/restore", "key"),
        ("cache", "cache/restore", "key"),
    ] {
        let f = Fixture::new();
        let upload = USE
            .replace("upload-artifact", save)
            .replace("name:", &format!("{selector}:"));
        let yaml = format!(
            r#"{START}{GAP}{upload}  read:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - run: echo 'FOLDER=blue' >> "$GITHUB_ENV"
{GAP}      - uses: actions/{restore}@v4
        with: {{{selector}: example, path: '${{{{ env.FOLDER }}}}'}}
      - run: cat blue/item
"#
        );
        let c = compile(&f, &yaml);
        let member = c
            .manifest
            .member_receipts
            .iter()
            .find(|r| r.key.destination == "/workspace/blue/item")
            .expect(save);
        assert!(
            reaches(&f, &c, &format!("{} & pc_j1 = done", member.received)),
            "{save}"
        );
    }
}

#[test]
fn prior_env_overrides_job_default_but_not_the_consumers_own_env() {
    let initial = START.replace("    steps:", "    env: {FOLDER: default}\n    steps:");
    for (explicit, expected) in [
        (false, vec!["/workspace/blue", "/workspace/red"]),
        (true, vec!["/workspace/explicit"]),
    ] {
        let action = if explicit {
            USE.replace(
                "        with:",
                "        env: {FOLDER: explicit}\n        with:",
            )
        } else {
            USE.to_owned()
        };
        let yaml = format!("{initial}{AGAIN}{CONDITION}{GAP}{action}");
        let f = Fixture::new();
        let c = compile(&f, &yaml);
        let paths = c
            .manifest
            .objects
            .iter()
            .map(|o| o.path.as_str())
            .collect::<Vec<_>>();
        assert_eq!(paths, expected);
        if !explicit {
            for i in 0..=1 {
                assert!(reaches(&f, &c, &format!("pc_j0 = done & object_{i}")));
            }
        }
    }
}

#[test]
fn an_explicit_success_guard_preserves_the_ordinary_step_prerequisite() {
    let gated = USE.replace(
        "        with:",
        "        if: success() && github.head_ref == 'topic'\n        with:",
    );
    for reference in ["env.FOLDER", "steps.first.outputs.p"] {
        for if_guard in ["success()", "true"] {
            let producer = START.replace(
                "      - id: first",
                &format!("      - id: first\n        if: {if_guard}"),
            );
            let f = Fixture::new();
            let c = compile(
                &f,
                &format!("{producer}{GAP}{gated}").replace("env.FOLDER", reference),
            );
            assert_eq!(c.manifest.objects.len(), 1, "{reference} {if_guard}");
            assert!(reaches(&f, &c, "object_0 & pc_j0 = done"));
            assert!(!reaches(
                &f,
                &c,
                &format!("object_0 & outcome_j0_s0 != {}", atom("success"))
            ));
        }
    }
}

#[test]
fn unknown_and_failure_bypassing_consumers_do_not_gain_paths() {
    for guard in [
        "always() || success()",
        "!success()",
        "failure()",
        "cancelled()",
        "unsupported()",
        "startsWith(github.head_ref, 'f') || always ()",
    ] {
        let action = USE.replace(
            "        with:",
            &format!("        if: \"{guard}\"\n        with:"),
        );
        let f = Fixture::new();
        let ir = parser::parse_workflows(&[f.put("a.yml", &format!("{START}{action}"))]).unwrap();
        assert!(
            ir.diagnostics.iter().any(|d| d.code == "workspace-path"),
            "{guard}"
        );
    }
}

#[test]
fn single_shell_alias_uses_the_final_literal_and_preserves_the_raw_path() {
    for (key, target, reference, value) in [
        ("FOLDER", "GITHUB_ENV", "env.FOLDER", "$WHERE"),
        ("p", "GITHUB_OUTPUT", "steps.first.outputs.p", "${WHERE}"),
    ] {
        let setup=START.replace("          echo 'FOLDER=blue' >> \"$GITHUB_ENV\"\n          echo 'p=blue' >> \"$GITHUB_OUTPUT\"", &format!("          WHERE=red\n          WHERE=./blue/\n          echo \"{key}={value}\" >> \"${target}\""));
        let f = Fixture::new();
        let c = compile(
            &f,
            &format!("{setup}{GAP}{USE}").replace("env.FOLDER", reference),
        );
        assert_eq!(
            c.manifest.ir.jobs[0].steps[2].path_inputs[0].value,
            "./blue/"
        );
        assert_eq!(c.manifest.objects[0].patterns, ["/workspace/blue/"]);
        assert!(reaches(&f, &c, "object_0 & pc_j0 = done"));
    }
}

#[test]
fn shell_aliases_do_not_evaluate_literals_or_reuse_a_value_after_a_dynamic_read() {
    for body in [
        "WHERE=blue\n          echo 'FOLDER=$WHERE' >> \"$GITHUB_ENV\"",
        "WHERE=blue\n          WHERE=$(cat red/item)\n          echo \"FOLDER=$WHERE\" >> \"$GITHUB_ENV\"",
        "WHERE=blue\n          echo \"FOLDER=${WHERE}/../red\" >> \"$GITHUB_ENV\"",
        "echo 'FOLDER=/' >> \"$GITHUB_ENV\"",
        "echo 'FOLDER=../../red' >> \"$GITHUB_ENV\"",
    ] {
        let f = Fixture::new();
        let input = START.replace("echo 'FOLDER=blue' >> \"$GITHUB_ENV\"", body) + USE;
        let ir = parser::parse_workflows(&[f.put("test.yml", &input)]).unwrap();
        assert!(
            ir.diagnostics.iter().any(|d| d.code == "workspace-path"),
            "{body}"
        );
    }
}

#[test]
fn the_latest_slot_controls_both_the_conditional_action_and_cache_post() {
    let gated = USE.replace(
        "        with:",
        "        if: env.FOLDER == 'blue'\n        with:",
    );
    for action in ["upload-artifact", "cache/save", "cache"] {
        let f = Fixture::new();
        let mut use_case = gated.replace("upload-artifact", action);
        if action.starts_with("cache") {
            use_case = use_case.replace("name:", "key:");
        }
        let yaml = format!("{START}{AGAIN}{CONDITION}{GAP}{use_case}");
        let c = compile(&f, &yaml);
        let [blue, red] = c.manifest.objects.as_slice() else {
            panic!("two path cases for {action}")
        };
        let changed = format!("outcome_j0_s1 = {}", atom("success"));
        let skipped = format!("outcome_j0_s3 = {}", atom("skipped"));
        assert!(
            reaches(&f, &c, &format!("pc_j0 = done & {}", blue.id)),
            "{action}"
        );
        assert!(
            reaches(&f, &c, &format!("pc_j0 = done & {changed} & {skipped}")),
            "{action}"
        );
        assert!(
            !reaches(
                &f,
                &c,
                &format!("{} | ({} & ({changed} | {skipped}))", red.id, blue.id)
            ),
            "{action}"
        );
    }
}

#[test]
fn relative_path_normalization_preserves_the_cache_version_inputs() {
    let f = Fixture::new();
    let producer = START.replace("FOLDER=blue", "FOLDER=./blue/");
    let save = USE
        .replace("upload-artifact", "cache/save")
        .replace("name:", "key:");
    let c = compile(&f, &format!("{producer}{GAP}{save}"));
    let step = &c.manifest.ir.jobs[0].steps[2];
    let [
        workflow_smv::ir::Operation::Cache {
            cache_version_paths,
            path,
            ..
        },
    ] = step.operations.as_slice()
    else {
        panic!("one cache")
    };
    assert_eq!(cache_version_paths, &["./blue/"]);
    assert_eq!(path, "/workspace/blue");
    assert!(reaches(&f, &c, "object_0 & pc_j0 = done"));
}

const ROOTED: &str = r#"on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo blue > "$RUNNER_TEMP/color.txt"
      - id: mark
        run: echo "FOLDER=${RUNNER_TEMP}/color.txt" >> "$GITHUB_ENV"
      - uses: actions/upload-artifact@v4
        with: {name: example, path: '${{ env.FOLDER }}'}
"#;

#[test]
fn rooted_slot_requires_the_producers_success_and_the_matching_runtime_value() {
    for (name, root) in [
        ("RUNNER_TEMP", "/tmp/runner"),
        ("GITHUB_WORKSPACE", "/workspace"),
        ("RUNNER_TOOL_CACHE", "/runner-tool-cache"),
    ] {
        for output in [false, true] {
            let f = Fixture::new();
            let mut y = ROOTED.replace("RUNNER_TEMP", name);
            if output {
                y = y
                    .replace("GITHUB_ENV", "GITHUB_OUTPUT")
                    .replace("env.FOLDER", "steps.mark.outputs.FOLDER")
                    .replace(&format!("${{{name}}}"), &format!("${name}"));
            }
            let c = compile(&f, &y);
            let slot = &c.manifest.ir.jobs[0].steps[2].path_inputs;
            assert_eq!(slot.len(), 1, "{y}");
            assert_eq!(slot[0].value, format!("{root}/color.txt"));
            assert!(reaches(
                &f,
                &c,
                "pc_j0 = done & object_0 & path_ready_j0_s2"
            ));
            assert!(!reaches(
                &f,
                &c,
                &format!("object_0 & outcome_j0_s1 != {}", atom("success"))
            ));
        }
    }
}

#[test]
fn rooted_slot_has_no_reinterpretation_or_unknown_defaults() {
    for y in [
        ROOTED.replace("${RUNNER_TEMP}", "$HOME"),
        ROOTED.replace("${RUNNER_TEMP}", "$USERPROFILE"),
        ROOTED.replace("${RUNNER_TEMP}", "$RUNNER_TEMP_OTHER"),
        ROOTED.replace("${RUNNER_TEMP}", "$RUNNER_TEMP/.."),
        ROOTED.replace("${RUNNER_TEMP}", "$RUNNER_TEMP/$UNKNOWN"),
        ROOTED.replace(
            "echo \"FOLDER=${RUNNER_TEMP}/color.txt\"",
            "echo 'FOLDER=$RUNNER_TEMP/color.txt'",
        ),
        ROOTED.replace("path: '", "path: 'inner/"),
        ROOTED.replace("id: mark", "id: mark\n        if: false"),
        ROOTED.replace(
            "id: mark",
            "id: mark\n        env: {RUNNER_TEMP: alternate}",
        ),
        ROOTED.replace("id: mark", "id: mark\n        continue-on-error: true"),
        ROOTED.replace(
            "run: echo \"FOLDER",
            "run: |\n          RUNNER_TEMP=local\n          echo \"FOLDER",
        ),
        ROOTED.replace("with: {name:", "env: {FOLDER: local}\n        with: {name:"),
    ] {
        let f = Fixture::new();
        let parsed = parser::parse_workflows(&[f.put("counter.yml", &y)]).unwrap();
        let step = &parsed.jobs[0].steps[2];
        assert!(
            step.path_inputs.is_empty() && step.path_cases.is_empty(),
            "{y}"
        );
    }
}

#[test]
fn rooted_slot_applies_to_the_five_direct_actions() {
    for (action, field) in [
        ("upload-artifact@v4", "name"),
        ("download-artifact@v4", "name"),
        ("cache@v4", "key"),
        ("cache/save@v4", "key"),
        ("cache/restore@v4", "key"),
    ] {
        let f = Fixture::new();
        let y = ROOTED
            .replace("upload-artifact@v4", action)
            .replace("name: example", &format!("{field}: example"));
        let c = compile(&f, &y);
        assert_eq!(
            c.manifest.ir.jobs[0].steps[2].path_inputs.len(),
            1,
            "{action}"
        );
        assert!(reaches(&f, &c, "path_ready_j0_s2 & pc_j0 = s2"));
    }
}
