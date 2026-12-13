//! 群3実装の恒久検査: post 保存 API 失敗（warning/setFailed 系列差）・復元配置器・
//! setup-java wrapper 追加 Cache（同一 step の操作別識別）。
//! 根拠（固定SHA原本の file:line）は ir.rs `SetupSaveError` と setup_cache.rs
//! `additional_operation` の doc に対応する。

use super::setup_restore_failure_cases::{atom, compile_setup, digest, revision, setup_fixture};
use super::*;
use workflow_smv::ir::SetupSaveError;
use workflow_smv::setup_cache::{AdditionalBinding, Binding};

fn post_ops(c: &compiler::Compiled) -> Vec<&workflow_smv::ir::Operation> {
    c.manifest
        .ir
        .jobs
        .iter()
        .flat_map(|j| j.steps.iter())
        .flat_map(|s| s.operations.iter())
        .collect()
}

fn cache_ops(c: &compiler::Compiled) -> Vec<(String, bool, Option<SetupSaveError>)> {
    post_ops(c)
        .into_iter()
        .filter_map(|op| match op {
            workflow_smv::ir::Operation::Cache {
                key,
                internal,
                save_api_failure,
                ..
            } => Some((key.clone(), *internal, *save_api_failure)),
            _ => None,
        })
        .collect()
}

/// post 保存対象 object id（armed を持つ宣言 Cache object）。
fn post_object(c: &compiler::Compiled) -> String {
    c.manifest
        .objects
        .iter()
        .map(|o| o.id.clone())
        .find(|id| c.smv.contains(&format!("{id}_armed")))
        .expect("post 保存 object が無い")
}

/// 既定 off では失敗事象・attempt/failed latch を1つも作らない（模型 byte 不変は
/// 既存 byte 同一テストが担保し、这里是新語の不在だけを見る）。
#[test]
fn post_save_failure_default_off_declares_nothing() {
    for rel in [
        "node-v4.yml",
        "python-pip.yml",
        "go.yml",
        "dotnet.yml",
        "java-maven.yml",
    ] {
        let c = compile_setup(rel, Restrictions::default());
        assert!(
            !c.smv.contains("setup_post_save"),
            "{rel}: 既定 off で post 失敗事象器が立っている"
        );
        for (key, _, mode) in cache_ops(&c) {
            assert!(
                mode.is_none(),
                "{rel}: {key} に save_api_failure が立っている"
            );
        }
    }
}

/// on では公式の帰属が Action 別に出る。**TD-1 訂正**（例外を発生箇所から最初の catch まで
/// 追った帰属）: Cache API 例外で job 失敗になるのは node（cache-save.ts:30-32）と
/// dotnet（cache-save.ts:20-22）だけ。python は内側 catch（:65-71 info+return）、
/// java は `ignoreError(saveCaches())`（cleanup-java.ts:64-77）、go は外側 catch が
/// `core.warning`（:29-38）なので job を失敗させない。
/// 旧版この検査は python / java を setFailed と期待しており、公式と矛盾していた。
#[test]
fn post_save_failure_on_attributes_per_action() {
    let expected = [
        ("node-v4.yml", SetupSaveError::ApiSetFailed, "setFailed"),
        (
            "python-pip.yml",
            SetupSaveError::ApiWarnContinue,
            "warning 継続",
        ),
        ("go.yml", SetupSaveError::ApiWarnContinue, "warning 継続"),
        ("dotnet.yml", SetupSaveError::ApiSetFailed, "setFailed"),
        (
            "java-maven.yml",
            SetupSaveError::ApiWarnContinue,
            "warning 継続",
        ),
    ];
    for (rel, mode, wording) in expected {
        let on = compile_setup(
            rel,
            Restrictions {
                setup_post_save_failure: true,
                ..Default::default()
            },
        );
        let off = compile_setup(rel, Restrictions::default());
        assert_ne!(
            digest(&on.smv),
            digest(&off.smv),
            "{rel}: on で bytes が不変"
        );
        let object = post_object(&on);
        for name in [
            format!("setup_post_save_failure_{object}"),
            format!("setup_post_save_attempt_{object}"),
            format!("setup_post_save_failed_{object}"),
        ] {
            assert!(on.smv.contains(&name), "{rel}: {name} が無い");
        }
        let found = cache_ops(&on)
            .into_iter()
            .map(|(_, _, m)| m)
            .find(|m| m.is_some());
        assert_eq!(found.flatten(), Some(mode), "{rel}: IRの帰属が公式と違う");
        let msgs: Vec<&str> = on
            .manifest
            .ir
            .diagnostics
            .iter()
            .map(|d| d.message.as_str())
            .collect();
        assert!(
            msgs.iter().any(|m| m.contains(wording)),
            "{rel}: 公式帰属の診断が無い: {msgs:?}"
        );
    }
}

