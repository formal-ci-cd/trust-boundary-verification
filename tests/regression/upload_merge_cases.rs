//! `actions/upload-artifact/merge`（v7.0.2 の merge サブAction）の回帰検査。
//!
//! 根拠は固定 SHA `cf430e030ddbb5b0abf93d22962f4752f3646cd9` の公式
//! `src/merge/merge-artifacts.ts`・`src/merge/input-helper.ts`・`src/shared/search.ts` の読解で
//! 確定した期待結果（期待表: `outputs/stage3-overnight-88201e3/cases/d-upload-merge.json`）。
//! D9（合成先が元名と一致する行）と D15/D16 はレビュー指摘を受けて
//! `outputs/stage3-overnight-88201e3-fix1/cases/d-upload-merge-fix1.json` で訂正した。旧表は
//! 変更せず置き、訂正理由と公式根拠は新表側だけに書く。
//! EB 原本は使わず inline YAML のみを扱う。実 workflow・実 Shell は実行せず、生成モデルの
//! 診断・map 構造・NuSMV 到達性だけを見る。
//!
//! 対照群（期待表の行 ID 対応）:
//! - `merge_places_every_candidate_directly_under_the_download_path`（D3/D5: separate-directories: false は候補を tmpDir 直下へ展開し、再保存後の entry もそのまま）
//! - `separate_directories_nests_each_candidate_under_its_artifact_name`（D4: true は `<artifact名>/<member>`）
//! - `a_merge_step_with_no_matching_artifact_fails_the_step`（D2: 0件は throw → step 失敗。download-artifact の0件成功と逆）
//! - `candidates_that_share_a_member_name_keep_the_merged_artifact_unmodelled`（D3: 重なる候補は診断だけ。勝者を作らない）
//! - `an_opaque_producer_blocks_the_placement`（D3: 内容を列挙できない候補は「重ならない」を証明できない）
//! - `delete_merged_removes_the_source_artifacts`（D7/D8: 再保存後に name 単位で削除）
//! - `merging_into_an_existing_artifact_name_fails_the_upsert`（D9 訂正: 合成先が既存名と一致すると
//!   upsert が既存同名で失敗し、合成物も削除も生まれない）
//! - `a_hidden_only_merge_has_nothing_to_upload_and_fails`／
//!   `a_hidden_only_merge_with_include_hidden_files_succeeds`（D15: 候補は1件でも再保存対象 file が
//!   0 件なら FilesNotFoundError。hidden true の対照は成功）
//! - `a_mixed_candidate_set_re_saves_only_the_visible_members`（D15 境界: 隠し member だけ落ちても
//!   可視 member が1件以上あれば再保存は成功する）
//! - `candidates_under_a_directory_and_a_file_name_collide`／
//!   `sibling_names_sharing_a_prefix_are_not_a_collision`（D16: `a` と `a/b.txt` は衝突、
//!   `a` と `ab/b.txt` は衝突でない）
//! - `a_hidden_member_reaches_the_merged_artifact_only_with_include_hidden_files`（D12）
//! - `the_merged_artifact_keeps_the_untrusted_origin_of_its_candidates`（D6: 名前が変わっても由来は消えない）
//! - `the_artifact_id_output_of_a_merge_selects_the_merged_artifact`（D11）
//! - `invalid_booleans_keep_the_merge_unsupported`／`unmodelled_inputs_keep_their_diagnostics`（D13）
//! - `a_merge_without_a_path_input_is_not_reported_as_a_path_failure`（D14: 合成は workspace の path を取らない）
//! - `an_unregistered_merge_reference_stays_unsupported`（範囲外: 未確認の版は効果を発生させない）
use super::Fixture;
use std::fs;
use workflow_smv::{compiler, ir::Restrictions, parser, smv::atom, verification};

/// 保存側: EB-MERGE-01 と同じ固定 SHA の v7.0.2。
const UPLOAD: &str = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9";
/// 対象: 同じ SHA の merge サブAction（`merge/action.yml` を参照する公式のサブAction）。
const MERGE: &str = "actions/upload-artifact/merge@cf430e030ddbb5b0abf93d22962f4752f3646cd9";
/// 合成物を取り出す download-artifact v8.0.2。
const DOWNLOAD: &str = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333";
/// 未登録参照の対照: merge サブAction のこの版は原本を確認していない。
const MERGE_UNREGISTERED: &str = "actions/upload-artifact/merge@v6";

const X_BODY: &str = "pr-x";
const Y_BODY: &str = "pr-y";

/// merge-multiple と違い、separate-directories: false の既定は候補の member 名をそのまま使う
/// （`merge-artifacts.ts` L43-49、`search.ts` L154-157 が root を tmpDir にする）。
const OUT_X: &str = "/workspace/out/x.js";
const OUT_Y: &str = "/workspace/out/y.js";
/// separate-directories: true のときだけ成立する名前別 dir 配置。
const NEST_X: &str = "/workspace/out/part-x/x.js";
const NEST_Y: &str = "/workspace/out/part-y/y.js";
/// 削除後の元 Artifact を名前で取得したときの復元先（D10）。
const ORIG_X: &str = "/workspace/orig/x.js";
/// 検査する配置の file を読む後続 step。名指ししていない path は file 状態を作らないので、
/// 否定対照に使う path もここで読む。
const READ_ALL: &str =
    "          cat out/x.js out/y.js out/part-x/x.js out/part-y/y.js 2>/dev/null || true\n";
const READ_ORIG: &str = "          cat orig/x.js 2>/dev/null || true\n";
/// ON-2 の対照で使う dot file の保存・取得。候補側は include-hidden-files: true で保存する。
const SECRET_BODY: &str = "secret";
const OUT_SECRET: &str = "/workspace/out/.secret";
const READ_HIDDEN: &str = "          cat out/.secret 2>/dev/null || true\n";
/// F1-2 の対照で使う可視 member。`src/visible.txt` を作る場合と作らない場合を同じ形で行う。
const VISIBLE_BODY: &str = "visible";
const OUT_VISIBLE: &str = "/workspace/out/visible.txt";
const READ_VISIBLE: &str =
    "          cat src/visible.txt out/visible.txt out/.secret 2>/dev/null || true\n";
/// ON-3 の対照で使う `a`（file）と `a/b.txt`（dir 配下）の配置。
const A_BODY: &str = "a";
const B_BODY: &str = "b";
const OUT_A: &str = "/workspace/out/a";
const OUT_A_B: &str = "/workspace/out/a/b.txt";
const OUT_AB_B: &str = "/workspace/out/ab/b.txt";
const READ_DIR: &str = "          cat out/a out/a/b.txt out/ab/b.txt 2>/dev/null || true\n";

