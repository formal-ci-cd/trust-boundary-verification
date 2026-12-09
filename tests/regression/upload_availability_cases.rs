//! 通常 `actions/upload-artifact` の「実際に保存物が出来たか」と、保存しなかった・失敗した後に
//! 何が実行されるかを、同じ実行状態の組として対応させる検査（G1-1・G1-2 の Upload 直接範囲）。
//!
//! 根拠は固定 SHA `cf430e030ddbb5b0abf93d22962f4752f3646cd9`（v7.0.2）の公式
//! `src/upload/upload-artifact.ts`・`src/upload/input-helper.ts`・`src/shared/search.ts`・
//! `action.yml` と、`@actions/artifact` 6.3.1 の `originals-2026-12-04-round4/artifact631/ul.js`。
//! 期待表は `outputs/stage3-upload-availability-c3b33c5/cases/upload-availability-expectations.json`、
//! 実測（基準版 c3b33c5）は同 `cases/measurement-at-c3b33c5.json` に置いてある。
//! EB 原本は使わず inline YAML のみを扱う。実 workflow・実 Shell は実行しない。
//!
//! 対照群（期待表の行 ID 対応）:
//! - `an_upload_with_no_matching_file_saves_nothing_and_keeps_the_step_successful`（U1/U2: warn・ignore は保存せず step は失敗にしない）
//! - `a_zero_match_upload_fails_the_step_only_in_error_mode`（U3: error だけが step を失敗させる）
//! - `an_upload_with_matching_files_creates_the_artifact`（U4: 1件以上は object 存在と step 成功が対応）
//! - `a_hidden_only_upload_saves_nothing_unless_include_hidden_files`（U9: hidden 除外は0件扱い）
//! - `an_upload_into_a_region_the_model_does_not_track_keeps_saving_possible`（U10: 未知領域を0件と断定しない）
//! - `an_overwrite_upload_with_no_match_keeps_the_existing_artifact`（U5: 0件では旧 Artifact を消さない）
//! - `an_overwrite_upload_with_matching_files_replaces_the_existing_artifact`（U6: 削除と新規保存が対応し2件並存しない）
//! - `a_zero_match_error_upload_skips_the_default_successor_but_not_an_always_step`（U3+U13）
//! - `a_zero_match_error_upload_with_continue_on_error_still_runs_the_next_step`（U12: 生 outcome と結論を分けて後続実行）
//! - `a_skipped_upload_saves_nothing_and_is_reported_as_skipped`（U11）
//! - `probe_an_upload_that_fails_after_creating_the_artifact_is_not_expressible`（ignore: 書込み後失敗の未表現。根拠と未決着点を書いた下調べ）
use super::Fixture;
use std::fs;
use workflow_smv::{compiler, ir::Restrictions, parser, verification};

/// 保存側: v7.0.2 の固定 SHA。
const UPLOAD: &str = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9";
/// 取得側: v8.0.2 の固定 SHA（後続実行の対照にだけ使い、本次の修正対象にしない）。
const DOWNLOAD: &str = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333";

fn atom(value: &str) -> String {
    workflow_smv::smv::atom(value)
}

/// job 0 の file 状態名。
fn file(path: &str) -> String {
    format!("file_j0_{}", atom(path))
}

/// upload（step 1）→ download（step 2）→ 読取り（step 3）の後段を共通の形でおく。
/// 読取りは `|| true` 付きなので、後続到達（`pc_j0 = done`）は前段の失敗有無だけで決まる。
fn workflow(head: &str) -> String {
    format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n{head}\
         \x20     - uses: {DOWNLOAD}\n        with:\n          name: a\n          path: dl\n\
         \x20     - id: readstep\n        run: |\n          cat dl/x.txt 2>/dev/null || true\n"
    )
}

