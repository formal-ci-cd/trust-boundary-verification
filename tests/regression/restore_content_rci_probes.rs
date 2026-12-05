//! 独立レビュー（Codex）restore-content 2巡目の検査を恒久化したもの（RCI-1〜RCI-3）。
//!
//! 元検査: `outputs/hashfiles-cache-key-2026-12-04/restore-content-codex-review/probes-v2.rs`
//! （sha256 `fd61677947504087671564ae35a2db98a820ff4dff53243c3b37e471f6a65eb2`）。
//! 元検査と同じ関数名を保ち、対応表として読めるようにする。受理条件の説明は
//! `hashfiles-cache-key-restore-content-implementation-review.json` の RCI-1〜RCI-3。
//! YAMLは解析するだけで、workflow・Shell・Actionは実行しない。
use super::*;
use std::path::Path;
use std::sync::atomic::Ordering;
use workflow_smv::{compiler, ir::Restrictions, parser, shell, smv::atom, verification};

/// 元検査 `compile` と同じ条件（`trace_uses` を立てて read site を map に残す）。
/// 検査ごとに別 dir・別 log 名を使い、NuSMV の `File exists` を避ける。
fn compile(yaml: &str, label: &str) -> (compiler::Compiled, PathBuf) {
    let root = Fixture::new().root.join(label);
    fs::create_dir_all(&root).unwrap();
    let file = root.join("input.yml");
    fs::write(&file, yaml).unwrap();
    let input = parser::parse_workflows(&[file]).unwrap();
    let restrictions = Restrictions {
        trace_uses: true,
        ..Default::default()
    };
    let compiled = compiler::compile(input, restrictions).unwrap();
    fs::write(root.join("model.smv"), &compiled.smv).unwrap();
    fs::write(
        root.join("map.json"),
        serde_json::to_vec_pretty(&compiled.manifest).unwrap(),
    )
    .unwrap();
    (compiled, root)
}

/// 元検査 `basic` と同じ形（workflow / job の defaults と step shell を差し替えられる）。
fn basic(top: &str, job: &str, shell: &str) -> String {
    format!(
        "on: push\n{top}jobs:\n  build:\n    runs-on: ubuntu-latest\n{job}    steps:\n      - run: |\n          test -f a || echo \"x\" > a\n          cat a\n{shell}"
    )
}

/// `||` fallback を閉じた契約で受理したか（IR に `WriteIfAbsent` が残るか）。
fn has_fallback(compiled: &compiler::Compiled) -> bool {
    serde_json::to_string(&compiled.manifest.ir)
        .unwrap()
        .contains("WriteIfAbsent")
}

/// 到達性検査（元検査 `reachable` と同じ正規化照合。log 名は連番で一意化する）。
fn reachable(compiled: &compiler::Compiled, root: &Path, expr: &str) -> bool {
    let n = NEXT.fetch_add(1, Ordering::SeqCst);
    let model = root.join(format!("query-{n}.smv"));
    let log = root.join(format!("query-{n}.log"));
    fs::write(
        &model,
        format!(
            "{}\nCTLSPEC NAME rc_i_probe := AG !({expr});\n",
            compiled.smv
        ),
    )
    .unwrap();
    let result = verification::verify(&model, &log, 120).unwrap();
    let output = fs::read_to_string(&log).unwrap();
    assert_eq!(result.exit_code, Some(0), "{output}");
    assert!(output.contains("No deadlock state exists"), "{output}");
    // NuSMV は式を括弧込みで返すので、空白と括弧を落とした正規形で突き合わせる。
    let normalize = |value: &str| {
        value
            .chars()
            .filter(|c| !c.is_whitespace() && *c != '(' && *c != ')')
            .collect::<String>()
    };
    let want = normalize(&format!("AG !({expr})"));
    let found: Vec<_> = result
        .properties
        .iter()
        .filter(|p| normalize(&p.expression) == want)
        .collect();
    assert_eq!(found.len(), 1, "{output}");
    !found[0].value
}

