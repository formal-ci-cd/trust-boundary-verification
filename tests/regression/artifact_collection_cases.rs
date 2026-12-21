//! `actions/download-artifact` v8 の候補集合取得（静的 pattern・name 省略の全件）の回帰検査。
//!
//! 根拠は固定 SHA `9000827ccba6bdab643e8b6fd33ac0654aef8333`（v8.0.2）の公式
//! `src/download-artifact.ts` の読解で確定した期待結果。EB 原本は使わず inline YAML のみを扱う。
//! 実 workflow・実 Shell は実行せず、生成モデルの診断・map 構造・NuSMV 到達性だけを見る。
//!
//! 対照群:
//! - `pattern_selects_both_artifacts_into_named_subdirectories`（2件一致は両方を名前別 subdir。内容・由来・shared・read site の内容観測が同時に成立）
//! - `untrusted_origin_shared_content_and_write_privilege_hold_together`（未信頼由来・内容・write 権限の連合）
//! - `pattern_with_no_match_keeps_step_success`／`all_with_nothing_uploaded_succeeds`（0件でも step 成功・後続実行）
//! - `all_downloads_every_artifact`／`single_result_lands_directly_under_path`（全件と1件の配置規則）
//! - `name_with_brackets_is_exact_match`（name の角括弧は厳密一致で pattern に化けない）
//! - `name_and_pattern_keeps_name_precedence`（name 優先で pattern は読まれない）
//! - `existing_name_mismatch_still_fails`（単一 name 不一致は失敗のまま）
//! - `api_permission_failure_is_not_a_zero_match_success`（API 権限失敗を0件成功にしない）
//! - `unsupported_collection_inputs_keep_diagnostics`（brace・comment・artifact-ids・merge-multiple・旧版は診断保持）
//! - `digest_error_keeps_written_files_when_the_step_fails`（展開後失敗で書込みと step 成否を分ける）
//!
//! `artifact-ids` の増分（受理は `${{ steps.<ID>.outputs.artifact-id }}` の閉じた形のみ。
//! server 採番の数値 ID はモデルに持たせません）:
//! - `id_reference_restores_only_the_upload_it_names`／`two_id_references_split_by_name_and_a_duplicate_reference_counts_once`
//! - `a_reference_to_a_skipped_upload_falls_back_to_fetching_every_artifact`（出力未設定＝空文字なので全件取得）
//! - `a_partial_id_reference_restores_only_the_existing_upload`（空 token を落として残りで絞る）
//! - `comma_separated_references_with_all_outputs_unset_fail_the_step`（カンマが残れば全件取得にならない）
//! - `references_that_expand_to_an_empty_string_fetch_all_artifacts`（未明示 ID・未存在 step・未設定 output）
//! - `an_overwritten_artifact_id_does_not_resolve_but_the_new_one_does`（latest: true で古い ID は不発＝step 失敗）
//! - `empty_and_blank_ids_inputs_download_all_but_a_comma_stays_unsupported`（getInput は前後空白を除く）
//! - `unresolved_id_references_keep_the_whole_call_unsupported`（name併用・数値literal・任意式・非upload参照は未対応）
//! - `ids_precedence_ignores_pattern`／`id_reference_carries_untrusted_origin_and_write_privilege`
//! - `pattern_whitespace_is_trimmed_like_javascript_not_rust`／`ids_input_trim_matches_the_official_character_set`（前後除去は JavaScript の文字集合。U+0085 は残り U+FEFF は落ちる）
//! - `an_id_token_with_a_javascript_non_whitespace_prefix_stays_unsupported`（先頭に U+0085 を付けた参照は公式が数値変換に失敗するので未対応）
use super::Fixture;
use std::{fs, path::PathBuf};
use workflow_smv::{compiler, ir::Restrictions, parser, smv::atom, verification};

/// 保存側は EB-PATTERN-01 と同じ固定 SHA の v7.0.2。
const UPLOAD: &str = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9";
/// 対象: v8.0.2 の固定 SHA。`artifact-collection` 機能はこの参照と、同じ SHA を指す登録参照だけが持つ。
const DOWNLOAD: &str = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333";
/// 旧版の対照: 登録済みv4.3.0の固定SHA。一覧は名前別に展開する．IDs は未対応．
const V4_PINNED: &str = "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093";
const A_BODY: &str = "a-pr\n";
const B_BODY: &str = "b-pr\n";
const ONE_BODY: &str = "one-pr\n";

// 単一の通常 file を直接指定した upload は、search.ts が archive root を親ディレクトリへ移すため
// member は `a.js` だけになる。よって既定 merge-multiple: false の候補集合取得では、
// 複数件のとき `path/<artifact名>/<member>`、結果1件のとき `path/<member>` が公式の配置である。
/// 2件以上のときだけ成立する名前別 subdir 配置。
const OUT_A: &str = "/workspace/out/part-a/a.js";
const OUT_B: &str = "/workspace/out/part-b/b.js";
const OUT_ONE: &str = "/workspace/out/only-one/one.js";
/// 結果1件のときだけ成立する path 直下配置。
const DIRECT_A: &str = "/workspace/out/a.js";
const DIRECT_B: &str = "/workspace/out/b.js";
const DIRECT_ONE: &str = "/workspace/out/one.js";
/// 検証する配置の file を読む後続 step。読んでいない path は file 状態そのものを作らないため、
/// 否定対照に使う path もここで読む。
const READ_A_B: &str =
    "          cat out/a.js out/part-a/a.js out/b.js out/part-b/b.js 2>/dev/null || true\n";
const READ_ALL: &str = "          cat out/a.js out/part-a/a.js out/b.js out/part-b/b.js 2>/dev/null || true\n          cat out/one.js out/only-one/one.js 2>/dev/null || true\n";
const READ_ONLY_ONE: &str =
    "          cat out/one.js out/only-one/one.js out/a.js out/part-a/a.js 2>/dev/null || true\n";

/// 保存する Artifact（name, 生成 path, 内容, upload の path 指定）。
struct Put(
    &'static str,
    &'static str,
    &'static str,
    Option<&'static str>,
);

/// 既定は生成 path をそのまま upload path にする（単一 file 指定は root が親 dir になる）。
fn put(name: &'static str, path: &'static str, body: &'static str) -> Put {
    Put(name, path, body, None)
}

/// 生成 path と upload path を分ける。glob で dir 配下を渡すと member 名がその dir からの
/// 相対パスになるので、候補同士で `a` と `a/b.txt` のような配置を作る検査に使える。
fn put_globbed(
    name: &'static str,
    create: &'static str,
    glob: &'static str,
    body: &'static str,
) -> Put {
    Put(name, create, body, Some(glob))
}

/// 既定の3件（`part-a`・`part-b`・`only-one`）。
fn puts() -> Vec<Put> {
    vec![
        put("part-a", "src/a.js", A_BODY),
        put("part-b", "src/b.js", B_BODY),
        put("only-one", "src/one.js", ONE_BODY),
    ]
}

/// `puts` を同一 run に保存し、`download` の取得 step と後続 step を挟む workflow。
/// `events` は trigger（PR 由来の未信頼性を立てる対照は `pull_request` を使う）。
fn workflow_with(events: &str, puts: &[Put], download: &str, read: &str) -> String {
    let mut commands = if puts.is_empty() {
        vec!["echo \"setup\" > setup.txt".to_owned()]
    } else {
        vec!["mkdir -p src".to_owned()]
    };
    let mut uploads = String::new();
    let mut echos = Vec::new();
    let mut extra_dirs: Vec<String> = Vec::new();
    for (index, Put(name, path, body, upload_path)) in puts.iter().enumerate() {
        // `echo` が LF を付けるので、YAML へ埋める literal は末尾 LF を除く
        // （閉じ quote が別行になると YAML も Shell 契約も壊れる）。期待内容は `a-pr` + LF のまま。
        let line = body.strip_suffix('\n').unwrap_or(body);
        assert!(
            path.starts_with("src") && upload_path.unwrap_or(path).starts_with("src"),
            "このfixtureの生成先と upload path は src 配下に固定します"
        );
        // 親を持つ path は先に `mkdir -p <親>` を立てる（単一語のみ受理される限定形のまま）。
        let parent = path.rsplit_once('/').map_or("src", |(dir, _)| dir);
        let dir = format!("mkdir -p {parent}");
        if parent != "src" && !extra_dirs.contains(&dir) {
            extra_dirs.push(dir);
        }
        echos.push(format!(
            "echo {} > {path}",
            serde_json::to_string(line).unwrap()
        ));
        // YAML の flow sequence として解釈させないため、名前に特殊文字があれば quoting する。
        let quoted = if name
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
        {
            (*name).to_owned()
        } else {
            format!("\"{name}\"")
        };
        // step ID は `artifact-ids` の参照対照が使う。`with:` の後ろに置いたので、
        // `with` 本文を差し替える既存の対照（skip・overwrite）はそのまま通る。
        let selected = upload_path.unwrap_or(path);
        uploads.push_str(&format!(
            "      - uses: {UPLOAD}\n        with:\n          name: {quoted}\n          path: {selected}\n        id: put{index}\n"
        ));
    }
    commands.extend(extra_dirs);
    commands.extend(echos);
    // 生成は既存の限定した && 契約だけを使い、未対応Shell由来の推測を検査へ混ぜない。
    // `&&` 連鎖は最大4要素（`shell.rs` の split_top_level_and）なので、溢れたら step index が
    // ずれる前にここで止める。
    assert!(
        commands.len() <= 4,
        "生成 step の && 連鎖が公式契約の4要素を超えるため step index がずれる: {commands:?}"
    );
    let created = format!("          {}\n", commands.join(" && "));
    format!(
        "on: {events}\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - id: gen\n        run: |\n{created}{uploads}      - uses: {DOWNLOAD}\n        with:\n{download}      - id: readstep\n        run: |\n{read}"
    )
}

/// 既定3件・`on: push` の workflow（download は step index 4）。
fn workflow(download: &str, read: &str) -> String {
    workflow_with("push", &puts(), download, read)
}

/// 実行条件。操作の成否は固定し、read site の内容追跡と既定 write 権限を有効にする。
fn scenario_at(event: &str, fork: bool) -> Restrictions {
    let json = format!(
        r#"{{"operation_outcome": true,
          "repository_default_write": true,
          "runs": [{{"run": "run0", "event": "{event}", "base_branch": "main", "fork": {fork}}}]}}"#
    );
    let mut restrictions: Restrictions =
        serde_json::from_str(&json).unwrap_or_else(|e| panic!("scenario不正 {json}: {e}"));
    restrictions.trace_uses = true;
    restrictions
}

fn scenario() -> Restrictions {
    scenario_at("push", false)
}

fn compile(f: &Fixture, yaml: &str) -> compiler::Compiled {
    compile_with(f, yaml, scenario())
}

fn compile_with(f: &Fixture, yaml: &str, restrictions: Restrictions) -> compiler::Compiled {
    let path = f.put("wf.yml", yaml);
    compiler::compile(
        parser::parse_workflows(std::slice::from_ref(&path)).unwrap(),
        restrictions,
    )
    .unwrap()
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

/// map に残った download 操作（`kind`・`name`・`collection` の入り方）を JSON で採る。
fn downloads(compiled: &compiler::Compiled) -> Vec<serde_json::Value> {
    operations(compiled)
        .into_iter()
        .filter(|op| op["kind"] == "Download")
        .collect()
}

/// map に残った未対応操作の一覧。
fn unsupported(compiled: &compiler::Compiled) -> Vec<String> {
    operations(compiled)
        .into_iter()
        .filter(|op| op["kind"] == "Unsupported")
        .map(|op| op["action"].as_str().unwrap_or_default().to_owned())
        .collect()
}

fn operations(compiled: &compiler::Compiled) -> Vec<serde_json::Value> {
    compiled
        .manifest
        .ir
        .jobs
        .iter()
        .flat_map(|job| job.steps.iter())
        .flat_map(|step| step.operations.iter())
        .map(|op| serde_json::to_value(op).unwrap())
        .collect()
}

/// job j の file 状態名（実行解決後の絶対 path から決まる）。
fn file(j: usize, path: &str) -> String {
    format!("file_j{}_{}", j, atom(path))
}

/// 制御位置: `puts` 件の保存の後、取得 step の効果を適用済み（offset 2）・
/// 後続 step まで適用済み（offset 3）。step 番号は 0 = 生成 → 保存 → 取得 → 読取り。
fn after(puts: usize, offset: usize) -> String {
    if offset == 3 {
        "pc_j0 = done".into()
    } else {
        format!("pc_j0 = s{}", puts + offset)
    }
}

/// `pattern: <value>` + `path: out` の `with` 本文。
fn pattern(value: &str) -> String {
    format!(
        "          pattern: {}\n          path: out\n",
        serde_json::to_string(value).unwrap()
    )
}

/// `artifact-ids: <value>` + `path: out` の `with` 本文（value は YAML string として quoting）。
fn ids(value: &str) -> String {
    format!(
        "          artifact-ids: {}\n          path: out\n",
        serde_json::to_string(value).unwrap()
    )
}

/// upload step の `artifact-id` 出力参照。公式が IDs 入力へ渡す閉じた形そのものを作る。
/// 数値 ID は使わない（server 採番の値はモデルに存在しない）。
fn id_of(step: &str) -> String {
    format!("${{{{ steps.{step}.outputs.artifact-id }}}}")
}

/// 複数の ID 参照を comma 区切りへ並べる（公式の split 対象）。
fn id_list(steps: &[&str]) -> String {
    steps
        .iter()
        .map(|step| id_of(step))
        .collect::<Vec<String>>()
        .join(",")
}

/// 読み時点の内容観測（flag 名・値の名前）を対象 file の read site から採る。
fn read_site(compiled: &compiler::Compiled, path: &str) -> (String, String) {
    compiled
        .manifest
        .use_sites
        .iter()
        .find(|site| {
            site.content_flag.is_some()
                && site.content_value.is_some()
                && site.file.as_deref().is_some_and(|f| atom(f) == atom(path))
        })
        .map(|site| {
            (
                site.content_flag.clone().unwrap(),
                site.content_value.clone().unwrap(),
            )
        })
        .expect("read site の内容観測がない")
}

/// probe 式（`AG !(expr)`）の到達可否を NuSMV で読む。式で照会を特定するので、
/// NuSMV が properties を並べ替えても別の照会結果と取り違えない。
fn reachable(model: &str, f: &Fixture, name: &str, expr: &str) -> bool {
    let path = f.put(
        name,
        &format!("{model}\nCTLSPEC NAME probe := AG !({expr});\n"),
    );
    let log_path = f
        .root
        .join(format!("{}.log", name.trim_end_matches(".smv")));
    let result = verification::verify(&path, &log_path, 120).unwrap();
    // 検証へ渡した制約付きモデルと NuSMV 生ログ、入力 workflow を既存の SMV_TEST_OUTPUT 規則で
    // 証拠側へ残す（fixture は drop で消えるため、失敗時の再読にも使う）。
    if let Ok(out) = std::env::var("SMV_TEST_OUTPUT") {
        let dest = PathBuf::from(out).join(f.root.file_name().unwrap());
        fs::create_dir_all(&dest).unwrap();
        fs::copy(&path, dest.join(name)).unwrap();
        fs::copy(&log_path, dest.join(log_path.file_name().unwrap())).unwrap();
        for entry in fs::read_dir(&f.root).unwrap() {
            let entry = entry.unwrap();
            if entry
                .path()
                .extension()
                .is_some_and(|ext| ext == "yml" || ext == "json")
            {
                fs::copy(entry.path(), dest.join(entry.file_name())).unwrap();
            }
        }
    }
    let log = fs::read_to_string(&log_path).unwrap();
    assert_eq!(result.exit_code, Some(0), "{log}");
    assert_eq!(result.initial_states_nonempty, Some(true), "{log}");
    assert!(log.contains("No deadlock state exists"), "{log}");
    let normalize = |s: &str| {
        s.chars()
            .filter(|c| !c.is_whitespace() && *c != '(' && *c != ')')
            .collect::<String>()
    };
    let want = normalize(&format!("AG !({expr})"));
    let found: Vec<bool> = result
        .properties
        .iter()
        .filter(|p| normalize(&p.expression) == want)
        .map(|p| p.value)
        .collect();
    assert!(!found.is_empty(), "{:?}", result.properties);
    assert!(
        found.iter().all(|v| *v == found[0]),
        "同じ式の結果が食い違う: {:?}",
        found
    );
    !found[0]
}

#[test]
fn pattern_selects_both_artifacts_into_named_subdirectories() {
    let f = Fixture::new();
    let (a, b) = (file(0, OUT_A), file(0, OUT_B));
    let (dl, read) = (after(3, 2), after(3, 3));
    let compiled = compile(&f, &workflow(&pattern("part-*"), READ_A_B));
    // selector が IR/map へ乗り、name 欄は照合に使わない（単一 name 規則とは別物）。
    let op = &downloads(&compiled)[0];
    assert_eq!(op["collection"]["kind"], "Pattern", "{op}");
    assert_eq!(op["collection"]["pattern"], "part-*", "{op}");
    assert_eq!(op["name"], "", "{op}");
    // 2件一致はどちらか1つを選ばせず、同じ制御位置で両方が名前別 subdir に存在する。
    assert!(
        reachable(&compiled.smv, &f, "both.smv", &format!("{dl} & {a} & {b}")),
        "2件が同時に存在しない: {:?}",
        codes(&compiled)
    );
    // 内容はそれぞれの保存物由来（取り違えない）。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "contents.smv",
            &format!(
                "{dl} & {a}_content = {} & {b}_content = {}",
                atom(A_BODY),
                atom(B_BODY)
            )
        ),
        "復元内容が混ざった"
    );
    // 1件のときだけ通る直下配置は、2件では成立しない（既定 merge-multiple: false）。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "direct.smv",
            &format!("{dl} & {}", file(0, DIRECT_A))
        ),
        "2件なのに path 直下へ復元した"
    );
    // 実 Read による内容観測（読み時点の flag と値）も同じ対象で成立する。
    let (flag, value) = read_site(&compiled, OUT_A);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "read-content.smv",
            &format!("{read} & {a} & {flag} & {value} = {}", atom(A_BODY))
        ),
        "読み時点の内容観測が立たない"
    );
}

