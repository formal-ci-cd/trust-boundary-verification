//! 固定 path への literal 生成（限定した `&&` 連鎖）と固定 path の `cat … 2>/dev/null || true` の回帰検査。
//!
//! 根拠は `outputs/expected-current-868d17b/design-r1a-r1b-increment.md` とレビュー条件 R1-IMP-1〜4
//! （`design-r1a-r1b-review.json`）。実Shellは実行せず、生成モデルの診断・map 構造・NuSMV 到達性だけを見る。
//!
//! EB 原本（`experiments/expected-behavior/` は未追跡）へは依存せず、run 本文はすべてこのファイル内の
//! inline YAML に書く（R1-IMP-3: 恒久テストを未追跡EBのコンパイルへ依存させない）。内容・由来・成否の
//! 期待値は `expected-results.json` の独立期待を写す（R1-IMP-2）。
//!
//! 検査群の対応:
//! - `accepted_forms_depend_on_bash_fail_fast`（R1-IMP-3: 既定bashの `set -e` を受理根拠にし、
//!   `bash -e`・custom template・cmd・pwsh では不受理として根拠を診断へ残す）
//! - `glob_pair_tracks_each_file_separately`（GLOB対: 保存 member・復元・由来・内容利用を file 単位で分ける）
//! - `name_pair_restore_and_missing_name_stay_apart`（NAME対: 保存→復元→由来→利用の同一状態と名前不一致で不達）
//! - `perm_pair_content_and_write_guard_contrast`（PERM対: trusted生成なので由来は不成立、write権限guardだけ分ける）
//! - `chain_failure_keeps_writes_before_it`（R1a: 末尾失敗で成功済み書込みを残し後続 step は走らない）
//! - `cat_read_failure_keeps_other_operand_and_step`（R1-IMP-1: 引数ごとの読取り失敗を分ける）
//! - `bare_cat_missing_file_still_fails_step`（裸 `cat` の停止型意味を変えない）
//! - `rejected_forms_keep_opaque_approximation`（未対応形は `shell-contract` と未知近似のまま）
//! - `accepted_cat_paths_are_declared_files`（R1-IMP-2: cat 引数が内容状態・hashFiles候補の universe へ入る）
//! - `stderr_suppression_must_be_a_separate_trailing_word`（R1R-1: `2>/dev/null` は独立した語の
//!   ときだけ認め、`cat file2>/dev/null` や `cat a 12>/dev/null` は不受理）
//! - `accepted_stderr_suppression_variants_keep_operand_paths`（R1R-1: 受理する2変種は元の引数 path を保つ）
//! - `chain_at_block_end_is_not_accepted`（R1R-2: `fi`・`else` 等の直前は本文終端でなく受理しない）
use super::*;
use workflow_smv::{compiler, ir::Restrictions, parser, verification};

/// 生成 step の `&&` 連鎖（EB-GLOB の生成本文と同じ形）。
const GLOB_CHAIN: &str = "mkdir -p dist/generated && echo \"trusted\" > dist/app.js \
                          && echo \"pr-editable\" > dist/generated/generated.js";
/// 単一 file を生成する連鎖（EB-NAME の生成本文）。
const SINGLE_CHAIN: &str = "mkdir -p dist && echo \"pr-editable\" > dist/app.js";
/// push で生成する連鎖（EB-PERM の `built`）。
const PUSH_CHAIN: &str = "mkdir -p dist && echo \"built\" > dist/app.js";
/// 読む path とは無関係な file を保存する連鎖（復元物なしの対照用）。
const OTHER_CHAIN: &str = "mkdir -p dist/other && echo \"other\" > dist/other/deep.txt";
/// 2つの固定 path を読む、エラー抑制つきの `cat`（EB-GLOB の消費本文）。
const CAT_TWO: &str = "cat out/app.js out/generated/generated.js 2>/dev/null || true";
/// 単一 path を読む、エラー抑制つきの `cat`（EB-NAME・EB-PERM の消費本文）。
const CAT_ONE: &str = "cat out/app.js 2>/dev/null || true";
/// 復元 side の file path（模型の state 名は実行 directory 解決後なので map から引く）。
const OUT_APP: &str = "/workspace/out/app.js";
const OUT_GENERATED: &str = "/workspace/out/generated/generated.js";
/// GLOB対の期待内容（EB-GLOB の生成本文どおり。`trusted` は内容語であり信頼性の根拠ではない）。
const TRUSTED: &str = "trusted\n";
const PR_EDITABLE: &str = "pr-editable\n";
const BUILT: &str = "built\n";

/// `run: |` block を1つ作る。`shell` を指定した run step すべてへ付けて実行環境を変える（R1-IMP-3）。
fn run_step(body: &str, shell: Option<&str>) -> String {
    let mut text = String::from("      - run: |\n");
    for line in body.lines() {
        text.push_str("          ");
        text.push_str(line);
        text.push('\n');
    }
    if let Some(value) = shell {
        text.push_str(&format!("        shell: {value}\n"));
    }
    text
}

fn upload_step(name: &str, paths: &[&str]) -> String {
    let mut text = format!(
        "      - uses: actions/upload-artifact@v4\n        with:\n          name: {name}\n          path: |\n"
    );
    for path in paths {
        text.push_str(&format!("            {path}\n"));
    }
    text
}

fn download_step(name: &str) -> String {
    format!(
        "      - uses: actions/download-artifact@v4\n        with:\n          name: {name}\n          path: out\n"
    )
}

/// pull_request の単一 job で保存→復元→消費する形（EB-GLOB・EB-NAME と同じ組み立て）。
/// `extra` は消費 step の後ろに足す後続 step（`|| true` の後続継続を見る検査用）。
fn pr_pair(
    generation: &str,
    upload_paths: &[&str],
    download_name: &str,
    cat: &str,
    extra: &[&str],
    shell: Option<&str>,
) -> String {
    let mut text = format!(
        "name: Pair\non: pull_request\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n{}{}{}{}",
        run_step(generation, shell),
        upload_step("dist-out", upload_paths),
        download_step(download_name),
        run_step(cat, shell)
    );
    for body in extra {
        text.push_str(&run_step(body, shell));
    }
    text
}