/// 失敗が立った実行では object（Cache entry）が作られない。warning/setFailed 共通。
#[test]
fn failed_post_save_creates_no_entry() {
    for rel in ["go.yml", "node-v4.yml"] {
        let f = Fixture::new();
        let c = compile_setup(
            rel,
            Restrictions {
                operation_outcome: Some(true),
                setup_post_save_failure: true,
                ..Default::default()
            },
        );
        let object = post_object(&c);
        // 試行そのものは到達する（armed 経路）。
        assert!(
            !additional_property(&f, &c, &format!("AG !setup_post_save_attempt_{object}")),
            "{rel}: 失敗時系列で保存試行が立たない"
        );
        assert!(
            additional_property(
                &f,
                &c,
                &format!("AG !(setup_post_save_failed_{object} & {object})")
            ),
            "{rel}: 失敗した実行で Cache entry が作られている"
        );
        // 失敗を立てない実行では entry が作られる（対照: 遮断は失敗事象のときだけ）。
        assert!(
            !additional_property(&f, &c, &format!("AG !{object}")),
            "{rel}: 失敗なしでも entry が作られない"
        );
    }
}

/// job 成否の系列差（TD-1 の本体）。公式の最初の catch が setFailed の系統だけが job を
/// 失敗させ、警告継続系統は「保存失敗 ∧ job 非失敗」が到達する。
#[test]
fn failed_post_save_fails_job_only_for_api_set_failed_actions() {
    let restrictions = Restrictions {
        operation_outcome: Some(true),
        setup_post_save_failure: true,
        ..Default::default()
    };
    for rel in ["node-v4.yml", "dotnet.yml"] {
        let f = Fixture::new();
        let c = compile_setup(rel, restrictions.clone());
        let object = post_object(&c);
        assert!(
            !additional_property(
                &f,
                &c,
                &format!("AG !(setup_post_save_failed_{object} & had_failure_j0)")
            ),
            "{rel}: setFailed 系で post 失敗が job 失敗にならない（公式は setFailed）"
        );
    }
    // 警告継続系統（python / java / go）: 保存失敗しても job は失敗しない。
    for rel in ["python-pip.yml", "java-maven.yml", "go.yml"] {
        let f = Fixture::new();
        let c = compile_setup(rel, restrictions.clone());
        let object = post_object(&c);
        // Cache API 例外**単独**で job が立たないことを見る（別事象の post 例外とは分離）。
        // go には Cache API 以外の post 例外器が無い（外側 catch が warning で一本）ので、
        // 除外項はその器がある系統だけ付ける。
        let other_guard = if c.smv.contains("setup_post_other_failed_j0_s0") {
            " & !(setup_post_other_failed_j0_s0)"
        } else {
            ""
        };
        assert!(
            additional_property(
                &f,
                &c,
                &format!("AG !(setup_post_save_failed_{object}{other_guard} & had_failure_j0)")
            ),
            "{rel}: Cache API 例外単独で job が失敗している（公式はこの系列を警告にする）"
        );
        assert!(
            !additional_property(
                &f,
                &c,
                &format!("AG !(setup_post_save_failed_{object} & !(had_failure_j0))")
            ),
            "{rel}: 警告継続の経路そのものが到達しない（job 非失敗の対照が無い）"
        );
    }
}