/// 保存する Artifact（name, 生成 path, 内容, `include-hidden-files`, upload の path 指定）。
struct Put(
    &'static str,
    &'static str,
    &'static str,
    bool,
    Option<&'static str>,
);

/// 既定は生成 path をそのまま upload path にする。
fn put(name: &'static str, path: &'static str, body: &'static str, hidden: bool) -> Put {
    Put(name, path, body, hidden, None)
}

/// 生成 path と upload path を分ける。glob で dir 配下を渡すと member 名がその dir からの
/// 相対パスになり（`search.ts` が単一 file の root を親 dir にする規則）、跨ぎの衝突を作る
/// 検査に使える。
fn put_globbed(
    name: &'static str,
    create: &'static str,
    glob: &'static str,
    body: &'static str,
) -> Put {
    Put(name, create, body, false, Some(glob))
}

/// 既定2件（`part-x`・`part-y`）。内容は PR の YAML 内 literal（PR 由来の未信頼性を立てる）。
fn puts() -> Vec<Put> {
    vec![
        put("part-x", "src/x.js", X_BODY, false),
        put("part-y", "src/y.js", Y_BODY, false),
    ]
}

/// `merge/action.yml` の `name`・`pattern` を引数から作る（既定値も公式と同じ）。
fn merge_with(name: &str, pattern: &str, extra: &str) -> String {
    format!("          name: {name}\n          pattern: {pattern}\n{extra}")
}

/// 生成 step → 保存 step 群 → merge step → `extra_steps` → 読み step。
/// step 番号は 0 = 生成、1..=puts.len() = 保存、puts.len()+1 = merge。
fn workflow(puts: &[Put], merge_body: &str, extra_steps: &str, read: &str) -> String {
    // `&&` 連鎖は公式契約で最大4要素（`shell.rs` の split_top_level_and）なので、親 dir は
    // 実際に必要な分だけ立てる。要素が溢れたら step index がずれる前にここで止める。
    let mut mkdirs = Vec::new();
    let mut uploads = String::new();
    let mut echos = Vec::new();
    for Put(name, path, body, hidden, upload_path) in puts {
        assert!(
            path.starts_with("src") && upload_path.unwrap_or(path).starts_with("src"),
            "このfixtureの生成先と upload path は src 配下に固定します"
        );
        // 親を持つ path（`src/a/b.txt`）は先に `mkdir -p <親>` を立てる。`mkdir -p <単一語>` は
        // file 状態を作らない限定形のままなので、unknown_region 化して検査に混まない。
        let parent = path.rsplit_once('/').map_or("src", |(dir, _)| dir);
        let dir = format!("mkdir -p {parent}");
        if !mkdirs.contains(&dir) {
            mkdirs.push(dir);
        }
        echos.push(format!(
            "echo {} > {path}",
            serde_json::to_string(body).unwrap()
        ));
        let selected = upload_path.unwrap_or(path);
        uploads.push_str(&format!(
            "      - uses: {UPLOAD}\n        with:\n          name: {name}\n          path: {selected}\n"
        ));
        if *hidden {
            uploads.push_str("          include-hidden-files: 'true'\n");
        }
    }
    let mut commands = mkdirs;
    commands.extend(echos);
    assert!(
        commands.len() <= 4,
        "生成 step の && 連鎖が公式契約の4要素を超えるため step index がずれる: {commands:?}"
    );
    // 生成は既存の限定した && 契約だけを使い、未対応Shell由来の推測を検査へ混ぜない。
    let created = format!("          {}\n", commands.join(" && "));
    format!(
        "on: pull_request\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - id: gen\n        run: |\n{created}{uploads}      - id: m\n        uses: {MERGE}\n        with:\n{merge_body}{extra_steps}      - id: readstep\n        run: |\n{read}"
    )
}

/// 合成物を取得する download step の `uses:` 本体。
fn download_name(name: &str, path: &str) -> String {
    format!(
        "      - uses: {DOWNLOAD}\n        with:\n          name: {name}\n          path: {path}\n"
    )
}

/// `artifact-ids` で merge step の出力を参照する取得 step。
fn download_ids(value: &str, path: &str) -> String {
    format!(
        "      - uses: {DOWNLOAD}\n        with:\n          artifact-ids: {}\n          path: {path}\n",
        serde_json::to_string(value).unwrap()
    )
}

/// 実行条件。操作の成否は固定し、read site の内容追跡と既定 write 権限を有効にする。
fn scenario(event: &str) -> Restrictions {
    let json = format!(
        r#"{{"operation_outcome": true,
          "repository_default_write": true,
          "runs": [{{"run": "run0", "event": "{event}", "base_branch": "main", "fork": false}}]}}"#
    );
    let mut restrictions: Restrictions =
        serde_json::from_str(&json).unwrap_or_else(|e| panic!("scenario不正 {json}: {e}"));
    restrictions.trace_uses = true;
    restrictions
}