#[test]
fn untrusted_origin_shared_content_and_write_privilege_hold_together() {
    let f = Fixture::new();
    let a = file(0, OUT_A);
    // 同じリポジトリ内のPRを前提に、PR由来の内容と有効なwrite権限を同時に確認する。
    let yaml = workflow_with("pull_request", &puts(), &pattern("part-*"), READ_A_B);
    let compiled = compile_with(&f, &yaml, scenario_at("pull_request", false));
    // 未信頼由来・共有物経由・内容・write 権限の連合が、同一対象で同時に立つ。
    // `privileged_untrusted_download` は未信頼 object の転送と write 権限を結んだ既存の記録。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "untrusted-union.smv",
            &format!(
                "{} & {a} & {a}_shared & {a}_untrusted & {a}_content = {} & privileged_untrusted_download",
                after(3, 2),
                atom(A_BODY)
            )
        ),
        "未信頼由来・shared・内容・write権限の連合が立たない: {:?}",
        codes(&compiled)
    );
}

#[test]
fn pattern_with_no_match_keeps_step_success() {
    let f = Fixture::new();
    let after_file = file(0, "/workspace/after.txt");
    let (dl, read) = (after(3, 2), after(3, 3));
    // `nightly-*` は1つも一致しない。
    let compiled = compile(
        &f,
        &workflow(
            &pattern("nightly-*"),
            "          echo done > after.txt\n          cat out/part-a/a.js 2>/dev/null || true\n",
        ),
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "zero-success.smv",
            &format!(
                "{read} & outcome_j0_s4 = {} & {after_file}",
                atom("success")
            )
        ),
        "0件で step が失敗した: {:?}",
        codes(&compiled)
    );
    // 候補0件のときに復元先を勝手に存在させない。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "zero-restore.smv",
            &format!("{dl} & {}", file(0, OUT_A))
        ),
        "0件なのに復元した"
    );
}

#[test]
fn all_downloads_every_artifact() {
    let f = Fixture::new();
    let (a, b, one) = (file(0, OUT_A), file(0, OUT_B), file(0, OUT_ONE));
    let dl = after(3, 2);
    // name も pattern も省略 = 全件取得。
    let compiled = compile(&f, &workflow("          path: out\n", READ_ALL));
    let op = &downloads(&compiled)[0];
    assert_eq!(op["collection"]["kind"], "All", "{op}");
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "all-three.smv",
            &format!("{dl} & {a} & {b} & {one}")
        ),
        "全件取得で3件が同時に揃わない: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "all-direct.smv",
            &format!("{dl} & {}", file(0, DIRECT_ONE))
        ),
        "全件取得で直下配置が成立した"
    );
}

#[test]
fn all_with_nothing_uploaded_succeeds() {
    let f = Fixture::new();
    let after_file = file(0, "/workspace/after.txt");
    let (dl, read) = (after(0, 2), after(0, 3));
    // 保存物が1つもない run での全件取得（step index: 0 = 生成, 1 = 取得, 2 = 読取り）。
    let compiled = compile(
        &f,
        &workflow_with(
            "push",
            &[],
            "          path: out\n",
            "          echo done > after.txt\n          cat out/part-a/a.js 2>/dev/null || true\n",
        ),
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "all-zero.smv",
            &format!(
                "{read} & outcome_j0_s1 = {} & {after_file}",
                atom("success")
            )
        ),
        "全件取得が0件で失敗した: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "all-zero-none.smv",
            &format!("{dl} & {}", file(0, OUT_A))
        ),
        "保存物がないのに復元した"
    );
}

#[test]
fn single_result_lands_directly_under_path() {
    let f = Fixture::new();
    let direct = file(0, DIRECT_A);
    let named = file(0, OUT_A);
    let dl = after(1, 2);
    // 一致が1件だけなら path 直下（既定 merge-multiple: false でも名前別 dir を作らない）。
    let compiled = compile(
        &f,
        &workflow_with(
            "push",
            &[put("part-a", "src/a.js", A_BODY)],
            &pattern("part-*"),
            "          cat out/a.js out/part-a/a.js 2>/dev/null || true\n",
        ),
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "one-direct.smv",
            &format!("{dl} & {direct}")
        ),
        "結果1件が path 直下に復元されない: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "one-named.smv",
            &format!("{dl} & {named}")
        ),
        "結果1件なのに名前別 subdir へ復元した"
    );
}

#[test]
fn name_with_brackets_is_exact_match() {
    let f = Fixture::new();
    // name の角括弧は文字クラスにならない。厳密一致で `[build]` だけを取り、`b` は取らない。
    let yaml = workflow_with(
        "push",
        &[
            put("[build]", "src/flag.txt", "flagged\n"),
            put("b", "src/one.txt", "single\n"),
        ],
        "          name: \"[build]\"\n          path: out\n",
        "          cat out/flag.txt out/one.txt 2>/dev/null || true\n",
    );
    let compiled = compile(&f, &yaml);
    let op = &downloads(&compiled)[0];
    assert_eq!(op["name"], "[build]", "{op}");
    assert!(
        op["collection"].is_null(),
        "name 指定が候補集合になった: {op}"
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "brackets-exact.smv",
            &format!("{} & {}", after(2, 2), file(0, "/workspace/out/flag.txt"))
        ),
        "角括弧を含む name の厳密一致が復元されない: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "brackets-class.smv",
            &format!("{} & {}", after(2, 2), file(0, "/workspace/out/one.txt"))
        ),
        "name が character class として扱われた"
    );
}

#[test]
fn name_and_pattern_keeps_name_precedence() {
    let f = Fixture::new();
    // name があるとき公式は pattern を読まない。単一 name 規則（1件・path 直下）のままであること。
    let mut with = pattern("part-*");
    with.insert_str(0, "          name: only-one\n");
    let compiled = compile(&f, &workflow(&with, READ_ONLY_ONE));
    let op = &downloads(&compiled)[0];
    assert_eq!(op["name"], "only-one", "{op}");
    assert!(
        op["collection"].is_null(),
        "name 優先のはずが候補集合になった: {op}"
    );
    assert!(
        messages(&compiled, "artifact-collection-pattern-ignored").len() == 1,
        "pattern を読まなかった記録がない: {:?}",
        codes(&compiled)
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "name-first.smv",
            &format!("{} & {}", after(3, 2), file(0, DIRECT_ONE))
        ),
        "name の単一取得が復元されない"
    );
    for (label, path) in [("direct", DIRECT_A), ("named", OUT_A)] {
        assert!(
            !reachable(
                &compiled.smv,
                &f,
                &format!("pattern-ignored-{label}.smv"),
                &format!("{} & {}", after(3, 2), file(0, path))
            ),
            "無視すべき pattern が候補になっていた（{label}）"
        );
    }
}

#[test]
fn existing_name_mismatch_still_fails() {
    let f = Fixture::new();
    let dl = after(3, 2);
    let compiled = compile(
        &f,
        &workflow(
            "          name: no-such-artifact\n          path: out\n",
            "          cat out/a.js out/part-a/a.js 2>/dev/null || true\n",
        ),
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "mismatch-success.smv",
            &format!("{dl} & outcome_j0_s4 = {}", atom("success"))
        ),
        "単一 name 不一致が成功した"
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "mismatch-restore.smv",
            &format!("{dl} & {}", file(0, DIRECT_A))
        ),
        "不一致なのに復元した"
    );
}

#[test]
fn api_permission_failure_is_not_a_zero_match_success() {
    // 公式は候補一覧を Actions API で取るので、権限不足の 401/403 は「一致0件」と別物。
    // actions: read なら 0件でも後続 step へ到達し、actions: none では到達しない対。
    for (permission, reached) in [("read", true), ("none", false)] {
        let f = Fixture::new();
        let producer = f.put(
            "producer.yml",
            "name: Producer\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo a-pr > part-a.js\n      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9\n        with:\n          name: part-a\n          path: part-a.js\n",
        );
        let consumer = f.put(
            "consumer.yml",
            &format!("name: Consumer\non:\n  workflow_run:\n    workflows: [Producer]\n    types: [completed]\npermissions:\n  actions: {permission}\njobs:\n  get:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {DOWNLOAD}\n        with:\n          pattern: nightly-*\n          path: out\n          run-id: ${{{{ github.event.workflow_run.id }}}}\n          github-token: ${{{{ github.token }}}}\n      - run: echo done > after.txt\n"),
        );
        let compiled = compiler::compile(
            parser::parse_workflows(&[producer, consumer]).unwrap(),
            scenario(),
        )
        .unwrap();
        // consumer job は2番目（j1）。step 0 = 取得、step 1 = 後続 step。
        let marker = file(1, "/workspace/after.txt");
        let got = reachable(
            &compiled.smv,
            &f,
            &format!("api-{permission}.smv"),
            &format!("pc_j1 = done & {marker}"),
        );
        assert_eq!(
            got,
            reached,
            "actions: {permission} の後続 step 到達が期待と違う: {:?}",
            codes(&compiled)
        );
    }
}

#[test]
fn unsupported_collection_inputs_keep_diagnostics() {
    let cases: Vec<(&str, String, &str)> = vec![
        // Minimatch の brace は未移植。false へ握り潰さず操作ごと未対応にする。
        (
            "brace",
            pattern("part-{a,b}"),
            "artifact-collection-selector",
        ),
        // Minimatch 既定の comment も「一致しない」を装わず未対応へ寄せる。
        (
            "comment",
            pattern("#part-a"),
            "artifact-collection-selector",
        ),
        (
            "ids",
            "          artifact-ids: \"12\"\n          path: out\n".to_owned(),
            "artifact-collection-ids",
        ),
        // merge-multiple: true は配置が変わるだけの公式機能として受理する（既定 false との差は
        // `merge_multiple_places_every_candidate_directly_under_path`。衝突する候補組だけを
        // `merge_multiple_refuses_candidates_that_share_a_relative_path` で明示的に未対応にする）。
        // v4 でも閉じていないパターンは未対応のまま．
        (
            "old-version",
            pattern("part-{a,b}"),
            "artifact-collection-selector",
        ),
    ];
    for (label, with, code) in cases {
        let f = Fixture::new();
        let yaml = workflow(&with, READ_A_B);
        let yaml = if label == "old-version" {
            yaml.replace(DOWNLOAD, V4_PINNED)
        } else {
            yaml
        };
        let compiled = compile(&f, &yaml);
        assert!(
            codes(&compiled).contains(&code.to_owned()),
            "{label}: 診断 {code} がない: {:?}",
            codes(&compiled)
        );
        assert!(
            downloads(&compiled)
                .iter()
                .all(|op| op["collection"].is_null()),
            "{label}: 未対応のまま候補集合を受理した: {:?}",
            downloads(&compiled)
        );
        assert!(
            unsupported(&compiled)
                .iter()
                .any(|action| action.contains("download-artifact")),
            "{label}: 未取得操作が未対応として残っていない: {:?}",
            unsupported(&compiled)
        );
    }
}

#[test]
fn digest_error_keeps_written_files_when_the_step_fails() {
    let f = Fixture::new();
    let (a, b) = (file(0, OUT_A), file(0, OUT_B));
    let dl = after(3, 2);
    // v8 の digest-mismatch 既定は error。検査は展開後に起きるため、失敗しても書込みは残る。
    let mut with = pattern("part-*");
    with.push_str("          digest-mismatch: error\n");
    let compiled = compile(&f, &workflow(&with, READ_A_B));
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "digest-fail.smv",
            &format!("{dl} & {a} & {b} & outcome_j0_s4 = {}", atom("failure"))
        ),
        "展開後失敗で書込みまで消えた: {:?}",
        codes(&compiled)
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "digest-ok.smv",
            &format!("{dl} & {a} & {b} & outcome_j0_s4 = {}", atom("success"))
        ),
        "digest 一致経路が立たない"
    );
}

/// merge-multiple: true は候補をすべて `path` 直下へ展開する（download-artifact.ts L189-195 の
/// path 式。action.yml L17-23 の description も同じ）。この fixture の候補は member 名が
/// 交わらない（part-a: `a.js`、part-b: `b.js`）ので、勝者を決めずに配置を建模できる。
/// 対照の merge-multiple: false は同じ入力で名前別 subdir を作る（配置が違うことを確認する）。
#[test]
fn merge_multiple_places_every_candidate_directly_under_path() {
    let f = Fixture::new();
    let mut with = pattern("part-*");
    with.push_str("          merge-multiple: true\n");
    let c = compile(&f, &workflow(&with, READ_A_B));
    assert!(
        !codes(&c).contains(&"artifact-collection-merge-collision".to_owned()),
        "member 名が交わらない候補組に衝突診断が立った: {:?}",
        codes(&c)
    );
    assert!(
        downloads(&c)
            .iter()
            .all(|op| op["merge_multiple"] == serde_json::Value::Bool(true)),
        "map へ merge-multiple の意図が残っていない: {:?}",
        downloads(&c)
    );
    let dl = after(3, 2);
    // 2件が同時に path 直下（1本の照会で揃う＝合成された配置）。
    assert!(
        reachable(
            &c.smv,
            &f,
            "merge-both-direct.smv",
            &format!("{dl} & {} & {}", file(0, DIRECT_A), file(0, DIRECT_B))
        ),
        "merge-multiple: true で 2件が path 直下へ揃わない: {:?}",
        codes(&c)
    );
    // 名前別 subdir は作らない（既定 false の配置が混ざらない）。
    for (label, path) in [("a.js", OUT_A), ("b.js", OUT_B)] {
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("merge-no-subdir-{label}.smv"),
                &format!("{dl} & {}", file(0, path))
            ),
            "merge-multiple: true で名前別 subdir に {label} が現れた"
        );
    }
    // 内容は各候補のまま（合成でも内容が混ざらないこと）。内容観測は読み step 以降なので
    // 制御位置は after(3, 3)（取得直後ではない）。
    let (flag_a, value_a) = read_site(&c, DIRECT_A);
    let (flag_b, value_b) = read_site(&c, DIRECT_B);
    assert!(
        reachable(
            &c.smv,
            &f,
            "merge-contents.smv",
            &format!(
                "{} & {} & {} & {flag_a} & {value_a} = {} & {flag_b} & {value_b} = {}",
                after(3, 3),
                file(0, DIRECT_A),
                file(0, DIRECT_B),
                atom(A_BODY),
                atom(B_BODY)
            )
        ),
        "合成後の内容が各候補と結び付かない"
    );
    // 対: 既定 false は同じ入力で名前別 subdir（path 直下には置かない）。
    let g = Fixture::new();
    let d = compile(&g, &workflow(&pattern("part-*"), READ_A_B));
    let dl = after(3, 2);
    assert!(
        reachable(
            &d.smv,
            &g,
            "no-merge-subdirs.smv",
            &format!("{dl} & {} & {}", file(0, OUT_A), file(0, OUT_B))
        ),
        "既定 false の名前別 subdir 配置が崩れた: {:?}",
        codes(&d)
    );
    assert!(
        !reachable(
            &d.smv,
            &g,
            "no-merge-no-direct.smv",
            &format!("{dl} & {}", file(0, DIRECT_A))
        ),
        "既定 false が path 直下へ置いた"
    );
}

/// 候補が1件のとき merge-multiple: true/false は共通で path 直下
/// （download-artifact.ts L191-194 は `artifacts.length === 1` でも resolvedPath を選ぶ）。
#[test]
fn merge_multiple_with_a_single_candidate_matches_the_single_artifact_placement() {
    for merge in [true, false] {
        let f = Fixture::new();
        let mut with = pattern("only-one");
        if merge {
            with.push_str("          merge-multiple: true\n");
        }
        let c = compile(&f, &workflow(&with, READ_ALL));
        let dl = after(3, 2);
        assert!(
            reachable(
                &c.smv,
                &f,
                &format!("single-{merge}-direct.smv"),
                &format!("{dl} & {}", file(0, DIRECT_ONE))
            ),
            "候補1件で path 直下へ復元されていない（merge: {merge}）: {:?}",
            codes(&c)
        );
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("single-{merge}-subdir.smv"),
                &format!("{dl} & {}", file(0, OUT_ONE))
            ),
            "候補1件で名前別 subdir が成立した（merge: {merge}）"
        );
    }
}

/// 別名の artifact でも同じ regular file 名なら merge-multiple: true は同じ file に重なる。
/// 公式は `Extract._processEntry`（`dist/merge/index.js` L68899-68941）で既存 regular file へ
/// `fs.createWriteStream` を開くので、これは**上書き**であり、`a` と `a/b.txt` のような
/// dir/file 反転（同時に置けない名前）とは別の話である。診断 code を分ける（F1-1）。
/// downloadPromises は全件先に作られ chunk ごとに await するので後着は完了順で決まり
/// （download-artifact.ts L185-205、dl.js L125-131）、SMV の case 順を勝者にできない。
/// よって復元効果を出さないが、これは実装方針の確認であり、公式が上書きに成功する意味的一致は
/// ここで主張していない（診断にもその旨を書く）。既定 false は同じ入力で名前別 subdir に
/// 分かれるので建模できる。
#[test]
fn merge_multiple_reports_same_named_files_as_an_open_overwrite() {
    const READ_DUP: &str =
        "          cat out/a.js out/part-a/a.js out/part-dup/a.js 2>/dev/null || true\n";
    let dupes = [
        put("part-a", "src/a.js", A_BODY),
        put("part-dup", "src/a.js", B_BODY),
    ];
    let mut with = pattern("part-*");
    with.push_str("          merge-multiple: true\n");
    let f = Fixture::new();
    let c = compile(&f, &workflow_with("push", &dupes, &with, READ_DUP));
    assert!(
        codes(&c).contains(&"artifact-collection-merge-overwrite-unknown".to_owned()),
        "同じ regular file 名の候補組に上書き診断が立たない: {:?}",
        codes(&c)
    );
    assert!(
        !codes(&c).contains(&"artifact-collection-merge-collision".to_owned()),
        "同名 regular file の上書きを dir/file 反転の衝突として数えた: {:?}",
        codes(&c)
    );
    let message = messages(&c, "artifact-collection-merge-overwrite-unknown").join("\n");
    assert!(
        message.contains("part-a") && message.contains("part-dup") && message.contains("a.js"),
        "上書き診断が候補名と相対パスを挙げていない: {message}"
    );
    assert!(
        message.contains("上書き") && message.contains("完了順"),
        "上書き診断が上書きであることと勝者が決まらない理由を書いていない: {message}"
    );
    // 復元効果も残存も主張しない（未信頼由来を false に確定させるのも避ける）。
    let dl = after(2, 2);
    assert!(
        !reachable(
            &c.smv,
            &f,
            "merge-collision-direct.smv",
            &format!("{dl} & {}", file(0, DIRECT_A))
        ),
        "衝突する merge-multiple: true が path 直下へ復元した"
    );
    // 対: 既定 false は同じ2件を名前別 subdir へ分けて復元できる（拒否は merge 側の判定）。
    let g = Fixture::new();
    let d = compile(
        &g,
        &workflow_with("push", &dupes, &pattern("part-*"), READ_DUP),
    );
    assert!(
        reachable(
            &d.smv,
            &g,
            "no-merge-dup-subdirs.smv",
            &format!(
                "{dl} & {} & {}",
                file(0, OUT_A),
                file(0, "/workspace/out/part-dup/a.js")
            )
        ),
        "既定 false の名前別 subdir 配置が崩れた: {:?}",
        codes(&d)
    );
}