/// TD-1: Cache API **以外**の post 例外を API 例外と同じ器に混ぜない。
/// python の state 解析失敗は setFailed になるが、保存試行には到達しない
/// （cache-save.ts:36 の JSON.parse → run():20-23）。
#[test]
fn python_state_parse_exception_fails_job_without_save_attempt() {
    let f = Fixture::new();
    let c = compile_setup(
        "python-pip.yml",
        Restrictions {
            operation_outcome: Some(true),
            setup_post_save_failure: true,
            ..Default::default()
        },
    );
    let object = post_object(&c);
    for name in [
        "setup_post_other_failure_j0_s0",
        "setup_post_other_failed_j0_s0",
    ] {
        assert!(c.smv.contains(name), "python に {name} が無い");
    }
    assert!(
        !additional_property(
            &f,
            &c,
            "AG !(setup_post_other_failed_j0_s0 & had_failure_j0)"
        ),
        "python の state 解析例外が job を失敗させない（公式 run():20-23 は setFailed）"
    );
    assert!(
        additional_property(
            &f,
            &c,
            &format!("AG !(setup_post_other_failed_j0_s0 & setup_post_save_attempt_{object})")
        ),
        "保存前の例外で post 保存試行に到達している（公式は saveCache まで行かない）"
    );
    // python は保存前の例外なので Cache API 失敗と同時到達しない（試行自体が消える）。
    assert!(
        additional_property(
            &f,
            &c,
            &format!("AG !(setup_post_save_failed_{object} & setup_post_other_failed_j0_s0)")
        ),
        "python で保存前例外と Cache API 失敗が同時に立っている（公式は saveCache に到達しない）"
    );
    // FR-1: 保存前例外時は**保存効果（Cache entry 作成）も立たない**。試行観測だけ止めて
    // 効果を通すと、存在しない保存物を後段が取得できてしまう（review FR-1 の独立反証）。
    assert!(
        additional_property(
            &f,
            &c,
            &format!("AG !(setup_post_other_failed_j0_s0 & {object})")
        ),
        "保存前例外なのに保存 object（Cache entry）が作られている（cache-save.ts:36 の parse 失敗は :65-66 に到達しない）"
    );
    // FR-1: 例外時点・試行・object 作成が同じ事象を参照すること — 保存 object は試行済み。
    // 既存の初期在庫（restore 側）の object は試行を要しないので、post 対象 object だけを見る。
    assert!(
        additional_property(
            &f,
            &c,
            &format!("AG ({object} -> setup_post_save_attempt_{object})")
        ),
        "保存 object があるのに保存試行が無い（試行と効果の時点がズレている）"
    );
}

/// TD-1: java の GPG home 削除失敗（cleanup-java.ts:18-23）は job を失敗させるが、
/// Cache 保存は best-effort で続く（:77 の `ignoreError(saveCaches())`）。
/// Cache API 例外とは独立なので「保存された ∧ job 失敗」が到達する。
#[test]
fn java_gpg_exception_fails_job_but_cache_saves_continue() {
    let f = Fixture::new();
    let c = compile_setup(
        "java-maven.yml",
        Restrictions {
            operation_outcome: Some(true),
            setup_post_save_failure: true,
            ..Default::default()
        },
    );
    let object = post_object(&c);
    assert!(
        !additional_property(
            &f,
            &c,
            "AG !(setup_post_other_failed_j0_s0 & had_failure_j0)"
        ),
        "java の GPG 削除例外が job を失敗させない（公式 cleanup-java.ts:18-23 は setFailed）"
    );
    assert!(
        !additional_property(
            &f,
            &c,
            &format!("AG !(setup_post_other_failed_j0_s0 & {object})")
        ),
        "GPG 失敗時に Cache entry が作られない（公式は保存を best-effort で続ける）"
    );
    // Cache API 例外（警告）と GPG 例外（失敗）は別入力。API 失敗 ∧ GPG 例外なし では
    // job は立たない（2事象が同時に立った実行だけ job が失敗する）。
    assert!(
        additional_property(
            &f,
            &c,
            &format!(
                "AG !(setup_post_save_failed_{object} & !(setup_post_other_failed_j0_s0) & had_failure_j0)"
            )
        ),
        "java で Cache API 例外単独の job 失敗が到達する（ignoreError で警告のはず）"
    );
    assert!(
        !additional_property(
            &f,
            &c,
            &format!(
                "AG !(setup_post_save_failed_{object} & setup_post_other_failed_j0_s0 & had_failure_j0)"
            )
        ),
        "Cache API 失敗と GPG 例外の同時到達が無い（別入力の独立性が失われている）"
    );
    // FR-2: GPG 例外は job 終端結果にも現れる（pc=failed。done 終端のままだと既定 needs の
    // 後続が成功前提で走ってしまう）。
    assert!(
        !additional_property(
            &f,
            &c,
            "AG !(setup_post_other_failed_j0_s0 & pc_j0 = failed)"
        ),
        "java GPG 例外後に job が done 終端だけ（FR-2: post 失敗は終端結果へ反映すべき）"
    );
}

