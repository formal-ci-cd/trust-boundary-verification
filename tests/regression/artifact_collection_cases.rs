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
use super::Fixture;
use std::fs;
use workflow_smv::{compiler, ir::Restrictions, parser, smv::atom, verification};

/// 保存側は EB-PATTERN-01 と同じ固定 SHA の v7.0.2。
const UPLOAD: &str = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9";
/// 対象: v8.0.2 の固定 SHA。`artifact-collection` 機能はこの参照と、同じ SHA を指す登録参照だけが持つ。
const DOWNLOAD: &str = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333";
/// 旧版の対照: 登録済みv4.3.0の固定SHA。機能指定を持たないので候補集合を受理しない。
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
const DIRECT_ONE: &str = "/workspace/out/one.js";
/// 検証する配置の file を読む後続 step。読んでいない path は file 状態そのものを作らないため、
/// 否定対照に使う path もここで読む。
const READ_A_B: &str =
    "          cat out/a.js out/part-a/a.js out/b.js out/part-b/b.js 2>/dev/null || true\n";
const READ_ALL: &str = "          cat out/a.js out/part-a/a.js out/b.js out/part-b/b.js 2>/dev/null || true\n          cat out/one.js out/only-one/one.js 2>/dev/null || true\n";
const READ_ONLY_ONE: &str =
    "          cat out/one.js out/only-one/one.js out/a.js out/part-a/a.js 2>/dev/null || true\n";

/// 保存する Artifact（name, workspace 相対 path, 内容）。
struct Put(&'static str, &'static str, &'static str);

/// 既定の3件（`part-a`・`part-b`・`only-one`）。
fn puts() -> Vec<Put> {
    vec![
        Put("part-a", "src/a.js", A_BODY),
        Put("part-b", "src/b.js", B_BODY),
        Put("only-one", "src/one.js", ONE_BODY),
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
    for Put(name, path, body) in puts {
        // `echo` が LF を付けるので、YAML へ埋める literal は末尾 LF を除く
        // （閉じ quote が別行になると YAML も Shell 契約も壊れる）。期待内容は `a-pr` + LF のまま。
        let line = body.strip_suffix('\n').unwrap_or(body);
        assert!(
            path.starts_with("src/"),
            "このfixtureの生成先はsrc配下に固定します"
        );
        commands.push(format!(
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
        uploads.push_str(&format!(
            "      - uses: {UPLOAD}\n        with:\n          name: {quoted}\n          path: {path}\n"
        ));
    }
    // 生成は既存の限定した && 契約だけを使い、未対応Shell由来の推測を検査へ混ぜない。
    let created = format!("          {}\n", commands.join(" && "));
    format!(
        "on: {events}\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n{created}{uploads}      - uses: {DOWNLOAD}\n        with:\n{download}      - run: |\n{read}"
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
            &[Put("part-a", "src/a.js", A_BODY)],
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
            Put("[build]", "src/flag.txt", "flagged\n"),
            Put("b", "src/one.txt", "single\n"),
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
        (
            "merge",
            "          pattern: part-*\n          merge-multiple: true\n          path: out\n"
                .to_owned(),
            "artifact-collection-merge",
        ),
        // 旧版の name 省略・pattern は版ごとの公式差を確認するまで未対応のままとする。
        (
            "old-version",
            "          pattern: part-*\n          path: out\n".to_owned(),
            "artifact-download-all",
        ),
    ];
    for (label, with, code) in cases {
        let f = Fixture::new();
        let yaml = workflow(&with, READ_A_B);
        let yaml = if label == "old-version" {
            // v8 以外の参照では機能指定が効かない（固定 SHA の根拠に結びつけた）。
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
            Put("bundle", "src/a.js", A_BODY),
            Put("bundle", "src/b.js", B_BODY),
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