fn compile(f: &Fixture, yaml: &str) -> compiler::Compiled {
    compile_with(f, yaml, scenario("pull_request"))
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

/// 合成 object（`merge` を持つ object）とその member 名。
fn merged_members(compiled: &compiler::Compiled) -> (Vec<String>, Vec<String>) {
    let ids: Vec<String> = compiled
        .manifest
        .objects
        .iter()
        .filter(|obj| serde_json::to_value(obj).unwrap()["merge"] != serde_json::Value::Null)
        .map(|obj| obj.id.clone())
        .collect();
    let members = compiled
        .manifest
        .members
        .iter()
        .filter(|member| ids.contains(&member.object))
        .map(|member| member.relative_path.clone())
        .collect();
    (ids, members)
}

/// job 0 の file 状態名。
fn file(path: &str) -> String {
    format!("file_j0_{}", atom(path))
}

/// 名前と作成 step で object を特定して SMV id を返す（同名 object を混同しないため）。
fn object_id(compiled: &compiler::Compiled, name: &str, step: usize) -> String {
    compiled
        .manifest
        .objects
        .iter()
        .find(|obj| obj.name == name && obj.step == Some(step))
        .unwrap_or_else(|| {
            panic!(
                "{name}（step {step}）という object が無い: {:?}",
                compiled
                    .manifest
                    .objects
                    .iter()
                    .map(|o| (&o.id, &o.name, o.step))
                    .collect::<Vec<_>>()
            )
        })
        .id
        .clone()
}

/// 制御位置: step index `step` の効果を適用済み（`pc_j0 = s{step+1}`）。
fn after(step: usize) -> String {
    format!("pc_j0 = s{}", step + 1)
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
fn merge_places_every_candidate_directly_under_the_download_path() {
    let f = Fixture::new();
    // 既定の separate-directories: false。tmpDir 直下展開なので entry 名は候補の member そのまま。
    let yaml = workflow(
        &puts(),
        &merge_with("merged", "part-*", ""),
        &download_name("merged", "out"),
        READ_ALL,
    );
    let compiled = compile(&f, &yaml);
    let (ids, members) = merged_members(&compiled);
    assert_eq!(ids.len(), 1, "合成 object は 1 件: {ids:?}");
    assert_eq!(members, vec!["x.js".to_owned(), "y.js".to_owned()]);
    // 合成物から取り出した配置: 候補の member 名がそのまま out/ 直下に来る。
    for (path, body) in [(OUT_X, X_BODY), (OUT_Y, Y_BODY)] {
        let n = file(path);
        assert!(
            reachable(
                &compiled.smv,
                &f,
                &format!("merged-direct-{}.smv", atom(path).trim_start_matches('v')),
                &format!(
                    "{} & {n} & {n}_content = {}",
                    after(4),
                    atom(&format!("{body}\n"))
                )
            ),
            "合成物の {path} が復元されない: {:?}",
            codes(&compiled)
        );
    }
    // false のときに名前別 dir は作らない（作るのは separate-directories: true だけ）。
    for path in [NEST_X, NEST_Y] {
        let n = file(path);
        assert!(
            !reachable(
                &compiled.smv,
                &f,
                &format!("merged-no-nest-{}.smv", atom(path).trim_start_matches('v')),
                &format!("{} & {n}", after(4))
            ),
            "separate-directories: false で {path} が復元される"
        );
    }
}

#[test]
fn separate_directories_nests_each_candidate_under_its_artifact_name() {
    let f = Fixture::new();
    let yaml = workflow(
        &puts(),
        &merge_with(
            "merged",
            "part-*",
            "          separate-directories: 'true'\n",
        ),
        &download_name("merged", "out"),
        READ_ALL,
    );
    let compiled = compile(&f, &yaml);
    let (_, members) = merged_members(&compiled);
    assert_eq!(
        members,
        vec!["part-x/x.js".to_owned(), "part-y/y.js".to_owned()]
    );
    for path in [NEST_X, NEST_Y] {
        let n = file(path);
        assert!(
            reachable(
                &compiled.smv,
                &f,
                &format!("merged-nested-{}.smv", atom(path).trim_start_matches('v')),
                &format!("{} & {n}", after(4))
            ),
            "separate-directories: true で {path} が復元されない: {:?}",
            codes(&compiled)
        );
    }
    for path in [OUT_X, OUT_Y] {
        let n = file(path);
        assert!(
            !reachable(
                &compiled.smv,
                &f,
                &format!(
                    "merged-not-direct-{}.smv",
                    atom(path).trim_start_matches('v')
                ),
                &format!("{} & {n}", after(4))
            ),
            "separate-directories: true で {path} が直下に復元される"
        );
    }
}

#[test]
fn a_merge_step_with_no_matching_artifact_fails_the_step() {
    let f = Fixture::new();
    let after_file = file("/workspace/after.txt");
    // download-artifact なら候補 0 件でも step は成功するが、merge は throw する。
    let yaml = workflow(
        &puts(),
        &merge_with("merged", "nightly-*", ""),
        "",
        "          echo done > after.txt\n          cat out/x.js 2>/dev/null || true\n",
    );
    let compiled = compile(&f, &yaml);
    let merge_step = puts().len() + 1;
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-zero-fails.smv",
            &format!("outcome_j0_s{merge_step} = {}", atom("failure"))
        ),
        "候補 0 件の merge が成功する（公式は throw）: {:?}",
        codes(&compiled)
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-zero-had-failure.smv",
            "had_failure_j0"
        ),
        "候補 0 件の merge が job の失敗履歴を作らない: {:?}",
        codes(&compiled)
    );
    // step 失敗の後、後続の通常 step は走らない（`after.txt` も out/ も作らない）。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "merge-zero-stops.smv",
            &format!("pc_j0 = done & {after_file}")
        ),
        "失敗した merge の後続 step が効果を出している"
    );
}

/// F1-2: 候補 Artifact に `.secret` だけを実在させ、`src/visible.txt` は後続 step の読みで
/// 追跡するが作らない。merge の既定 `include-hidden-files: false` で dot member が落ちると、
/// 残る member は宣言済みだが存在しない `visible.txt` だけになる。公式は実ファイル仕様が
/// 0 件なら FilesNotFoundError（`artifact631/ul.js` L42-48）なので、合成 object・artifact-id・
/// 保存後削除は発生しない。静的な member 宣言の非空（`placed.is_empty()`）で判定した旧実装は、
/// ここ合成成功と ID 発行を許していた。
#[test]
fn a_member_declared_by_a_candidate_but_absent_leaves_nothing_to_re_save() {
    let f = Fixture::new();
    // upload path を glob にして、実在する `.secret` と、読み step で追跡されるだけの
    // `src/visible.txt` を同じ候補の member 在庫に立てる。
    let absent = vec![Put(
        "part-x",
        "src/.secret",
        SECRET_BODY,
        true,
        Some("src/**"),
    )];
    let merge_step = absent.len() + 1;
    let download_step = merge_step + 1;
    let yaml = workflow(
        &absent,
        &merge_with("merged", "part-*", "          delete-merged: 'true'\n"),
        &download_ids("${{ steps.m.outputs.artifact-id }}", "out"),
        READ_VISIBLE,
    );
    let compiled = compile(&f, &yaml);
    let (ids, members) = merged_members(&compiled);
    assert_eq!(ids.len(), 1, "合成 object の宣言は1件: {ids:?}");
    assert_eq!(
        members,
        vec!["visible.txt".to_owned()],
        "宣言済み member が合成物の宣言に現れない: {members:?}"
    );
    // 宣言は非空なので 0 件診断（静的判定）は立たない。効くのは member の現在の存在だけ。
    assert!(
        !codes(&compiled).contains(&"artifact-collection-merge-no-files".to_owned()),
        "宣言済み member が残る組に静的な 0 件診断が立った: {:?}",
        codes(&compiled)
    );
    assert!(
        !codes(&compiled).contains(&"artifact-collection-merge-collision".to_owned()),
        "存在しない member の組を衝突として数えた: {:?}",
        codes(&compiled)
    );
    let merged = &ids[0];
    assert!(
        !reachable(&compiled.smv, &f, "sparse-member-exists.smv", merged),
        "実在しない member だけの合成 Artifact が存在した: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "sparse-member-id.smv",
            &format!("artifact_id_issued_j0_s{merge_step}")
        ),
        "実在しない member だけの合成に artifact-id を発行した: {:?}",
        codes(&compiled)
    );
    let success = atom("success");
    let failure = atom("failure");
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "sparse-member-success.smv",
            &format!("outcome_j0_s{merge_step} = {success}")
        ),
        "実在しない member だけの merge が成功した: {:?}",
        codes(&compiled)
    );
    // step は失敗し、候補（元 object）は delete-merged が走らないため残る。
    let source = object_id(&compiled, "part-x", 1);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "sparse-member-failure.smv",
            &format!("outcome_j0_s{merge_step} = {failure} & {source}")
        ),
        "実在しない member だけで失敗した merge が候補を消した: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "sparse-member-restore.smv",
            &format!("{} & {}", after(download_step), file(OUT_VISIBLE))
        ),
        "実在しない member が後続の取得で復元された: {:?}",
        codes(&compiled)
    );
}