/// 元検査（RCI-3）: `echo` の option 相当値と複数引数を単一 literal として受理しない。
#[test]
fn literal_fallback_rejects_echo_options_and_multiword_syntax() {
    let mut accepted = Vec::new();
    for script in [
        "test -f a || echo -n > a",
        "test -f a || echo \"-n\" > a",
        "test -f a || echo \"a\" \"b\" > a",
    ] {
        let parsed = shell::parse_with(script, shell::FailFast::Enabled);
        if parsed.is_ok() {
            accepted.push(format!("{script} => {parsed:?}"));
        }
    }
    assert!(
        accepted.is_empty(),
        "範囲外のechoを単一literalの書込みとして受理: {accepted:?}"
    );
}

/// 追加対照（RCI-3 acceptance）: 通常の `echo "<語>"` は受理し、末尾LFつきの内容になる。
#[test]
fn single_quoted_echo_fallback_keeps_trailing_lf_at_read_site() {
    let (compiled, root) = compile(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          test -f a || echo \"run-created\" > a\n          cat a\n",
        "rci3-lf",
    );
    assert!(has_fallback(&compiled), "通常の fallback 形が不受理");
    let sites: Vec<_> = compiled
        .manifest
        .use_sites
        .iter()
        .filter(|site| site.content_flag.is_some())
        .collect();
    assert_eq!(sites.len(), 1, "read site が1件にならない");
    let flag = sites[0].content_flag.clone().unwrap();
    let value = sites[0].content_value.clone().unwrap();
    assert!(
        reachable(
            &compiled,
            &root,
            &format!("{flag} & {value} = {}", atom("run-created\n"))
        ),
        "fallback が作った内容（末尾LFつき）を読み site に残さない"
    );
}

/// 元検査（RCI-2）: workflow `defaults.run.shell: bash {0}` を無視して受理しない。
#[test]
fn workflow_custom_shell_default_is_not_ignored() {
    let (compiled, _) = compile(
        &basic("defaults:\n  run:\n    shell: bash {0}\n", "", ""),
        "rci2-workflow",
    );
    assert!(
        !has_fallback(&compiled),
        "workflow defaultsのcustom shellでfallbackを受理"
    );
    // 不受理は Opaque 近似に戻り、診断が残る（受理根拠の診断は出ない）。
    let codes: Vec<String> = compiled
        .manifest
        .ir
        .diagnostics
        .iter()
        .map(|d| d.code.clone())
        .collect();
    assert!(codes.contains(&"shell-fail-fast".to_owned()), "{codes:?}");
    assert!(codes.contains(&"run-defaults".to_owned()), "{codes:?}");
    // 不受理の step は Opaque 近似へ戻っている（受理時の診断文ではないことも見る）。
    let ir = serde_json::to_string(&compiled.manifest.ir).unwrap();
    assert!(ir.contains("Opaque"), "Opaque 近似に戻っていない");
    let reasons: Vec<String> = compiled
        .manifest
        .ir
        .diagnostics
        .iter()
        .filter(|d| d.code == "shell-fail-fast")
        .map(|d| d.message.clone())
        .collect();
    assert!(
        reasons.iter().any(|m| m.contains("受理しない")),
        "不受理理由が残っていない: {reasons:?}"
    );
}

/// 元検査（RCI-2）: job `defaults.run.shell: bash {0}` を無視して受理しない。
#[test]
fn job_custom_shell_default_is_not_ignored() {
    let (compiled, _) = compile(
        &basic(
            "",
            "    defaults:\n      run:\n        shell: bash {0}\n",
            "",
        ),
        "rci2-job",
    );
    assert!(
        !has_fallback(&compiled),
        "job defaultsのcustom shellでfallbackを受理"
    );
}

