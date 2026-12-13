//! TD-6 恒久対照: **前段 hook に失敗源があり、最後の hook に失敗源が無い** job 並び
//! （step 順は setup-go → setup-node、post hook は逆順なので node → go）で、前段 hook の
//! setFailed を無視して `pc=done` にならないこと。
//!
//! 再現元: outputs/weekend-stage3-run-20261210T155318Z/groupA/
//! repro_multi_post_hook_terminal2-v3（`result.json` に NuSMV 生ログ付きの実答）。
//! 修正の条件は `src/compiler.rs` の `post_can_fail`（job 全体の post hook に
//! `ApiSetFailed` または独立 post 例外源があるときだけ終端で失敗履歴を見る）。
//! 失敗源が job 中に無いときは器導入前と同じ `done` 直進を保つので、既定 off の
//! bytes を固定する既存テスト（cache_inventory / saturation / setup_restore_failure の
//! byte 同一検査）の期待 digest は変更していない。
//!
//! 検査は 4 つを別テストにする（レビュー WEND-1 の要求）。同じ失敗配置で
//! 「失敗発生自体が到達可能」「失敗後に `pc=done` と既定 needs の後続成功が不到達」
//! 「`pc=failed` は到達可能」を、失敗源を 1 つも立てない対照配置で「成功可能」を見る。

use super::setup_restore_failure_cases::{atom, digest, revision};
use super::*;
use workflow_smv::setup_cache::Binding;

/// TD-6 の配置（build: setup-go → setup-node / post: node → go、downstream: 既定 needs）。
/// `setup_post_save_failure` は公式の帰属に分ける: node の post 保存 API は setFailed、
/// go は warning 継続（根拠は `ir.rs` の `SetupSaveError` と
/// `setup_post_save_cases.rs::post_save_failure_on_attributes_per_action`）。
fn td6_compile(f: &Fixture, name: &str, setup_post_save_failure: bool) -> compiler::Compiled {
    let text = "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5\n        with:\n          cache: \"true\"\n      - uses: actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce\n        with:\n          cache: \"npm\"\n  downstream:\n    needs: build\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo downstream\n";
    let path = f.put(name, text);
    let key_tail = "9".repeat(64);
    let binding = |step: usize, action: &str, obj_path: &str, primary_key: String| Binding {
        run: "run0".into(),
        job: "build".into(),
        source: format!("{}:jobs.build.steps[{step}]", path.display()),
        workflow_sha256: digest(text),
        action_revision: revision(action),
        path: obj_path.into(),
        primary_key,
        version: Some("fixture-version".into()),
        berry_managed: None,
        additional: Vec::new(),
        evidence: "TD-6 恒久対照の合成供給（実 repository の観測ではなく合成 fixture）".into(),
    };
    let bindings = vec![
        binding(
            0,
            "actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5",
            "/runner-home/.cache/go-build",
            format!("setup-go-Linux-x64-ubuntu24.04-go-1.23.0-{key_tail}"),
        ),
        binding(
            1,
            "actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce",
            "/runner-home/.npm",
            format!("node-cache-Linux-x64-npm-{key_tail}"),
        ),
    ];
    // binding が path を参照するので、parse へ渡す前に組み立てる。
    let workflows = parser::parse_workflows(&[path]).unwrap();
    compiler::compile(
        workflows,
        Restrictions {
            operation_outcome: Some(true),
            setup_cache_bindings: bindings,
            setup_post_save_failure,
            ..Default::default()
        },
    )
    .unwrap()
}

/// 配置の前提: post hook が 2 つ（node → go）あり、node 側が ApiSetFailed、go 側が
/// 警告継続であることを model / IR 側で確認する。object id は model 生成順に依存する
/// ため、名前で引く（TD-6 は「前段 hook が失敗源、最後の hook が非失敗源」の並びそのものを見る）。
fn td6_objects(c: &compiler::Compiled) -> (String, String) {
    let object = |prefix: &str| {
        c.manifest
            .objects
            .iter()
            .find(|o| o.name.starts_with(prefix))
            .map(|o| o.id.clone())
            .unwrap_or_else(|| panic!("post 保存 object が見つからない: {prefix}"))
    };
    let go = object("setup-go-");
    let node = object("node-cache-");
    // post hook が 2 段階（post0 = node, post1 = go）であること。
    assert!(
        c.smv.contains("post0") && c.smv.contains("post1") && !c.smv.contains("post2"),
        "post hook が 2 つの配置になっていない"
    );
    assert!(
        c.smv.contains(&format!("setup_post_save_failed_{node}"))
            && c.smv.contains(&format!("setup_post_save_failed_{go}")),
        "post 失敗観測 latch が両 hook に無い"
    );
    (go, node)
}