/// 上の対照: 同じ形でも `src/visible.txt` を実際に作れば、隠し member が落ちても再保存対象が
/// 1件残るので合成は成功する（0 件失敗との境界）。候補名を `part-*` に当てない Artifact で
/// file を作り、同名 member の重なり（F1-1 の上書き）が混まないようにする。
#[test]
fn a_declared_member_that_actually_exists_lets_the_merge_re_save() {
    let f = Fixture::new();
    let present = vec![
        Put("part-x", "src/.secret", SECRET_BODY, true, Some("src/**")),
        put("other-z", "src/visible.txt", VISIBLE_BODY, false),
    ];
    let merge_step = present.len() + 1;
    let download_step = merge_step + 1;
    let yaml = workflow(
        &present,
        &merge_with("merged", "part-*", ""),
        &download_name("merged", "out"),
        READ_VISIBLE,
    );
    let compiled = compile(&f, &yaml);
    for code in [
        "artifact-collection-merge-no-files",
        "artifact-collection-merge-collision",
        "artifact-collection-merge-overwrite-unknown",
    ] {
        assert!(
            !codes(&compiled).contains(&code.to_owned()),
            "実在する member の組に {code} が立った: {:?}",
            codes(&compiled)
        );
    }
    let (ids, members) = merged_members(&compiled);
    assert_eq!(
        members,
        vec!["visible.txt".to_owned()],
        "隠し member が落ちて可視 member が残る配置にならない: {members:?}"
    );
    let merged = &ids[0];
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "sparse-present-success.smv",
            &format!("{} & {merged}", after(merge_step))
        ),
        "実在する member が1件ある merge が合成 object を作らない: {:?}",
        codes(&compiled)
    );
    // この対照は合成物を名前で取得するので artifact-id 出力は追われない。よって step 成功そのものを見る。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "sparse-present-step-success.smv",
            &format!("outcome_j0_s{merge_step} = {}", atom("success"))
        ),
        "実在する member が1件ある merge の step が成功しない: {:?}",
        codes(&compiled)
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "sparse-present-restore.smv",
            &format!("{} & {}", after(download_step), file(OUT_VISIBLE))
        ),
        "再保存された可視 member が復元されない: {:?}",
        codes(&compiled)
    );
    // dot member は既定の再保存で落ちたまま。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "sparse-present-hidden.smv",
            &format!("{} & {}", after(download_step), file(OUT_SECRET))
        ),
        "既定の再保存で dot member が復元される: {:?}",
        codes(&compiled)
    );
}

/// `resaved_files` は候補 object の**現在値**を読む。前の merge で `delete-merged: true` が
/// 候補を消したあと、同じ pattern の merge は実在する候補を持たないので合成物を作らない。
/// 宣言配列の非空だけで判断していないことの下検査も兼ねる。
#[test]
fn a_merge_after_the_candidate_was_deleted_re_saves_nothing() {
    let f = Fixture::new();
    // 生成(0) → 保存(1) → merge#1(2, delete-merged) → merge#2(3) → 読み(4)
    let yaml = format!(
        "on: pull_request\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - id: gen\n        run: |\n          mkdir -p src && echo \"{}\" > src/.secret\n      - uses: {}\n        with:\n          name: part-x\n          path: src/**\n          include-hidden-files: 'true'\n      - id: m1\n        uses: {}\n        with:\n          name: merged-one\n          pattern: part-*\n          include-hidden-files: 'true'\n          delete-merged: 'true'\n      - id: m2\n        uses: {}\n        with:\n          name: merged-two\n          pattern: part-*\n          include-hidden-files: 'true'\n      - id: readstep\n        run: |\n          cat out/.secret 2>/dev/null || true\n",
        SECRET_BODY, UPLOAD, MERGE, MERGE
    );
    let compiled = compile(&f, &yaml);
    let first = object_id(&compiled, "merged-one", 2);
    let second = object_id(&compiled, "merged-two", 3);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "deleted-candidate-first.smv",
            &format!("{} & {first}", after(2))
        ),
        "1件目の merge が合成物を作らない（前提が崩れている）: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(&compiled.smv, &f, "deleted-candidate-second.smv", &second),
        "削除後の候補で2件目の merge が合成物を作った: {:?}",
        codes(&compiled)
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "deleted-candidate-failure.smv",
            &format!("outcome_j0_s3 = {}", atom("failure"))
        ),
        "実在する候補が残らない merge が失敗しない: {:?}",
        codes(&compiled)
    );
}