/// 元検査（RCI-2）: step の `shell: bash` は custom な workflow defaults より強い。
#[test]
fn explicit_bash_can_override_custom_workflow_default() {
    let (compiled, _) = compile(
        &basic(
            "defaults:\n  run:\n    shell: bash {0}\n",
            "",
            "        shell: bash\n",
        ),
        "rci2-step-override",
    );
    assert!(
        has_fallback(&compiled),
        "stepのbashによる上書きが無視された"
    );
}

/// 追加対照（RCI-2 acceptance 3）: matrix producer も job defaults → 対象workflow defaults の順。
/// fail-fast を確定できないと、producer は `||` fallback を受理できず候補を確定できない。
fn matrix_workflow(defaults: &str, step_shell: &str) -> String {
    format!(
        "on: push\njobs:\n  gen:\n    runs-on: ubuntu-latest\n{defaults}    outputs:\n      matrix: ${{{{ steps.emit.outputs.matrix }}}}\n    steps:\n      - id: emit\n{step_shell}        run: |\n          test -f a || echo \"x\" > a\n          echo 'matrix=[\"a\",\"b\"]' >> \"$GITHUB_OUTPUT\"\n  build:\n    needs: gen\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        target: ${{{{ fromJSON(needs.gen.outputs.matrix) }}}}\n    steps:\n      - run: echo done\n"
    )
}

#[test]
fn matrix_producer_job_shell_default_is_not_ignored() {
    let f = Fixture::new();
    // (1) job defaults が `bash {0}`（step指定なし）: fail-fast を確定できないので候補を作らない。
    let rejected = f.put(
        "matrix-rejected.yml",
        &matrix_workflow("    defaults:\n      run:\n        shell: bash {0}\n", ""),
    );
    let error = parser::parse_workflows(&[rejected])
        .map(|_| ())
        .expect_err("job defaults の custom shell を無視して matrix を確定した");
    assert!(error.contains("matrix生成Shell"), "想定と違う失敗: {error}");
    // (2) 同じ job defaults で step に `shell: bash`: step が勝るので確定できる。
    let overridden = f.put(
        "matrix-override.yml",
        &matrix_workflow(
            "    defaults:\n      run:\n        shell: bash {0}\n",
            "        shell: bash\n",
        ),
    );
    let input = parser::parse_workflows(&[overridden])
        .expect("step の bash が job defaults に勝って確定できない");
    assert_eq!(
        input
            .jobs
            .iter()
            .filter(|job| job.original_id == "build")
            .count(),
        2,
        "step指定の上書きで matrix 候補が増えていない"
    );
    // (3) job defaults が `bash`（既定Shellと同じ宣言）: 確定できる。
    let declared = f.put(
        "matrix-declared-bash.yml",
        &matrix_workflow("    defaults:\n      run:\n        shell: bash\n", ""),
    );
    parser::parse_workflows(&[declared]).expect("job defaults の bash を確定できない");
}

/// 追加対照（RCI-2 acceptance 3）: 再利用 workflow の包み defaults（呼出し先定義）と
/// 再利用先 job defaults の両方を使う。呼出し元 workflow の設定は持ち込まない。
fn reusable_caller(f: &Fixture, workflow_defaults: &str, job_defaults: &str, step_shell: &str) {
    let callee = format!(
        "on:\n  workflow_call:\n{workflow_defaults}jobs:\n  gen:\n    runs-on: ubuntu-latest\n{job_defaults}    outputs:\n      matrix: ${{{{ steps.emit.outputs.matrix }}}}\n    steps:\n      - id: emit\n{step_shell}        run: |\n          test -f a || echo \"x\" > a\n          echo 'matrix=[\"a\",\"b\"]' >> \"$GITHUB_OUTPUT\"\n  build:\n    needs: gen\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        target: ${{{{ fromJSON(needs.gen.outputs.matrix) }}}}\n    steps:\n      - run: echo done\n"
    );
    f.put("called.yml", &callee);
    f.put(
        "caller.yml",
        "on: push\njobs:\n  invoke:\n    uses: ./.github/workflows/called.yml\n",
    );
}