/// push の gen job＋consume job（consume job の `permissions: contents` だけ変える対、EB-PERM と同じ形）。
fn perm_pair(permission: &str, cat: &str, shell: Option<&str>) -> String {
    format!(
        "name: Perm\non:\n  push:\n    branches: [release-test]\njobs:\n  gen:\n    runs-on: ubuntu-latest\n    steps:\n{}{}  consume:\n    needs: gen\n    runs-on: ubuntu-latest\n    permissions:\n      contents: {permission}\n    steps:\n{}{}",
        run_step(PUSH_CHAIN, shell),
        upload_step("rel-out", &["dist/**"]),
        download_step("rel-out"),
        run_step(cat, shell)
    )
}

/// 正本 scenario（`EB-*.opok.json`）と同じ前提で step 成否を固定する。
fn fixed(event: &str, fork: bool) -> Restrictions {
    Restrictions {
        operation_outcome: Some(true),
        repository_default_write: Some(false),
        send_write_tokens: Some(false),
        trace_uses: true,
        runs: vec![RunRestriction {
            run: "run0".into(),
            event: Some(event.into()),
            fork: Some(fork),
            ..Default::default()
        }],
        ..Default::default()
    }
}

/// per-op の io 成功入力を持たせる open 系（`EB-*.open.json` 相当）。失敗経路の検査はこっちを使う。
fn open(event: &str, fork: bool) -> Restrictions {
    let mut restrictions = fixed(event, fork);
    restrictions.operation_outcome = None;
    restrictions
}

fn compile(f: &Fixture, yaml: &str, restrictions: Restrictions) -> compiler::Compiled {
    let path = f.put("wf.yml", yaml);
    compiler::compile(parser::parse_workflows(&[path]).unwrap(), restrictions).unwrap()
}

fn codes(compiled: &compiler::Compiled) -> Vec<String> {
    compiled
        .manifest
        .ir
        .diagnostics
        .iter()
        .map(|d| d.code.clone())
        .collect()
}

fn messages(compiled: &compiler::Compiled, code: &str) -> Vec<String> {
    compiled
        .manifest
        .ir
        .diagnostics
        .iter()
        .filter(|d| d.code == code)
        .map(|d| d.message.clone())
        .collect()
}

/// 読取り site を file path で引く（job index・site 記号は map から対応させる。R1-IMP-2: 決め打ちしない）。
fn site<'a>(compiled: &'a compiler::Compiled, file: &str) -> &'a compiler::UseSite {
    compiled
        .manifest
        .use_sites
        .iter()
        .find(|site| site.kind == "file-read" && site.file.as_deref() == Some(file))
        .unwrap_or_else(|| {
            panic!(
                "{file} の file-read site が無い: {:?}",
                compiled.manifest.use_sites
            )
        })
}

/// 保存 member を relative path で引く。
fn member<'a>(
    compiled: &'a compiler::Compiled,
    relative_path: &str,
) -> &'a compiler::MemberSnapshot {
    compiled
        .manifest
        .members
        .iter()
        .find(|m| m.relative_path == relative_path)
        .unwrap_or_else(|| {
            panic!(
                "member {relative_path} が無い: {:?}",
                compiled
                    .manifest
                    .members
                    .iter()
                    .map(|m| &m.relative_path)
                    .collect::<Vec<_>>()
            )
        })
}

/// per-op の io 成功入力（`shell_io_success_j<j>_s<s>_<通し番号>`）を命令順に取り出す。
/// 通し番号は lowering 順に増えるので、数値順が命令順と同じになる。
fn io_inputs(model: &str, job: usize, step: usize) -> Vec<String> {
    let prefix = format!("shell_io_success_j{job}_s{step}_");
    let mut found = std::collections::BTreeSet::new();
    let mut rest = model;
    while let Some(at) = rest.find(&prefix) {
        let tail = &rest[at + prefix.len()..];
        let digits: String = tail.chars().take_while(|c| c.is_ascii_digit()).collect();
        if digits.is_empty() {
            rest = tail;
            continue;
        }
        found.insert((
            digits.parse::<usize>().unwrap(),
            format!("{prefix}{digits}"),
        ));
        rest = &tail[digits.len()..];
    }
    found.into_iter().map(|(_, name)| name).collect()
}

/// NuSMV は summary で括弧と空白を正規化して再現するので、比較は正規形で行う。
fn normalize(expr: &str) -> String {
    expr.chars()
        .filter(|c| !c.is_whitespace() && *c != '(' && *c != ')')
        .collect()
}

/// probe 式（`AG !(expr)`）の到達可否を読む。`AG !expr` が偽なら到達可能。
fn reachable(model: &str, f: &Fixture, name: &str, expr: &str) -> bool {
    let path = f.put(
        name,
        &format!("{model}\nCTLSPEC NAME probe := AG !({expr});\n"),
    );
    let log_path = f
        .root
        .join(format!("{}.log", name.trim_end_matches(".smv")));
    let result = verification::verify(&path, &log_path, 120).unwrap();
    let log = fs::read_to_string(&log_path).unwrap();
    assert_eq!(result.exit_code, Some(0), "{log}");
    assert!(log.contains("No deadlock state exists"), "{log}");
    let want = normalize(&format!("AG !({expr})"));
    let found: Vec<bool> = result
        .properties
        .iter()
        .filter(|p| normalize(&p.expression) == want)
        .map(|p| p.value)
        .collect();
    // 同じ式を2度持つ性質（job単位で同じlatchを照会する等）もあるので、値が揃うことを要求する。
    assert!(
        !found.is_empty(),
        "probe式が結果に無い: {expr}: {:?}",
        result.properties
    );
    assert!(
        found.iter().all(|v| *v == found[0]),
        "同じ式の結果が食い違う: {expr}: {found:?}"
    );
    !found[0]
}

fn atom(text: &str) -> String {
    workflow_smv::smv::atom(text)
}