/// 生成 step（`run` 本文）と upload の `with` 追加行から workflow を組む。
fn workflow_with_created(created: &str, upload_with: &str) -> String {
    workflow(&format!(
        "      - id: gen\n        run: |\n          {created}\n\
         \x20     - id: put\n        uses: {UPLOAD}\n        with:\n          name: a\n\
         {upload_with}"
    ))
}

/// 検索が0件になる Upload（既定の `if-no-files-found: warn`）。追加入力は `extra` に渡す。
fn zero_match_upload(extra: &str) -> String {
    workflow_with_created(
        "echo \"x\" > other.txt",
        &format!("          path: out\n{extra}"),
    )
}

/// `out/x.txt` を作って保存する Upload（1件以上の対照）。
fn matched_upload(extra: &str) -> String {
    workflow_with_created(
        "mkdir -p out && echo \"x\" > out/x.txt",
        &format!("          path: out\n{extra}"),
    )
}

/// 既定の job 単位制限。操作成否は自由入力のまま（配送失敗の経路を消さない）。
fn restrictions() -> Restrictions {
    let json = r#"{"runs":[{"run":"run0","event":"push","base_branch":"main","fork":false}]}"#;
    let mut restrictions: Restrictions = serde_json::from_str(json).unwrap();
    restrictions.trace_uses = true;
    restrictions
}

fn compile(f: &Fixture, yaml: &str) -> compiler::Compiled {
    let path = f.put("wf.yml", yaml);
    compiler::compile(
        parser::parse_workflows(std::slice::from_ref(&path)).unwrap(),
        restrictions(),
    )
    .unwrap()
}

/// 名前と作成 step で object を特定して SMV id を返す。
fn object_id(compiled: &compiler::Compiled, name: &str, step: usize) -> String {
    compiled
        .manifest
        .objects
        .iter()
        .find(|obj| obj.name == name && obj.step == Some(step))
        .unwrap_or_else(|| panic!("{name}（step {step}）の object が無い"))
        .id
        .clone()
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
    // 検証へ渡した制約付きモデルと NuSMV 生ログを既存の SMV_TEST_OUTPUT 規則で証拠側へ残す。
    if let Ok(out) = std::env::var("SMV_TEST_OUTPUT") {
        let dest = std::path::PathBuf::from(out).join(f.root.file_name().unwrap());
        fs::create_dir_all(&dest).unwrap();
        fs::copy(&path, dest.join(name)).unwrap();
        fs::copy(&log_path, dest.join(log_path.file_name().unwrap())).unwrap();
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

/// 観測位置: 生成（step 0）・保存（step 1）・取得（step 2）の効果まで適用済み。
const AT: &str = "pc_j0 = s3";

/// 保存 step の成否・skip を表す状態値（`outcome` は生の結果、`conclusion` は continue-on-error 後）。
fn outcome(step: usize, value: &str) -> String {
    format!("outcome_j0_s{step} = {}", atom(value))
}

fn conclusion(step: usize, value: &str) -> String {
    format!("conclusion_j0_s{step} = {}", atom(value))
}

#[test]
fn an_upload_with_no_matching_file_saves_nothing_and_keeps_the_step_successful() {
    // U1（既定 warn）・U2（ignore）: 保存せず、step を失敗にせず、後続 step は実行される。
    for mode in ["warn", "ignore"] {
        let extra = format!("          if-no-files-found: {mode}\n");
        let f = Fixture::new();
        let yaml = zero_match_upload(&extra);
        let compiled = compile(&f, &yaml);
        let obj = object_id(&compiled, "a", 1);
        assert!(
            reachable(
                &compiled.smv,
                &f,
                "no_present.smv",
                &format!("{AT} & !{obj} & {}", outcome(1, "success")),
            ),
            "{mode}: 0件で保存せずに成功する実行が無い: {:?}",
            yaml
        );
        assert!(
            !reachable(&compiled.smv, &f, "present.smv", &format!("{AT} & {obj}"),),
            "{mode}: 検索0件なのに Artifact が立った（保存物の実在条件が緩い）"
        );
        // 後続の取得 step は skip されない（`AT` 自体が step 2 効果適用後の位置）。
        assert!(
            reachable(
                &compiled.smv,
                &f,
                "successor_runs.smv",
                &format!("{AT} & !{obj} & !({})", outcome(2, "skipped")),
            ),
            "{mode}: 0件 upload の後続 step が実行されない"
        );
    }
}

#[test]
fn a_zero_match_upload_fails_the_step_only_in_error_mode() {
    // U3: `if-no-files-found: error` は保存せず step 失敗。warn/ignore（上の検査）と対照にする。
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &zero_match_upload("          if-no-files-found: error\n"),
    );
    let obj = object_id(&compiled, "a", 1);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "failure.smv",
            &format!("{AT} & !{obj} & {}", outcome(1, "failure")),
        ),
        "0件 error で step が失敗しない"
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "success.smv",
            &format!("{AT} & {}", outcome(1, "success")),
        ),
        "0件 error でも step 成功が到達可能（失敗が強制されていない）"
    );
    assert!(
        !reachable(&compiled.smv, &f, "present.smv", &format!("{AT} & {obj}")),
        "失敗するはずの0件 upload で Artifact が立った"
    );
}