/// merge-multiple: true の候補名は dir と file が逆になるときも重なる。`a`（file）を置く先に
/// `a/b.txt` は展開できないし、逆順も同じ path を奪い合う（download-artifact.ts L189-195 は
/// 全候補を destination 直下へ展開する）。よって同一宛先と同じく衝突として扱い、勝者を作らず
/// 復元效果を出さない。
#[test]
fn merge_multiple_treats_a_directory_and_file_name_as_a_collision() {
    const READ_DIR: &str = "          cat out/a out/a/b.txt out/ab/b.txt 2>/dev/null || true\n";
    let clash = [
        put("part-a", "src/a", A_BODY),
        put_globbed("part-b", "src2/a/b.txt", "src2/**", B_BODY),
    ];
    let mut with = pattern("part-*");
    with.push_str("          merge-multiple: true\n");
    let f = Fixture::new();
    let c = compile(&f, &workflow_with("push", &clash, &with, READ_DIR));
    let message = messages(&c, "artifact-collection-merge-collision").join("\n");
    assert!(
        message.contains("part-a") && message.contains("part-b") && message.contains("a/b.txt"),
        "dir と file が逆になる候補名を衝突として診断していない: {:?}",
        codes(&c)
    );
    let dl = after(2, 2);
    assert!(
        !reachable(
            &c.smv,
            &f,
            "merge-dir-prefix-collision.smv",
            &format!(
                "{dl} & {} & {}",
                file(0, "/workspace/out/a"),
                file(0, "/workspace/out/a/b.txt")
            )
        ),
        "衝突する組が path 直下へ両方を復元した: {:?}",
        codes(&c)
    );
}

/// `ab` は `a` の子成分ではないので、`a` と `ab/b.txt` は重ならない。string prefix で衝突を
/// 判定している場合、この対照が落ちて上の正対照と区別できなくなる。
#[test]
fn merge_multiple_keeps_sibling_names_that_only_share_a_prefix() {
    const READ_DIR: &str = "          cat out/a out/a/b.txt out/ab/b.txt 2>/dev/null || true\n";
    let siblings = [
        put("part-a", "src/a", A_BODY),
        put_globbed("part-b", "src2/ab/b.txt", "src2/**", B_BODY),
    ];
    let mut with = pattern("part-*");
    with.push_str("          merge-multiple: true\n");
    let f = Fixture::new();
    let c = compile(&f, &workflow_with("push", &siblings, &with, READ_DIR));
    assert!(
        messages(&c, "artifact-collection-merge-collision").is_empty(),
        "prefix を共有するだけの兄弟名を衝突にした: {:?}",
        messages(&c, "artifact-collection-merge-collision")
    );
    let dl = after(2, 2);
    assert!(
        reachable(
            &c.smv,
            &f,
            "merge-dir-prefix-siblings.smv",
            &format!(
                "{dl} & {} & {}",
                file(0, "/workspace/out/a"),
                file(0, "/workspace/out/ab/b.txt")
            )
        ),
        "衝突しない兄弟名を path 直下へ復元しなかった: {:?}",
        codes(&c)
    );
}

/// IDs 指定＋merge-multiple: true は選択した候補だけを path 直下へ置く
/// （IDs 経路の候補規則はそのまま、配置だけ変わる）。
#[test]
fn merge_multiple_with_ids_does_not_add_unselected_artifacts() {
    let f = Fixture::new();
    let mut with = ids(&id_of("put0"));
    with.push_str("          merge-multiple: true\n");
    let c = compile(&f, &workflow(&with, READ_A_B));
    let dl = after(3, 2);
    assert!(
        reachable(
            &c.smv,
            &f,
            "merge-ids-selected.smv",
            &format!("{dl} & {}", file(0, DIRECT_A))
        ),
        "IDs で選んだ候補が path 直下へ復元されない: {:?}",
        codes(&c)
    );
    assert!(
        !reachable(
            &c.smv,
            &f,
            "merge-ids-unselected.smv",
            &format!("{dl} & {}", file(0, DIRECT_B))
        ),
        "IDs が選んでいない候補が merge で紛れ込んだ"
    );
    assert!(
        !codes(&c).contains(&"artifact-collection-merge-collision".to_owned()),
        "1候補に衝突診断が立った: {:?}",
        codes(&c)
    );
}

/// 候補が0件の merge-multiple: true は公式も成功する（throw は name 経路と IDs 経路だけ。
/// download-artifact.ts L148-173・L244）。file も作らない。
#[test]
fn merge_multiple_with_no_candidate_writes_nothing() {
    let f = Fixture::new();
    let mut with = pattern("nothing-*");
    with.push_str("          merge-multiple: true\n");
    let c = compile(&f, &workflow(&with, READ_A_B));
    assert!(
        !unsupported(&c)
            .iter()
            .any(|action| action.starts_with("actions/download-artifact")),
        "候補0件を未対応にした: {:?}",
        unsupported(&c)
    );
    assert!(
        !codes(&c).contains(&"artifact-collection-merge-collision".to_owned()),
        "候補0件に衝突診断が立った: {:?}",
        codes(&c)
    );
    assert!(
        !reachable(
            &c.smv,
            &f,
            "merge-zero.smv",
            &format!("{} & {}", after(3, 2), file(0, DIRECT_A))
        ),
        "候補0件で file が現れた"
    );
}

/// digest-mismatch: error は全 chunk の展開後に throw するので、合成された file は残る
/// （download-artifact.ts L205-241）。失敗と残存を同じ照会に書くのは既存の digest 検査と同じで、
/// 後続 step の到達は別照会（公式の step 失敗で後続が走らない表現は未移植）。
#[test]
fn merge_multiple_keeps_written_files_when_the_digest_check_fails() {
    let f = Fixture::new();
    let mut with = pattern("part-*");
    with.push_str("          merge-multiple: true\n          digest-mismatch: error\n");
    let c = compile(&f, &workflow(&with, READ_A_B));
    let dl = after(3, 2);
    assert!(
        reachable(
            &c.smv,
            &f,
            "merge-digest-fail.smv",
            &format!(
                "{dl} & {} & {} & outcome_j0_s4 = {}",
                file(0, DIRECT_A),
                file(0, DIRECT_B),
                atom("failure")
            )
        ),
        "digest 不一致失敗で合成後の file まで消えた: {:?}",
        codes(&c)
    );
}

/// 候補の内容が既知 file から決まらない（生成 step が未対応Shellで、保存時に選ばれる member が
/// 列挙し尽くせない）とき、merge-multiple: true は「重ならない」ことを証明できないので、
/// 勝者を作らず診断を立てる（復元効果を出さないこと自体は
/// `merge_multiple_refuses_candidates_that_share_a_relative_path` で model 側の欠如として確認する。
/// 未対応Shellは追跡fileの生成自体を自由にするため、この検査では file の有無を見ない）。
/// 同じ入力の merge-multiple: false は artifact 名別 dir に分かれるので、拒否が merge 側の
/// 判定だと分かる対照にする。
#[test]
fn merge_multiple_refuses_candidates_whose_content_is_not_enumerable() {
    let yaml = format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - id: gen\n        run: |\n          ./make-artifacts.sh\n      - uses: {UPLOAD}\n        with:\n          name: part-a\n          path: src/a.js\n        id: puta\n      - uses: {UPLOAD}\n        with:\n          name: part-b\n          path: docs/b.js\n        id: putb\n      - uses: {DOWNLOAD}\n        with:\n          pattern: part-*\n          merge-multiple: true\n          path: out\n      - id: readstep\n        run: |\n          cat out/a.js out/b.js out/part-a/a.js out/part-b/b.js 2>/dev/null || true\n"
    );
    let f = Fixture::new();
    let c = compile(&f, &yaml);
    assert!(
        codes(&c).contains(&"artifact-collection-merge-unverifiable".to_owned()),
        "内容を列挙し尽くせない候補を merge-multiple: true で受理した: {:?}",
        codes(&c)
    );
    assert!(
        !codes(&c).contains(&"artifact-collection-merge-collision".to_owned()),
        "列挙不能を dir/file 反転の衝突として数えた: {:?}",
        codes(&c)
    );
    let message = messages(&c, "artifact-collection-merge-unverifiable").join("\n");
    assert!(
        message.contains("証明できない")
            && message.contains("part-a")
            && message.contains("part-b"),
        "衝突診断が証明できない理由と候補名を書いていない: {message}"
    );
    // 対: 同じ入力の既定 false は artifact 名別 dir に分かれる（衝突の心配が無い側は建模する）。
    let g = Fixture::new();
    let d = compile(&g, &yaml.replace("          merge-multiple: true\n", ""));
    for code in [
        "artifact-collection-merge-collision",
        "artifact-collection-merge-unverifiable",
        "artifact-collection-merge-overwrite-unknown",
    ] {
        assert!(
            !codes(&d).contains(&code.to_owned()),
            "merge-multiple: false に {code} が立った: {:?}",
            codes(&d)
        );
    }
}

/// 候補が1件の merge-multiple: true は重ねる相手自体が無いので、内容を列挙し尽くせなくても
/// 衝突の証明を要求しない（公式も `artifacts.length === 1` で `resolvedPath` を選ぶ）。
/// 未知内容の候補は復元効果そのものを出さないため、ここでは判定の有無だけを見る。
#[test]
fn merge_multiple_does_not_demand_a_collision_proof_for_a_single_candidate() {
    let yaml = format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - id: gen\n        run: |\n          ./make-artifacts.sh\n      - uses: {UPLOAD}\n        with:\n          name: part-a\n          path: src/a.js\n        id: puta\n      - uses: {DOWNLOAD}\n        with:\n          pattern: part-*\n          merge-multiple: true\n          path: out\n      - id: readstep\n        run: |\n          cat out/a.js 2>/dev/null || true\n"
    );
    let f = Fixture::new();
    let c = compile(&f, &yaml);
    assert!(
        !codes(&c).contains(&"artifact-collection-merge-collision".to_owned()),
        "候補1件に衝突診断が立った: {:?}",
        codes(&c)
    );
}

/// 宣言数ではなく実在数を使うことを、同じ2宣言の成立・遮断で確認する。
#[test]
fn skipped_uploads_do_not_count_toward_collection_layout() {
    for both in [false, true] {
        let f = Fixture::new();
        let mut yaml = workflow_with("push", &puts()[..2], &pattern("part-*"), READ_A_B);
        for name in if both {
            vec!["part-a", "part-b"]
        } else {
            vec!["part-b"]
        } {
            let before = format!("      - uses: {UPLOAD}\n        with:\n          name: {name}");
            let after = format!(
                "      - uses: {UPLOAD}\n        if: false\n        with:\n          name: {name}"
            );
            assert_eq!(yaml.matches(&before).count(), 1);
            yaml = yaml.replace(&before, &after);
        }
        let c = compile(&f, &yaml);
        assert_eq!(
            reachable(&c.smv, &f, "direct.smv", &file(0, DIRECT_A)),
            !both
        );
        assert!(!reachable(&c.smv, &f, "named.smv", &file(0, OUT_A)));
        if both {
            assert!(reachable(
                &c.smv,
                &f,
                "empty-success.smv",
                "pc_j0 = done & !transfer"
            ));
        }
    }
}

/// overwriteで消えたobjectのmemberを、後続の全件取得で復活させない。
#[test]
fn overwritten_artifact_is_not_restored_by_collection() {
    let f = Fixture::new();
    let mut yaml = workflow_with(
        "push",
        &[
            put("bundle", "src/a.js", A_BODY),
            put("bundle", "src/b.js", B_BODY),
        ],
        "          path: out\n",
        "          cat out/a.js out/b.js out/bundle/a.js out/bundle/b.js 2>/dev/null || true\n",
    );
    yaml = yaml.replace(
        "          path: src/b.js\n",
        "          path: src/b.js\n          overwrite: true\n",
    );
    let c = compile(&f, &yaml);
    assert!(reachable(
        &c.smv,
        &f,
        "latest.smv",
        &file(0, "/workspace/out/b.js")
    ));
    assert!(!reachable(
        &c.smv,
        &f,
        "deleted.smv",
        &file(0, "/workspace/out/bundle/a.js")
    ));
}

/// core.getInputの既定に合わせ、patternの前後空白を除去してから選択する。
#[test]
fn collection_pattern_trims_input_whitespace() {
    let f = Fixture::new();
    let c = compile(&f, &workflow(&pattern("  part-*  "), READ_A_B));
    assert!(reachable(
        &c.smv,
        &f,
        "trimmed.smv",
        &format!("{} & {}", file(0, OUT_A), file(0, OUT_B))
    ));
}

// ---------------------------------------------------------------------------
// `artifact-ids`（受理するのは `${{ steps.<ID>.outputs.artifact-id }}` の閉じた形だけ）
//
// 公式 v8.0.2 は取得元 run の一覧（latest: true）を server が採番した数値 ID で絞る。
// その数値はモデルに持たせず、upload step が作った object との関係だけで解決するため、
// ここでは「どの upload を指したか」が分かる対照だけを置く。
// ---------------------------------------------------------------------------

/// 取得後に後続 step の実行マーカーを立てる読み取り本文（全配置 path を読む。cat は4語までが既存の
/// Shell 契約なので2行に分ける。読んでいない path は file 状態そのものを作らない）。
const READ_IDS_ALL: &str = "          echo done > after.txt\n          cat out/a.js out/part-a/a.js out/b.js out/part-b/b.js 2>/dev/null || true\n          cat out/one.js out/only-one/one.js 2>/dev/null || true\n";

/// `name` の upload step だけを `if: false` で skip する（公式の後続 skip 規則は検証しない）。
fn skip_upload(yaml: &str, name: &str) -> String {
    let before = format!("      - uses: {UPLOAD}\n        with:\n          name: {name}");
    let after =
        format!("      - uses: {UPLOAD}\n        if: false\n        with:\n          name: {name}");
    assert_eq!(
        yaml.matches(&before).count(),
        1,
        "skip 対象の upload が一意でない: {name}"
    );
    yaml.replace(&before, &after)
}

#[test]
fn id_reference_restores_only_the_upload_it_names() {
    let f = Fixture::new();
    let (a, b) = (file(0, DIRECT_A), file(0, DIRECT_B));
    let dl = after(3, 2);
    let compiled = compile(&f, &workflow(&ids(&id_of("put0")), READ_A_B));
    // selector は step ID 関係として IR へ乗り、name 欄も pattern も使わない。
    let op = &downloads(&compiled)[0];
    assert_eq!(op["collection"]["kind"], "Ids", "{op}");
    assert_eq!(
        op["collection"]["steps"],
        serde_json::json!(["put0"]),
        "{op}"
    );
    assert_eq!(op["name"], "", "{op}");
    // 存在する候補は1件なので path 直下（既定 merge-multiple: false）。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "ids-direct.smv",
            &format!("{dl} & {a} & {a}_content = {}", atom(A_BODY))
        ),
        "ID参照で保存物が復元されない: {:?}",
        codes(&compiled)
    );
    // 別名の artifact を混ぜず、2件以上でだけ通る名前別 subdir にも置かない。
    assert!(
        !reachable(&compiled.smv, &f, "ids-other.smv", &format!("{dl} & {b}")),
        "別名の artifact を復元した"
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "ids-named.smv",
            &format!("{dl} & {}", file(0, OUT_A))
        ),
        "1件なのに名前別 subdir へ復元した"
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "ids-success.smv",
            &format!("{dl} & {a} & outcome_j0_s4 = {}", atom("success"))
        ),
        "IDが一致した取得が失敗した: {:?}",
        codes(&compiled)
    );
}

#[test]
fn two_id_references_split_by_name_and_a_duplicate_reference_counts_once() {
    // 2つの ID 参照が両方存在する run では、名前別 subdir へ分けて両方復元する。
    let f = Fixture::new();
    let (a, b) = (file(0, OUT_A), file(0, OUT_B));
    let dl = after(3, 2);
    let compiled = compile(&f, &workflow(&ids(&id_list(&["put0", "put1"])), READ_A_B));
    assert_eq!(
        downloads(&compiled)[0]["collection"]["steps"],
        serde_json::json!(["put0", "put1"]),
        "{:?}",
        downloads(&compiled)
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "ids-two.smv",
            &format!(
                "{dl} & {a} & {b} & {a}_content = {} & {b}_content = {}",
                atom(A_BODY),
                atom(B_BODY)
            )
        ),
        "2つの ID 参照で両方が揃わない: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "ids-two-direct.smv",
            &format!("{dl} & {}", file(0, DIRECT_A))
        ),
        "2件なのに path 直下へ復元した"
    );
    // 同じ ID を2回数えても object は1件。直下配置になり、復元回数は増えない。
    let f = Fixture::new();
    let compiled = compile(&f, &workflow(&ids(&id_list(&["put0", "put0"])), READ_A_B));
    assert_eq!(
        downloads(&compiled)[0]["collection"]["steps"],
        serde_json::json!(["put0"]),
        "重複参照が残っている: {:?}",
        downloads(&compiled)
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "ids-dup.smv",
            &format!(
                "{dl} & {} & {}_content = {}",
                file(0, DIRECT_A),
                file(0, DIRECT_A),
                atom(A_BODY)
            )
        ),
        "重複 ID 参照で1件が復元されない: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "ids-dup-named.smv",
            &format!("{dl} & {}", file(0, OUT_A))
        ),
        "重複参照が2件として名前別 subdir に置かれた"
    );
}