/// 受理の根拠は runner が既定bashへ適用する `set -e`。`bash` 明示と既定では受理し、引数を足した
/// 形・custom template・cmd・pwsh は実行環境を確定できないので不受理にする（R1-IMP-3）。
#[test]
fn accepted_forms_depend_on_bash_fail_fast() {
    let f = Fixture::new();
    let yaml =
        |shell: Option<&str>| pr_pair(SINGLE_CHAIN, &["dist/**"], "dist-out", CAT_ONE, &[], shell);

    for (label, shell) in [
        ("既定Shell", None),
        ("bash", Some("bash")),
        ("sh", Some("sh")),
    ] {
        let compiled = compile(&f, &yaml(shell), fixed("pull_request", true));
        let accepted = messages(&compiled, "shell-restricted-form")
            .into_iter()
            .any(|m| m.contains("を受理"));
        assert!(
            accepted,
            "{label} で受理根拠の診断が無い: {:?}",
            messages(&compiled, "shell-restricted-form")
        );
        assert!(
            !codes(&compiled).contains(&"shell-contract".to_owned()),
            "{label} で受理したのに未知近似診断: {:?}",
            codes(&compiled)
        );
        assert!(
            !serde_json::to_string(&compiled.manifest)
                .unwrap()
                .contains("opaque-may-read"),
            "{label} で受理したのに opaque 近似が残る"
        );
        assert!(
            compiled
                .manifest
                .use_sites
                .iter()
                .any(|s| s.kind == "file-read" && s.file.as_deref() == Some(OUT_APP)),
            "{label} で file-read site が立っていない"
        );
        // 受理根拠を実行環境込みで残す。
        let text = messages(&compiled, "shell-restricted-form").join("\n");
        match shell {
            None => assert!(text.contains("既定Shell"), "{text}"),
            Some(value) => assert!(text.contains(&format!("step指定 shell: {value}")), "{text}"),
        }
    }

    // `bash -e` でも runner が渡す flag は custom template と同じ扱いなので確定できない。
    for shell in [
        "bash -e",
        "bash -eo pipefail",
        "bash -x",
        "bash {0}",
        "cmd",
        "pwsh",
        "powershell",
    ] {
        let compiled = compile(&f, &yaml(Some(shell)), fixed("pull_request", true));
        assert!(
            serde_json::to_string(&compiled.manifest)
                .unwrap()
                .contains("opaque-may-read"),
            "{shell} で閉じたformを受理した: {:?}",
            codes(&compiled)
        );
        assert!(
            messages(&compiled, "shell-fail-fast")
                .iter()
                .any(|m| m.contains("fail-fastを確定できない") && m.contains(shell)),
            "{shell}: 不受理の根拠が診断に残らない: {:?}",
            messages(&compiled, "shell-fail-fast")
        );
        assert!(
            !compiled
                .manifest
                .use_sites
                .iter()
                .any(|s| s.kind == "file-read"),
            "{shell} で読取りsiteまで立ってしまった"
        );
    }
}

/// GLOB対: 保存 member・復元・由来・内容利用を file 単位で分ける（R1-IMP-2 の期待値）。
/// `app.js` は `trusted`+LF、`generated/generated.js` は `pr-editable`+LF。PR-ref YAML の生成なので
/// 両方とも未信頼由来（`trusted` という文字列を信頼性の根拠にしない）。
#[test]
fn glob_pair_tracks_each_file_separately() {
    let f = Fixture::new();
    let model = compile(
        &f,
        &pr_pair(GLOB_CHAIN, &["dist/**"], "dist-out", CAT_TWO, &[], None),
        fixed("pull_request", true),
    );
    let smv = model.smv.clone();

    // 保存: 2つの member が別々に列挙される（未知 region 近似ではない）。
    let app = member(&model, "app.js");
    let generated = member(&model, "generated/generated.js");
    assert_ne!(app.presence, generated.presence);
    assert!(
        reachable(&smv, &f, "glob_save_app.smv", &app.presence),
        "app.js の保存が不達"
    );
    assert!(
        reachable(&smv, &f, "glob_save_generated.smv", &generated.presence),
        "generated/generated.js の保存が不達"
    );

    // 内容利用: site ごとに別々の値を読む（取り違えは不達）。
    let app_site = site(&model, OUT_APP);
    let generated_site = site(&model, OUT_GENERATED);
    let app_content = app_site.content_flag.clone().unwrap();
    let generated_content = generated_site.content_flag.clone().unwrap();
    let app_value = app_site.content_value.clone().unwrap();
    let generated_value = generated_site.content_value.clone().unwrap();
    assert!(
        reachable(
            &smv,
            &f,
            "glob_app_content.smv",
            &format!("{app_content} & {app_value} = {}", atom(TRUSTED))
        ),
        "app.js を trusted+LF で読んでいない"
    );
    assert!(
        reachable(
            &smv,
            &f,
            "glob_generated_content.smv",
            &format!(
                "{generated_content} & {generated_value} = {}",
                atom(PR_EDITABLE)
            )
        ),
        "generated/generated.js を pr-editable+LF で読んでいない"
    );
    assert!(
        !reachable(
            &smv,
            &f,
            "glob_swap.smv",
            &format!("{app_content} & {app_value} = {}", atom(PR_EDITABLE))
        ),
        "app.js を pr-editable+LF で読めてしまう（member と file の対応が壊れている）"
    );

    // 由来: 2ファイルとも未信頼（`_untrusted`）として読める。
    let app_file = format!(
        "file_j{}_{}",
        app_site.job,
        atom(app_site.file.as_deref().unwrap())
    );
    let generated_file = format!(
        "file_j{}_{}",
        generated_site.job,
        atom(generated_site.file.as_deref().unwrap())
    );
    assert!(
        reachable(
            &smv,
            &f,
            "glob_app_untrusted.smv",
            &format!("{app_content} & {app_file}_untrusted & {app_file}_shared")
        ),
        "app.js の読取りが未信頼・shared由来として立っていない"
    );
    assert!(
        reachable(
            &smv,
            &f,
            "glob_generated_untrusted.smv",
            &format!("{generated_content} & {generated_file}_untrusted & {generated_file}_shared")
        ),
        "generated/generated.js の読取りが未信頼・shared由来として立っていない"
    );

    // 対: `!dist/generated/**` を足すと member 検索から外れ、復元・内容利用だけ不達になる。
    let excluded = compile(
        &f,
        &pr_pair(
            GLOB_CHAIN,
            &["dist/**", "!dist/generated/**"],
            "dist-out",
            CAT_TWO,
            &[],
            None,
        ),
        fixed("pull_request", true),
    );
    assert_eq!(
        excluded
            .manifest
            .members
            .iter()
            .map(|m| m.relative_path.clone())
            .collect::<Vec<_>>(),
        vec!["app.js".to_owned()],
        "'!'除外が member 列挙に効いていない"
    );
    let excluded_smv = excluded.smv.clone();
    let excluded_app = site(&excluded, OUT_APP);
    let excluded_generated = site(&excluded, OUT_GENERATED);
    assert!(
        reachable(
            &excluded_smv,
            &f,
            "glob2_app_content.smv",
            &format!(
                "{} & {} = {}",
                excluded_app.content_flag.clone().unwrap(),
                excluded_app.content_value.clone().unwrap(),
                atom(TRUSTED)
            )
        ),
        "除外後も app.js の内容利用は成立するはず"
    );
    assert!(
        !reachable(
            &excluded_smv,
            &f,
            "glob2_generated_content.smv",
            &excluded_generated.content_flag.clone().unwrap()
        ),
        "除外した generated/generated.js の内容利用が到達可能"
    );
}