/// 別名の候補が同じ regular file 名を持つケース（F1-1）。公式は `Extract._processEntry`
/// （`dist/merge/index.js` L68899-68941）で既存 regular file へ `fs.createWriteStream(destPath)`
/// を開くので、これは**上書き**であり、`a` と `a/b.txt` のような dir/file 反転とは違う。
/// よって合成成功経路を消してはならない（旧実装は衝突として必須失敗にしていた）。
/// 勝者と内容は並列完了順で決まるため、SMV の case 順（候補の登録順）を勝者にしない:
/// 合成 member の宣言は立てず、成否は自由入力で未決定のまま残す。
#[test]
fn candidates_that_share_a_member_name_leave_the_overwrite_open() {
    let f = Fixture::new();
    let colliding = vec![
        put("part-x", "src/x.js", X_BODY, false),
        put("part-y", "src/x2.js", Y_BODY, false),
    ];
    let mut yaml = workflow(
        &colliding,
        &merge_with("merged", "part-*", ""),
        &download_name("merged", "out"),
        READ_ALL,
    );
    // part-y の member 名を part-x と同じ `x.js` に寄せる（別名の artifact でも member 名は同じ）。
    yaml = yaml.replace("path: src/x2.js", "path: src/x.js");
    let compiled = compile(&f, &yaml);
    let merge_step = colliding.len() + 1;
    let download_step = merge_step + 1;
    let noted = messages(&compiled, "artifact-collection-merge-overwrite-unknown");
    assert!(
        !noted.is_empty(),
        "同名 file の上書きに上書き診断が立たない: {:?}",
        codes(&compiled)
    );
    let message = noted.join("\n");
    assert!(
        message.contains("x.js") && message.contains("part-x") && message.contains("part-y"),
        "上書き診断が候補名と重なる member 名を挙げていない: {message}"
    );
    assert!(
        message.contains("上書き") && message.contains("完了順"),
        "上書き診断が上書きであることと勝者が決まらない理由を書いていない: {message}"
    );
    assert!(
        !codes(&compiled).contains(&"artifact-collection-merge-collision".to_owned()),
        "同名 regular file の上書きを dir/file 反転の衝突として数えた: {:?}",
        codes(&compiled)
    );
    // 勝者を候補の登録順で決めないため、合成 member の宣言は立たない。
    let (ids, members) = merged_members(&compiled);
    assert_eq!(ids.len(), 1, "合成 object の宣言は1件: {ids:?}");
    assert!(
        members.is_empty(),
        "同名上書きの組で勝者を決める合成 member を作った: {members:?}"
    );
    let merged = &ids[0];
    // 成功経路そのものは残る（合成 object が立ち、後続の取得で out/x.js が復元される）。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-overwrite-object.smv",
            &format!("{} & {merged}", after(merge_step))
        ),
        "同名 file 上書きで合成 object が立たない（成功経路を消している）: {:?}",
        codes(&compiled)
    );
    // file 単位は主張しない（合成 member の宣言を立てない範囲）。公式は上書き後の file を1件
    // 持つので、この方向は過小主張として report の残件に対応付ける。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "merge-overwrite-restore.smv",
            &format!("{} & {}", after(download_step), file(OUT_X))
        ),
        "合成 member を決めない同名上書きで file 效果まで出した: {:?}",
        codes(&compiled)
    );
    // 逆方向も決める: 成否は未決定なので失敗も到達する（必須成功にもしない）。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-overwrite-failure.smv",
            &format!("outcome_j0_s{merge_step} = {}", atom("failure"))
        ),
        "同名 file 上書きの成否を成功へ確定させた: {:?}",
        codes(&compiled)
    );
}

#[test]
fn an_opaque_producer_blocks_the_placement() {
    let f = Fixture::new();
    // part-y の中身は限定形以外の生成（`printf` にパイプを足した形）で作るので、モデルは
    // member を列挙できない（unknown_region 由来の自由候補）。
    let yaml = workflow(
        &puts(),
        &merge_with("merged", "part-*", ""),
        &download_name("merged", "out"),
        READ_ALL,
    )
    .replace(
        "echo \"pr-y\" > src/y.js",
        "printf '%s\\n' \"$BUILD_OUTPUT\" > src/y.js",
    );
    let compiled = compile(&f, &yaml);
    let blocked = messages(&compiled, "artifact-collection-merge-unverifiable");
    assert!(
        !blocked.is_empty(),
        "内容を列挙できない候補组に未対応診断が立たない: {:?}",
        codes(&compiled)
    );
    let (_, members) = merged_members(&compiled);
    assert!(
        members.is_empty(),
        "未知内容の組で合成 member を作っている: {members:?}"
    );
    // 列挙不能は公式の成否を決められない（file 0 件なら失敗、1件以上なら成功）。よって自由入力を
    // 立てて両値を残す。衝突と同じ code にしないことで、未対応を遮断成功として数えない。
    assert!(
        compiled.smv.contains("merge_reusable_j0_s3"),
        "列挙不能の合成成否を自由入力として残していない: {:?}",
        codes(&compiled)
    );
    // ここまで（診断・member 在庫・未決定の入力）が合成效果を出さないことの検査。NuSMV の到達性までは
    // 見ない：未知 Shell を含む model は free choice が膨らんで 120 秒で決着しないため、
    // 負の到達性は重なる member 名側の検査に委ねる。
}

#[test]
fn delete_merged_removes_the_source_artifacts() {
    let f = Fixture::new();
    let keep = workflow(
        &puts(),
        &merge_with("merged", "part-*", "          delete-merged: 'false'\n"),
        &format!(
            "{}{}",
            download_name("merged", "out"),
            download_name("part-x", "orig")
        ),
        &format!("{READ_ALL}{READ_ORIG}"),
    );
    let removed = workflow(
        &puts(),
        &merge_with("merged", "part-*", "          delete-merged: 'true'\n"),
        &format!(
            "{}{}",
            download_name("merged", "out"),
            download_name("part-x", "orig")
        ),
        &format!("{READ_ALL}{READ_ORIG}"),
    );
    let kept = compile(&f, &keep);
    let gone = compile(&f, &removed);
    let orig = file(ORIG_X);
    let out = file(OUT_X);
    // delete-merged: false は候補が残るので、後の name 取得で復元できる。
    assert!(
        reachable(
            &kept.smv,
            &f,
            "merge-keep-source.smv",
            &format!("{} & {orig}", after(5))
        ),
        "delete-merged: false で元 Artifact が取得できない: {:?}",
        codes(&kept)
    );
    // true は再保存後に name 単位で削除するので、同じ取得は失敗する（合成物自体は残る）。
    assert!(
        !reachable(
            &gone.smv,
            &f,
            "merge-delete-source.smv",
            &format!("{} & {orig}", after(5))
        ),
        "delete-merged: true でも元 Artifact が取得できる: {:?}",
        codes(&gone)
    );
    assert!(
        reachable(
            &gone.smv,
            &f,
            "merge-delete-keeps-merged.smv",
            &format!("{} & {out}", after(4))
        ),
        "delete-merged: true で合成物まで失われた: {:?}",
        codes(&gone)
    );
}