/// 公式は IDs 入力を取得先の membership にしか使わず、一覧自体は id 降順（`filterLatest`）で
/// 並ぶ。よって ID 参照を書いた順は file 状態を決めない。モデルが byte で一致することを見て、
/// 候補の登録順を可観測にする実装変更をここで止める。
#[test]
fn id_references_do_not_depend_on_their_order_in_the_input() {
    let f = Fixture::new();
    let forward = compile(&f, &workflow(&ids(&id_list(&["put0", "put1"])), READ_A_B));
    let g = Fixture::new();
    let backward = compile(&g, &workflow(&ids(&id_list(&["put1", "put0"])), READ_A_B));
    assert_eq!(forward.smv, backward.smv, "ID参照の記述順がモデルへ出た");
    // IR の記録は記述順を残すので、集合として同じ候補を指すことまで確認する。
    let steps = |c: &compiler::Compiled| -> Vec<String> {
        let mut v: Vec<String> = downloads(c)[0]["collection"]["steps"]
            .as_array()
            .unwrap_or_else(|| panic!("collection がない: {:?}", downloads(c)))
            .iter()
            .map(|item| item.as_str().unwrap_or_default().to_owned())
            .collect();
        v.sort();
        v
    };
    assert_eq!(steps(&forward), steps(&backward));
    assert_eq!(steps(&forward), vec!["put0".to_owned(), "put1".to_owned()]);
}

/// 公式は `artifacts.filter(artifact => artifactIds.includes(artifact.id))`（L126-133）で一覧側を回す
/// ので、同じ参照を並べたり空 token を混ぜたりしても復元される artifact は増えない。
/// ただし入力にカンマが残る形は展開後も空でないので IDs 経路にとどまり、単一 token のとき
/// （出力未設定なら全件取得）とは成功条件が違う。よってモデル text の一致ではなく、
/// 参照先だけ復元し他は復元しない点と、map.json の owners・single_token の区別を検査する。
#[test]
fn a_repeated_id_reference_restores_the_same_files_as_a_single_one() {
    let f = Fixture::new();
    let single = compile(&f, &workflow(&ids(&id_of("put0")), READ_A_B));
    assert_eq!(
        downloads(&single)[0]["collection"]["single_token"],
        serde_json::json!(true),
        "カンマの無い入力が single_token でない: {:?}",
        downloads(&single)
    );
    for (label, value) in [
        // 公式の split は comma の前後を trim するので `, ` 区切りも同じ入力である。
        ("repeated", format!("{}, {}", id_of("put0"), id_of("put0"))),
        ("padded", format!(",{}, ,", id_of("put0"))),
    ] {
        let g = Fixture::new();
        let c = compile(&g, &workflow(&ids(&value), READ_A_B));
        let dl = after(3, 2);
        assert_eq!(
            downloads(&c)[0]["collection"]["kind"],
            "Ids",
            "{label}: カンマが残る入力が全件取得へ落ちた: {:?}",
            downloads(&c)
        );
        assert_eq!(
            downloads(&c)[0]["collection"]["steps"],
            downloads(&single)[0]["collection"]["steps"],
            "{label}: 重複参照が owner 集合を変えた"
        );
        assert_eq!(
            downloads(&c)[0]["collection"]["single_token"],
            serde_json::json!(false),
            "{label}: カンマが残る入力が single_token になった"
        );
        assert!(
            reachable(
                &c.smv,
                &f,
                &format!("ids-{label}-direct.smv"),
                &format!("{dl} & {}", file(0, DIRECT_A))
            ),
            "{label}: 参照先の復元が単一参照と違う結果になった"
        );
        // 未参照の upload（part-b）を復元していたら、IDs ではなく全件取得になっている。
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("ids-{label}-other.smv"),
                &format!("{dl} & {}", file(0, DIRECT_B))
            ),
            "{label}: 参照していない upload を復元した（重複が候補を増やした）"
        );
    }
}

/// 公式は `!!inputs.artifactIds`（L61）で IDs 経路に入るか決める。`core.getInput` は既定で入力全体の
/// 前後空白を除く（pinned @actions/core 3.0.1 lib/core.js の getInput）ので、空文字も空白のみも
/// falsy で全件取得へ落ちる。`,` だけのように展開後も空でない入力は token 0 件で throw（L109-111）
/// なので、全件取得へ混ぜない。
#[test]
fn empty_and_blank_ids_inputs_download_all_but_a_comma_stays_unsupported() {
    for (label, value) in [("empty", ""), ("blank", "   ")] {
        let f = Fixture::new();
        let all = compile(&f, &workflow(&ids(value), READ_A_B));
        assert!(
            downloads(&all)[0]["collection"].is_null()
                || downloads(&all)[0]["collection"]["kind"] == "All",
            "{label}: 空白のみの IDs 指定が候補集合を絞った: {:?}",
            downloads(&all)
        );
        assert!(
            reachable(
                &all.smv,
                &f,
                &format!("ids-{label}-all.smv"),
                &format!("{} & {}", after(3, 2), file(0, OUT_A))
            ),
            "{label}: 空白のみの IDs 指定で全件取得が立たない: {:?}",
            codes(&all)
        );
    }
    let g = Fixture::new();
    let comma = compile(&g, &workflow(&ids(" , "), READ_A_B));
    assert!(
        messages(&comma, "artifact-collection-ids")
            .iter()
            .any(|m| m.contains("カンマのみ")),
        "カンマのみの IDs 入力が未対応になっていない: {:?}",
        codes(&comma)
    );
    assert!(
        downloads(&comma).is_empty(),
        "カンマのみの IDs 入力が取得として受理された: {:?}",
        downloads(&comma)
    );
}

/// 参照した upload が走らなければ `artifact-id` 出力は未設定のまま（action.yml の outputs 説明
/// 「Empty if the artifact upload failed」。`setOutput` は `uploadArtifact` 成功直後だけ）。
/// 展開後の入力は空文字なので公式は IDs 経路に入らず全件取得する（L61）。よって step は成功し、
/// 他に保存された artifact が全部復元される。
#[test]
fn a_reference_to_a_skipped_upload_falls_back_to_fetching_every_artifact() {
    let f = Fixture::new();
    let yaml = skip_upload(&workflow(&ids(&id_of("put1")), READ_IDS_ALL), "part-b");
    let c = compile(&f, &yaml);
    let (dl, done) = (after(3, 2), after(3, 3));
    // 全件取得なので part-a と only-one の2件が名前別 dir へ復元される（IDs で絞った結果ではない）。
    for (tag, path) in [("a", OUT_A), ("one", OUT_ONE)] {
        assert!(
            reachable(
                &c.smv,
                &f,
                &format!("ids-skip-fallback-{tag}.smv"),
                &format!("{dl} & {}", file(0, path))
            ),
            "{path}: skip 参照が全件取得に落ちていない: {:?}",
            codes(&c)
        );
    }
    // skip された upload の物は復元しない。
    assert!(
        !reachable(
            &c.smv,
            &f,
            "ids-skip-fallback-b.smv",
            &format!("{dl} & {}", file(0, OUT_B))
        ),
        "skip された upload を復元した"
    );
    // 入力が空なので throw せず成功し、後続 step が走る。
    assert!(
        reachable(
            &c.smv,
            &f,
            "ids-skip-fallback-after.smv",
            &format!("{done} & {}", file(0, "/workspace/after.txt"))
        ),
        "skip 参照で step が失敗した（公式は全件取得で成功する）"
    );
}

/// 2件の参照のうち1件だけスキップすると、展開後の入力は「存在する ID とカンマ」。公式は空 token を
/// 落として（L107）残った ID で絞るので、存在する upload の物だけが復元され、step は成功する。
#[test]
fn a_partial_id_reference_restores_only_the_existing_upload() {
    let f = Fixture::new();
    let yaml = skip_upload(
        &workflow(&ids(&id_list(&["put0", "put1"])), READ_IDS_ALL),
        "part-b",
    );
    let c = compile(&f, &yaml);
    let (dl, done) = (after(3, 2), after(3, 3));
    let a = file(0, DIRECT_A);
    // 絞込み後の結果は1件なので path 直下配置。
    assert!(
        reachable(
            &c.smv,
            &f,
            "ids-partial-direct.smv",
            &format!("{dl} & {a} & {a}_content = {}", atom(A_BODY))
        ),
        "部分参照で存在する upload の物が復元されない: {:?}",
        codes(&c)
    );
    // 全件取得に落ちていると only-one が混ざり、1件の復元なのに名前別 dir は立たない。
    assert!(
        !reachable(
            &c.smv,
            &f,
            "ids-partial-one.smv",
            &format!("{dl} & {}", file(0, OUT_ONE))
        ),
        "部分参照が全件取得になった"
    );
    assert!(
        !reachable(
            &c.smv,
            &f,
            "ids-partial-named.smv",
            &format!("{dl} & {}", file(0, OUT_A))
        ),
        "1件の復元なのに名前別 dir に置いた"
    );
    assert!(
        reachable(
            &c.smv,
            &f,
            "ids-partial-after.smv",
            &format!("{done} & {}", file(0, "/workspace/after.txt"))
        ),
        "部分参照で step が失敗した"
    );
}

/// カンマが残る入力は、全参照の `artifact-id` 出力が未設定でも展開後 `,` になって空にならない。
/// 公式は IDs 経路に入って token 0件で throw（L109-111）するので、単一 token のときのような
/// 全件取得には落ちない。存在する `only-one` も復元せず、後続 step も走らない。
#[test]
fn comma_separated_references_with_all_outputs_unset_fail_the_step() {
    let f = Fixture::new();
    let yaml = skip_upload(
        &skip_upload(
            &workflow(&ids(&id_list(&["put0", "put1"])), READ_IDS_ALL),
            "part-a",
        ),
        "part-b",
    );
    let c = compile(&f, &yaml);
    let (dl, done) = (after(3, 2), after(3, 3));
    assert_eq!(
        downloads(&c)[0]["collection"]["kind"],
        "Ids",
        "カンマ付きの IDs 指定が全件取得へ落ちた: {:?}",
        downloads(&c)
    );
    let failure = format!("outcome_j0_s4 = {}", atom("failure"));
    assert!(
        reachable(
            &c.smv,
            &f,
            "ids-comma-failure.smv",
            &format!("{dl} & {failure}")
        ),
        "token 0件の throw が step 失敗になっていない: {:?}",
        codes(&c)
    );
    // 全件取得に落ちていると、参照されていない `only-one` が復元される。
    for path in [DIRECT_ONE, OUT_ONE] {
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("ids-comma-{}.smv", atom(path)),
                &format!("{dl} & {}", file(0, path))
            ),
            "{path}: 全件取得してはならない入力（カンマが残る）で復元した"
        );
    }
    assert!(
        !reachable(
            &c.smv,
            &f,
            "ids-comma-after.smv",
            &format!("{done} & {}", file(0, "/workspace/after.txt"))
        ),
        "throw した step の後続 step が走った"
    );
}

/// 常に空文字へ展開される参照は、公式では IDs 入力そのものを空にするので全件取得になる。
/// steps context のキーは YAML で明示した id だけなので、id を省略した upload の内部採番 ID
/// （`index2`）を書いた参照はこの job から解決できない。未存在 step ID・後続 step の出力・
/// 対応済み upload が設定しない output 名も同じく空文字。
#[test]
fn references_that_expand_to_an_empty_string_fetch_all_artifacts() {
    for (label, value, anonymize) in [
        ("internal-index", id_of("index2"), true),
        ("unknown-step", id_of("nope"), false),
        ("later-step", id_of("readstep"), false),
        (
            "output-not-set-by-upload",
            "${{ steps.put0.outputs.cache-primary-key }}".to_owned(),
            false,
        ),
    ] {
        let f = Fixture::new();
        let mut yaml = workflow(&ids(&value), READ_IDS_ALL);
        if anonymize {
            // step index 2 の upload の id を消して、内部採番 ID が実在する形にする。
            yaml = yaml.replace("        id: put1\n", "");
        }
        let c = compile(&f, &yaml);
        let dl = after(3, 2);
        assert!(
            messages(&c, "artifact-collection-ids")
                .iter()
                .any(|m| m.contains("空文字に展開")),
            "{label}: 全件取得へ落ちたことが診断に残っていない: {:?}",
            codes(&c)
        );
        assert!(
            downloads(&c)[0]["collection"].is_null()
                || downloads(&c)[0]["collection"]["kind"] == "All",
            "{label}: 空文字に展開される参照が候補集合を絞った: {:?}",
            downloads(&c)
        );
        // 全件取得なので part-a・part-b・only-one が名前別 dir に揃って復元される。
        for (tag, path) in [("a", OUT_A), ("b", OUT_B), ("one", OUT_ONE)] {
            assert!(
                reachable(
                    &c.smv,
                    &f,
                    &format!("ids-empty-ref-{label}-{tag}.smv"),
                    &format!("{dl} & {}", file(0, path))
                ),
                "{label}: 全件取得で {path} が復元されない"
            );
        }
    }
}

/// 同名 artifact を `overwrite: true` で保存し直した run。公式は latest: true の一覧を ID で
/// 絞るので、古い upload の ID は一覧に載らず不発になる（新しい ID だけが残る）。
#[test]
fn an_overwritten_artifact_id_does_not_resolve_but_the_new_one_does() {
    for (step, expect) in [("put0", false), ("put1", true)] {
        let f = Fixture::new();
        let mut yaml = workflow_with(
            "push",
            &[
                put("bundle", "src/a.js", A_BODY),
                put("bundle", "src/b.js", B_BODY),
            ],
            &ids(&id_of(step)),
            "          echo done > after.txt\n          cat out/a.js out/b.js out/bundle/a.js out/bundle/b.js 2>/dev/null || true\n",
        );
        // 2件目の upload だけ overwrite（同一 run の同名を latest で返す前提）。
        yaml = yaml.replace(
            "          path: src/b.js\n",
            "          path: src/b.js\n          overwrite: true\n",
        );
        let c = compile(&f, &yaml);
        assert_eq!(
            downloads(&c)[0]["collection"]["kind"],
            "Ids",
            "IDs 参照が受理されていない: {:?}",
            codes(&c)
        );
        // step index: 0 = 生成, 1 = put0, 2 = put1, 3 = 取得, 4 = 読取り。
        let (dl, done) = (after(2, 2), after(2, 3));
        let new_file = file(0, "/workspace/out/b.js");
        // 存在する方の ID だけが復元され、配置は結果1件の path 直下。
        assert_eq!(
            reachable(
                &c.smv,
                &f,
                &format!("ovr-{step}-new.smv"),
                &format!("{dl} & {new_file}")
            ),
            expect,
            "{step}: 新しい artifact の復元が公式と違う"
        );
        // 古い upload の member を、新しい object へ付け替えて復活させない。
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("ovr-{step}-old.smv"),
                &format!(
                    "{dl} & {} | {dl} & {}",
                    file(0, "/workspace/out/a.js"),
                    file(0, "/workspace/out/bundle/a.js")
                )
            ),
            "{step}: overwrite で消えた artifact を復元した"
        );
        assert_eq!(
            reachable(
                &c.smv,
                &f,
                &format!("ovr-{step}-outcome.smv"),
                &format!("{dl} & outcome_j0_s3 = {}", atom("success"))
            ),
            expect,
            "{step}: 取得 step の成否が公式と違う"
        );
        assert_eq!(
            reachable(
                &c.smv,
                &f,
                &format!("ovr-{step}-after.smv"),
                &format!("{done} & {}", file(0, "/workspace/after.txt"))
            ),
            expect,
            "{step}: 後続 step の実行有無が公式と違う"
        );
    }
}