/// NAME対: 名前一致では保存→復元→由来→内容利用が1状態に揃う。名前不一致では復元物が生えず、
/// 内容利用も不達になる（保存自体は成功したまま）。
#[test]
fn name_pair_restore_and_missing_name_stay_apart() {
    let f = Fixture::new();
    let restored = compile(
        &f,
        &pr_pair(SINGLE_CHAIN, &["dist/**"], "dist-out", CAT_ONE, &[], None),
        fixed("pull_request", true),
    );
    let smv = restored.smv.clone();
    let read = site(&restored, OUT_APP);
    let file = format!("file_j{}_{}", read.job, atom(OUT_APP));
    let flag = read.content_flag.clone().unwrap();
    let value = read.content_value.clone().unwrap();
    // 復元（存在・shared）＋由来（未信頼）＋内容利用（読んだ値）を同じ状態で見せる。
    assert!(
        reachable(
            &smv,
            &f,
            "name_full_chain.smv",
            &format!(
                "{file} & {file}_shared & {file}_untrusted & {flag} & {value} = {}",
                atom(PR_EDITABLE)
            )
        ),
        "保存→復元→由来→利用が1状態に揃わない"
    );

    // 対: download name を不一致にすると復元物が生えず、読取りも到達しない（保存 member は残る）。
    let missing = compile(
        &f,
        &pr_pair(
            SINGLE_CHAIN,
            &["dist/**"],
            "dist-out-missing",
            CAT_ONE,
            &[],
            None,
        ),
        fixed("pull_request", true),
    );
    assert!(
        missing
            .manifest
            .members
            .iter()
            .any(|m| m.relative_path == "app.js"),
        "upload 自体は成功しているので保存 member は消えない"
    );
    let missing_smv = missing.smv.clone();
    let missing_read = site(&missing, OUT_APP);
    let missing_file = format!("file_j{}_{}", missing_read.job, atom(OUT_APP));
    assert!(
        !reachable(&missing_smv, &f, "name_missing_present.smv", &missing_file),
        "名前不一致で復元物が到達してしまう"
    );
    assert!(
        !reachable(
            &missing_smv,
            &f,
            "name_missing_use.smv",
            &missing_read.content_flag.clone().unwrap()
        ),
        "名前不一致で内容利用が到達してしまう"
    );
}

/// PERM対: push で生成した内容なので復元物は未信頼由来ではなく、strict な `privileged_untrusted_use`
/// は両者不達（境界到達は期待しない）。権限差は、同じ `built`+LF の読取りに write 権限 guard を
/// 組み合わせた照会でのみ分ける（信頼された内容を未信頼へ変更して通す検査にしない）。
#[test]
fn perm_pair_content_and_write_guard_contrast() {
    let f = Fixture::new();
    let write = compile(&f, &perm_pair("write", CAT_ONE, None), fixed("push", false));
    let read = compile(&f, &perm_pair("read", CAT_ONE, None), fixed("push", false));
    for (label, compiled) in [("write", &write), ("read", &read)] {
        let smv = compiled.smv.clone();
        let site_ = site(compiled, OUT_APP);
        let flag = site_.content_flag.clone().unwrap();
        let value = site_.content_value.clone().unwrap();
        let file = format!("file_j{}_{}", site_.job, atom(OUT_APP));
        assert!(
            reachable(
                &smv,
                &f,
                &format!("perm_content_{label}.smv"),
                &format!("{flag} & {value} = {}", atom(BUILT))
            ),
            "{label} で built+LF の内容利用が不達"
        );
        // push 生成なので復元内容は未信頼由来ではない（provenance=no）。
        assert!(
            !reachable(
                &smv,
                &f,
                &format!("perm_untrusted_{label}.smv"),
                &format!("{flag} & {file}_untrusted")
            ),
            "{label} で復元内容が未信頼由来として読めてしまう"
        );
        // 境界到達（未信頼内容×write権限）は両者不達が期待。
        assert!(
            !reachable(
                &smv,
                &f,
                &format!("perm_boundary_{label}.smv"),
                "privileged_untrusted_use"
            ),
            "{label} で strict 境界が到達可能"
        );
    }
    // write 権限 guard を積んだ照会だけが開く（内容は同じ built+LF のまま、信頼状態は変えない）。
    // guard 式は map の同一読取り site のものを使う（`make_queries.py` の context_effective_write と同じ照会）。
    let write_site = site(&write, OUT_APP);
    let read_site = site(&read, OUT_APP);
    assert!(
        reachable(
            &write.smv,
            &f,
            "perm_write_guard.smv",
            &format!(
                "{} & {}",
                write_site.content_flag.clone().unwrap(),
                write_site.privilege_guard
            )
        ),
        "contents: write で write権限下の読取りが不達: {:?}",
        write_site.privilege_guard
    );
    assert!(
        !reachable(
            &read.smv,
            &f,
            "perm_read_guard.smv",
            &format!(
                "{} & {}",
                read_site.content_flag.clone().unwrap(),
                read_site.privilege_guard
            )
        ),
        "contents: read でも write権限下の読取りが到達する: {:?}",
        read_site.privilege_guard
    );
}

