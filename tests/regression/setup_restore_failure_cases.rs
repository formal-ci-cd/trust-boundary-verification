use super::*;
use sha2::{Digest, Sha256};
use workflow_smv::ir::SetupRestoreError;
use workflow_smv::setup_cache::Binding;

fn digest(text: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(text.as_bytes());
    hasher
        .finalize()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

/// 契約表（2系統）から revision を引く。テスト側でrevisionを写すと表の更新に追従しないので引く。
fn revision(reference: &str) -> String {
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
fn setup_fixture(rel: &str) -> (PathBuf, Binding) {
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
        evidence: "合成対照の明示仮定．実repositoryの観測ではない".into(),
    };
    (source, binding)
}

fn compile_setup(rel: &str, mut restrictions: Restrictions) -> compiler::Compiled {
    let (source, binding) = setup_fixture(rel);
    restrictions.setup_cache_bindings = vec![binding];
    compiler::compile(parser::parse_workflows(&[source]).unwrap(), restrictions).unwrap()
}

/// `--setup-restore-failure` を立てたときの失敗事象。
/// 入変数そのものは CTL 式に書けないので、状態 latch 側を照会する。
const FAILED: &str = "setup_restore_failed_j0_s0";
const FAILED_INPUT: &str = "setup_restore_failure_j0_s0";

fn atom(text: &str) -> String {
    workflow_smv::smv::atom(text)
}

fn outcome(step: usize, value: &str) -> String {
    format!("outcome_j0_s{step} = {}", atom(value))
}

/// 既定 off で、5 fixture の SMV・map.json が `--setup-restore-failure` 導入前と byte 同一。
/// digest は commit 02af863（本機能導入前）のコンパイラ実測値。
#[test]
fn setup_restore_failure_default_off_is_byte_identical() {
    let pinned = [
        (
            "node-v4.yml",
            "39d00858ee8173d63680b1ed559ef5540056156830546e35890e4836699f7b9d",
            "97a2a23c6bff02c17dd59330e7b303ab761f22d026049c7e5e7778fc03f32d7e",
        ),
        (
            "python-pip.yml",
            "e38de91c7ab84d33426be40cc3d3c9197eefbb78b896ba3d679f013a3bd835c0",
            "4224ff04737b1d5706a357a2bc2c5a14ab6311cf0ef939397aacdab2c0fa07b3",
        ),
        (
            "go.yml",
            "39d00858ee8173d63680b1ed559ef5540056156830546e35890e4836699f7b9d",
            "e71bbb30dc5486170c9fa19e4b94ff2f8f6fc60adaf3a5b027081005db3251a8",
        ),
        (
            "dotnet.yml",
            "39d00858ee8173d63680b1ed559ef5540056156830546e35890e4836699f7b9d",
            "651540c3239cc77fb8c8be3faf88d548afb67122882dc1cbfe9cbcdeb817cba6",
        ),
        (
            "java-maven.yml",
            "f2c78082cedcfec422767dcd51f982452eeda9f26a0ca794c3a83963f48f3253",
            "56e7b0b86591c93fb5678cc7b9d906b8f3e4c5df00d80957cae452a9a5541c1c",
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