#[test]
fn merging_into_an_existing_artifact_name_fails_the_upsert() {
    let f = Fixture::new();
    // 合成先名が候補（前 step で保存した part-x）と同じ。merge は options を立てないので overwrite を
    // 渡せず（merge/action.yml に入力がない）、公式の upload-artifact は overwrite 既定 false で
    // 「同名 Artifact が既にあれば失敗する」（README.md L100-104）。候補の削除は再保存の成功後
    // （merge-artifacts.ts L81-87）なので、この時点で候補は消えていない。
    // 旧期待表 D9 は「出来たばかりの合成物まで消える」と読んでいたが、upsert が先に失敗するため
    // 合成物も削除も生まれない（訂正理由と公式根拠は fix1 の期待表に書く）。
    let merge_step = puts().len() + 1;
    let download_step = merge_step + 1;
    let yaml = workflow(
        &puts(),
        &merge_with("part-x", "part-*", "          delete-merged: 'true'\n"),
        &download_name("part-x", "orig"),
        READ_ORIG,
    )
    // step 失敗でも後続を走らせ、削除が走っていないことを效果側でも確認する。
    .replace(
        "      - id: m\n",
        "      - id: m\n        continue-on-error: true\n",
    );
    let compiled = compile(&f, &yaml);
    let source = object_id(&compiled, "part-x", 1);
    let (ids, _) = merged_members(&compiled);
    assert_eq!(ids.len(), 1, "合成 object の宣言は1件: {ids:?}");
    let merged = &ids[0];
    let success = atom("success");
    let failure = atom("failure");
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "merge-existing-name-success.smv",
            &format!("outcome_j0_s{merge_step} = {success} & {merged}")
        ),
        "同名既存 Artifact への再保存が合成 object を作った: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "merge-existing-name-failure-object.smv",
            &format!("outcome_j0_s{merge_step} = {failure} & {merged}")
        ),
        "失敗した merge が合成 object を作った: {:?}",
        codes(&compiled)
    );
    // delete-merged: true でも削除は走らない（deleteArtifact は再保存の成功後にしか届かない）。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-existing-name-source-kept.smv",
            &format!("outcome_j0_s{merge_step} = {failure} & {source}")
        ),
        "失敗した merge で元 Artifact が消えた: {:?}",
        codes(&compiled)
    );
    let orig = file(ORIG_X);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-existing-name-source-downloadable.smv",
            &format!("{} & {orig}", after(download_step))
        ),
        "失敗後も元 Artifact がそのまま取得できない: {:?}",
        codes(&compiled)
    );
}

#[test]
fn a_hidden_member_reaches_the_merged_artifact_only_with_include_hidden_files() {
    let f = Fixture::new();
    // part-y を include-hidden-files: true で保存するので、候補の archive には `.secret` が入る。
    let with_hidden = vec![
        put("part-x", "src/x.js", X_BODY, false),
        put("part-y", "src/y.js", Y_BODY, true),
    ];
    // `printf` の dot file 生成は限定形なので、unknown_region 化しない形で増やす。
    let build_hidden = |extra: &str| {
        workflow(
            &with_hidden,
            &merge_with("merged", "part-*", extra),
            &download_name("merged", "out"),
            READ_ALL,
        )
    };
    let excluded = compile(&f, &build_hidden(""));
    let (_, members) = merged_members(&excluded);
    assert!(
        members.iter().all(|m| !m.starts_with('.')),
        "include-hidden-files: false で dot member が合成物に入る: {members:?}"
    );
    // dot file を候補に含めて保存した組でも、merge 側の旗が false なら再保存時に落ちることを
    // 診断ではなく member 在庫で確認する（上記 assert がその判定）。true のときは残る。
    let included = compile(
        &f,
        &build_hidden("          include-hidden-files: 'true'\n"),
    );
    let (_, included_members) = merged_members(&included);
    assert!(
        included_members.iter().all(|m| !m.starts_with('.')),
        "候補側の archive に dot member が無いので merge 側 true でも増えない（候補側が既定 false のため）: {included_members:?}"
    );
}

#[test]
fn the_merged_artifact_keeps_the_untrusted_origin_of_its_candidates() {
    let f = Fixture::new();
    // 生成 step は PR の workflow YAML 内の echo なので、内容も由来も PR 由来。
    let yaml = workflow(
        &puts(),
        &merge_with("merged", "part-*", ""),
        &download_name("merged", "out"),
        READ_ALL,
    );
    let compiled = compile_with(&f, &yaml, scenario("pull_request"));
    let a = file(OUT_X);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-origin.smv",
            &format!(
                "{} & {a} & {a}_shared & {a}_untrusted & {a}_content = {} & untrusted_transfer",
                after(4),
                atom(&format!("{X_BODY}\n"))
            )
        ),
        "合成物経由でも未信頼由来・shared・内容が届かない: {:?}",
        codes(&compiled)
    );
}

#[test]
fn the_artifact_id_output_of_a_merge_selects_the_merged_artifact() {
    let f = Fixture::new();
    // merge も `artifact-id` 出力を持つ（src/shared/upload-artifact.ts は upload と共通）。
    let yaml = workflow(
        &puts(),
        &merge_with("merged", "part-*", ""),
        &download_ids("${{ steps.m.outputs.artifact-id }}", "out"),
        READ_ALL,
    );
    let compiled = compile(&f, &yaml);
    let (ids, members) = merged_members(&compiled);
    assert_eq!(ids.len(), 1, "合成 object は 1 件: {ids:?}");
    assert_eq!(members, vec!["x.js".to_owned(), "y.js".to_owned()]);
    let out = file(OUT_X);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-id-output.smv",
            &format!("{} & {out}", after(4))
        ),
        "merge の artifact-id 参照で合成物が取得できない: {:?}",
        codes(&compiled)
    );
}

#[test]
fn invalid_booleans_keep_the_merge_unsupported() {
    let f = Fixture::new();
    // core.getBooleanInput は true/false 以外で TypeError → step 失敗。ここでは受理して効果を
    // 発生させない（Unsupported + 診断）ことを確認する。
    for key in [
        "separate-directories",
        "delete-merged",
        "include-hidden-files",
    ] {
        let yaml = workflow(
            &puts(),
            &merge_with("merged", "part-*", &format!("          {key}: 'yes'\n")),
            &download_name("merged", "out"),
            READ_ALL,
        );
        let compiled = compile(&f, &yaml);
        assert!(
            codes(&compiled).contains(&"artifact-boolean-input".to_owned()),
            "{key}: 'yes' を受理した: {:?}",
            codes(&compiled)
        );
        let (ids, members) = merged_members(&compiled);
        assert!(
            ids.is_empty() && members.is_empty(),
            "{key}: 'yes' で合成 object を作った: {ids:?} {members:?}"
        );
    }
}

#[test]
fn unmodelled_inputs_keep_their_diagnostics() {
    let f = Fixture::new();
    let yaml = workflow(
        &puts(),
        &merge_with(
            "merged",
            "part-*",
            "          retention-days: '5'\n          compression-level: '0'\n",
        ),
        &download_name("merged", "out"),
        READ_ALL,
    );
    let compiled = compile(&f, &yaml);
    let noted = messages(&compiled, "artifact-merge-unmodeled-input");
    assert_eq!(
        noted.len(),
        2,
        "retention-days と compression-level の未建模診断: {noted:?}"
    );
    // 未建模の旗は追跡状態を変えないので、合成自体は従来どおり建模される。
    let (ids, members) = merged_members(&compiled);
    assert_eq!(ids.len(), 1, "合成 object は 1 件: {ids:?}");
    assert_eq!(members, vec!["x.js".to_owned(), "y.js".to_owned()]);
}