/// 単一 job の job index を id から引く（R1-IMP-2: job index を決め打ちしない）。
fn job_index(compiled: &compiler::Compiled, id: &str) -> usize {
    compiled
        .manifest
        .ir
        .jobs
        .iter()
        .position(|job| job.id == id)
        .unwrap_or_else(|| panic!("job {id} が無い"))
}

/// R1a: 本文末尾の `&&` 連鎖で末尾要素だけが失敗するとき、成功済み prefix の書込みは残り、
/// 後続要素と後続 step は走らない。`&&` を改行へ機械的に置換した意味（全部走る）と違うことを見る。
#[test]
fn chain_failure_keeps_writes_before_it() {
    let f = Fixture::new();
    let marker = "echo \"marker\" > later.txt";
    let compiled = compile(
        &f,
        &pr_pair(
            GLOB_CHAIN,
            &["dist/**"],
            "dist-out",
            CAT_ONE,
            &[marker],
            None,
        ),
        open("pull_request", true),
    );
    let smv = compiled.smv.clone();
    let job = job_index(&compiled, "build");
    // 要素ごとの io 成功入力が残っていること（失敗の可能性を丸ごと消していない）を先に確認する。
    let io = io_inputs(&smv, job, 0);
    assert_eq!(io.len(), 3, "mkdir・書込み2本の per-op 入力が無い: {io:?}");
    let app = format!("file_j{job}_{}", atom("/workspace/dist/app.js"));
    let generated = format!(
        "file_j{job}_{}",
        atom("/workspace/dist/generated/generated.js")
    );
    let restored = format!("file_j{job}_{}", atom(OUT_APP));
    let later = format!("file_j{job}_{}", atom("/workspace/later.txt"));
    let read_flag = site(&compiled, OUT_APP).content_flag.clone().unwrap();

    // io 入力は IVAR で CTLSPEC に書けないので、経路は状態効果で分ける。
    // `dist/generated/generated.js` を書く命令はこの连锁の末尾要素だけなので、
    // app.js だけ書けて generated.js が書けない状態＝末尾要素だけが失敗した経路になる。
    assert!(
        reachable(
            &smv,
            &f,
            "chain_tail_prefix_kept.smv",
            &format!("{app} & !{generated}")
        ),
        "成功済み prefix の書込みが残らない"
    );
    assert!(
        reachable(
            &smv,
            &f,
            "chain_tail_step_failure.smv",
            &format!("{app} & !{generated} & had_failure_j{job}")
        ),
        "末尾要素の失敗が step 失敗にならない"
    );
    // 順序は保つ: 前半の書込みが無いまま末尾要素だけが走る経路は無い。
    assert!(
        !reachable(
            &smv,
            &f,
            "chain_order_swapped.smv",
            &format!("!{app} & {generated}")
        ),
        "prefix を飛ばして末尾要素だけが走った"
    );
    // 连锁の失敗は job 失敗として伝わり、後続 step（download・cat・後続 run）は実行されない。
    assert!(
        !reachable(
            &smv,
            &f,
            "chain_tail_downloads.smv",
            &format!("{app} & !{generated} & {restored}")
        ),
        "连锁失敗後も download が復元してしまう"
    );
    assert!(
        !reachable(
            &smv,
            &f,
            "chain_tail_later_steps.smv",
            &format!("{app} & !{generated} & {later}")
        ),
        "连锁失敗後も後続 step が走る"
    );
    assert!(
        !reachable(
            &smv,
            &f,
            "chain_tail_still_reads.smv",
            &format!("{app} & !{generated} & {read_flag}")
        ),
        "连锁失敗後も復元内容の読取りが到達する"
    );
    // 全要素が成功する経路では両方書けて後続 step も走る。
    assert!(
        reachable(
            &smv,
            &f,
            "chain_all_success.smv",
            &format!("{app} & {generated} & {later}")
        ),
        "全要素成功の経路で後続 step が走らない"
    );
}