/// IDs 増分で受理しない形は、呼出し全体を理由付き未対応に留める（解ける token だけを選んで
/// 欠落を隠さない。数値 ID を object 番号などへ割り付けることもしない）。
#[test]
fn unresolved_id_references_keep_the_whole_call_unsupported() {
    let cases: Vec<(&str, String)> = vec![
        // 公式が失敗する併用は、その失敗の規則を確認するまで name 優先で代用しない。
        (
            "name-and-ids",
            format!("          name: part-a\n{}", ids(&id_of("put0"))),
        ),
        ("literal", ids("12")),
        ("mixed-literal", ids(&format!("{},12", id_of("put0")))),
        (
            "expression",
            ids(&format!(
                "${{{{ {} || 1 }}}}",
                "steps.put0.outputs.artifact-id"
            )),
        ),
        (
            "other-output-of-non-upload",
            ids("${{ steps.gen.outputs.cache-primary-key }}"),
        ),
        // 同じ job の先行 step でも、対応済み Upload が作る object でなければ使えない
        // （run 本文で同名 output を echo したものを Upload 扱いしない）。
        ("not-an-upload", ids(&id_of("gen"))),
        // runner の識別子規則（`ExpressionUtility.cs` L136-172 の `IsLegalKeyword`）に反する参照は、
        // 公式では `TokenKind.Unexpected` で式全体が失敗する。ここを解くと「常に空文字へ展開される
        // token」扱いになり、単一 token なら IDs 経路が空いて全件取得（`collection: All`）になった
        // （8回目レビューの指摘1。数字始まり2件はレビャー側で NuSMV 到達も確認されている）。
        (
            "illegal-step-id-digit",
            ids("${{ steps.0.outputs.artifact-id }}"),
        ),
        ("illegal-output-digit", ids("${{ steps.put0.outputs.0 }}")),
        ("illegal-output-dash", ids("${{ steps.put0.outputs.-foo }}")),
        // `artifact-ids` は简约せず原文の token を閉じた形で検査するので、`.` の後に空白・`[…]`・数値が
        // 来る並び（10回目レビューの指摘1）も IDs 側では閉じた参照と数えて未対応にする。
        ("lex-blank-then-digit", ids("${{ 'x' || matrix. 0 }}")),
        ("lex-index-then-digit", ids("${{ 'x' || matrix['y'].0 }}")),
        // 旧版は機能指定を持たないので IDs を受理しない。
        ("old-version", ids(&id_of("put0"))),
    ];
    for (label, with) in cases {
        let f = Fixture::new();
        let yaml = workflow(&with, READ_A_B);
        let yaml = if label == "old-version" {
            yaml.replace(DOWNLOAD, V4_PINNED)
        } else {
            yaml
        };
        let c = compile(&f, &yaml);
        // 検出は2段になった（11回目指摘1で `artifact-ids` も共通の式検査へ通した）。
        // 字句・構文で語れない式は式検査（`action-expression-unverifiable`）が先に落ち、
        // それ以外は IDs 側の閉じた形検査（`artifact-collection-ids`）が落とす。
        let gate = if [
            "illegal-step-id-digit",
            "illegal-output-digit",
            "illegal-output-dash",
            "lex-blank-then-digit",
            "lex-index-then-digit",
        ]
        .contains(&label)
        {
            "action-expression-unverifiable"
        } else {
            "artifact-collection-ids"
        };
        assert!(
            codes(&c).contains(&gate.to_owned()),
            "{label}: 診断 {gate} がない: {:?}",
            codes(&c)
        );
        assert!(
            unsupported(&c)
                .iter()
                .any(|action| action.contains("download-artifact")),
            "{label}: 未対応操作として残っていない: {:?}",
            unsupported(&c)
        );
        assert!(
            downloads(&c).iter().all(|op| op["collection"].is_null()),
            "{label}: 未対応のまま候補集合を受理した: {:?}",
            downloads(&c)
        );
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("ids-reject-{label}.smv"),
                &format!("{} & {}", after(3, 2), file(0, DIRECT_A))
            ),
            "{label}: 未対応の ID 参照で復元した"
        );
    }
}

/// runner の字句解析で語れない式を、元式（简约前）の段階で検査する。
///
/// `name: ${{ true || steps.0.outputs.artifact-id }}`・`name: ${{ 'part-a' || matrix. 0 }}` のような式は、
/// `expansion::selector_text` の短絡評価で右辺が消えるので、简约後の値は `true` や `part-a` になる。runner は
/// 式全体を評価前に字句解析するので受理しない（`ExpressionParser.cs` L16-49 の `CreateTree` は `TryGetNextToken`
/// でトークンを読み切り、`TokenKind.Unexpected` を即 `ParseException(UnexpectedSymbol)` にする。L41-44）。
/// `.` の後ろはプロパティ名でなければならない（`.` を含めて語Readingを続けるのは数値トークンのときだけ。
/// `Tokens/LexicalAnalyzer.cs` L82-100 と L118-140）なので、`.` と語の間に空白や `[…]` を挟む並びも失敗する。
/// 結果は無診断で保存名が登録され、その upload を閉じた IDs 参照で取得できる＝公式では存在しない Artifact を
/// 復元できる状態になっていた（Codex 9回目・10回目の指摘1）。
/// 11回目指摘1: matrix・env 展開は `${{ matrix.0 }}` を空文字へ化かす。式の妥当性検査を
/// **展開前の原文**へ接続したことで、展開に化かされず診断が立つこと、逆に正しい式は従来どおり
/// 受理されること（展開そのものは壊していない）を両側から固定する。
#[test]
fn context_expansion_cannot_hide_an_unverifiable_expression_from_the_check() {
    let matrix_job =
        "    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        \"0\": [\"\"]\n";
    let env_job = "    runs-on: ubuntu-latest\n    env:\n      \"0\": \"\"\n";
    // `strategy.matrix` のキーも `env` の名前も、固定版スキーマでは非空文字列なら許される
    // （workflow-v1.0.json）。 runner 側の式パーサは `matrix.0`・`env.0` を数値 token と组合せて拒否する。
    for (label, injection, with) in [
        ("matrix-ids", matrix_job, ids("${{ matrix.0 }}").as_str()),
        ("env-ids", env_job, ids("${{ env.0 }}").as_str()),
        (
            "matrix-pattern",
            matrix_job,
            "          pattern: ${{ matrix.0 }}\n          path: out\n",
        ),
        ("env-path", env_job, "          path: ${{ env.0 }}\n"),
    ] {
        let f = Fixture::new();
        let yaml = workflow_with("push", &puts(), with, READ_ALL)
            .replace("    runs-on: ubuntu-latest\n", injection);
        assert!(yaml.contains(if label.contains("matrix") {
            "matrix"
        } else {
            "env:"
        }));
        let c = compile(&f, &yaml);
        assert!(
            codes(&c).contains(&"action-expression-unverifiable".to_owned()),
            "{label}: 展開前の原文に対する式検査が走っていない: {:?}",
            codes(&c)
        );
        let reported = messages(&c, "action-expression-unverifiable")
            .iter()
            .any(|message| message.contains("展開前の原文"));
        assert!(
            reported,
            "{label}: 診断が展開前検査である事を示していない: {:?}",
            messages(&c, "action-expression-unverifiable")
        );
        assert!(
            unsupported(&c)
                .iter()
                .any(|action| action.contains("download-artifact")),
            "{label}: 呼出し全体が未対応になっていない: {:?}",
            unsupported(&c)
        );
        assert!(
            downloads(&c).iter().all(|op| op["collection"].is_null()),
            "{label}: 未対応のまま候補集合を受理した: {:?}",
            downloads(&c)
        );
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("expand-{label}.smv"),
                &format!("{} & {}", after(3, 2), file(0, DIRECT_A))
            ),
            "{label}: 空文字展開经由で復元できた"
        );
    }

    // 対照A: matrix を持つ job でも、閉じた `artifact-id` 参照は従来どおり受理される
    // （全件未対応へ寄せて受理経路を失っていない）。
    let f = Fixture::new();
    let yaml = workflow_with("push", &puts(), &ids(&id_of("put0")), READ_ALL).replace(
        "    runs-on: ubuntu-latest\n",
        "    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        target: [\"x\"]\n",
    );
    let c = compile(&f, &yaml);
    assert!(
        !codes(&c).contains(&"action-expression-unverifiable".to_owned()),
        "対照A: matrix を持つ正しい閉じた参照まで未対応にした: {:?}",
        codes(&c)
    );
    assert!(
        downloads(&c).iter().any(|op| !op["collection"].is_null()),
        "対照A: matrix job の閉じた IDs 参照が候補集合を受理しなくなった: {:?}",
        downloads(&c)
    );

    // 対照B: env 展開自体は壊していない。`name: ${{ env.NAME }}` は runner も語れる式なので、
    // 展開後の値（`part-a`）がそのまま保存名になり、静的名の取得で復元できる。
    let f = Fixture::new();
    let yaml = workflow_with("push", &puts(), &ids("900001"), READ_ALL)
        .replace("    runs-on: ubuntu-latest\n", env_job)
        .replace(
            "    env:\n      \"0\": \"\"\n",
            "    env:\n      NAME: part-a\n",
        )
        .replace(
            "          name: part-a\n",
            "          name: ${{ env.NAME }}\n",
        );
    let c = compile(&f, &yaml);
    assert!(
        !codes(&c).contains(&"action-expression-unverifiable".to_owned()),
        "対照B: `env.NAME` まで字句検査で弾いた: {:?}",
        codes(&c)
    );
    let names: Vec<String> = c
        .manifest
        .objects
        .iter()
        .filter(|object| !object.cache)
        .map(|object| object.name.clone())
        .collect();
    assert!(
        names.iter().any(|name| name == "part-a"),
        "対照B: env 展開後の保存名が登録されていない: {names:?}"
    );
}

/// 11回目指摘2・3の対照側: 固定原本が受理する数値表記（小文字接頭辞・範囲内）と、
/// 関数名・引数数が正しい呼び出しは、引き続き受理する（過小評価へ広げすぎていない）。
#[test]
fn runner_accepted_number_and_function_forms_stay_supported() {
    for (label, supplied) in [
        ("小文字16進", "${{ 'part-a' || 0x1 }}"),
        ("小文字8進", "${{ 'part-a' || 0o1 }}"),
        ("16進の上限", "${{ 'part-a' || 0xFFFFFFFF }}"),
        ("8進の符号ビット直前", "${{ 'part-a' || 0o17777777777 }}"),
        // 12回目指摘1: 基数8は uint32 まで読んで (int) に写す（`Convert.ToInt32(…, 8)` →
        // `ParseNumbers.GrabInts` の基数10以外の枝。0o20000000000 = -2147483648、0o37777777777 = -1）
        ("8進の符号ビット", "${{ 'part-a' || 0o20000000000 }}"),
        ("8進の符号ビット全1", "${{ 'part-a' || 0o37777777777 }}"),
        ("10進と指数", "${{ 'part-a' || 1.5e2 }}"),
        ("先頭ゼロの10進", "${{ 'part-a' || 007 }}"),
        ("引数2個のcontains", "${{ 'part-a' || contains('a', 'b') }}"),
        (
            "入れ子の関数",
            "${{ 'part-a' || join(fromJSON('[]'), ',') }}",
        ),
        (
            "可変長のformat",
            "${{ 'part-a' || format('{0}{1}', 'a', 'b') }}",
        ),
        ("既定条件の関数", "${{ 'part-a' || !cancelled() }}"),
        (
            "hashFilesの1引数",
            "${{ 'part-a' || hashFiles('src/a.js') }}",
        ),
    ] {
        let f = Fixture::new();
        let yaml = workflow_with(
            "push",
            &[put(supplied, "src/a.js", A_BODY)],
            &ids(&id_of("put0")),
            READ_ALL,
        );
        let c = compile(&f, &yaml);
        assert!(
            !codes(&c).contains(&"action-expression-unverifiable".to_owned()),
            "{label}: 公式が受理する式を字句・構文検査で弾いた: {:?}",
            codes(&c)
        );
        assert!(
            downloads(&c).iter().any(|op| !op["collection"].is_null()),
            "{label}: 正しい閉じた IDs 参照の受理経路が失われた: {:?}",
            downloads(&c)
        );
    }
}

#[test]
fn an_expression_the_runner_cannot_lex_is_rejected_before_simplification() {
    for (label, supplied) in [
        (
            "数字始まりの索引",
            "${{ true || steps.0.outputs.artifact-id }}",
        ),
        ("数字だけのoutput名", "${{ true || steps.put0.outputs.0 }}"),
        ("Dash始まりの索引", "${{ true || steps.put0.outputs.-foo }}"),
        ("ドットと数値の間の空白", "${{ 'part-a' || matrix. 0 }}"),
        ("空白を挟んだドット", "${{ 'part-a' || matrix .0 }}"),
        (
            "角括弧の後のドットと数値",
            "${{ 'part-a' || matrix['x'].0 }}",
        ),
        // 11回目指摘2: `ParseNumber`（ExpressionUtility.cs L209-243）は接頭辞を小文字だけ試す。
        // 範囲は 16進・8進とも 32ビット（`Int32.TryParse(…, AllowHexSpecifier)` と `Convert.ToInt32(…, 8)`。
        // 後者は `ParseNumbers.GrabInts` が基数10以外で uint32 まで読み (int) へ写すので、符号ビットは使える）。
        // 大文字接頭辞と 2^32 以上の範囲外だけ NaN → `Unexpected`。
        ("大文字の16進接頭辞", "${{ 'part-a' || 0X1 }}"),
        ("大文字の8進接頭辞", "${{ 'part-a' || 0O1 }}"),
        ("16進が32ビット超過", "${{ 'part-a' || 0x100000000 }}"),
        ("8進が32ビット超過", "${{ 'part-a' || 0o40000000000 }}"),
        // 11回目指摘3: 関数名は `PushOperand`（ExpressionParser.cs L114-127）が `UnrecognizedFunction`、
        // 引数数は `CloseFunction`（L344-351）が `TooFewParameters`／`TooManyParameters` にする。
        // いずれも評価前なので、短絡で消える右辺でも式全体が失敗する。
        ("引数ゼロのcontains", "${{ 'part-a' || contains() }}"),
        ("引数1個のcontains", "${{ 'part-a' || contains('a') }}"),
        ("既知でない関数", "${{ 'part-a' || notafunc('a') }}"),
        ("formatの引数ゼロ", "${{ 'part-a' || format() }}"),
        (
            "引数超過のstartsWith",
            "${{ 'part-a' || startsWith('a', 'b', 'c') }}",
        ),
    ] {
        let f = Fixture::new();
        // 保存 step は1件（`put0`）。取得はその step の `artifact-id` 閉じた参照（公式と同じ形）で行う。
        let yaml = workflow_with(
            "push",
            &[put(supplied, "src/a.js", A_BODY)],
            &ids(&id_of("put0")),
            READ_ALL,
        );
        let c = compile(&f, &yaml);
        assert!(
            codes(&c).contains(&"action-expression-unverifiable".to_owned()),
            "{label}: 简约前の式に対する字句検査の診断がない: {:?}",
            codes(&c)
        );
        assert!(
            unsupported(&c)
                .iter()
                .any(|action| action.contains("upload-artifact")),
            "{label}: 呼出し全体が未対応になっていない: {:?}",
            unsupported(&c)
        );
        let names: Vec<String> = c
            .manifest
            .objects
            .iter()
            .filter(|object| !object.cache)
            .map(|object| object.name.clone())
            .collect();
        assert!(
            !names.iter().any(|name| name == "true" || name == "part-a"),
            "{label}: 简约後の値（`true` や `part-a`）が保存名に登録された: {names:?}"
        );
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("short-circuit-{label}.smv"),
                &format!("{} & {}", after(1, 2), file(0, DIRECT_A))
            ),
            "{label}: 公式が構文エラーにする upload で復元できた"
        );
    }
    // 対照（意図した過小評価）: 正しい識別子の短絡形 `${{ 'part-a' || steps.gen.outputs.name }}` は公式が
    // 短絡して `part-a` を作る。モデルは短絡評価の建模（どの値が真になるか、真値の書式）を置いていないので
    // 解かず、`steps` 参照を含む名前として呼出し未対応へ寄せる。
    let f = Fixture::new();
    let yaml = workflow_with(
        "push",
        &[put(
            "${{ 'part-a' || steps.gen.outputs.name }}",
            "src/a.js",
            A_BODY,
        )],
        &ids(&id_of("put0")),
        READ_ALL,
    );
    let c = compile(&f, &yaml);
    assert!(
        codes(&c).contains(&"artifact-name-expression-unresolved".to_owned()),
        "正しい識別子の短絡形が `steps` 参照として検出されていない: {:?}",
        codes(&c)
    );
    assert!(
        unsupported(&c)
            .iter()
            .any(|action| action.contains("upload-artifact")),
        "正しい識別子の短絡形が呼出し未対応になっていない: {:?}",
        unsupported(&c)
    );
}

/// 12回目以降の残件B: `with:` の式に、その位置（`jobs.<job_id>.steps.with`）の語彙へ無い named value
/// が混ざると、公式は**評価前の構文木生成**で式全体を失敗させる
/// （`ExpressionParser.cs` L132-147 の `ParseException(UnrecognizedNamedValue)`。語彙は
/// `TemplateContext.cs` L193-201 が `ExpressionValues` の key から作り、実行時は `ExecutionContext.cs`
/// L859-906 と `StepsRunner.cs` L84・L90 が登録する）。短絡（`||`）で値に使わない位置でも式全体が
/// 落ちるので、`${{ foo || 'part-a' }}` の `part-a` が保存名へ残る受理は誤り。
#[test]
fn an_unregistered_context_name_in_a_with_expression_keeps_the_call_unsupported() {
    for (label, supplied) in [
        ("未知語を短絡の左に", "${{ foo || 'part-a' }}"),
        ("未知語だけ", "${{ foo }}"),
        ("未知語を短絡の右に", "${{ 'part-a' || foo }}"),
        ("未知語を論理積の左に", "${{ foo && matrix.target }}"),
        ("未知語を単項否定の項に", "${{ !foo }}"),
        ("未知語の索引", "${{ foo.bar }}"),
        (
            "表に無い services（job の下位語）",
            "${{ services.web.health }}",
        ),
        (
            "大文字混在の true（Ordinal 比較で語彙外）",
            "${{ True || 'part-a' }}",
        ),
    ] {
        let f = Fixture::new();
        let yaml = workflow_with(
            "push",
            &[put(supplied, "src/a.js", A_BODY)],
            &ids(&id_of("put0")),
            READ_ALL,
        );
        let c = compile(&f, &yaml);
        assert!(
            codes(&c).contains(&"action-expression-unverifiable".to_owned()),
            "{label}: 語彙外の named value に対する診断がない: {:?}",
            codes(&c)
        );
        assert!(
            messages(&c, "action-expression-unverifiable")
                .iter()
                .any(|message| message.contains("named value")),
            "{label}: 診断が named value を挙げていない: {:?}",
            messages(&c, "action-expression-unverifiable")
        );
        assert!(
            unsupported(&c)
                .iter()
                .any(|action| action.contains("upload-artifact")),
            "{label}: 呼出し全体が未対応になっていない: {:?}",
            unsupported(&c)
        );
        let names: Vec<String> = c
            .manifest
            .objects
            .iter()
            .filter(|object| !object.cache)
            .map(|object| object.name.clone())
            .collect();
        assert!(
            !names.iter().any(|name| name == "part-a" || name == "true"),
            "{label}: 簡約後の値が保存名に登録された: {names:?}"
        );
    }
}