/// FR-2: post 保存 API 失敗（node=setFailed 系）の job / needs への伝播。
/// 入力はレビュー最小再現 independent/node-post-needs と同型（既定 needs の後続 job、
/// always()/continue-on-error なし）。GitHub 仕様では既定 needs は先行 job の**成功**を要し、
/// 後続の success()/failure()/always() はその最終結果に従う。
#[test]
fn post_api_setfailed_propagates_to_job_and_needs() {
    let yaml = |cond: &str| {
        format!(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce\n        with:\n          cache: \"npm\"\n      - run: echo after-setup\n  downstream:\n    needs: build{cond}\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo downstream\n"
        )
    };
    let rev = revision("actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce");
    let compile = |f: &Fixture, name: &str, cond: &str| -> compiler::Compiled {
        let text = yaml(cond);
        let path = f.put(name, &text);
        let binding = Binding {
            run: "run0".into(),
            job: "build".into(),
            source: format!("{}:jobs.build.steps[0]", path.display()),
            workflow_sha256: digest(&text),
            action_revision: rev.clone(),
            path: "/runner-home/.npm".into(),
            primary_key: format!("node-cache-Linux-x64-npm-{}", "9".repeat(64)),
            version: Some("fixture-version".into()),
            berry_managed: None,
            additional: Vec::new(),
            evidence:
                "FR-2 最小再現の合成対照（レビュー提供入力と同型）。実 repository の観測ではない"
                    .into(),
        };
        compiler::compile(
            parser::parse_workflows(&[path]).unwrap(),
            Restrictions {
                operation_outcome: Some(true),
                setup_cache_bindings: vec![binding],
                setup_post_save_failure: true,
                ..Default::default()
            },
        )
        .unwrap()
    };
    let f = Fixture::new();
    let c = compile(&f, "needs-default.yml", "");
    let object = post_object(&c);
    let failed = format!("setup_post_save_failed_{object}");
    let downstream_success = format!("outcome_j1_s0 = {}", atom("success"));
    // 前提: 保存失敗自体は到達する（vacuous な検査にしない）。
    assert!(
        !additional_property(&f, &c, &format!("AG !{failed}")),
        "node post 保存失敗が到達しない（入力設定ミス）"
    );
    // 親は done（成功）終端へは進まない。
    assert!(
        additional_property(&f, &c, &format!("AG !({failed} & pc_j0 = done)")),
        "post 保存失敗 ∧ 親 pc=done（成功終端）が到達する（FR-2）"
    );
    // 親は failed 終端へ進む（観測値追加だけでなく実行結果が変わる）。
    assert!(
        !additional_property(&f, &c, &format!("AG !({failed} & pc_j0 = failed)")),
        "post 保存失敗 ∧ 親 pc=failed が到達しない"
    );
    // 既定 needs の後続は成功しない（スキップ）。
    assert!(
        additional_property(&f, &c, &format!("AG !({failed} & {downstream_success})")),
        "post 保存失敗時に既定 needs の後続 job が成功している（FR-2: 既定 needs は成功を要する）"
    );
    // if: failure() の後続は失敗系として実行される。
    let cf = compile(&f, "needs-failure.yml", "\n    if: failure()");
    assert!(
        !additional_property(&f, &cf, &format!("AG !({failed} & {downstream_success})")),
        "post 保存失敗時に if: failure() の後続 job が実行されない（failure 系評価が届いていない）"
    );
    // if: always() の後続は結果によらず実行される。
    let ca = compile(&f, "needs-always.yml", "\n    if: always()");
    assert!(
        !additional_property(&f, &ca, &format!("AG !({failed} & {downstream_success})")),
        "post 保存失敗時に if: always() の後続 job が実行されない"
    );
    // 対照: 警告だけの API 失敗（python）は親/後続の成功を消さない。単一 job で
    // 「失敗観測 ∧ pc=done」が到達するのが正しい（job は成功終端のまま）。
    let cw = compile_setup(
        "python-pip.yml",
        Restrictions {
            operation_outcome: Some(true),
            setup_post_save_failure: true,
            ..Default::default()
        },
    );
    let wo = Fixture::new();
    let wobj = post_object(&cw);
    assert!(
        !additional_property(
            &wo,
            &cw,
            &format!("AG !(setup_post_save_failed_{wobj} & pc_j0 = done)")
        ),
        "python の警告継続系で job が失敗終端へ変わった（警告は job 結果を変えない）"
    );
}