/// R1-IMP-1: `cat <a> <b> 2>/dev/null || true` の読取り失敗は引数ごとに分かれる。片方の読みが
/// 失敗しても他方の内容利用は成立し、`|| true` で step status は成功のまま後続行が走る。
/// generic な step 失敗（`had_failure`）とは別軸で照会する。
#[test]
fn cat_read_failure_keeps_other_operand_and_step() {
    let f = Fixture::new();
    let marker = "echo \"marker\" > later.txt";
    let compiled = compile(
        &f,
        &pr_pair(
            GLOB_CHAIN,
            &["dist/**"],
            "dist-out",
            CAT_TWO,
            &[marker],
            None,
        ),
        open("pull_request", true),
    );
    let smv = compiled.smv.clone();
    let job = job_index(&compiled, "build");
    // cat step は引数ぶんの per-path 読取り入力を持つ（失敗可能性を削除していない）。
    let io = io_inputs(&smv, job, 3);
    assert_eq!(
        io.len(),
        2,
        "cat の per-path 読取り入力が引数と違う: {io:?}"
    );
    let app = format!("file_j{job}_{}", atom(OUT_APP));
    let generated = format!("file_j{job}_{}", atom(OUT_GENERATED));
    let app_flag = site(&compiled, OUT_APP).content_flag.clone().unwrap();
    let generated_flag = site(&compiled, OUT_GENERATED).content_flag.clone().unwrap();
    let later = format!("file_j{job}_{}", atom("/workspace/later.txt"));

    // 両方復元された状態でも、片方の読みだけ失敗させればその引数の観測だけが不達になる。
    assert!(
        reachable(
            &smv,
            &f,
            "cat_tail_read_fails.smv",
            &format!(
                "{app} & {generated} & {app_flag} & !{generated_flag} & !had_failure_j{job} & {later}"
            )
        ),
        "後ろの引数だけの読取り失敗で app.js の利用か後続行まで落ちる"
    );
    // 先頭の引数が失敗する対照（file は存在するが読取りが失敗する条件）。
    assert!(
        reachable(
            &smv,
            &f,
            "cat_head_read_fails.smv",
            &format!(
                "{app} & {generated} & !{app_flag} & {generated_flag} & !had_failure_j{job} & {later}"
            )
        ),
        "先頭の引数だけの読取り失敗で後の引数と後続行まで落ちる"
    );
    // 両方の読みが失敗しても内容観測は生じず、step は成功したまま後続行が走る。
    assert!(
        reachable(
            &smv,
            &f,
            "cat_both_reads_fail.smv",
            &format!(
                "{app} & {generated} & !{app_flag} & !{generated_flag} & !had_failure_j{job} & {later}"
            )
        ),
        "両方の読取り失敗で step が失敗し後続行が止まる"
    );
    // 読みが全て成功する経路では2つの観測が揃う。
    assert!(
        reachable(
            &smv,
            &f,
            "cat_both_read.smv",
            &format!("{app_flag} & {generated_flag}")
        ),
        "両方の読取りが成功する経路が無い"
    );

    // 読む path がどちらも復元されないケース（保存 member は別 file。download 自体は成功する）:
    // 内容観測は生じないが、エラー抑制で後続 step は進む。
    let missing = compile(
        &f,
        &pr_pair(
            OTHER_CHAIN,
            &["dist/**"],
            "dist-out",
            CAT_TWO,
            &[marker],
            None,
        ),
        fixed("pull_request", true),
    );
    let missing_smv = missing.smv.clone();
    let missing_job = job_index(&missing, "build");
    let missing_app = format!("file_j{missing_job}_{}", atom(OUT_APP));
    let missing_generated = format!("file_j{missing_job}_{}", atom(OUT_GENERATED));
    let missing_later = format!("file_j{missing_job}_{}", atom("/workspace/later.txt"));
    assert!(
        !reachable(
            &missing_smv,
            &f,
            "cat_none_present.smv",
            &format!("{missing_app} | {missing_generated}")
        ),
        "復元が無いのに復元 file が存在する経路がある"
    );
    assert!(
        !reachable(
            &missing_smv,
            &f,
            "cat_no_content.smv",
            &format!(
                "{} | {}",
                site(&missing, OUT_APP).content_flag.clone().unwrap(),
                site(&missing, OUT_GENERATED).content_flag.clone().unwrap()
            )
        ),
        "復元が無いのに内容観測が生じる"
    );
    assert!(
        reachable(
            &missing_smv,
            &f,
            "cat_none_continues.smv",
            &format!("{missing_later} & !had_failure_j{missing_job}")
        ),
        "復元物なしで `|| true` の後続 step が走らない（step失敗と混同されている）"
    );
}

/// 裸の `cat <path>`（既存受理）は意味を変えない: file が無ければ per-op io の失敗として step が
/// 失敗し、後続 step は走らない。
#[test]
fn bare_cat_missing_file_still_fails_step() {
    let f = Fixture::new();
    let marker = "echo \"marker\" > later.txt";
    let compiled = compile(
        &f,
        &pr_pair(
            GLOB_CHAIN,
            &["dist/**"],
            "dist-out",
            "cat out/app.js",
            &[marker],
            None,
        ),
        open("pull_request", true),
    );
    let smv = compiled.smv.clone();
    let job = job_index(&compiled, "build");
    let app = format!("file_j{job}_{}", atom(OUT_APP));
    let later = format!("file_j{job}_{}", atom("/workspace/later.txt"));
    let flag = site(&compiled, OUT_APP).content_flag.clone().unwrap();
    assert!(
        reachable(
            &smv,
            &f,
            "bare_cat_fails.smv",
            &format!("!{app} & had_failure_j{job}")
        ),
        "裸 cat の欠損が step 失敗にならない"
    );
    assert!(
        !reachable(
            &smv,
            &f,
            "bare_cat_continues.smv",
            &format!("!{app} & {later}")
        ),
        "裸 cat が欠損後も後続 step を走らせてしまう"
    );
    assert!(
        reachable(
            &smv,
            &f,
            "bare_cat_reads.smv",
            &format!("{app} & {flag} & {later}")
        ),
        "存在する経路で読みと後続が揃って到達しない"
    );
}