#[test]
fn an_upload_with_matching_files_creates_the_artifact() {
    // U4: 1件以上は object 存在と step 成功が同じ実行状態対応。
    let f = Fixture::new();
    let compiled = compile(&f, &matched_upload(""));
    let obj = object_id(&compiled, "a", 1);
    let member = format!("{obj}_member_{}_present", atom("x.txt"));
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "present_success.smv",
            &format!("{AT} & {obj} & {member} & {}", outcome(1, "success")),
        ),
        "保存可能な upload で object と step 成功が同時に立たない"
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "success_without_present.smv",
            &format!("{AT} & !{obj} & {}", outcome(1, "success")),
        ),
        "file が在る upload で保存なしの成功が立つ（保存成功と object 存在が対応しない）"
    );
    // 取得側が同じ物を取り出せる（保存物と観測可能な効果の対応）。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "downloaded.smv",
            &format!("{AT} & {}", file("/workspace/dl/x.txt")),
        ),
        "保存した member が後続の取得で復元されない"
    );
}

#[test]
fn a_hidden_only_upload_saves_nothing_unless_include_hidden_files() {
    // U9: `include-hidden-files` 既定 false では dot file だけなら検索0件（warn 相当）。
    let f = Fixture::new();
    let compiled = compile(&f, &matched_hidden_upload(false));
    let obj = object_id(&compiled, "a", 1);
    assert!(
        !reachable(&compiled.smv, &f, "present.smv", &format!("{AT} & {obj}")),
        "hidden 除外なのに dot file だけで Artifact が立った"
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "success.smv",
            &format!("{AT} & !{obj} & {}", outcome(1, "success")),
        ),
        "hidden 除外の0件（既定 warn）で step が成功しない"
    );
    // 対照: `include-hidden-files: true` は保存する。
    let f = Fixture::new();
    let compiled = compile(&f, &matched_hidden_upload(true));
    let obj = object_id(&compiled, "a", 1);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "hidden_present.smv",
            &format!(
                "{AT} & {obj} & {obj}_member_{}_present & {}",
                atom(".hidden"),
                outcome(1, "success")
            ),
        ),
        "include-hidden-files: true で dot file が保存されない"
    );
}

/// `out/.hidden` だけを作り、`include-hidden-files` を切り替えて保存する workflow。
fn matched_hidden_upload(hidden: bool) -> String {
    let extra = if hidden {
        "          include-hidden-files: 'true'\n"
    } else {
        ""
    };
    workflow_with_created(
        "mkdir -p out && echo \"x\" > out/.hidden",
        &format!("          path: out\n{extra}"),
    )
}