#[test]
fn a_merge_without_a_path_input_is_not_reported_as_a_path_failure() {
    let f = Fixture::new();
    // merge には path 入力が無い（`merge/constants.ts` の Inputs 参照）。単一 path 規則の診断を
    // 出してから Unsupported にしていた後退を防ぐ。
    let yaml = workflow(
        &puts(),
        &merge_with("merged", "part-*", ""),
        &download_name("merged", "out"),
        READ_ALL,
    );
    let compiled = compile(&f, &yaml);
    assert!(
        !codes(&compiled).contains(&"workspace-path".to_owned()),
        "merge に path 規則の診断が付いた: {:?}",
        messages(&compiled, "workspace-path")
    );
    assert!(
        !codes(&compiled).contains(&"action-input".to_owned()),
        "merge の既知入力を未対応入力として診断した: {:?}",
        messages(&compiled, "action-input")
    );
}

#[test]
fn an_unregistered_merge_reference_stays_unsupported() {
    let f = Fixture::new();
    let yaml = workflow(
        &puts(),
        &merge_with("merged", "part-*", ""),
        &download_name("merged", "out"),
        READ_ALL,
    )
    .replace(MERGE, MERGE_UNREGISTERED);
    let compiled = compile(&f, &yaml);
    assert!(
        codes(&compiled).contains(&"action-contract".to_owned()),
        "未登録の merge 参照を黙って受理した: {:?}",
        codes(&compiled)
    );
    let (ids, members) = merged_members(&compiled);
    assert!(
        ids.is_empty() && members.is_empty(),
        "未登録の merge 参照で合成效果を出した: {ids:?} {members:?}"
    );
}

#[test]
fn merge_into_a_name_matching_its_own_pattern_does_not_select_itself() {
    let f = Fixture::new();
    // listArtifacts は再保存より前に走る（merge-artifacts.ts L23-25）ので、合成先名が pattern に
    // 当たっても自分の object を候補にしない。間違えると「同名候補が2件」で衝突になる。
    let yaml = workflow(
        &puts(),
        &merge_with("part-merged", "part-*", ""),
        &download_name("part-merged", "out"),
        READ_ALL,
    );
    let compiled = compile(&f, &yaml);
    assert!(
        messages(&compiled, "artifact-collection-merge-collision").is_empty(),
        "自分自身を候補にして衝突診断が立った: {:?}",
        messages(&compiled, "artifact-collection-merge-collision")
    );
    let (_, members) = merged_members(&compiled);
    assert_eq!(members, vec!["x.js".to_owned(), "y.js".to_owned()]);
}

#[test]
fn a_hidden_only_merge_has_nothing_to_upload_and_fails() {
    let f = Fixture::new();
    // 候補は1件見つかるので listArtifacts の 0 件 throw（merge-artifacts.ts L34-36）は通る。
    // しかし候補の中身は dot file だけなので、既定 include-hidden-files: false の再保存では
    // 展開後の file が 0 件になり、uploadArtifact 内で FilesNotFoundError（artifact631/ul.js
    // L42-48 の getUploadZipSpecification(...).length === 0）が出る。候補件数と再保存対象 file 件数は
    // 別条件である。
    let hidden_only = vec![put("part-x", "src/.secret", SECRET_BODY, true)];
    let merge_step = hidden_only.len() + 1;
    let yaml = workflow(
        &hidden_only,
        &merge_with("merged", "part-*", "          delete-merged: 'true'\n"),
        &download_ids("${{ steps.m.outputs.artifact-id }}", "out"),
        READ_HIDDEN,
    );
    let compiled = compile(&f, &yaml);
    let noted = messages(&compiled, "artifact-collection-merge-no-files");
    assert!(
        !noted.is_empty(),
        "file 0 件の merge に 0 件診断が立たない: {:?}",
        codes(&compiled)
    );
    let (ids, members) = merged_members(&compiled);
    assert_eq!(ids.len(), 1, "合成 object の宣言は1件: {ids:?}");
    assert!(
        members.is_empty(),
        "file 0 件の合成物に member を付けた: {members:?}"
    );
    let merged = &ids[0];
    let source = object_id(&compiled, "part-x", 1);
    let success = atom("success");
    let failure = atom("failure");
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "merge-no-files-object.smv",
            &format!("outcome_j0_s{merge_step} = {success} & {merged}")
        ),
        "file 0 件の merge が合成 object を作った: {:?}",
        codes(&compiled)
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "merge-no-files-id.smv",
            &format!("artifact_id_issued_j0_s{merge_step} & outcome_j0_s{merge_step} = {success}")
        ),
        "file 0 件の merge が artifact-id を発行した: {:?}",
        codes(&compiled)
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-no-files-source-kept.smv",
            &format!("outcome_j0_s{merge_step} = {failure} & {source}")
        ),
        "file 0 件で失敗した merge が候補を削除した: {:?}",
        codes(&compiled)
    );
    // `artifact-ids` が解決しない取得は公式の「全 Artifact を取得」へ落ちるので、dot file そのものは
    // 候補 part-x 由来で復元され得る。よって合成 Artifact が一度も存在しないことそのものを見る。
    assert!(
        !reachable(&compiled.smv, &f, "merge-no-files-never-exists.smv", merged),
        "file 0 件でも合成 Artifact が存在している: {:?}",
        codes(&compiled)
    );
}

#[test]
fn a_hidden_only_merge_with_include_hidden_files_succeeds() {
    let f = Fixture::new();
    // 上記の成功対照。merge 側でも include-hidden-files: true を立てると展開後の file は1件なので
    // 再保存は成功し、artifact-id も発行される。
    let hidden_only = vec![put("part-x", "src/.secret", SECRET_BODY, true)];
    let merge_step = hidden_only.len() + 1;
    let download_step = merge_step + 1;
    let yaml = workflow(
        &hidden_only,
        &merge_with(
            "merged",
            "part-*",
            "          include-hidden-files: 'true'\n",
        ),
        &download_ids("${{ steps.m.outputs.artifact-id }}", "out"),
        READ_HIDDEN,
    );
    let compiled = compile(&f, &yaml);
    assert!(
        !codes(&compiled).contains(&"artifact-collection-merge-no-files".to_owned()),
        "file が1件ある merge に 0 件診断が立った: {:?}",
        messages(&compiled, "artifact-collection-merge-no-files")
    );
    let (ids, members) = merged_members(&compiled);
    assert_eq!(ids.len(), 1, "合成 object の宣言は1件: {ids:?}");
    assert_eq!(members, vec![".secret".to_owned()]);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-hidden-id.smv",
            &format!(
                "artifact_id_issued_j0_s{merge_step} & outcome_j0_s{merge_step} = {}",
                atom("success")
            )
        ),
        "file 1件の merge で artifact-id が発行されない: {:?}",
        codes(&compiled)
    );
    let secret = file(OUT_SECRET);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-hidden-restore.smv",
            &format!(
                "{} & {secret} & {secret}_untrusted & {secret}_content = {}",
                after(download_step),
                atom(&format!("{SECRET_BODY}\n"))
            )
        ),
        "include-hidden-files: true の合成物から dot file が復元されない: {:?}",
        codes(&compiled)
    );
}