/// 未対応形は `shell-contract` 診断と追跡fileへの未知近似（`opaque-may-read`）のまま（設計1.3）。
#[test]
fn rejected_forms_keep_opaque_approximation() {
    let f = Fixture::new();
    let cases: [(&str, &str, &str); 15] = [
        (
            "glob展開したcat",
            SINGLE_CHAIN,
            "cat out/* 2>/dev/null || true",
        ),
        (
            "flag付きcat",
            SINGLE_CHAIN,
            "cat -n out/app.js 2>/dev/null || true",
        ),
        (
            "stderr抑制なしの複数cat",
            SINGLE_CHAIN,
            "cat out/app.js out/generated/generated.js || true",
        ),
        (
            "|| trueなしのcat",
            SINGLE_CHAIN,
            "cat out/app.js 2>/dev/null",
        ),
        ("stdinリダイレクト読み", SINGLE_CHAIN, "cat < out/app.js"),
        (
            "catと&&の後続command",
            SINGLE_CHAIN,
            "cat out/app.js && echo x > out/other.txt",
        ),
        (
            "连锁の後ろに別command",
            "mkdir -p dist && echo \"x\" > dist/app.js\necho second > dist/second.js",
            CAT_ONE,
        ),
        (
            "连锁に混ざる未対応要素",
            "mkdir -p dist && cat dist/app.js",
            CAT_ONE,
        ),
        (
            "连锁のflag風payload",
            "mkdir -p dist && echo \"-n\" > dist/app.js",
            CAT_ONE,
        ),
        (
            "连锁の引用付きpath",
            "mkdir -p dist && echo \"x\" > \"dist/app.js\"",
            CAT_ONE,
        ),
        (
            "连锁のcommand substitution path",
            "mkdir -p dist && echo \"x\" > \"$(echo dist)/app.js\"",
            CAT_ONE,
        ),
        (
            "连锁のglob path",
            "mkdir -p dist && echo \"x\" > dist/*.js",
            CAT_ONE,
        ),
        (
            "连锁のhome展開path",
            "mkdir -p ~/.cache && echo \"x\" > ~/.cache/app.js",
            CAT_ONE,
        ),
        (
            "连锁のappend",
            "mkdir -p dist && echo \"x\" >> dist/app.js",
            CAT_ONE,
        ),
        (
            "连锁のrm要素",
            "rm -rf dist && echo \"x\" > dist/app.js",
            CAT_ONE,
        ),
    ];
    for (label, generation, cat) in cases {
        let compiled = compile(
            &f,
            &pr_pair(generation, &["dist/**"], "dist-out", cat, &[], None),
            fixed("pull_request", true),
        );
        assert!(
            codes(&compiled).contains(&"shell-contract".to_owned()),
            "{label}: 未知近似の診断が残らない: {:?}",
            codes(&compiled)
        );
        assert!(
            serde_json::to_string(&compiled.manifest)
                .unwrap()
                .contains("opaque-may-read"),
            "{label}: 未知操作近似が消えている: {:?}",
            codes(&compiled)
        );
        // 別の run step（生成の连锁）は受理できるので、診断 code の有無だけでは不受理を判定できない。
        // 未知近似が残ること（上の2つ）を不受理の根拠にする。
    }
}

/// 受理した `cat` の引数は既知 file として内容状態を宣言し、`mkdir -p` の directory は
/// regular file として登録しない（hashFiles の候補集合と同じ universe に載る。R1-IMP-2・R1-IMP-4）。
#[test]
fn accepted_cat_paths_are_declared_files() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &pr_pair(GLOB_CHAIN, &["dist/**"], "dist-out", CAT_TWO, &[], None),
        fixed("pull_request", true),
    );
    let job = job_index(&compiled, "build");
    let generated = format!("file_j{job}_{}", atom(OUT_GENERATED));
    for suffix in ["", "_shared", "_untrusted", "_content"] {
        assert!(
            compiled
                .manifest
                .variables
                .contains_key(&format!("{generated}{suffix}")),
            "cat の引数 {OUT_GENERATED} の状態 {suffix} が宣言されていない"
        );
    }
    let directory = format!("file_j{job}_{}", atom("/workspace/dist/generated"));
    assert!(
        !compiled.manifest.variables.contains_key(&directory),
        "mkdir -p の directory が regular file として登録されている"
    );
}

/// レビュー R1R-1: stderr 抑止は**独立した語**としての `2>/dev/null`（`2> /dev/null`）だけを末尾で
/// 認める。語境界のない末尾を剥がすと `cat file2>/dev/null` は `file` という別 path を、
/// `cat a 12>/dev/null` は存在しない引数 `1` を作ってしまう。どちらも不受理にして、
/// `shell-contract` 診断と未知近似を残す（一般リダイレクト対応は追加しない）。
#[test]
fn stderr_suppression_must_be_a_separate_trailing_word() {
    use workflow_smv::shell::{self, FailFast};
    let cases = [
        ("語境界のない stderr 抑止", "cat file2>/dev/null || true"),
        ("fd12 を fd2 と誤読する形", "cat a 12>/dev/null || true"),
        ("fd1 の抑止", "cat a 1>/dev/null || true"),
        (
            "引用符内の stderr 抑止風",
            "cat \"out/app.js2>/dev/null\" || true",
        ),
        (
            "stderr 抑止の2重指定",
            "cat a 2>/dev/null 2>/dev/null || true",
        ),
        ("dev/null 以外の抑止先", "cat a 2>/dev/zero || true"),
        ("stdout への折返し", "cat a > /dev/null || true"),
    ];
    for (label, body) in cases {
        assert!(
            shell::parse_with(body, FailFast::Enabled).is_err(),
            "{label}: `{body}` を受理してしまった"
        );
    }
    // 生成モデル側でも未知近似と診断が残る（書き換えた path の file 状態を作らない）。
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &pr_pair(
            GLOB_CHAIN,
            &["dist/**"],
            "dist-out",
            "cat out/app.js2>/dev/null || true",
            &[],
            None,
        ),
        fixed("pull_request", true),
    );
    assert!(
        codes(&compiled).contains(&"shell-contract".to_owned()),
        "語境界のない stderr 抑止の診断が消えている: {:?}",
        codes(&compiled)
    );
    let dumped = serde_json::to_string(&compiled.manifest).unwrap();
    assert!(dumped.contains("opaque-may-read"), "未知近似が消えている");
    // 書き換えた path（`app.js2`）の file 状態・読取り site を作っていないことを名前で検査する
    // （`app.js2` という文字列自体は Opaque 命令に残った原文なので、変数名で見る）。
    let mutated = atom("/workspace/out/app.js2");
    assert!(
        !compiled
            .manifest
            .variables
            .keys()
            .any(|name| name.contains(&mutated)),
        "語境界のない末尾から別 path の file 状態を作っている: {:?}",
        compiled
            .manifest
            .variables
            .keys()
            .filter(|name| name.starts_with("file_"))
            .collect::<Vec<_>>()
    );
    assert!(
        compiled.manifest.use_sites.iter().all(|s| !s
            .file
            .as_deref()
            .unwrap_or_default()
            .ends_with("app.js2")),
        "語境界のない末尾から別 path の読取り site を作っている"
    );
}