#[test]
fn reusable_wrapper_defaults_drive_matrix_producer_resolution() {
    let custom = "    defaults:\n      run:\n        shell: bash {0}\n";
    for (label, workflow_defaults, job_defaults) in [
        // 呼出し先 workflow 全体の defaults（context の包み経由で解決する）。
        ("workflow", "defaults:\n  run:\n    shell: bash {0}\n", ""),
        // 呼出し先の job defaults。
        ("job", "", custom),
        // 両方ある場合は job defaults が勝つ（それでも確定できないことの確認）。
        ("both", "defaults:\n  run:\n    shell: bash {0}\n", custom),
    ] {
        let f = Fixture::new();
        reusable_caller(&f, workflow_defaults, job_defaults, "");
        let source = f.root.join("caller.yml");
        let error = parser::parse_workflows(&[source])
            .err()
            .unwrap_or_else(|| panic!("{label}: 再利用先の custom shell を無視して確定した"));
        assert!(
            error.contains("matrix生成Shell"),
            "{label} 想定外失敗: {error}"
        );
    }
    // 対照: 再利用先 step が `shell: bash` を宣言すると同じ組み立てで確定できる。
    let f = Fixture::new();
    reusable_caller(
        &f,
        "defaults:\n  run:\n    shell: bash {0}\n",
        custom,
        "        shell: bash\n",
    );
    let source = f.root.join("caller.yml");
    let input =
        parser::parse_workflows(&[source]).expect("step の bash が再利用先の defaults に勝てない");
    let builds = input
        .jobs
        .iter()
        .filter(|job| job.original_id.ends_with("build"))
        .count();
    assert_eq!(builds, 2, "再利用先 matrix の候補が増えていない");
}

/// 元検査（RCI-1）: fallback で作った file を hashFiles が 0件一致（`key-`）へ落とさない。
#[test]
fn fallback_created_file_is_not_empty_hashfiles_match() {
    let yaml = "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          test -f Cargo.lock || echo \"A\" > Cargo.lock\n      - uses: actions/cache/save@v4\n        with:\n          path: deps-store\n          key: key-${{ hashFiles('Cargo.lock') }}\n";
    let (compiled, _) = compile(yaml, "rci1-created");
    let names: Vec<String> = compiled
        .manifest
        .objects
        .iter()
        .map(|object| object.name.clone())
        .collect();
    assert!(
        !names.iter().any(|name| name == "key-"),
        "新しい書込み命令をhashFiles計算が無視し，空一致を導出: {names:?}"
    );
    // 同じ内容を直接書いた入力と key が一致すること（非空 hash の導出の対照）。
    let direct = compile(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          echo \"A\" > Cargo.lock\n      - uses: actions/cache/save@v4\n        with:\n          path: deps-store\n          key: key-${{ hashFiles('Cargo.lock') }}\n",
        "rci1-direct",
    );
    let direct_names: Vec<String> = direct
        .0
        .manifest
        .objects
        .iter()
        .map(|object| object.name.clone())
        .collect();
    assert_eq!(
        names, direct_names,
        "fallback 書込みの内容が直接書込みと違う key を導く"
    );
}

/// 追加対照（RCI-1 acceptance 2）: 既存 file があるとき fallback は内容を上書きしない。
#[test]
fn or_fallback_keeps_existing_file_content_for_hashfiles() {
    let existing = "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          echo \"lock-content-A\" > Cargo.lock\n      - run: |\n          test -f Cargo.lock || echo \"fallback\" > Cargo.lock\n      - uses: actions/cache/save@v4\n        with:\n          path: deps-store\n          key: key-${{ hashFiles('Cargo.lock') }}\n";
    let only = "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          echo \"lock-content-A\" > Cargo.lock\n      - uses: actions/cache/save@v4\n        with:\n          path: deps-store\n          key: key-${{ hashFiles('Cargo.lock') }}\n";
    let (with_fallback, _) = compile(existing, "rci1-kept");
    let (without, _) = compile(only, "rci1-kept-base");
    let names = |compiled: &compiler::Compiled| -> Vec<String> {
        compiled
            .manifest
            .objects
            .iter()
            .map(|object| object.name.clone())
            .collect()
    };
    assert_eq!(
        names(&with_fallback),
        names(&without),
        "既存 file に対する fallback が key を変えた（上書きしている）"
    );
    assert!(
        !names(&with_fallback).iter().any(|name| name == "key-"),
        "key が空一致へ落ちた: {:?}",
        names(&with_fallback)
    );
}