#[test]
fn a_mixed_candidate_set_re_saves_only_the_visible_members() {
    let f = Fixture::new();
    // 隠し member だけの候補と可視 member の候補を混ぜる。dot 成分は再保存時に落ちるが、
    // 可視 member が1件残るので再保存は成功する（0 件失敗との境界）。
    let mixed = vec![
        put("part-x", "src/.secret", SECRET_BODY, true),
        put("part-y", "src/y.js", Y_BODY, false),
    ];
    let merge_step = mixed.len() + 1;
    let download_step = merge_step + 1;
    let yaml = workflow(
        &mixed,
        &merge_with("merged", "part-*", ""),
        &download_name("merged", "out"),
        &format!("{READ_ALL}{READ_HIDDEN}"),
    );
    let compiled = compile(&f, &yaml);
    assert!(
        !codes(&compiled).contains(&"artifact-collection-merge-no-files".to_owned()),
        "可視 member が残る組に 0 件診断が立った: {:?}",
        messages(&compiled, "artifact-collection-merge-no-files")
    );
    let (_, members) = merged_members(&compiled);
    assert_eq!(
        members,
        vec!["y.js".to_owned()],
        "隠し member だけ落ちて可視 member が残る配置にならない"
    );
    let out_y = file(OUT_Y);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-mixed-visible.smv",
            &format!("{} & {out_y}", after(download_step))
        ),
        "混在候補の可視 member が復元されない: {:?}",
        codes(&compiled)
    );
    let secret = file(OUT_SECRET);
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "merge-mixed-hidden.smv",
            &format!("{} & {secret}", after(download_step))
        ),
        "既定の再保存で dot member が復元される: {:?}",
        codes(&compiled)
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-mixed-success.smv",
            &format!("outcome_j0_s{merge_step} = {}", atom("success"))
        ),
        "可視 member が1件ある merge が成功しない: {:?}",
        codes(&compiled)
    );
}

#[test]
fn candidates_under_a_directory_and_a_file_name_collide() {
    let f = Fixture::new();
    // part-x の member `a` は file、part-y の member `a/b.txt` は `a` を dir にする。同じ一時 dir に
    // 同時には置けないので再保存できない。`a` と `ab/b.txt` を混同しないよう成分単位で比べる。
    let nested = vec![
        put_globbed("part-x", "src2/a", "src2/**", A_BODY),
        put_globbed("part-y", "src3/a/b.txt", "src3/**", B_BODY),
    ];
    let merge_step = nested.len() + 1;
    let download_step = merge_step + 1;
    let yaml = workflow(
        &nested,
        &merge_with("merged", "part-*", ""),
        &download_name("merged", "out"),
        READ_DIR,
    );
    let compiled = compile(&f, &yaml);
    let blocked = messages(&compiled, "artifact-collection-merge-collision");
    assert!(
        !blocked.is_empty()
            && blocked[0].contains("a/b.txt")
            && blocked[0].contains("part-x")
            && blocked[0].contains("part-y"),
        "dir と file が逆になる候補名に衝突診断が立たない: {:?}",
        messages(&compiled, "artifact-collection-merge-collision")
    );
    let (ids, members) = merged_members(&compiled);
    assert_eq!(ids.len(), 1, "合成 object の宣言は1件: {ids:?}");
    assert!(
        members.is_empty(),
        "dir/file 反転の組で合成 member を作っている: {members:?}"
    );
    let merged = &ids[0];
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "merge-dir-file-collision-object.smv",
            &format!("outcome_j0_s{merge_step} = {} & {merged}", atom("success"))
        ),
        "衝突する組で merge が成功した: {:?}",
        codes(&compiled)
    );
    let a = file(OUT_A);
    let a_b = file(OUT_A_B);
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "merge-dir-file-collision-restore.smv",
            &format!("{} & {a} & {a_b}", after(download_step))
        ),
        "衝突する組で合成物が復元される: {:?}",
        codes(&compiled)
    );
}

#[test]
fn sibling_names_sharing_a_prefix_are_not_a_collision() {
    let f = Fixture::new();
    // `ab` は `a` の子成分ではないので重ならない。string prefix で衝突を判定している場合、
    // ここが失敗して上記の正対照と区別できなくなる。
    let siblings = vec![
        put_globbed("part-x", "src2/a", "src2/**", A_BODY),
        put_globbed("part-y", "src3/ab/b.txt", "src3/**", B_BODY),
    ];
    let download_step = siblings.len() + 2;
    let yaml = workflow(
        &siblings,
        &merge_with("merged", "part-*", ""),
        &download_name("merged", "out"),
        READ_DIR,
    );
    let compiled = compile(&f, &yaml);
    assert!(
        messages(&compiled, "artifact-collection-merge-collision").is_empty(),
        "prefix を共有するだけの兄弟名を衝突にした: {:?}",
        messages(&compiled, "artifact-collection-merge-collision")
    );
    let (_, members) = merged_members(&compiled);
    assert_eq!(members, vec!["a".to_owned(), "ab/b.txt".to_owned()]);
    let a = file(OUT_A);
    let ab_b = file(OUT_AB_B);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "merge-sibling-prefix-restore.smv",
            &format!("{} & {a} & {ab_b}", after(download_step))
        ),
        "衝突しない兄弟名の名前配列が復元されない: {:?}",
        codes(&compiled)
    );
}

#[test]
fn invalid_merge_name_keeps_the_original_generations() {
    let f = Fixture::new();
    let yaml = workflow(
        &puts(),
        &merge_with("bad/name", "part-*", "          delete-merged: 'true'\n"),
        "",
        "          echo done > after.txt\n",
    );
    let c = compile(&f, &yaml);
    assert!(reachable(
        &c.smv,
        &f,
        "invalid-merge-name.smv",
        &format!(
            "pc_j0 = failed & object_0 & object_1 & !object_2 & outcome_j0_s3 = {}",
            atom("failure")
        )
    ));
    assert!(!reachable(
        &c.smv,
        &f,
        "invalid-merge-object.smv",
        "object_2"
    ));
}