#[test]
fn an_upload_into_a_region_the_model_does_not_track_keeps_saving_possible() {
    // U10: checkout が作る領域は追跡 file が無い。有限 member の不在で「検索0件」を断定しない。
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &workflow(&format!(
            "      - uses: actions/checkout@v4\n\
             \x20     - id: put\n        uses: {UPLOAD}\n\
             \x20       with:\n          name: a\n          path: out\n"
        )),
    );
    let obj = object_id(&compiled, "a", 1);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "unknown_region_present.smv",
            &format!("{AT} & {obj} & {}", outcome(1, "success")),
        ),
        "未知領域の upload で保存成功が到達不能（0件と断定している）: {:?}",
        compiled
            .manifest
            .ir
            .diagnostics
            .iter()
            .map(|d| d.code.clone())
            .collect::<Vec<_>>()
    );
    // 同時に「この領域では何も一致しなかった」実行も残す（未知を存在側に倒さない）。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "unknown_region_empty.smv",
            &format!("{AT} & !{obj} & {}", outcome(1, "success")),
        ),
        "未知領域の upload で0件実行が消えている"
    );
}

#[test]
fn an_overwrite_upload_with_no_match_keeps_the_existing_artifact() {
    // U5: `overwrite: true` でも検索0件なら削除分岐に入らない（旧 Artifact は残り、新規は立たない）。
    let f = Fixture::new();
    let compiled = compile(&f, &two_uploads("nothing"));
    let first = object_id(&compiled, "a", 1);
    let second = object_id(&compiled, "a", 2);
    let at = "pc_j0 = s4".to_owned();
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "kept.smv",
            &format!("{at} & {first} & !{second}"),
        ),
        "2件目の0件 upload で既存 Artifact が消えた（削除が0件分岐で走っている）"
    );
}

#[test]
fn an_overwrite_upload_with_matching_files_replaces_the_existing_artifact() {
    // U6: 1件以上なら削除と新規保存が対応する。旧 Artifact と新規が同時に立つ実行は無い。
    let f = Fixture::new();
    let compiled = compile(&f, &two_uploads("other2"));
    let first = object_id(&compiled, "a", 1);
    let second = object_id(&compiled, "a", 2);
    let at = "pc_j0 = s4".to_owned();
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "replaced.smv",
            &format!("{at} & !{first} & {second}"),
        ),
        "overwrite の新規保存が既存削除と対応しない"
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "both.smv",
            &format!("{at} & {first} & {second}"),
        ),
        "同名 Artifact が2件並存した（overwrite の削除と保存が同じ実行状態で作られた）"
    );
}

/// 生成 → 1件目（`out` を保存）→ 2件目（`second_path` を `overwrite: true` で保存）→ 取得 → 読取り。
fn two_uploads(second_path: &str) -> String {
    format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n\
         \x20     - id: gen\n        run: |\n          mkdir -p out && mkdir -p other2 && \
         echo \"x\" > out/x.txt && echo \"y\" > other2/y.txt\n\
         \x20     - id: put1\n        uses: {UPLOAD}\n\
         \x20       with:\n          name: a\n          path: out\n\
         \x20     - id: put2\n        uses: {UPLOAD}\n\
         \x20       with:\n          name: a\n          path: {second_path}\n\
         \x20         overwrite: true\n\
         \x20     - uses: {DOWNLOAD}\n        with:\n          name: a\n          path: dl\n\
         \x20     - id: readstep\n        run: |\n          cat dl/x.txt 2>/dev/null || true\n"
    )
}