/// 対照（過大拒否の防止）: `jobs.<job_id>.steps.with` の語彙に在る語は、式検査側で弾かない。
/// 名前が解決できずに呼出しが未対応になる経路（`artifact-name-expression-unresolved`）とは別段で、
/// ここでは **字句・構文検査の診断が出ないこと**だけを固定する。
#[test]
fn a_registered_context_name_in_a_with_expression_is_not_rejected_by_the_expression_check() {
    // docs の Context availability 表 `jobs.<job_id>.steps.with` 行の11語
    for (label, supplied) in [
        ("github", "${{ github.sha }}"),
        ("needs", "${{ needs.build.outputs.name }}"),
        ("strategy", "${{ strategy.job-target }}"),
        ("matrix", "${{ matrix.target }}"),
        ("job", "${{ job.status }}"),
        ("runner", "${{ runner.os }}"),
        ("env", "${{ env.MY_VAR }}"),
        ("vars", "${{ vars.MY_VAR }}"),
        ("secrets", "${{ secrets.MY_SECRET }}"),
        ("steps", "${{ steps.gen.outputs.name }}"),
        ("inputs", "${{ inputs.release }}"),
        // 大小文字を区別しない索引（`ExpressionParser.cs` L423）
        ("大文字小文字の混在", "${{ Github.Sha }}"),
        // named value でない語（`.` の右・literal 内）は語彙を見ない。`(` が続く未知語は
        // named value ではなく関数表で落ちる（`notafunc('a')` は字句検査側で拒否済み）
        ("プロパティ名 foo", "${{ matrix.foo }}"),
        ("literal内の foo", "${{ format('foo', 1) }}"),
    ] {
        let f = Fixture::new();
        let yaml = workflow_with(
            "push",
            &[put(supplied, "src/a.js", A_BODY)],
            &ids(&id_of("put0")),
            READ_ALL,
        );
        let c = compile(&f, &yaml);
        assert!(
            !codes(&c).contains(&"action-expression-unverifiable".to_owned()),
            "{label}: 語彙に在る語／named value でない語を式検査で弾いた: {:?}",
            codes(&c)
        );
    }
}

/// IDs 指定では公式が pattern を読まない（IDs 優先。pattern を併記しても引き金を増やさない）。
#[test]
fn ids_precedence_ignores_pattern() {
    let f = Fixture::new();
    let mut with = ids(&id_of("put0"));
    with.push_str("          pattern: part-*\n");
    let c = compile(&f, &workflow(&with, READ_A_B));
    assert!(
        messages(&c, "artifact-collection-pattern-ignored")
            .iter()
            .any(|message| message.contains("IDs 優先")),
        "IDs優先の診断がない: {:?}",
        messages(&c, "artifact-collection-pattern-ignored")
    );
    let op = &downloads(&c)[0];
    assert_eq!(op["collection"]["kind"], "Ids", "{op}");
    let dl = after(3, 2);
    assert!(
        reachable(
            &c.smv,
            &f,
            "ids-over-pattern.smv",
            &format!("{dl} & {}", file(0, DIRECT_A))
        ),
        "IDs 優先で復元されていない: {:?}",
        codes(&c)
    );
    // pattern が別 artifact を候補へ足していない。
    assert!(
        !reachable(
            &c.smv,
            &f,
            "ids-over-pattern-other.smv",
            &format!("{dl} & {} | {dl} & {}", file(0, DIRECT_B), file(0, OUT_B))
        ),
        "無視すべき pattern が候補になっていた"
    );
}

/// ID 参照でも未信頼由来・shared・内容・有効 write の連合が同一対象で立つ
/// （同一リポジトリ内の PR = fork false、既定の read-only を破らない前提）。
#[test]
fn id_reference_carries_untrusted_origin_and_write_privilege() {
    let f = Fixture::new();
    let a = file(0, DIRECT_A);
    let yaml = workflow_with("pull_request", &puts(), &ids(&id_of("put0")), READ_A_B);
    let c = compile_with(&f, &yaml, scenario_at("pull_request", false));
    assert!(
        reachable(
            &c.smv,
            &f,
            "ids-untrusted.smv",
            &format!(
                "{} & {a} & {a}_shared & {a}_untrusted & {a}_content = {} & privileged_untrusted_download",
                after(3, 2),
                atom(A_BODY)
            )
        ),
        "未信頼由来・shared・内容・write権限の連合が立たない: {:?}",
        codes(&c)
    );
    // 同じ対象について、read site による読み時点の内容観測も成立する。
    let (flag, value) = read_site(&c, DIRECT_A);
    assert!(
        reachable(
            &c.smv,
            &f,
            "ids-read-site.smv",
            &format!(
                "{} & {a} & {flag} & {value} = {}",
                after(3, 3),
                atom(A_BODY)
            )
        ),
        "read site の内容観測が立たない"
    );
}

/// runner の steps context は `DictionaryContextData` で、索引が `StringComparer.OrdinalIgnoreCase`
/// （Runner v2.330.0 src/Sdk/DTPipelines/Pipelines/ContextData/DictionaryContextData.cs L77、参照は
/// TryGetValue L114-119 でキー表記は保持される）。よって `${{ steps.PUT0.outputs.artifact-id }}` は
/// id `put0` と同じ step を指し、`${{ steps.put0.outputs.ARTIFACT-ID }}` も同じ出力。map の owner は
/// YAML の表記へ正規化されるので、モデルは大小を変えない表記と byte 一致する。
#[test]
fn an_id_reference_is_resolved_ignoring_letter_case() {
    let base_yaml = workflow(&ids(&id_of("put0")), READ_A_B);
    let base = compile(&Fixture::new(), &base_yaml);
    assert_eq!(
        downloads(&base)[0]["collection"]["steps"],
        serde_json::json!(["put0"]),
        "対照の owner 表記が不正: {:?}",
        downloads(&base)
    );
    for (label, template) in [
        ("step-id", "${{ steps.PUT0.outputs.artifact-id }}"),
        ("output", "${{ steps.put0.outputs.ARTIFACT-ID }}"),
        ("both", "${{ steps.Put0.outputs.Artifact-Id }}"),
    ] {
        let f = Fixture::new();
        let yaml = base_yaml.replace("${{ steps.put0.outputs.artifact-id }}", template);
        assert!(yaml != base_yaml, "{label}: 置換が入力へ入っていない");
        let c = compile(&f, &yaml);
        assert_eq!(
            downloads(&c)[0]["collection"]["steps"],
            serde_json::json!(["put0"]),
            "{label}: 大小を変えた参照が解決されないか owner 表記が狂った: {:?}",
            downloads(&c)
        );
        assert_eq!(
            c.smv, base.smv,
            "{label}: 大小を変えた参照でモデルが変わった（別 step を指している）"
        );
    }
    // 大小を変えた参照でも参照先だけ復元し、他は復元しない。
    let g = Fixture::new();
    let c = compile(
        &g,
        &base_yaml.replace(
            "${{ steps.put0.outputs.artifact-id }}",
            "${{ steps.PUT0.outputs.artifact-id }}",
        ),
    );
    let dl = after(3, 2);
    assert!(
        reachable(
            &c.smv,
            &g,
            "ids-case-upper-direct.smv",
            &format!("{dl} & {}", file(0, DIRECT_A))
        ),
        "大小を変えた参照で参照先が復元されない: {:?}",
        codes(&c)
    );
    assert!(
        !reachable(
            &c.smv,
            &g,
            "ids-case-upper-other.smv",
            &format!("{dl} & {}", file(0, DIRECT_B))
        ),
        "大小を変えた参照が全件取得へ落ちた"
    );
}

/// 大小文字だけ違う step id が同じ job にあると、公式は steps context の索引を作るときの `Add` が
/// 重複キーで例外になる（DictionaryContextData.cs L152-157）。`artifact-ids` の参照がどちらを指すか
/// 決まらないので、全件取得でも参照先の絞込みでもない。呼出し全体を未対応にする。
#[test]
fn step_ids_differing_only_by_case_keep_the_whole_call_unsupported() {
    for (label, yaml) in [
        // 明示的に大小だけ違う id を並べた形。
        (
            "explicit",
            workflow(&ids(&id_of("put0")), READ_A_B)
                .replace("        id: put1\n", "        id: PUT0\n"),
        ),
        // 完全に同一の id の重複（公式は同じ索引に2件入れられない）。
        (
            "identical",
            workflow(&ids(&id_of("put0")), READ_A_B)
                .replace("        id: put1\n", "        id: put0\n"),
        ),
    ] {
        let f = Fixture::new();
        assert!(
            yaml.contains("id: PUT0") || yaml.matches("id: put0").count() == 2,
            "{label}: 対照を作れていない"
        );
        let c = compile(&f, &yaml);
        assert!(
            downloads(&c).is_empty(),
            "{label}: 一意に決まらない参照が取得として受理された: {:?}",
            downloads(&c)
        );
        assert!(
            unsupported(&c)
                .iter()
                .any(|action| action.starts_with("actions/download-artifact")),
            "{label}: 未対応として落とされていない: {:?}",
            unsupported(&c)
        );
        assert!(
            messages(&c, "artifact-collection-ids")
                .iter()
                .any(|m| m.contains("一意に決まらない")),
            "{label}: 解決できない理由が診断に残っていない: {:?}",
            codes(&c)
        );
    }
}

/// `artifact-digest` と `artifact-url` は upload が実際に設定する出力（v7.0.2 dist/upload/index.js
/// L130597-130602）なので、展開値は空でも数値でもない。公式の `parseInt(id, 10)` は WhiteSpace と
/// LineTerminator を除いたうえで先頭から読める数値だけを返すので、artifact-url（先頭が `h`）は NaN で
/// L117-123 が throw、artifact-digest は十進数字始まりならその先頭部分を返す（`12ab34cd-2` → 12、
/// `abcdef-2` → NaN。node v26.7.0 で実測）。いずれの値も参照先 upload の artifact id にはならないので、
/// 空文字展開＝全件取得へ代用せず、呼出し全体を未対応にする。
#[test]
fn a_reference_to_the_digest_or_url_output_keeps_the_whole_call_unsupported() {
    for (label, template) in [
        ("digest", "${{ steps.put0.outputs.artifact-digest }}"),
        ("url", "${{ steps.put0.outputs.artifact-url }}"),
        ("url-upper", "${{ steps.put0.outputs.ARTIFACT-URL }}"),
        ("digest-mixed", "${{ steps.PUT0.outputs.Artifact-Digest }}"),
    ] {
        let f = Fixture::new();
        let c = compile(&f, &workflow(&ids(template), READ_ALL));
        assert!(
            downloads(&c).is_empty(),
            "{label}: 数値にならない出力参照が全件取得として受理された: {:?}",
            downloads(&c)
        );
        assert!(
            unsupported(&c)
                .iter()
                .any(|action| action.starts_with("actions/download-artifact")),
            "{label}: 未対応として落とされていない: {:?}",
            unsupported(&c)
        );
        assert!(
            messages(&c, "artifact-collection-ids")
                .iter()
                .any(|m| m.contains("数値変換")),
            "{label}: 数値変換に失敗する旨の診断がない: {:?}",
            codes(&c)
        );
    }
}

/// 単一 token の `artifact-ids` が空文字に展開すると入力全体が空になり、公式は IDs 経路に入らず
/// 一覧経路へ落ちる（L61）。そこで `if (inputs.pattern)` が効くので（L157-164）、併記された pattern に
/// 一致しない artifact は復元しない。一致する物だけが残り、結果1件なので path 直下へ復元される。
#[test]
fn a_blank_id_reference_with_a_pattern_filters_by_the_pattern() {
    for (label, glob, wanted, unwanted) in [
        ("part", "part-*", DIRECT_A, [OUT_A, OUT_ONE, DIRECT_ONE]),
        ("only", "only-*", DIRECT_ONE, [OUT_ONE, OUT_A, DIRECT_A]),
    ] {
        // put1（part-b）を skip するので `artifact-ids` は空文字に展開される（単一 token＝入力全体が空）。
        let mut with = ids(&id_of("put1"));
        with.push_str(&format!("          pattern: {glob}\n"));
        let yaml = skip_upload(&workflow(&with, READ_ALL), "part-b");
        let f = Fixture::new();
        let c = compile(&f, &yaml);
        let op = &downloads(&c)[0];
        assert_eq!(op["collection"]["kind"], "Ids", "{label}: {op}");
        assert_eq!(
            op["collection"]["fallback_pattern"],
            serde_json::json!(glob),
            "{label}: 空文字展開時の pattern が map に残っていない: {op}"
        );
        assert!(
            messages(&c, "artifact-collection-pattern-fallback")
                .iter()
                .any(|m| m.contains("空文字に展開")),
            "{label}: pattern が効く条件の診断がない: {:?}",
            codes(&c)
        );
        let dl = after(3, 2);
        assert!(
            reachable(
                &c.smv,
                &f,
                &format!("ids-pattern-fallback-{label}.smv"),
                &format!("{dl} & {}", file(0, wanted))
            ),
            "{label}: pattern に一致する artifact が復元されない: {:?}",
            codes(&c)
        );
        for path in unwanted {
            assert!(
                !reachable(
                    &c.smv,
                    &f,
                    &format!("ids-pattern-filter-{label}-{}", atom(path)),
                    &format!("{dl} & {}", file(0, path))
                ),
                "{label}: {path} を復元した（pattern で絞れていないか配置が違う）"
            );
        }
    }
}

/// `core.getInput` の前後除去は JavaScript の WhiteSpace/LineTerminator に従う。Rust の
/// `str::trim` は Unicode の White_Space を使うので、この2文字で公式と反対に振る舞う。
/// U+0085 は公式では残り、U+FEFF は公式では落ちる。
///
/// `put1`（part-b）を skip して `artifact-ids` が空文字に展開され、静的 pattern が候補を絞る形で作る。
/// 公式の照合先は `getInput('pattern')` の値そのものなので、`"\u0085part-a"` は `part-a` に一致せず
/// 復元0件（step は成功）。U+FEFF なら落ちて `part-a` に一致する。Rust の trim を使った実装は
/// 公式が取得しない Artifact を復元できたことになる（Codex 3 ラウンド目の指摘）。
#[test]
fn pattern_whitespace_is_trimmed_like_javascript_not_rust() {
    // escaped は YAML の double-quoted 表記、decoded は公式の getInput が前後除去後に持つ値。
    // 一致するのは part-a（put0）だけで、put1 は skip・only-one は pattern 不一致なので候補1件＝
    // 既定 merge-multiple: false では `path` 直下へ置かれる（名前別 subdir には置かない）。
    for (label, escaped, decoded, restores) in [
        ("U+0085", "\\u0085part-a", "\u{0085}part-a", vec![]),
        ("U+FEFF", "\\ufeffpart-a", "part-a", vec![DIRECT_A]),
        ("LF", "\\npart-a", "part-a", vec![DIRECT_A]),
    ] {
        // 生文字を YAML へ書くと libyaml が改行へ正規化して意味が消えるため、必ず escape 表記で渡す。
        let mut with = ids(&id_of("put1"));
        with.push_str(&format!("          pattern: \"{escaped}\"\n"));
        let yaml = skip_upload(&workflow(&with, READ_ALL), "part-b");
        let f = Fixture::new();
        let c = compile(&f, &yaml);
        let op = &downloads(&c)[0];
        assert_eq!(op["collection"]["kind"], "Ids", "{label}: {op}");
        assert_eq!(
            op["collection"]["fallback_pattern"],
            serde_json::json!(decoded),
            "{label}: 公式が前後除去後に持つ値で候補を絞っていない（{op}）"
        );
        assert!(
            messages(&c, "artifact-collection-pattern-fallback")
                .iter()
                .any(|m| m.contains("空文字に展開")),
            "{label}: pattern が効く条件の診断がない: {:?}",
            codes(&c)
        );
        let dl = after(3, 2);
        for (index, path) in [OUT_A, DIRECT_A, OUT_ONE].into_iter().enumerate() {
            let want = restores.contains(&path);
            let got = reachable(
                &c.smv,
                &f,
                &format!("trim-{label}-{index}.smv"),
                &format!("{dl} & {}", file(0, path)),
            );
            assert_eq!(
                got,
                want,
                "{label}: {path} を復元 {}（公式の照合先は trim 後の値）",
                if want { "すべき" } else { "しない" }
            );
        }
    }
}

/// 同じ字種差が `artifact-ids` 側にもある。公式は token を前後除去したあと、先頭から数値として読めるか
/// だけを見る（`parseInt` は WhiteSpace と LineTerminator を除く）。よって先頭に U+0085 を付けた
/// 参照は、出力が設定されていてもされていなくても NaN 変換に失敗して step が失敗する。
/// U+FEFF は公式では落ちるので、そのまま参照として解ける。
#[test]
fn an_id_token_with_a_javascript_non_whitespace_prefix_stays_unsupported() {
    for (label, escaped, resolves) in [
        ("U+0085", "\\u0085", false),
        ("U+FEFF", "\\ufeff", true),
        // TAB と LF は公式でも落ちるので閉じた形のままである。
        ("TAB", "\\t", true),
        ("LF", "\\n", true),
    ] {
        let yaml = workflow(
            &format!(
                "          artifact-ids: \"{escaped}${{{{ steps.put1.outputs.artifact-id }}}}\"\n          path: out\n"
            ),
            READ_ALL,
        );
        let yaml = skip_upload(&yaml, "part-b");
        let f = Fixture::new();
        let c = compile(&f, &yaml);
        let codes = codes(&c);
        assert_eq!(
            codes.contains(&"artifact-collection-ids".to_owned()),
            !resolves,
            "{label}: 呼出し全体を未対応にしたか {codes:?}"
        );
        if !resolves {
            assert!(
                messages(&c, "artifact-collection-ids")
                    .iter()
                    .any(|m| m.contains("完全な形")),
                "{label}: 閉じた形として解かない理由が診断に残らない {:?}",
                messages(&c, "artifact-collection-ids")
            );
        }
        let ops = downloads(&c);
        if resolves {
            assert_eq!(ops[0]["collection"]["kind"], "Ids", "{label}: {}", ops[0]);
        } else {
            assert!(ops.is_empty(), "{label}: 未対応のまま残す {ops:?}");
            assert!(
                unsupported(&c)
                    .iter()
                    .any(|action| action.contains("download-artifact")),
                "{label}: download が未対応操作として残る {codes:?}"
            );
        }
    }
}