/// 失敗 latch（node post 保存 API の setFailed）。
fn failed(node: &str) -> String {
    format!("setup_post_save_failed_{node}")
}

/// 失敗発生自体が到達可能であることを確認する。加えて post が node → go と続くこと
/// （go 側の保存試行も到達する）を見て、以降の「不到達」検査が空振りでないことを担保する。
#[test]
fn td6_post_failure_event_is_reachable_and_post_sequence_continues() {
    let f = Fixture::new();
    let c = td6_compile(&f, "td6-failure.yml", true);
    let (go, node) = td6_objects(&c);
    assert!(
        !additional_property(&f, &c, &format!("AG !{}", failed(&node))),
        "node post 保存 API 失敗が到達しない（対照が vacuous になる）"
    );
    assert!(
        !additional_property(
            &f,
            &c,
            &format!("AG !({} & setup_post_save_attempt_{go})", failed(&node))
        ),
        "node post で失敗が立った実行で go の post 保存が試行されない（post が node → go と続く配置になっていない）"
    );
}

/// 失敗後に `pc=done`（成功終端）と既定 needs の後続成功が不到達であること。
#[test]
fn td6_post_failure_leaves_no_done_terminal_and_blocks_default_needs() {
    let f = Fixture::new();
    let c = td6_compile(&f, "td6-failure.yml", true);
    let (_, node) = td6_objects(&c);
    let failed = failed(&node);
    assert!(
        !additional_property(&f, &c, &format!("AG !({failed} & had_failure_j0)")),
        "node post 保存失敗で had_failure_j0 が立たない（失敗履歴そのものが失われている）"
    );
    assert!(
        additional_property(
            &f,
            &c,
            &format!("AG !({failed} & had_failure_j0 & pc_j0 = done)")
        ),
        "post 保存失敗 ∧ had_failure ∧ pc=done（成功終端）が到達する（TD-6）"
    );
    let downstream_success = format!("outcome_j1_s0 = {}", atom("success"));
    assert!(
        additional_property(&f, &c, &format!("AG !({failed} & {downstream_success})")),
        "post 保存失敗時に既定 needs の後続 job が成功している（TD-6）"
    );
}

/// 同じ失敗配置で `pc=failed` は到達可能（前の不達が「job が進まない」だけではないこと）。
#[test]
fn td6_post_failure_reaches_failed_terminal() {
    let f = Fixture::new();
    let c = td6_compile(&f, "td6-failure.yml", true);
    let (_, node) = td6_objects(&c);
    let failed = failed(&node);
    assert!(
        !additional_property(
            &f,
            &c,
            &format!("AG !({failed} & had_failure_j0 & pc_j0 = failed)")
        ),
        "post 保存失敗 ∧ had_failure ∧ pc=failed が到達しない（failed 終端が開いていない）"
    );
}

/// 正常対照: post 失敗源を 1 つも立てない同じ workflow では成功が可能で、終端は
/// `done` 直進のまま（失敗源の無い job に終端 case を入れない条件の確認）。
#[test]
fn td6_control_without_post_failure_source_can_still_succeed() {
    let f = Fixture::new();
    let c = td6_compile(&f, "td6-control.yml", false);
    // 器自体が立っていないこと（既定 off）。
    assert!(
        !c.smv.contains("setup_post_save"),
        "既定 off で post 失敗事象器が立っている"
    );
    assert!(
        !additional_property(&f, &c, "AG !(pc_j0 = done)"),
        "正常対照で pc=done（成功終端）が到達しない"
    );
    let downstream_success = format!("outcome_j1_s0 = {}", atom("success"));
    assert!(
        !additional_property(
            &f,
            &c,
            &format!("AG !(pc_j0 = done & {downstream_success})")
        ),
        "正常対照で pc=done ∧ 既定 needs の後続成功が到達しない"
    );
    assert!(
        additional_property(&f, &c, "AG !had_failure_j0"),
        "失敗源の無い対照で had_failure_j0 が立つ"
    );
}