#[test]
fn a_zero_match_error_upload_skips_the_default_successor_but_not_an_always_step() {
    // U3 + U13: 失敗後の既定 step は skip、`if: always()` の step は実行される。
    // 取得 step 自身は Artifact 不在で失敗しうるので、実行されたか（skip でないか）だけを見る。
    let base = format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n\
         \x20     - id: gen\n        run: |\n          echo \"x\" > other.txt\n\
         \x20     - id: put\n        uses: {UPLOAD}\n\
         \x20       with:\n          name: a\n          path: out\n\
         \x20         if-no-files-found: error\n\
         \x20     - uses: {DOWNLOAD}{{cond}}\n        with:\n          name: a\n          path: dl\n\
         \x20     - id: readstep\n        run: |\n          cat dl/x.txt 2>/dev/null || true\n"
    );
    // 既定 step: upload 失敗なら skip。`if: always()`: skip でない（実行される）。
    let f = Fixture::new();
    let compiled = compile(&f, &base.replace("{cond}", ""));
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "default_skipped.smv",
            &format!(
                "{AT} & {} & {}",
                outcome(1, "failure"),
                outcome(2, "skipped")
            ),
        ),
        "失敗した upload の後続（既定）が skip にならない"
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "default_ran.smv",
            &format!(
                "{AT} & {} & !({})",
                outcome(1, "failure"),
                outcome(2, "skipped")
            ),
        ),
        "失敗した upload の後続（既定）が実行された"
    );
    let f = Fixture::new();
    let compiled = compile(&f, &base.replace("{cond}", "\n        if: always()"));
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "always_ran.smv",
            &format!(
                "{AT} & {} & !({})",
                outcome(1, "failure"),
                outcome(2, "skipped")
            ),
        ),
        "`if: always()` の後続が失敗した upload の後に実行されない"
    );
}

#[test]
fn a_zero_match_error_upload_with_continue_on_error_still_runs_the_next_step() {
    // U12: `continue-on-error: true` は生の outcome を失敗のまま残し、結論は成功、後続は走る。
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n\
             \x20     - id: gen\n        run: |\n          echo \"x\" > other.txt\n\
             \x20     - id: put\n        uses: {UPLOAD}\n        continue-on-error: true\n\
             \x20       with:\n          name: a\n          path: out\n\
             \x20         if-no-files-found: error\n\
             \x20     - id: after\n        run: |\n          echo after\n"
        ),
    );
    let obj = object_id(&compiled, "a", 1);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "coe.smv",
            &format!(
                "pc_j0 = done & {} & {} & {}",
                outcome(1, "failure"),
                conclusion(1, "success"),
                outcome(2, "success"),
            ),
        ),
        "continue-on-error の upload 失敗で後続 step が走らない"
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "coe_present.smv",
            &format!("pc_j0 = done & {obj}"),
        ),
        "continue-on-error で保存物は作られるが Artifact が立った"
    );
    // 対照: `continue-on-error` 無しでは job は後続を実行しない。
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n\
             \x20     - id: gen\n        run: |\n          echo \"x\" > other.txt\n\
             \x20     - id: put\n        uses: {UPLOAD}\n\
             \x20       with:\n          name: a\n          path: out\n\
             \x20         if-no-files-found: error\n\
             \x20     - id: after\n        run: |\n          echo after\n"
        ),
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "no_coe.smv",
            &format!(
                "pc_j0 = done & {} & {}",
                outcome(1, "failure"),
                outcome(2, "success")
            ),
        ),
        "continue-on-error 無しで upload 失敗後に後続 step が走った"
    );
}

#[test]
fn a_skipped_upload_saves_nothing_and_is_reported_as_skipped() {
    // U11: `if: false` は保存せず、step は skipped。後続の通常 step は実行される。
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n\
             \x20     - id: gen\n        run: |\n          mkdir -p out && echo \"x\" > out/x.txt\n\
             \x20     - id: put\n        uses: {UPLOAD}\n        if: false\n\
             \x20       with:\n          name: a\n          path: out\n\
             \x20     - uses: {DOWNLOAD}\n        with:\n          name: a\n          path: dl\n\
             \x20     - id: readstep\n        run: |\n          cat dl/x.txt 2>/dev/null || true\n"
        ),
    );
    let obj = object_id(&compiled, "a", 1);
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "skipped.smv",
            &format!("{AT} & !{obj} & {}", outcome(1, "skipped")),
        ),
        "if: false の upload が skip として扱われない"
    );
    assert!(
        !reachable(&compiled.smv, &f, "present.smv", &format!("{AT} & {obj}"),),
        "skip した upload で Artifact が立った"
    );
}