/// 公式と同じ文字集合で前後除去していることを、既定の入力形式そのもので確かめる。
/// `artifact-ids` 前後の NBSP・全角スペース・U+FEFF は公式では落ちて IDs 経路に残り、
/// U+0085 は残るので数値変換に失敗する（＝未対応）。
#[test]
fn ids_input_trim_matches_the_official_character_set() {
    for (label, escaped, resolves) in [
        ("NBSP", "\\u00a0", true),
        ("U+3000", "\\u3000", true),
        ("U+FEFF", "\\ufeff", true),
        ("U+0085", "\\u0085", false),
    ] {
        let yaml = workflow(
            &format!(
                "          artifact-ids: \"{escaped}${{{{ steps.put0.outputs.artifact-id }}}}{escaped}\"\n          path: out\n"
            ),
            READ_ALL,
        );
        let f = Fixture::new();
        let c = compile(&f, &yaml);
        let ops = downloads(&c);
        assert_eq!(
            ops.len() == 1 && ops[0]["collection"]["kind"] == "Ids",
            resolves,
            "{label}: 受理は公式が数値として読める token だけ {ops:?} {:?}",
            codes(&c)
        );
    }
}

/// 同じ pattern 併記でも、参照が実際に解決されて IDs 経路に残るとき公式は pattern を読まない。
/// 空文字展開時の規則を足しても、この優先順位（候補は参照先だけ・配置は1件直下）は変えない。
#[test]
fn a_resolved_id_reference_still_ignores_the_pattern() {
    let mut with = ids(&id_of("put0"));
    with.push_str("          pattern: part-*\n");
    let f = Fixture::new();
    let c = compile(&f, &workflow(&with, READ_ALL));
    assert!(
        messages(&c, "artifact-collection-pattern-ignored")
            .iter()
            .any(|m| m.contains("IDs 優先")),
        "IDs 優先の診断がない: {:?}",
        codes(&c)
    );
    let dl = after(3, 2);
    assert!(
        reachable(
            &c.smv,
            &f,
            "ids-resolved-pattern-kept.smv",
            &format!("{dl} & {}", file(0, DIRECT_A))
        ),
        "参照先が復元されない: {:?}",
        codes(&c)
    );
    // pattern に一致する part-b も、一致しない only-one も復元しない（IDs の絞込みだけ）。
    for path in [DIRECT_B, OUT_B, DIRECT_ONE, OUT_ONE, OUT_A] {
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("ids-resolved-pattern-{}.smv", atom(path)),
                &format!("{dl} & {}", file(0, path))
            ),
            "{path}: IDs 指定で pattern が効いた（候補が増えた）"
        );
    }
}

/// upload の name も `core.getInput` の既定 trim を通る（pinned upload-artifact
/// `src/upload/input-helper.ts` L9 の `core.getInput(Inputs.Name)`。`trimWhitespace: false` を
/// 使う入力は v7・v8 に1件もない）。JavaScript の trim は U+FEFF を落とし U+0085 を残すので、
/// Rust の `str::trim` とは同名か別名かが逆になる（Codex 4 ラウンド目の指摘1）。
/// 同名になれば `overwrite: true` の対象が広がり、別名なら古い Artifact が残る。
#[test]
fn an_upload_name_is_trimmed_with_the_official_character_set() {
    // escaped は YAML の double-quoted 表記、name は公式が getInput で前後を除いた後に持つ値。
    for (label, escaped, name, restores) in [
        // U+FEFF は公式が落とすので put0 と put1 は同じ name `part-a`。put1（b.js）が
        // overwrite: true で put0（a.js）を置換するため、put0 の ID 参照は不発になる。
        ("U+FEFF", "\\ufeffpart-a", "part-a", false),
        // U+0085 は公式が残すので別 name。put0 の ID 参照は a.js を復元する（結果1件＝直下）。
        ("U+0085", "\\u0085part-a", "\u{0085}part-a", true),
    ] {
        let f = Fixture::new();
        let mut yaml = workflow_with(
            "push",
            &[
                put(escaped, "src/a.js", A_BODY),
                put("part-a", "src/b.js", B_BODY),
            ],
            &ids(&id_of("put0")),
            READ_A_B,
        );
        yaml = yaml.replace(
            "          path: src/b.js\n",
            "          path: src/b.js\n          overwrite: true\n",
        );
        let c = compile(&f, &yaml);
        assert_eq!(
            downloads(&c)[0]["collection"]["kind"],
            "Ids",
            "{label}: IDs 参照が受理されていない: {:?}",
            codes(&c)
        );
        // 保存名は正規化後の値だけで、U+FEFF を含む名前は作らない。
        let names: Vec<String> = c
            .manifest
            .objects
            .iter()
            .filter(|object| !object.cache)
            .map(|object| object.name.clone())
            .collect();
        assert!(
            !names.iter().any(|n| n.contains('\u{FEFF}')),
            "{label}: 公式が落とす U+FEFF を含む保存名が残った: {names:?}"
        );
        assert!(
            names.iter().any(|n| n == name),
            "{label}: 公式の前後除去後の名前 {name} で登録されていない: {names:?}"
        );
        // step index: 0 = 生成, 1 = put0, 2 = put1, 3 = 取得, 4 = 読取り。
        let dl = after(2, 2);
        assert_eq!(
            reachable(
                &c.smv,
                &f,
                &format!("name-trim-{label}-a.smv"),
                &format!("{dl} & {}", file(0, DIRECT_A))
            ),
            restores,
            "{label}: put0 の a.js の復元が公式と違う: {names:?}"
        );
        assert_eq!(
            reachable(
                &c.smv,
                &f,
                &format!("name-trim-{label}-outcome.smv"),
                &format!("{dl} & outcome_j0_s3 = {}", atom("success"))
            ),
            restores,
            "{label}: 取得 step の成否が公式と違う"
        );
        // 別 name のときだけ part-a 側（b.js）はこの参照で復元されない。
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("name-trim-{label}-b.smv"),
                &format!("{dl} & {}", file(0, DIRECT_B))
            ),
            "{label}: 参照していない upload の b.js を復元した"
        );
    }
}

/// upload の path も公式と同じ前後除去を通る。`core.getInput(Inputs.Path)`（入力全体）に続いて、
/// @actions/glob 0.6.1 の Pattern ctor が行ごとに JavaScript の trim をかける
/// （pinned dist L129827-129855）。Rust の trim は U+0085 を落とすので、公式が一致0件になる
/// 指定を一致させてしまい、artifact-id 出力が設定される扱いになる
/// （Codex 4 ラウンド目の指摘2）。
#[test]
fn an_upload_path_is_trimmed_with_the_official_character_set() {
    for (label, escaped, restores) in [
        // U+0085 は公式では残るので pattern は `src/a.js` に一致せず、file 0件＝artifact 自体が
        // 作られない。put0 の ID 出力は未設定のままなので、単一 token の IDs 入力は空文字に
        // 展開され、公式は一覧経路（この job の part-b だけ）へ落ちる。
        ("U+0085", "\\u0085src/a.js", false),
        // U+FEFF は公式が落とすので `src/a.js` と一致し、part-a が作られて ID 参照が復元できる。
        ("U+FEFF", "\\ufeffsrc/a.js", true),
    ] {
        let f = Fixture::new();
        // 生成する file と `path:` 指定の文字列が異なる（`path:` 側に escape を残す）ので、
        // `workflow_with` の src/ 直下固定を使わず、同じ形の YAML をここで組み立てる。
        let yaml = format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - id: gen\n        run: |\n          mkdir -p src && echo \"a-pr\" > src/a.js && echo \"b-pr\" > src/b.js\n      - uses: {UPLOAD}\n        with:\n          name: part-a\n          path: \"{escaped}\"\n        id: put0\n      - uses: {UPLOAD}\n        with:\n          name: part-b\n          path: src/b.js\n        id: put1\n      - uses: {DOWNLOAD}\n        with:\n{}      - id: readstep\n        run: |\n{}",
            ids(&id_of("put0")),
            READ_A_B
        );
        let c = compile(&f, &yaml);
        let dl = after(2, 2);
        assert_eq!(
            reachable(
                &c.smv,
                &f,
                &format!("path-trim-{label}-a.smv"),
                &format!("{dl} & {}", file(0, DIRECT_A))
            ),
            restores,
            "{label}: path の前後除去の違いで a.js の復元が公式と違う"
        );
        assert_eq!(
            reachable(
                &c.smv,
                &f,
                &format!("path-trim-{label}-b.smv"),
                &format!("{dl} & {}", file(0, DIRECT_B))
            ),
            !restores,
            "{label}: ID 未設定の一覧経路での b.js の復元が公式と違う"
        );
        assert!(
            !reachable(
                &c.smv,
                &f,
                &format!("path-trim-{label}-subdir.smv"),
                &format!("{dl} & {}", file(0, OUT_A))
            ),
            "{label}: 復元されない a.js が名前別 subdir に現れた"
        );
    }
}

/// `merge-multiple` は `core.getBooleanInput` が読むので、`true | True | TRUE | false | False | FALSE`
/// 以外は TypeError になる（pinned @actions/core の getBooleanInput。既定の trim は JavaScript の
/// 文字集合なので `"\\u0085true"` は "true" にならない）。失敗を false へ丸めない
/// （Codex 4 ラウンド目の指摘3）。
#[test]
fn a_merge_multiple_value_the_official_boolean_reader_rejects_keeps_the_call_unsupported() {
    for (label, value) in [("U+0085-true", "\\u0085true"), ("garbage", "yes")] {
        let f = Fixture::new();
        let mut with = pattern("part-*");
        with.push_str(&format!("          merge-multiple: \"{value}\"\n"));
        let c = compile(&f, &workflow(&with, READ_A_B));
        assert!(
            downloads(&c).is_empty(),
            "{label}: 公式が失敗する merge-multiple 指定が復元処理を通過した: {:?}",
            downloads(&c)
        );
        assert!(
            unsupported(&c)
                .iter()
                .any(|action| action.starts_with("actions/download-artifact")),
            "{label}: 呼出し全体が未対応になっていない: {:?}",
            unsupported(&c)
        );
        assert!(
            messages(&c, "artifact-boolean-input")
                .iter()
                .any(|m| m.contains("merge-multiple")),
            "{label}: getBooleanInput が失敗する旨の診断がない: {:?}",
            codes(&c)
        );
        assert!(
            !codes(&c).contains(&"artifact-collection-merge-collision".to_owned()),
            "{label}: 配置の衝突で語った診断へ化けた: {:?}",
            codes(&c)
        );
    }
    // 対照1: 公式が false と読む表記（U+FEFF 付きでも落ちる）は従来どおり受理する。
    let f = Fixture::new();
    let mut with = pattern("part-*");
    with.push_str("          merge-multiple: \"\\ufefffalse\"\n");
    let c = compile(&f, &workflow(&with, READ_A_B));
    assert!(
        !downloads(&c).is_empty(),
        "公式が false と読む merge-multiple が弾かれた: {:?}",
        codes(&c)
    );
    // 対照2: U+FEFF は公式の trim で除かれるので "true" と読む（既定 false と違う配置になる）。
    let g = Fixture::new();
    let mut with = pattern("part-*");
    with.push_str("          merge-multiple: \"\\ufefftrue\"\n");
    let d = compile(&g, &workflow(&with, READ_A_B));
    assert!(
        messages(&d, "artifact-boolean-input").is_empty(),
        "U+FEFF 付き true を getBooleanInput の失敗にした: {:?}",
        codes(&d)
    );
    assert!(
        reachable(
            &d.smv,
            &g,
            "merge-feff-true.smv",
            &format!("{} & {}", after(3, 2), file(0, DIRECT_A))
        ),
        "U+FEFF 付き true が true として配置へ効いていない: {:?}",
        codes(&d)
    );
}

/// `name: ${{ steps.<ID>.outputs.<name> }}` のとき、候補名は実際の output 値である。展開された
/// 入力は `core.getInput` が既定で除くので、候補名も公式の文字集合で正規化する
/// （compiler の候補収集。Codex 4 ラウンド目の指摘1の後半）。
#[test]
fn a_dynamic_upload_name_candidate_is_trimmed_with_the_official_character_set() {
    for (label, escaped, wanted) in [
        // U+FEFF は公式が落とすので part-a になる（Rust の trim は残して別名にしていた）。
        ("U+FEFF", "\\ufeffpart-a", "part-a"),
        // U+0085 は公式でも残るため、この表記は別名のまま。
        ("U+0085", "\\u0085part-a", "\u{0085}part-a"),
    ] {
        let f = Fixture::new();
        // YAML の double-quoted scalar で \\u escape を解いてから shell literal へ渡す
        // （生 U+0085 は YAML が改行へ正規化して意味が消える）。
        let yaml = format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - id: gen\n        run: |\n          mkdir -p src && echo \"a-pr\" > src/a.js\n      - id: emit\n        run: \"echo 'name={escaped}' >> \\\"$GITHUB_OUTPUT\\\"\"\n      - uses: {UPLOAD}\n        with:\n          name: ${{{{ steps.emit.outputs.name }}}}\n          path: src/a.js\n"
        );
        let c = compile(&f, &yaml);
        assert!(
            codes(&c)
                .iter()
                .any(|code| code == "artifact-upload-selector-domain"),
            "{label}: step output 由来の名前候補として診断が残っていない: {:?}",
            codes(&c)
        );
        let names: Vec<String> = c
            .manifest
            .objects
            .iter()
            .filter(|object| !object.cache)
            .map(|object| object.name.clone())
            .collect();
        assert_eq!(
            names,
            vec![wanted.to_owned()],
            "{label}: 候補名の前後除去が公式と違う"
        );
    }
}

/// 名前の式が単独の step output 参照でなく、公式の前后除去後も文字が残る形（先頭に U+0085 を付けた
/// `"\u0085${{ steps.emit.outputs.name }}"`）は、`core.getInput` の既定 trim が U+0085 を落とさないため
/// 単独参照にならない。公式は展開値と前後の文字列を結んだ `\u0085part-a` を保存するので、`part-a` と
/// して登録すると同名か別名かが逆になり、`overwrite: true` の対象が広がって旧 ID が復元できなくなる
/// （Codex 5 ラウンド目の指摘1）。モデルは式の結果と文字列を結ぶ建模をしないので、名前を捏造せず
/// 呼出し全体を未対応にする。U+FEFF は公式が落とすので `name: ${{ … }}` と同じ単独参照として解ける。
#[test]
fn an_upload_name_expression_with_leftover_text_keeps_the_call_unsupported() {
    for (label, escaped, resolves) in [("U+0085", "\\u0085", false), ("U+FEFF", "\\ufeff", true)] {
        let f = Fixture::new();
        // YAML の double-quoted scalar で \\u escape を解いてから式を並べる
        // （生 U+0085 は YAML が改行へ正規化して意味が消える）。
        let yaml = format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - id: gen\n        run: |\n          mkdir -p src && echo \"a-pr\" > src/a.js\n      - id: emit\n        run: \"echo 'name=part-a' >> \\\"$GITHUB_OUTPUT\\\"\"\n      - uses: {UPLOAD}\n        with:\n          name: \"{escaped}${{{{ steps.emit.outputs.name }}}}\"\n          path: src/a.js\n"
        );
        let c = compile(&f, &yaml);
        assert_eq!(
            codes(&c)
                .iter()
                .any(|code| code == "artifact-name-expression-unresolved"),
            !resolves,
            "{label}: 公式の前后除去後も文字が残る名前の式の扱いが期待と違う: {:?}",
            codes(&c)
        );
        assert_eq!(
            unsupported(&c)
                .iter()
                .any(|action| action.starts_with("actions/upload-artifact")),
            !resolves,
            "{label}: 呼出し全体が未対応になっていない: {:?}",
            unsupported(&c)
        );
        let names: Vec<String> = c
            .manifest
            .objects
            .iter()
            .filter(|object| !object.cache)
            .map(|object| object.name.clone())
            .collect();
        assert_eq!(
            names,
            if resolves {
                vec!["part-a".to_owned()]
            } else {
                vec![]
            },
            "{label}: 単独参照として解けたか否かで保存名が変わっていない"
        );
    }
}

