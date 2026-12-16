use super::*;
use sha2::{Digest, Sha256};
use workflow_smv::ir::SetupRestoreError;
use workflow_smv::setup_cache::Binding;

pub(super) fn digest(text: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(text.as_bytes());
    hasher
        .finalize()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

/// 契約表（2系統）から revision を引く。テスト側でrevisionを写すと表の更新に追従しないので引く。
pub(super) fn revision(reference: &str) -> String {
    for catalog in [
        include_str!("../../assets/setup-node-references.json"),
        include_str!("../../assets/setup-cache-references.json"),
    ] {
        let value: serde_json::Value = serde_json::from_str(catalog).unwrap();
        if let Some(found) = value["references"][reference]["revision"].as_str() {
            return found.into();
        }
    }
    panic!("契約表に {reference} が無い");
}

/// digest 固定 fixture 5本（`benchmarks/corpus-setup-restore/`）と、それぞれに必要な観測値。
/// 主キー・revision・path は `setup_cache_cases.rs` の契約表実測と揃える。
/// step 0 = setup Action、step 1 = 後続の通常 step（失敗時の skip を見る）。
pub(super) fn setup_fixture(rel: &str) -> (PathBuf, Binding) {
    let (revision, primary, path) = match rel {
        "node-v4.yml" => (
            revision("actions/setup-node@v4"),
            format!("node-cache-Linux-x64-npm-{}", "a".repeat(64)),
            "/runner-home/cache".to_string(),
        ),
        "python-pip.yml" => (
            revision("actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0"),
            format!(
                "setup-python-Linux-x64-python-3.12.0-pip-{}",
                "b".repeat(64)
            ),
            "/runner-home/cache".to_string(),
        ),
        "go.yml" => (
            revision("actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5"),
            format!(
                "setup-go-Linux-x64-ubuntu24.04-go-1.23.0-{}",
                "c".repeat(64)
            ),
            "/runner-home/cache".to_string(),
        ),
        "dotnet.yml" => (
            revision("actions/setup-dotnet@0f4a354dd5547a28c70b7853dbd95d5b67886e73"),
            format!("dotnet-cache-Linux-{}", "d".repeat(64)),
            "/runner-home/cache".to_string(),
        ),
        _ => (
            revision("actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880"),
            format!("setup-java-Linux-x64-maven-{}", "e".repeat(64)),
            "/runner-home/.m2/repository".to_string(),
        ),
    };
    let source = PathBuf::from("benchmarks/corpus-setup-restore").join(rel);
    let binding = Binding {
        run: "run0".into(),
        job: "test".into(),
        source: format!("{}:jobs.test.steps[0]", source.display()),
        workflow_sha256: format!("{:x}", Sha256::digest(fs::read(&source).unwrap())),
        action_revision: revision,
        path,
        primary_key: primary,
        version: Some("fixture-version".into()),
        berry_managed: None,
        additional: Vec::new(),
        evidence: "合成対照の明示仮定．実repositoryの観測ではない".into(),
    };
    (source, binding)
}

pub(super) fn compile_setup(rel: &str, mut restrictions: Restrictions) -> compiler::Compiled {
    let (source, binding) = setup_fixture(rel);
    restrictions.setup_cache_bindings = vec![binding];
    compiler::compile(parser::parse_workflows(&[source]).unwrap(), restrictions).unwrap()
}

/// `--setup-restore-failure` を立てたときの失敗事象。
/// 入変数そのものは CTL 式に書けないので、状態 latch 側を照会する。
const FAILED: &str = "setup_restore_failed_j0_s0";
const FAILED_INPUT: &str = "setup_restore_failure_j0_s0";

pub(super) fn atom(text: &str) -> String {
    workflow_smv::smv::atom(text)
}

fn outcome(step: usize, value: &str) -> String {
    format!("outcome_j0_s{step} = {}", atom(value))
}

/// 既定 off で、5 fixture の SMV・map.json が器導入前の基準値と byte 同一であること
/// （=`--setup-restore-failure` 等が off のとき模型に何も足さない）。
/// digest は 2026-12-10 の群3実装後に再実測した基準。再実測に至った公式修正:
/// - SC-1 訂正（レビュー指摘）: 公式の pip restoreKey は主キーから `-{hash}` を除いた
///   接頭辞で末尾ハイフなし（pip-cache.ts:71）。旧実装は hash だけ切って `...-pip-` を渡していた。
/// - setup binding の miss 出力（python-pip / java-maven の SMV）: 公式の cache-hit は
///   Boolean で miss でも false を書く（setup-python cache-distributor.ts:95、
///   setup-java cache.ts:269）。候補0件のとき空文字を返していた実装を修正。
///   map の差分（全 fixture）は Cache 操作の setup_binding フィールド追録と上記診断文。
/// - 2026-12-12（fix5・Cache 未知 member の保存時結線）: 保存存在条件を選択 IVAR 単体から
///   `and(選択, 未知生成機会の実行)` へ結線したため SMV digest が全 fixture で変化した
///   （node/python/go/dotnet は同一形で 39d0085→ecad24b3、java は dfd7d6b→eaedba65）。
///   差分はいずれも save_choice の結線行のみで map.json digest は 5 fixture 不変。
///   根拠は binding 込みの CLI 再現（scenario JSON の setup_cache_bindings で同一 Binding を
///   供給し fix4/fix5 で差分 14 行＝結線のみ・fix5 digest が本 pin と一致）。原本は
///   /Users/bob/stage3-fix5-run/fix6/g1/rst-*-bound.diff（g1-digest-audit.json）。
#[test]
fn setup_restore_failure_default_off_is_byte_identical() {
    // v5: 空相対名のCache領域を保存時に再抽選しない．旧pinと新pinの差分は
    // experiments/provenance/v5/pin_audit.py で更新式と不要IVARの除去だけと確認．
    let pinned = [
        (
            "node-v4.yml",
            "08552fe5c3c7e7affd3b948991e4add3f5a47684c88814c8e4902d02244a327b",
            "259b115a732deb29465e0f623a05b35d7059cb8b451c19da3279c957900395fd",
        ),
        (
            "python-pip.yml",
            "08552fe5c3c7e7affd3b948991e4add3f5a47684c88814c8e4902d02244a327b",
            // SC-1 訂正後（公式 restoreKey 接頭辞・末尾ハイフなし）の map 実測値。
            "969c2abd3d52ff1832e6a081526226c9b3216b4434aae1fdc648f0122f57df9d",
        ),
        (
            "go.yml",
            "08552fe5c3c7e7affd3b948991e4add3f5a47684c88814c8e4902d02244a327b",
            "e1cd048a456ca492443b070d1867bc5115066bedfd3bbe54c9813a6314ab9c24",
        ),
        (
            "dotnet.yml",
            "08552fe5c3c7e7affd3b948991e4add3f5a47684c88814c8e4902d02244a327b",
            "9668dafb91b20251d08aedb621fd06d8df7c0060a06d2e5396b2f9bfee166f6f",
        ),
        (
            "java-maven.yml",
            "0af41e868e363126e726771493369fc55ad72a07ed8bdd937bb1f5e8486cc8a7",
            // 2026-12-10 追加Cache接続（群3）: binding.additional の観測値が無い系統の
            // setup-cache-additional-unsupported 診断文が「操作を作らない（供給手順つき）」へ
            // 更新されたための map 差分。SMV は不変（この fixture は追加 Cache 操作を持たない）。
            "6a8adeac3abedcb2c4b15fb541a6d9b79545d0653a8680a30d5df6cee69eba8f",
        ),
    ];
    for (rel, smv, map) in pinned {
        let c = compile_setup(rel, Restrictions::default());
        assert_eq!(digest(&c.smv), smv, "{rel}: SMVが変化した");
        let json = String::from_utf8(serde_json::to_vec_pretty(&c.manifest).unwrap()).unwrap();
        assert_eq!(digest(&json), map, "{rel}: map.jsonが変化した");
        assert!(
            !c.smv.contains(FAILED),
            "{rel}: 既定 off で失敗事変が立っている"
        );
    }
}

/// on では失敗事変・診断・IR の帰属が Action 別に出て、bytes は変化する。
#[test]
fn setup_restore_failure_on_declares_the_event_per_action() {
    for (rel, mode, wording) in [
        ("node-v4.yml", SetupRestoreError::MainFail, "main step 失敗"),
        (
            "python-pip.yml",
            SetupRestoreError::WarnHitFalse,
            "警告継続・cache-hit=false",
        ),
        (
            "go.yml",
            SetupRestoreError::WarnUnset,
            "警告継続・cache-hit 未設定",
        ),
        ("dotnet.yml", SetupRestoreError::MainFail, "main step 失敗"),
        (
            "java-maven.yml",
            SetupRestoreError::MainFail,
            "main step 失敗",
        ),
    ] {
        let off = compile_setup(rel, Restrictions::default());
        let on = compile_setup(
            rel,
            Restrictions {
                setup_restore_failure: true,
                ..Default::default()
            },
        );
        assert_ne!(
            digest(&on.smv),
            digest(&off.smv),
            "{rel}: on でも bytes が不変"
        );
        assert!(
            on.smv.contains(FAILED_INPUT),
            "{rel}: 失敗事象の入変数が無い"
        );
        assert!(
            on.smv.contains(FAILED),
            "{rel}: 失敗事象の状態 latch が無い"
        );
        let diagnostics: Vec<&str> = on
            .manifest
            .ir
            .diagnostics
            .iter()
            .map(|d| d.message.as_str())
            .collect();
        assert!(
            diagnostics.iter().any(|m| m.contains(wording)),
            "{rel}: 公式の帰属の診断が無い: {diagnostics:?}"
        );
        let declared = on
            .manifest
            .ir
            .jobs
            .iter()
            .flat_map(|j| j.steps.iter())
            .flat_map(|s| s.operations.iter())
            .find_map(|op| match op {
                workflow_smv::ir::Operation::Cache { restore_error, .. } => *restore_error,
                _ => None,
            });
        assert_eq!(declared, Some(mode), "{rel}: IRの帰属が契約と違う");
    }
}

/// setup-node / setup-dotnet / setup-java：公式は restoreCache の例外を main まで伝播させる。
/// 操作成否を true に固定しても、失敗事変aloneで step が失敗する（後続は skip）。
#[test]
fn a_failed_restore_fails_the_step_for_node_dotnet_and_java() {
    let restrictions = Restrictions {
        operation_outcome: Some(true),
        setup_restore_failure: true,
        ..Default::default()
    };
    for rel in ["node-v4.yml", "dotnet.yml", "java-maven.yml"] {
        let f = Fixture::new();
        let c = compile_setup(rel, restrictions.clone());
        assert!(
            !additional_property(
                &f,
                &c,
                &format!("AG !({FAILED} & {})", outcome(0, "failure"))
            ),
            "{rel}: 復元失敗で main step が失敗しない"
        );
        assert!(
            additional_property(
                &f,
                &c,
                &format!("AG !({FAILED} & {})", outcome(0, "success"))
            ),
            "{rel}: 復元失敗で main step が成功している"
        );
        assert!(
            !additional_property(
                &f,
                &c,
                &format!("AG !({FAILED} & {})", outcome(1, "skipped"))
            ),
            "{rel}: 失敗後に後続 step が skip されない"
        );
        assert!(
            additional_property(
                &f,
                &c,
                &format!("AG !({FAILED} & {})", outcome(1, "success"))
            ),
            "{rel}: 失敗後に後続 step が成功している"
        );
    }
}

/// setup-python / setup-go：公式は例外を catch して警告し継続する（cache-hit の扱いだけ違う）。
#[test]
fn a_failed_restore_only_warns_for_python_and_go() {
    let restrictions = Restrictions {
        operation_outcome: Some(true),
        setup_restore_failure: true,
        ..Default::default()
    };
    for rel in ["python-pip.yml", "go.yml"] {
        let f = Fixture::new();
        let c = compile_setup(rel, restrictions.clone());
        assert!(
            !additional_property(
                &f,
                &c,
                &format!("AG !({FAILED} & {})", outcome(0, "success"))
            ),
            "{rel}: 復元失敗で step が失敗している（公式は警告継続）"
        );
        assert!(
            additional_property(
                &f,
                &c,
                &format!("AG !({FAILED} & {})", outcome(0, "failure"))
            ),
            "{rel}: 復元失敗が step 失敗へ変わっている"
        );
        assert!(
            !additional_property(
                &f,
                &c,
                &format!("AG !({FAILED} & {})", outcome(1, "success"))
            ),
            "{rel}: 警告継続後に後続 step が走らない"
        );
    }
}

/// `cache-hit` の値と post 保存の前提も公式どおり分ける。
/// python は失敗時に false を書き、state 書込みが restore の後なので post 保存の前提が消える。
/// go は失敗時に `cache-hit` を設定せず（＝空）、state は restore 前に書くので post 保存経路が残る。
#[test]
fn a_failed_restore_sets_cache_hit_and_post_save_per_official_action() {
    let restrictions = Restrictions {
        operation_outcome: Some(true),
        setup_restore_failure: true,
        ..Default::default()
    };
    let cases = [
        ("python-pip.yml", atom("false"), false),
        ("go.yml", atom(""), true),
    ];
    for (rel, hit, save_possible) in cases {
        let f = Fixture::new();
        let c = compile_setup(rel, restrictions.clone());
        assert!(
            !additional_property(&f, &c, &format!("AG !({FAILED} & cache_hit_j0_s0 = {hit})")),
            "{rel}: 失敗時の cache-hit が公式の値と違う（期待 {hit}）"
        );
        let armed = c
            .manifest
            .objects
            .iter()
            .map(|o| format!("{}_armed", o.id))
            .find(|name| c.smv.contains(name))
            .expect("post 保存の前提（armed）が無い");
        let reached = !additional_property(&f, &c, &format!("AG !({FAILED} & {armed})"));
        assert_eq!(
            reached, save_possible,
            "{rel}: 失敗時の post 保存の前提が公式と違う（期待 reachable={save_possible}）"
        );
    }
}

/// 審査 SC-2 の恒久対（修正前に失敗し、修正後に成功する）。
/// 完全一致在庫がある状態で復元例外が立っても、post 保存の準備（armed）が消えてはならない。
/// 公式 go: 主キー state を restore 前に書き（cache-restore.ts:38）、取得成功後に matched key を
/// 書く（:49）。cache-save.ts:68-82 は primaryKey===state のときだけ保存を諦める →
/// 例外時（matched state 無し）post は保存の試行対象になる（サービスが同名保存を受け付けるか
/// までではなく、試行経路そのものについて主張する）。
/// 公式 python: primaryKey を restore の後に書く（cache-distributor.ts:81）→
/// 例外時は post 保存の前提そのものが消える。
#[test]
fn sc2_exact_inventory_exception_keeps_go_post_attempt_and_drops_python_premise() {
    let restrictions_for = |key: String| Restrictions {
        operation_outcome: Some(true),
        setup_restore_failure: true,
        runs: vec![RunRestriction {
            run: "run0".into(),
            event: Some("push".into()),
            base_branch: Some("main".into()),
            default_branch: Some("main".into()),
            fork: Some(false),
            ..Default::default()
        }],
        cache_inventory: vec![workflow_smv::ir::CacheInventoryEntry {
            id: "inv0".into(),
            scope: workflow_smv::ir::CacheInventoryScope {
                branch: Some("main".into()),
                run: None,
            },
            key,
            path: "/runner-home/cache".into(),
            version: Some("fixture-version".into()),
            created_order: 0,
            untrusted: false,
            members: vec![workflow_smv::ir::CacheInventoryMember {
                relative_path: "marker.txt".into(),
                contents: vec!["c1".into()],
            }],
        }],
        cache_inventory_complete: true,
        ..Default::default()
    };
    let f = Fixture::new();

    // go: 例外 ∧ main成功は同時に到達し、例外 ∧ armed も到達する（post 試行は消えない）。
    let (source, binding) = setup_fixture("go.yml");
    let compiled = compiler::compile(parser::parse_workflows(&[source]).unwrap(), {
        let mut r = restrictions_for(binding.primary_key.clone());
        r.setup_cache_bindings = vec![binding];
        r
    })
    .unwrap();
    assert!(
        !additional_property(
            &f,
            &compiled,
            &format!("AG !({FAILED} & {})", outcome(0, "success"))
        ),
        "SC-2: go の例外と main 成功が同時に到達しない"
    );
    assert!(
        !additional_property(&f, &compiled, &format!("AG !({FAILED} & object_0_armed)")),
        "SC-2: 完全一致在庫下有効で例外時に post 保存の準備が消えている（review SC-2）"
    );

    // python: 例外 ∧ armed は到達しない（state の主キーが restore 後の書き込みなので前提が消える）。
    let (source, binding) = setup_fixture("python-pip.yml");
    let compiled = compiler::compile(parser::parse_workflows(&[source]).unwrap(), {
        let mut r = restrictions_for(binding.primary_key.clone());
        r.setup_cache_bindings = vec![binding];
        r
    })
    .unwrap();
    assert!(
        additional_property(&f, &compiled, &format!("AG !({FAILED} & object_0_armed)")),
        "SC-2: python の post 保存前提が例外時にも残っている"
    );
}