#[test]
fn the_artifact_id_output_is_issued_only_when_the_upload_actually_saved_something() {
    // G1-1 の「ID 未発行/発行を対照」: 出力 `artifact-id` は upload が実際に保存したときだけ発行される。
    // 保存しなかった 0 件（既定 warn）では未発行のままなので、`artifact-ids` を受けた取得は全件 fallback へ落ちる。
    for (created, saved) in [
        ("mkdir -p out && echo \"x\" > out/x.txt", true),
        ("echo \"x\" > other.txt", false),
    ] {
        let f = Fixture::new();
        let compiled = compile(
            &f,
            &format!(
                "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n\
                 \x20     - id: gen\n        run: |\n          {created}\n\
                 \x20     - id: put\n        uses: {UPLOAD}\n\
                 \x20       with:\n          name: a\n          path: out\n\
                 \x20     - uses: {DOWNLOAD}\n        with:\n          artifact-ids: \
                 \"${{{{ steps.put.outputs.artifact-id }}}}\"\n          path: dl\n\
                 \x20     - id: readstep\n        run: |\n          cat dl/x.txt 2>/dev/null || true\n"
            ),
        );
        let obj = object_id(&compiled, "a", 1);
        let issued = "artifact_id_issued_j0_s1";
        let issued_now = reachable(&compiled.smv, &f, "issued.smv", &format!("{AT} & {issued}"));
        assert_eq!(
            issued_now,
            saved,
            "保存有無と ID 発行が対応しない（saved={saved} で issued={issued_now}）: {:?}",
            compiled
                .manifest
                .ir
                .diagnostics
                .iter()
                .map(|d| d.code.clone())
                .collect::<Vec<_>>()
        );
        let mismatch = if saved {
            format!("{AT} & {issued} & !{obj}")
        } else {
            format!("{AT} & {issued} & {obj}")
        };
        assert!(
            !reachable(&compiled.smv, &f, "mismatch.smv", &mismatch),
            "保存物の実在と ID 発行が食い違った実行が立つ（saved={saved}）"
        );
    }
}

/// 書込み後失敗（保存効果は出来たが step は失敗）が現在expressionできないことを採る下調べ。
///
/// 公式 `uploadArtifact`（`originals-2026-12-04-round4/artifact631/ul.js`）は
/// `CreateArtifact`（L67）→ `uploadToBlobStorage`（L81）→ 後段の update の順で、
/// 途中の例外を `run()` が受けると出力は設定されない（`action.yml` の
/// "Empty if the artifact upload failed"）。CreateArtifact 済みで後段が失敗したときに
/// server 側の不完全 Artifact が取得対象になるかを原本が決めきっていないため、
/// モデルは現状「保存効果と step 失敗を同時に成立させない」側に倒している。
/// 判断が決まるまで有効な検査にはしない（`outputs/stage3-upload-availability-c3b33c5/report.md` の未修正範囲）。
#[test]
#[ignore]
fn probe_an_upload_that_fails_after_creating_the_artifact_is_not_expressible() {
    let f = Fixture::new();
    let compiled = compile(&f, &matched_upload(""));
    let obj = object_id(&compiled, "a", 1);
    let partial = reachable(
        &compiled.smv,
        &f,
        "partial_effect.smv",
        &format!("{AT} & {obj} & {}", outcome(1, "failure")),
    );
    println!("object present & upload step failure reachable: {partial}");
    assert!(
        !partial,
        "書込み後失敗が表現できるようになったら検査の要否を判断する"
    );
}