/// `digest-mismatch` と `if-no-files-found` も `core.getInput` が読むので、公式の文字集合で前后を
/// 除く（pinned upload-artifact `src/upload/input-helper.ts` L15、download-artifact v8.0.2
/// `src/download-artifact.ts` L20-34）。Rust の `trim` だけだと `" error "` を不正値として未対応に
/// していた（Codex 5 ラウンド目の指摘2）。
///
/// 除去後に空になったときの既定値は、入力によって公式の経路が違う（Codex 6 ラウンド目の指摘2）:
///   - `digest-mismatch` は `core.getInput(…) || DigestMismatchBehavior.Error`（v8.0.2 の L31-32）で
///     空文字ならその場で `error` になる。よって `"\ufeff"` は既定の error として受理される。
///   - `if-no-files-found` は `NoFileOptions[ifNoFilesFound]` を引くだけで、既定値の補完は runner が
///     **未指定のときだけ** action.yml の `warn` で行う。明示した指定が前后除去後に空になると
///     `NoFileOptions['']` が undefined で `setFailed`（終了コード1）。pinned dist を node で実行した
///     実測（`official-oracle.json` 相当）でも `""` と `"\ufeff"` は exit 1、`" error "` は exit 0。
///     モデルは「Artifact は保存されたが step は失敗」を分離していないので、呼出しを未対応にする。
///     U+0085 は公式も落とさないので `"\u0085error"` は読めない値のまま（node 実測 exit 1）。
#[test]
fn a_policy_valued_action_input_is_trimmed_with_the_official_character_set() {
    // download 側: digest-mismatch の既定は error（閉じた IDs 参照を併記したまま測る）。
    for (label, value, accepted) in [
        ("通常空白", " error ", true),
        ("U+FEFFのみ", "\\ufeff", true),
        ("U+0085付き", "\\u0085error", false),
        ("読めない表記", "yes", false),
    ] {
        let f = Fixture::new();
        let mut with = ids(&id_of("put0"));
        with.push_str(&format!("          digest-mismatch: \"{value}\"\n"));
        let c = compile(&f, &workflow(&with, READ_A_B));
        assert_eq!(
            downloads(&c).len(),
            usize::from(accepted),
            "{label}: digest-mismatch の読み方が公式と違う: {:?}",
            downloads(&c)
        );
        assert_eq!(
            codes(&c)
                .iter()
                .any(|code| code == "artifact-digest-policy"),
            !accepted,
            "{label}: 読めない値の診断の有無が期待と違う: {:?}",
            codes(&c)
        );
    }
    // upload 側: 未指定は runner の既定 warn で読む。明示した指定が前后除去後に空になる表記と
    // 読めない表記は、公式が同じ setFailed 経路（終了コード1）なので呼出しを未対応にする。
    for (label, value, accepted) in [
        ("未指定", None, true),
        ("通常空白", Some(" error "), true),
        ("空文字", Some(""), false),
        ("U+FEFFのみ", Some("\\ufeff"), false),
        ("U+0085付き", Some("\\u0085error"), false),
        ("読めない表記", Some("yes"), false),
    ] {
        let f = Fixture::new();
        let yaml = workflow_with(
            "push",
            &[put("part-a", "src/a.js", A_BODY)],
            &ids(&id_of("put0")),
            READ_A_B,
        );
        let yaml = match value {
            Some(value) => yaml.replace(
                "          path: src/a.js\n",
                &format!("          path: src/a.js\n          if-no-files-found: \"{value}\"\n"),
            ),
            None => yaml,
        };
        let c = compile(&f, &yaml);
        assert_eq!(
            messages(&c, "action-input-value")
                .iter()
                .any(|m| m.contains("if-no-files-found")),
            !accepted,
            "{label}: if-no-files-found の前后除去と空文字の扱いが公式と違う: {:?}",
            codes(&c)
        );
        assert_eq!(
            unsupported(&c)
                .iter()
                .any(|action| action.starts_with("actions/upload-artifact")),
            !accepted,
            "{label}: setFailed する指定で呼出しが未対応になっていない: {:?}",
            unsupported(&c)
        );
        // 公式は失敗しても Upload 自体は完了させ artifact-id 出力を設定する。モデルは未対応側で
        // 物件を作らないので、受理時だけ part-a が登録される。
        let names: Vec<String> = c
            .manifest
            .objects
            .iter()
            .filter(|object| !object.cache)
            .map(|object| object.name.clone())
            .collect();
        assert_eq!(
            names,
            if accepted {
                vec!["part-a".to_owned()]
            } else {
                vec![]
            },
            "{label}: 受理可否と登録される保存名が食い違っている"
        );
    }
    // 対照: 前後に文字列（非空白）が付く指定は公式も読めない値なので、従来どおり診断が残る。
    let f = Fixture::new();
    let mut with = ids(&id_of("put0"));
    with.push_str("          digest-mismatch: \"xerror\"\n");
    let c = compile(&f, &workflow(&with, READ_A_B));
    assert!(
        codes(&c)
            .iter()
            .any(|code| code == "artifact-digest-policy"),
        "読み違える値が診断なしで通った: {:?}",
        codes(&c)
    );
}

/// 名前の式が `steps` を参照する形で、単独の閉じた参照以外（括弧・`format(...)` 経由・context 名の
/// 大文字表記・前后の文字列との連結）は、公式は式を展開して前后の文字列と結んだ名前で保存する。
/// 例: `name: "Raw${{ (steps.emit.outputs.name) }}"` の公式の保存名は `Rawpart-a`（runner の
/// ExpressionParser は context 名を大小文字無視で扱い、括弧と関数呼び出しを解釈する）。
/// モデルが展開されない原文を登録すると、公式では `Rawpart-a` と同名になって消えるはずの旧物件が
/// 残る／復元できるため、`expr.starts_with("steps.")` だけの照合では足りない（Codex 6 ラウンド目の指摘1）。
/// 呼び出し全体を未対応にし、公式が作らない名前を登録しない。
#[test]
fn a_name_expression_that_reaches_steps_by_other_syntax_keeps_the_call_unsupported() {
    // (説明, YAML の name 指定, 単独の閉じた参照として解けるか)
    for (label, supplied, resolves) in [
        ("単独参照", "${{ steps.emit.outputs.name }}", true),
        ("U+0085付き", "\\u0085${{ steps.emit.outputs.name }}", false),
        ("括弧付き連結", "Raw${{ (steps.emit.outputs.name) }}", false),
        (
            "format経由",
            "Raw${{ format('{0}', steps.emit.outputs.name) }}",
            false,
        ),
        ("大文字STEPS", "Raw${{ STEPS.emit.outputs.name }}", false),
        ("単独の括弧", "${{ (steps.emit.outputs.name) }}", false),
        (
            "bracket表記",
            "Raw${{ steps['emit']['outputs']['name'] }}",
            false,
        ),
        // 裸の `steps`（object は falsy でないので `&&` の右辺が返る）と、括弧のあとのプロパティ参照。
        ("裸のsteps連結", "Raw${{ steps && 'part-a' }}", false),
        (
            "括弧後のプロパティ参照",
            "Raw${{ (steps).emit.outputs.name }}",
            false,
        ),
        // runner の字句規則は `char.IsWhiteSpace` なので U+00A0 も縦タブもトークンの区切りになる
        // （ASCII 空白4文字だけを飛ばす実装では these を見逃していた）。
        (
            "U+00A0付きsteps",
            "Raw${{ steps\\u00a0.emit.outputs.name }}",
            false,
        ),
        (
            "縦タブ付きsteps",
            "Raw${{ steps\\u000b.emit.outputs.name }}",
            false,
        ),
        // 区切りの判定は runner より広く取っている。U+3000（全角スペース）・U+2028（行区切り）・
        // U+202F（NO-BREAK SPACE）・U+00A0・縦タブは .NET の `Char.IsWhiteSpace` に含まれるので、
        // runner もこれらをトークンの区切りとする（＝公式も `steps` を named value として引く）。
        (
            "全角スペース付きsteps",
            "Raw${{ steps\\u3000.emit.outputs.name }}",
            false,
        ),
        (
            "行区切り付きsteps",
            "Raw${{ steps\\u2028.emit.outputs.name }}",
            false,
        ),
        (
            "U+202F付きsteps",
            "Raw${{ steps\\u202f.emit.outputs.name }}",
            false,
        ),
        (
            "ſteps (U+017F)",
            "Raw${{ \\u017fteps.emit.outputs.name }}",
            false,
        ),
        // `1-steps` のように直前が演算子ではない記号のものは runner では字句解析の失敗になる
        // （`-` はトークンでも区切りでもない）。いずれにせよ解決できる式ではないので、名前を登録せず
        // 未対応へ寄せる（`mysteps` のような識別子の続きは区切りではないので対象外）。
        (
            "符号付きsteps",
            "Raw${{ 1-steps.emit.outputs.name }}",
            false,
        ),
        (
            "ſTEPS混在",
            "Raw${{ \\u017fTEPS['emit']['outputs']['name'] }}",
            false,
        ), // `steps` という語に触及るが steps context 参照ではない表記。公式は式として解決する（あるいは
        // 別の値に解決する）ので、これは**過小評価側の意図的な未対応**として固定する
        // （8回目レビューの指摘2。`build-steps` は `IsLegalKeyword` を通る合法な識別子で、
        // `github.event. steps` の `steps` はプロパティ名）。
        (
            "識別子の一部 build-steps",
            "Raw${{ needs.build-steps.outputs.name }}",
            false,
        ),
        (
            "プロパティ名の steps",
            "Raw${{ github.event. steps }}",
            false,
        ),
        // U+001C は .NET の `Char.IsWhiteSpace` に**含まれない**ので、runner では語の一部として読まれ
        // `IsLegalKeyword` を通らず式全体が失敗する。`ſTEPS`（U+017F）も ASCII でない識別子として
        // 拒否される（`ExpressionUtility.cs` L136-172）。これらを未対応へ寄せるのはこちらの独自方針で、
        // 公式が解決する参照を建模しているのではない（8回目レビューの指摘3）。
        (
            "情報区切り付きsteps",
            "Raw${{ steps\\u001c.emit.outputs.name }}",
            false,
        ),
        // U+212A（K に畳む）と全角 ｓ（U+FF33 に畳む）は OrdinalIgnoreCase でも `steps` にならない上、
        // ASCII でない語は `IsLegalKeyword` を通らないので式全体が失敗する（`ExpressionUtility.cs`
        // L136-172）。よって検出側（呼出し未対応）で固定する。
        (
            "別文字 U+212A",
            "Raw${{ \\u212aTEPS.emit.outputs.name }}",
            false,
        ),
        (
            "全角steps",
            "Raw${{ \\uff53teps.emit.outputs.name }}",
            false,
        ),
    ] {
        let f = Fixture::new();
        let yaml = "on: push\n\
             jobs:\n  \
             build:\n    \
             runs-on: ubuntu-latest\n    \
             steps:\n      \
             - id: gen\n        \
             run: |\n          \
             mkdir -p src && echo \"a-pr\" > src/a.js\n      \
             - id: emit\n        \
             run: \"echo 'name=part-a' >> \\\"$GITHUB_OUTPUT\\\"\"\n      \
             - uses: __UPLOAD__\n        \
             with:\n          \
             name: \"__NAME__\"\n          \
             path: src/a.js\n"
            .replace("__UPLOAD__", UPLOAD)
            .replace("__NAME__", supplied);
        let c = compile(&f, &yaml);
        // 検出は2経路ある: (1) `steps` を独立トークンとして拾う名前の検査（`artifact-name-expression-unresolved`）、
        // (2) runner の字句規則で語れない式を拾う検査（`action-expression-unverifiable`。`.` の後が数値、
        // 非 ASCII の語、単独の `=` など）。いずれも呼出し全体を未対応にするので、検出側はどちらか片方が出て
        // いれば足りる（`ſteps`・`ſTEPS混在`・`情報区切り付きsteps` は (2) 側で弾ける: `ReadKeywordToken` が
        // `IsLegalKeyword` を通らない語を `TokenKind.Unexpected` にする。LexicalAnalyzer.cs L142-204）。
        let flagged = codes(&c).iter().any(|code| {
            code == "artifact-name-expression-unresolved"
                || code == "action-expression-unverifiable"
        });
        assert_eq!(
            flagged,
            !resolves,
            "{label}: steps 参照の検出が公式の展開形式と合わない: {:?}",
            codes(&c)
        );
        assert_eq!(
            unsupported(&c)
                .iter()
                .any(|action| action.starts_with("actions/upload-artifact")),
            !resolves,
            "{label}: 呼出し全体が未対応になっていない: {:?}",
            unsupported(&c)
        );
        let names: Vec<String> = c
            .manifest
            .objects
            .iter()
            .filter(|object| !object.cache)
            .map(|object| object.name.clone())
            .collect();
        assert_eq!(
            names,
            if resolves {
                vec!["part-a".to_owned()]
            } else {
                vec![]
            },
            "{label}: 解けない式付きの原文が保存名に登録されている: {:?}",
            names
        );
    }
    // 対照: `steps` を参照せず、runner の字句規則でも語れる式では診断を出さない（`matrix.*` は候補解決、
    // `needs.*` は needs 経由の残件、`mysteps` は別トークン、single quote の literal 内は参照ではない）。
    // **`1-steps` は対照にしない**（直前が `-` なのでこちらの境界では区切り＝検出側。runner は `1-steps` を
    // 数値トークンの読取で `ParseNumber` が NaN になり式ごと失敗させる。LexicalAnalyzer.cs L118-140）。
    // `needs.build-steps.…` と `github.event. steps` も公式は解決するが、意図した過小評価側として上の検出側に
    // 置いた。非 ASCII の語（`ſteps`・全角ｓ始まり）も検出側へ移した（ runner は `IsLegalKeyword` で拒否し、
    // OrdinalIgnoreCase に到達しないので `steps` にもならない）。
    for (label, supplied) in [
        ("matrixのみ", "Raw${{ matrix.target }}"),
        ("needs経由", "Raw${{ needs.build.outputs.name }}"),
        ("needs経由の括弧", "Raw${{ (needs.build.outputs.name) }}"),
        // `mysteps` はこの対照群から外した（12回目以降の残件B）。`steps` 参照ではないというだけなら
        // 検出側ではないが、`mysteps` は `jobs.<job_id>.steps.with` の語彙に無い named value で、
        // runner は構文木生成時に `UnrecognizedNamedValue` にする。→ `an_unregistered_context_name_keeps_the_call_unsupported`
        ("literal内の steps", "${{ format('steps.a', 1) }}"),
        // 数値 literal と比較演算子は runner も受理する（`.` を含めて読むのは数値トークンのときだけ）
        ("数値と比較", "Raw${{ matrix.count > 1.5 }}"),
        ("角括弧の索引", "Raw${{ matrix['target'] }}"),
    ] {
        let f = Fixture::new();
        let yaml = "on: push\n\
             jobs:\n  \
             build:\n    \
             runs-on: ubuntu-latest\n    \
             steps:\n      \
             - id: gen\n        \
             run: |\n          \
             mkdir -p src && echo \"a-pr\" > src/a.js\n      \
             - uses: __UPLOAD__\n        \
             with:\n          \
             name: \"__NAME__\"\n          \
             path: src/a.js\n"
            .replace("__UPLOAD__", UPLOAD)
            .replace("__NAME__", supplied);
        let c = compile(&f, &yaml);
        assert!(
            !codes(&c)
                .iter()
                .any(|code| code == "artifact-name-expression-unresolved"),
            "{label}: steps 参照を含まない名前に誤った診断が出た: {:?}",
            codes(&c)
        );
        // 対照は字句検査にもかからず、呼出しは未対応にならない（受理経路が生きていることの確認）
        assert!(
            !codes(&c)
                .iter()
                .any(|code| code == "action-expression-unverifiable"),
            "{label}: runner の字句規則で語れる式を弾いた: {:?}",
            codes(&c)
        );
        assert!(
            !unsupported(&c)
                .iter()
                .any(|action| action.starts_with("actions/upload-artifact")),
            "{label}: 対照の呼出しが未対応になっている: {:?}",
            unsupported(&c)
        );
    }
}

#[test]
fn v4_collection_keeps_the_artifact_directory_even_for_one_match() {
    let f = Fixture::new();
    let both = workflow("          pattern: part-*\n          path: out\n", READ_A_B)
        .replace(DOWNLOAD, V4_PINNED);
    let compiled = compile(&f, &both);
    assert_eq!(downloads(&compiled)[0]["nested_single"], true);
    let one = workflow_with(
        "push",
        &[put("part-a", "src/a.js", A_BODY)],
        &pattern("part-*"),
        "          cat out/a.js out/part-a/a.js 2>/dev/null || true\n",
    );
    for (reference, nested) in [
        (V4_PINNED, true),
        ("actions/download-artifact@v4.1.8", true),
        ("actions/download-artifact@v5", false),
        ("actions/download-artifact@v7", false),
    ] {
        let f = Fixture::new();
        let c = compile(&f, &one.replace(DOWNLOAD, reference));
        for (label, path, want) in [
            ("named.smv", OUT_A, nested),
            ("direct.smv", DIRECT_A, !nested),
        ] {
            assert_eq!(
                reachable(
                    &c.smv,
                    &f,
                    label,
                    &format!("{} & {}", after(1, 2), file(0, path))
                ),
                want,
                "{reference}: {path}"
            );
        }
    }
}

#[test]
fn generated_id_selector_normalization_and_use_flags() {
    let f = Fixture::new();
    for space in ["", " ", "\u{feff}", "\u{00a0}", "\u{3000}"] {
        for index in 0..3 {
            for count in 1..=3 {
                let id = format!("put{index}");
                let refs = (0..count)
                    .map(|i| {
                        let token = if i % 2 == 0 {
                            id.to_ascii_uppercase()
                        } else {
                            id.clone()
                        };
                        format!("{space}{}{space}", id_of(&token))
                    })
                    .collect::<Vec<_>>()
                    .join(",");
                let c = compile(&f, &workflow(&ids(&refs), READ_ALL));
                let dl = downloads(&c);
                assert_eq!(dl.len(), 1, "{refs}");
                let spec = &dl[0]["collection"];
                assert_eq!(spec["kind"], "Ids");
                assert_eq!(spec["single_token"], count == 1);
                assert_eq!(spec["steps"], serde_json::json!([id]), "{refs}");
                assert!(!c.manifest.use_sites.is_empty());
                for site in &c.manifest.use_sites {
                    for sym in [&site.symbol, &site.privileged_symbol] {
                        let v = &c.manifest.variables[sym];
                        assert_eq!(v.initial.as_deref(), Some("FALSE"));
                        assert!(c.smv.contains(&format!("next({sym}) :=")));
                    }
                }
            }
        }
    }
}

#[test]
fn generated_boundary_whitespace_is_shared_by_ids_names_paths_and_policy() {
    let f = Fixture::new();
    let letters = [
        0x09, 0x20, 0xa0, 0x1680, 0x2003, 0x2028, 0x2029, 0x202f, 0x205f, 0x3000, 0xfeff, 0x85,
    ];
    for scalar in letters {
        let space = format!("\\u{scalar:04x}");
        let trim = scalar != 0x85;
        let padded = |v: &str| format!("\"{space}{v}{space}\"");
        let with = format!(
            "          artifact-ids: {}\n          path: out\n          digest-mismatch: {}\n",
            padded(&id_of("put0")),
            padded("warn")
        );
        let yaml = workflow(&with, READ_A_B)
            .replace("name: \"part-a\"", &format!("name: {}", padded("part-a")))
            .replace("path: src/a.js", &format!("path: {}", padded("src/a.js")));
        let c = compile(&f, &yaml);
        assert_eq!(downloads(&c).len(), usize::from(trim), "{space}");
        if trim {
            let o = &c.manifest.objects[0];
            assert_eq!(o.name, "part-a");
            assert_eq!(o.patterns, ["/workspace/src/a.js"]);
        } else {
            assert!(codes(&c).iter().any(|x| x == "artifact-digest-policy"));
        }
    }
}