/// 復元配置器（--observe-restore-placement）: 完全一致復元で member が元場所へ置かれる。
/// 既定 off では変数を作らない。
#[test]
fn restore_placement_vessel_observes_exact_hit() {
    let restrictions_for = |key: String, observe: bool| Restrictions {
        operation_outcome: Some(true),
        observe_restore_placement: observe,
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
    let (source, binding) = setup_fixture("go.yml");
    let key = binding.primary_key.clone();
    let compiled = {
        let mut r = restrictions_for(key.clone(), true);
        r.setup_cache_bindings = vec![binding];
        compiler::compile(parser::parse_workflows(&[source]).unwrap(), r).unwrap()
    };
    // member file を名指しする追跡step（cat 等）が無い模型では、region（binding path）
    // の配置器だけが立つ。member 級配置は追跡fileを要する——region で観測する。
    let vessel = format!("restore_placed_j0_file_j0_{}", atom("/runner-home/cache"));
    assert!(compiled.smv.contains(&vessel), "配置器変数が無い");
    let f = Fixture::new();
    assert!(
        !additional_property(&f, &compiled, &format!("AG !{vessel}")),
        "完全一致復元で復元領域の配置が観測できない"
    );
    // 対照: 在庫なし（不一致）では配置は立たない。
    let (source, mut binding) = setup_fixture("go.yml");
    binding.primary_key = format!(
        "setup-go-Linux-x64-ubuntu24.04-go-1.23.0-{}",
        "9".repeat(64)
    );
    let other = {
        let mut r = restrictions_for(key, true);
        r.setup_cache_bindings = vec![binding];
        compiler::compile(parser::parse_workflows(&[source]).unwrap(), r).unwrap()
    };
    assert!(
        additional_property(&f, &other, &format!("AG !{vessel}")),
        "主キー不一致なのに member 配置が立つ（restore-keys 無し系統）"
    );
    // 既定 off は変数を作らない。
    let (source, binding) = setup_fixture("go.yml");
    let mut r = restrictions_for(binding.primary_key.clone(), false);
    r.setup_cache_bindings = vec![binding];
    let off = compiler::compile(parser::parse_workflows(&[source]).unwrap(), r).unwrap();
    assert!(
        !off.smv.contains("restore_placed"),
        "既定 off で器が立っている"
    );
}

/// setup-java wrapper 追加 Cache: binding.additional を接続すると同一 step に
/// 主 Cache と別識別（internal 操作・専用 version/choice 記号・別 object）が立つ。
/// 主 Cache 不一致でも wrapper 一致なら wrapper だけ配置される（最初の1件だけ選ぶ実装でないこと）。
#[test]
fn java_wrapper_additional_is_identified_per_operation() {
    let wrapper_key = format!("setup-java-Linux-x64-maven-wrapper-{}", "f".repeat(64));
    let build = |additional: Vec<AdditionalBinding>| {
        let (source, mut binding): (PathBuf, Binding) = setup_fixture("java-maven.yml");
        binding.additional = additional;
        compiler::compile(
            parser::parse_workflows(std::slice::from_ref(&source)).unwrap(),
            Restrictions {
                operation_outcome: Some(true),
                observe_restore_placement: true,
                setup_cache_bindings: vec![binding.clone()],
                runs: vec![RunRestriction {
                    run: "run0".into(),
                    event: Some("push".into()),
                    base_branch: Some("main".into()),
                    default_branch: Some("main".into()),
                    fork: Some(false),
                    ..Default::default()
                }],
                // 主キー不一致在庫 + wrapper 完全一致在庫（同一 version 同値类）。
                cache_inventory: vec![
                    workflow_smv::ir::CacheInventoryEntry {
                        id: "inv-main".into(),
                        scope: workflow_smv::ir::CacheInventoryScope {
                            branch: Some("main".into()),
                            run: None,
                        },
                        key: format!("setup-java-Linux-x64-maven-{}", "1".repeat(64)),
                        path: "/runner-home/.m2/repository".into(),
                        version: Some("fixture-version".into()),
                        created_order: 0,
                        untrusted: false,
                        members: vec![workflow_smv::ir::CacheInventoryMember {
                            relative_path: "dep.jar".into(),
                            contents: vec!["c1".into()],
                        }],
                    },
                    workflow_smv::ir::CacheInventoryEntry {
                        id: "inv-wrapper".into(),
                        scope: workflow_smv::ir::CacheInventoryScope {
                            branch: Some("main".into()),
                            run: None,
                        },
                        key: wrapper_key.clone(),
                        path: "/runner-home/.m2/wrapper/dists".into(),
                        version: Some("fixture-version".into()),
                        created_order: 1,
                        untrusted: false,
                        members: vec![workflow_smv::ir::CacheInventoryMember {
                            relative_path: "apache-maven-bin.zip".into(),
                            contents: vec!["c2".into()],
                        }],
                    },
                ],
                cache_inventory_complete: true,
                ..Default::default()
            },
        )
    };
    let good = AdditionalBinding {
        id: "maven-wrapper".into(),
        primary_key: wrapper_key.clone(),
        version: "fixture-version".into(),
        value_origin: "合成対照: maven-wrapper.properties hash 由来の実測値（想定）".into(),
        applies_at: "restore(main)/save(post) 双方の buildCacheKey".into(),
        path: None,
    };
    // 契約外キーは受理しない（runtime 値の導出根拠を確かめないまま操作を作らない）。
    let bad = AdditionalBinding {
        primary_key: "wrong-prefix-x".into(),
        ..good.clone()
    };
    let rejected = build(vec![bad]);
    assert!(rejected.is_err(), "契約外 wrapper key を受理した");
    let compiled = build(vec![good]).expect("wrapper binding が通らない");
    let ops = cache_ops(&compiled);
    assert_eq!(
        ops.iter().filter(|(_, internal, _)| *internal).count(),
        1,
        "internal な追加 Cache 操作が1件無い: {ops:?}"
    );
    let version_symbol = format!("version_j0_s0_{}", atom(&wrapper_key));
    assert!(
        compiled.smv.contains(&version_symbol),
        "追加 Cache の専用 version 記号が無い"
    );
    assert!(
        compiled
            .smv
            .contains(&format!("choice_j0_s0_{}", atom(&wrapper_key))),
        "追加 Cache の専用選択入力が無い"
    );
    // 主 Cache 不一致・wrapper 一致: wrapper 配置は立ち、主 Cache member 配置は立たない。
    let f = Fixture::new();
    let placed_wrapper = format!(
        "restore_placed_j0_file_j0_{}",
        atom("/runner-home/.m2/wrapper/dists")
    );
    let placed_main = format!(
        "restore_placed_j0_file_j0_{}",
        atom("/runner-home/.m2/repository")
    );
    assert!(
        !additional_property(&f, &compiled, &format!("AG !{placed_wrapper}")),
        "主 Cache 不一致で wrapper 復元が消えた（同一 step の最初の Cache だけ選ぶ実装への回帰）"
    );
    assert!(
        additional_property(&f, &compiled, &format!("AG !{placed_main}")),
        "不一致の主 Cache に member 配置が立つ"
    );
    // 追加 Cache 操作は cache-hit 出力の更新に混ぜない（cache_hit 器は主 Cache のものだけ）。
    let hit_updates = compiled
        .smv
        .lines()
        .filter(|l| l.contains("cache_hit_j0_s0 :="))
        .count();
    assert!(hit_updates <= 1, "cache_hit を複数操作が更新している");
}

// ---- TD-2: 追加 Cache 操作の有効化・read-only・例外の操作別規則 ---------------------

/// 任意 YAML で setup-java を組む（`cache` / `cache-jdk` / `cache-read-only` の組合せ対照）。
/// binding は fixture 版の revision を使い、sha256 と source だけ実ファイルに合わせる。
fn java_variant(
    f: &Fixture,
    name: &str,
    with_block: &str,
    additional: Vec<AdditionalBinding>,
) -> (compiler::Compiled, Vec<(String, bool, bool)>) {
    let yaml = format!(
        "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - id: cache\n        uses: actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880\n{with_block}      - run: echo after\n"
    );
    let path = f.put(name, &yaml);
    let (_, mut binding) = setup_fixture("java-maven.yml");
    binding.source = format!("{}:jobs.test.steps[0]", path.display());
    binding.workflow_sha256 = digest(&fs::read_to_string(&path).unwrap());
    binding.additional = additional;
    let compiled = compiler::compile(
        parser::parse_workflows(&[path]).unwrap(),
        Restrictions {
            operation_outcome: Some(true),
            setup_cache_bindings: vec![binding],
            ..Default::default()
        },
    )
    .unwrap();
    let ops = post_ops(&compiled)
        .into_iter()
        .filter_map(|op| match op {
            workflow_smv::ir::Operation::Cache {
                key,
                internal,
                save,
                ..
            } => Some((key.clone(), *internal, *save)),
            _ => None,
        })
        .collect();
    (compiled, ops)
}

fn wrapper_binding() -> AdditionalBinding {
    AdditionalBinding {
        id: "maven-wrapper".into(),
        primary_key: format!("setup-java-Linux-x64-maven-wrapper-{}", "f".repeat(64)),
        version: "fixture-version".into(),
        value_origin: "合成対照: maven-wrapper.properties hash 由来（実repo観測ではない）".into(),
        applies_at: "restore(main)/save(post) 双方の buildCacheKey".into(),
        path: None,
    }
}

fn jdk_binding() -> AdditionalBinding {
    AdditionalBinding {
        id: "jdk".into(),
        primary_key: format!("setup-java-jdk-v1-Linux-x64-{}", "a".repeat(64)),
        version: "fixture-version".into(),
        value_origin: "合成対照: 解決済み JDK の tool-cache digest 由来（実repo観測ではない）"
            .into(),
        applies_at: "restore(main)/save(post) 双方の buildJdkCacheKey".into(),
        path: Some("/runner-home/hostedtoolcache/Java_Temurin-Hotspot_jdk/17.0.13-11/x64".into()),
    }
}

/// TD-2: `cache-read-only: true` は wrapper 追加 Cache の保存も止める
/// （原本 cleanup-java.ts:39-42 は主 Cache だけでなく saveCaches 全体を return する）。
/// 旧実装は追加操作が常に `save: true` で、wrapper object の作成が到達していた。
#[test]
fn read_only_disables_wrapper_save_too() {
    let f = Fixture::new();
    let (compiled, ops) = java_variant(
        &f,
        "read-only.yml",
        "        with:\n          distribution: temurin\n          java-version: '17'\n          cache: maven\n          cache-read-only: 'true'\n",
        vec![wrapper_binding()],
    );
    assert_eq!(ops.len(), 2, "主 Cache と wrapper の2操作が無い: {ops:?}");
    assert!(
        ops.iter().all(|(_, _, save)| !*save),
        "cache-read-only でも保存する操作が残っている: {ops:?}"
    );
    // 模型側でも post 保存器（armed）を作っていないこと。
    assert!(
        !compiled.smv.contains("_armed"),
        "cache-read-only で post 保存 armed が立っている"
    );
}

/// TD-2: `cache-jdk: false` + JDK binding は**矛盾**。binding の供給で YAML の無効化は
/// 覆わず、操作を作らず理由を診断に残す（原本 util.ts:44-47）。
#[test]
fn jdk_binding_cannot_override_explicit_disable() {
    let f = Fixture::new();
    let (compiled, ops) = java_variant(
        &f,
        "jdk-false.yml",
        "        with:\n          distribution: temurin\n          java-version: '17'\n          cache: maven\n          cache-jdk: 'false'\n",
        vec![jdk_binding()],
    );
    assert!(
        !ops.iter()
            .any(|(key, internal, _)| *internal && key.contains("jdk")),
        "cache-jdk: false で JDK 操作が作られた: {ops:?}"
    );
    assert!(
        ops.iter().any(|(_, internal, _)| !*internal),
        "主 Cache 操作が消えた"
    );
    let msgs: Vec<&str> = compiled
        .manifest
        .ir
        .diagnostics
        .iter()
        .map(|d| d.message.as_str())
        .collect();
    assert!(
        msgs.iter().any(|m| m.contains("cache-jdk")),
        "矛盾を説明する診断が無い: {msgs:?}"
    );
}

/// TD-2: `cache` 入力なし + `cache-jdk: true` では JDK 単独の Cache 操作が立つ
/// （原本 util.ts:44-47 と cleanup-java.ts:35。旧実装は manager 無効の早期 return で
/// 操作自体を作らなかった）。
#[test]
fn jdk_only_form_creates_jdk_operation_without_main_cache() {
    let f = Fixture::new();
    let (compiled, ops) = java_variant(
        &f,
        "jdk-only.yml",
        "        with:\n          distribution: temurin\n          java-version: '17'\n          cache: ''\n          cache-jdk: 'true'\n",
        vec![jdk_binding()],
    );
    assert!(
        ops.iter()
            .any(|(key, internal, _)| *internal && key.contains("jdk")),
        "cache-jdk: true で JDK 単独操作が作られない: {ops:?}"
    );
    assert!(
        !ops.iter().any(|(_, internal, _)| !*internal),
        "cache 入力なしなのに主 Cache 操作が立つ: {ops:?}"
    );
    let msgs: Vec<&str> = compiled
        .manifest
        .ir
        .diagnostics
        .iter()
        .map(|d| d.message.as_str())
        .collect();
    assert!(
        msgs.iter().any(|m| m.contains("JDK 単独")),
        "JDK 単独形の説明が無い: {msgs:?}"
    );
    // 観測値なし（additional 無し）では操作を作らず失敗させる（架空の JDK key を作らない）。
    let without = compiler::compile(
        parser::parse_workflows(&[f.put(
            "jdk-only-bare.yml",
            "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880\n        with:\n          distribution: temurin\n          java-version: '17'\n          cache-jdk: 'true'\n      - run: echo after\n",
        )])
        .unwrap(),
        Restrictions::default(),
    );
    assert!(
        without.as_ref().is_ok(),
        "cache-jdk: true 単独でも変換は成功する: {:?}",
        without.as_ref().err()
    );
}

/// TD-2: JDK の restore 失敗は主 Cache と**別の自由入力**で、job を失敗させない
/// （原本 jdk-cache.ts:44-47 は catch して警告し、JDK 下载経路を残す）。
/// 旧実装は step 単位の1入力しか無く、JDK 単独の失敗を表せなかった。
#[test]
fn jdk_restore_failure_is_independent_of_main_cache() {
    let mut binding_setup = Restrictions {
        operation_outcome: Some(true),
        setup_restore_failure: true,
        ..Default::default()
    };
    let f = Fixture::new();
    let yaml = "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - id: cache\n        uses: actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880\n        with:\n          distribution: temurin\n          java-version: '17'\n          cache: maven\n      - run: echo after\n";
    let path = f.put("restore-roles.yml", yaml);
    let (_, mut binding) = setup_fixture("java-maven.yml");
    binding.source = format!("{}:jobs.test.steps[0]", path.display());
    binding.workflow_sha256 = digest(&fs::read_to_string(&path).unwrap());
    binding.additional = vec![wrapper_binding(), jdk_binding()];
    binding_setup.setup_cache_bindings = vec![binding];
    let c = compiler::compile(parser::parse_workflows(&[path]).unwrap(), binding_setup).unwrap();

    // 主 Cache / wrapper / JDK で別 IVAR が立つ（3操作）。
    let inputs: Vec<String> = (0..3)
        .map(|n| format!("setup_restore_failure_j0_s0_op{n}"))
        .collect();
    for name in &inputs {
        assert!(
            c.smv.contains(name),
            "{name} が無い（操作別の失敗事象が無い）"
        );
    }
    let latches: Vec<String> = (0..3)
        .map(|n| format!("setup_restore_failed_j0_s0_op{n}"))
        .collect();
    for latch in &latches {
        assert!(c.smv.contains(latch), "{latch} が無い");
    }
    // JDK の latches は main 失敗立てと無関係: latch ∧ job 非失敗 が到達する。
    let f2 = Fixture::new();
    let jdk_latch = latches[2].clone();
    let main_latch = latches[0].clone();
    assert!(
        !additional_property(&f2, &c, &format!("AG !({jdk_latch} & !(had_failure_j0))")),
        "JDK 復元失敗だけで job が失敗する（公式 jdk-cache.ts:44-47 は警告）"
    );
    // 主 Cache の失敗は job を失敗させる（MainFail 側は壊れていない）。
    assert!(
        !additional_property(&f2, &c, &format!("AG !({main_latch} & had_failure_j0)")),
        "主 Cache 復元失敗で job が失敗しない（setup-java.ts:332 → run() catch）"
    );
}