/// R1R-1 の受理側: 承認した `2>/dev/null` と `2> /dev/null` の2変種は受理し、引数 path を
/// 変えない（`cat a b 2>/dev/null || true` は a・b 両方がそのまま残る）。
#[test]
fn accepted_stderr_suppression_variants_keep_operand_paths() {
    use workflow_smv::shell::{self, FailFast, Instruction};
    for (body, expected) in [
        ("cat a b 2>/dev/null || true", 2),
        ("cat a b 2> /dev/null || true", 2),
        ("cat a 2> /dev/null || true", 1),
        ("cat a 2>/dev/null || true", 1),
    ] {
        let program = shell::parse_with(body, FailFast::Enabled)
            .unwrap_or_else(|_| panic!("承認した形 `{body}` が不受理"));
        match program.instructions.as_slice() {
            [Instruction::ObserveExisting { paths }] => {
                assert_eq!(paths.len(), expected, "`{body}` の引数数が想定と違う")
            }
            other => panic!("`{body}` の命令列が想定と違う（要素数 {}）", other.len()),
        }
    }
    // 生成モデル側でも path 単位の内容状態と読取り site が元の path に立つ。
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &pr_pair(
            GLOB_CHAIN,
            &["dist/**"],
            "dist-out",
            "cat out/app.js out/generated/generated.js 2> /dev/null || true",
            &[],
            None,
        ),
        fixed("pull_request", true),
    );
    let job = job_index(&compiled, "build");
    for path in [OUT_APP, OUT_GENERATED] {
        assert!(
            compiled
                .manifest
                .variables
                .contains_key(&format!("file_j{job}_{}", atom(path))),
            "{path} の file 状態が宣言されていない"
        );
        let _ = site(&compiled, path);
    }
    assert!(
        !codes(&compiled).contains(&"shell-contract".to_owned()),
        "承認した空白変種で shell-contract 診断が出ている: {:?}",
        codes(&compiled)
    );
    assert!(
        codes(&compiled).contains(&"shell-restricted-form".to_owned()),
        "受理来歴の診断が残っていない: {:?}",
        codes(&compiled)
    );
}

/// レビュー R1R-2: `fi`・`else`・`esac`・`}` の直前はブロック終端であって本文終端ではない。
/// 承認済みの受理位置は「コメント・空行を除くトップレベルの本文ただ1行」だけなので、branch や
/// case に埋まった連鎖、前後に別 command を持つ連鎖は受理しない（`&&` の途中失敗を alive=false へ
/// 落とす実装は制御構造を含む一般形へは適用できないため）。
#[test]
fn chain_at_block_end_is_not_accepted() {
    use workflow_smv::shell::{self, FailFast};
    let cases = [
        (
            "fi の後ろに別command",
            "if [ \"x\" = \"x\" ]; then\nmkdir -p d && echo \"A\" > d/a\nfi\necho \"after\" > after\n",
        ),
        (
            "then 節にだけ埋まった连锁",
            "if [ \"x\" = \"x\" ]; then\nmkdir -p d && echo \"A\" > d/a\nfi\n",
        ),
        (
            "else 節に埋まった连锁",
            "if [ \"x\" = \"x\" ]; then\necho \"A\" > a\nelse\nmkdir -p d && echo \"B\" > d/b\nfi\n",
        ),
        (
            "连锁の後ろに別command",
            "mkdir -p d && echo \"A\" > d/a\necho \"after\" > after",
        ),
        (
            "别command の後ろに连锁",
            "echo \"A\" > a\nmkdir -p d && echo \"B\" > d/b",
        ),
    ];
    for (label, body) in cases {
        assert!(
            shell::parse_with(body, FailFast::Enabled).is_err(),
            "{label}: 承認外の连锁を受理してしまった"
        );
    }
    // 承認済み（トップレベルの本文ただ1行）は受理する。
    assert!(shell::parse_with("mkdir -p d && echo \"A\" > d/a", FailFast::Enabled).is_ok());
    // 生成モデル側でも未知近似と診断が残る。
    let f = Fixture::new();
    let generation = "if [ \"x\" = \"x\" ]; then\n  mkdir -p dist && echo \"x\" > dist/app.js\nfi\n  echo \"second\" > dist/second.js";
    let compiled = compile(
        &f,
        &pr_pair(generation, &["dist/**"], "dist-out", CAT_ONE, &[], None),
        fixed("pull_request", true),
    );
    assert!(
        codes(&compiled).contains(&"shell-contract".to_owned()),
        "ブロック終端の连锁の診断が消えている: {:?}",
        codes(&compiled)
    );
    assert!(
        serde_json::to_string(&compiled.manifest)
            .unwrap()
            .contains("opaque-may-read"),
        "ブロック終端の连锁で未知近似が消えている"
    );
}

#[test]
fn short_chain_only_accepts_literal_words_and_fixed_file_removal() {
    use workflow_smv::shell::{self, FailFast, Instruction};
    let body = "echo sample_1 > dist/a && rm -f dist/a";
    assert!(matches!(
        shell::parse_with(body, FailFast::Enabled)
            .unwrap()
            .instructions
            .as_slice(),
        [
            Instruction::Write { .. },
            Instruction::Remove { force: true, .. }
        ]
    ));
    for mode in [FailFast::Unknown, FailFast::Disabled] {
        assert!(shell::parse_with(body, mode).is_err());
    }
    for bad in [
        "rm -f ../a",
        "rm -f /a",
        "rm -f dir/*",
        "rm -f -r",
        "rm -f a b",
        "rm -f $X",
        "rm -f dir/",
        "rm -rf dir",
        "echo -n > a",
        "echo a b > a",
        "echo $x > a",
        "echo ~ > a",
        "echo a* > a",
        "echo x > #comment",
        "echo x > d/{a,b}",
    ] {
        assert!(
            shell::parse_with(&format!("echo ok > a && {bad}"), FailFast::Enabled).is_err(),
            "{bad}"
        );
    }
}