/// 追加対照（RCI-1 acceptance 2）: 実行されない経路がある場合は unknown として残す。
/// 誤って1つの key へ確定しないことを診断で確かめる。
#[test]
fn or_fallback_after_conditional_write_stays_unknown() {
    let yaml = "on: [push, pull_request]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - if: github.event_name == 'pull_request'\n        run: echo \"maybe\" > Cargo.lock\n      - run: |\n          test -f Cargo.lock || echo \"A\" > Cargo.lock\n      - uses: actions/cache/save@v4\n        with:\n          path: deps-store\n          key: key-${{ hashFiles('Cargo.lock') }}\n";
    let (compiled, _) = compile(yaml, "rci1-unknown");
    let unknown: Vec<String> = compiled
        .manifest
        .ir
        .diagnostics
        .iter()
        .filter(|d| d.code == "hashfiles-key-unknown")
        .map(|d| d.message.clone())
        .collect();
    assert!(
        !unknown.is_empty(),
        "条件付き書込み後の fallback を閉じた key に確定した: {:?}",
        compiled
            .manifest
            .ir
            .diagnostics
            .iter()
            .map(|d| (d.code.clone(), d.message.clone()))
            .collect::<Vec<_>>()
    );
    let names: Vec<String> = compiled
        .manifest
        .objects
        .iter()
        .map(|object| object.name.clone())
        .collect();
    assert!(
        !names
            .iter()
            .any(|name| name.starts_with("key-") && !name.contains("${{")),
        "unknown のはずが derived key を作った: {names:?}"
    );
}

/// 元検査（RC2-C）: 別の file を別 site で読んだ内容が同じ状態で両方残る。
#[test]
fn different_files_read_at_distinct_sites_keep_both_contents() {
    let (compiled, root) = compile(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          echo \"A\" > a\n          echo \"B\" > b\n          cat a\n          cat b\n",
        "rc2c-two-sites",
    );
    let sites: Vec<_> = compiled
        .manifest
        .use_sites
        .iter()
        .filter(|site| site.content_flag.is_some())
        .collect();
    assert_eq!(sites.len(), 2);
    let terms: Vec<String> = sites
        .iter()
        .zip(["A\n", "B\n"])
        .map(|(site, content)| {
            format!(
                "{} & {} = {}",
                site.content_flag.clone().unwrap(),
                site.content_value.clone().unwrap(),
                atom(content)
            )
        })
        .collect();
    assert!(
        reachable(&compiled, &root, &terms.join(" & ")),
        "別々の内容を同じ状態で保持できない"
    );
}

/// 元検査（RC2-C）: 実行されなかった branch の読み site は記録されない。
#[test]
fn reading_only_taken_branch_does_not_set_other_site() {
    let (compiled, root) = compile(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          echo \"A\" > a\n          echo \"B\" > b\n          if [ \"a\" = \"a\" ]; then\n          cat a\n          else\n          cat b\n          fi\n",
        "rc2c-branch",
    );
    let sites: Vec<_> = compiled
        .manifest
        .use_sites
        .iter()
        .filter(|site| site.content_flag.is_some())
        .collect();
    assert_eq!(sites.len(), 2);
    let taken = sites[0].content_flag.clone().unwrap();
    let untaken = sites[1].content_flag.clone().unwrap();
    assert!(reachable(
        &compiled,
        &root,
        &format!("{taken} & !{untaken}")
    ));
    assert!(
        !reachable(&compiled, &root, &untaken),
        "非実行branchの読取りが記録された"
    );
}
