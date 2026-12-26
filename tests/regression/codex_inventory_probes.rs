//! 独立レビュー（Codex）が差し出した検査の恒久テスト化（1巡目5件＋2巡目 CINV-3R/TEST1 の差分）。
//! 指摘 CINV-1〜CINV-3R と CINV-TEST1 の再現・回帰防止を兼ねる。YAMLは解析するだけで、workflow/Shellは実行しない。
//! `REVIEW_OUTPUT` を指定すると、model.smv・map.json・check.log・result.json をそのlabel配下へ保存する。
use serde_json::{Value, json};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::{env, fs};
use workflow_smv::{
    compiler,
    ir::{ModelInput, Operation, Restrictions},
    parser,
    smv::atom,
    verification,
};

static NEXT: AtomicUsize = AtomicUsize::new(0);

/// `version` は公式の `with:` 入力として偽装せず、既存IR上の検証用同値ラベルを明示的に束縛する。
fn bind_version(input: &mut ModelInput, version: Option<&str>) {
    for job in &mut input.jobs {
        for step in &mut job.steps {
            for op in &mut step.operations {
                if let Operation::Cache { version: slot, .. } = op {
                    *slot = version.map(str::to_owned);
                }
            }
        }
    }
}

fn dir(label: &str) -> PathBuf {
    // REVIEW_OUTPUT を指定したときだけ、label 配下へ model.smv 等を残す（証跡置き場）。
    // 未指定の通常実行は、実行ごとに違う一時dirを使い、check.log 既存エラーを避ける。
    let root = match env::var("REVIEW_OUTPUT") {
        Ok(value) => PathBuf::from(value),
        Err(_) => std::env::temp_dir().join(format!(
            "tbv-codex-probes-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        )),
    };
    let path = root.join(label);
    fs::create_dir_all(&path).unwrap();
    let _ = fs::remove_file(path.join("check.log"));
    path
}

/// 復元1件とread 2件を含む YAML。`path` だけを入れ替えて配置の違いを作る。
fn yaml(path: &str) -> String {
    format!(
        "on: [push, pull_request]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/restore@v4\n        with:\n          key: test-key\n          path: {path}\n      - run: a=$(cat deps-store/marker.txt)\n      - run: b=$(cat other/marker.txt)\n"
    )
}

fn entry(id: &str, scope: Value, order: i64, version: Option<&str>) -> Value {
    let mut value = json!({"id":id,"scope":scope,"key":"test-key","path":"deps-store",
        "created_order":order,"untrusted":false,"members":[{"relative_path":"marker.txt","contents":["inventory-A\n"]}]});
    if let Some(version) = version {
        value["version"] = json!(version);
    }
    value
}

fn compile(
    path: &Path,
    text: &str,
    event: &str,
    entries: Vec<Value>,
    version: Option<&str>,
) -> Result<compiler::Compiled, String> {
    let file = path.join("input.yml");
    fs::write(&file, text).unwrap();
    let mut input = parser::parse_workflows(&[file])?;
    bind_version(&mut input, version);
    let data = json!({"operation_outcome":true,
        "runs":[{"run":"run0","event":event,"base_branch":"main","default_branch":"main","fork":false}],
        "cache_inventory_complete":true,"cache_inventory":entries});
    fs::write(
        path.join("scenario.json"),
        serde_json::to_vec_pretty(&data).unwrap(),
    )
    .unwrap();
    let restrictions: Restrictions = serde_json::from_value(data).unwrap();
    let compiled = compiler::compile(input, restrictions);
    if let Err(error) = &compiled {
        fs::write(path.join("compile-error.txt"), error).unwrap();
    }
    compiled
}

fn check(
    path: &Path,
    mut compiled: compiler::Compiled,
    expressions: &[(&str, String)],
) -> verification::CheckResult {
    for (name, expression) in expressions {
        compiled.smv.push_str(&format!(
            "\nCTLSPEC NAME review_{name} := AG !({expression});\n"
        ));
    }
    let model = path.join("model.smv");
    fs::write(&model, &compiled.smv).unwrap();
    fs::write(
        path.join("model.smv.map.json"),
        serde_json::to_vec_pretty(&compiled.manifest).unwrap(),
    )
    .unwrap();
    let result = verification::verify(&model, &path.join("check.log"), 40).unwrap();
    fs::write(
        path.join("result.json"),
        serde_json::to_vec_pretty(&result).unwrap(),
    )
    .unwrap();
    println!(
        "{}: exit={:?}, nonempty={:?}",
        path.display(),
        result.exit_code,
        result.initial_states_nonempty
    );
    result
}

fn value(result: &verification::CheckResult, needle: &str) -> bool {
    let hits: Vec<_> = result
        .properties
        .iter()
        .filter(|property| property.expression.contains(needle))
        .collect();
    assert_eq!(hits.len(), 1, "query {needle}: {:?}", result.properties);
    hits[0].value
}

/// 復元stepが成功して次のstepへ移った時点だけを観測する（キャンセル後のスキップを拾わない）。
fn hit(value: &str) -> String {
    format!(
        "pc_j0 = s1 & conclusion_j0_s0 = {} & cache_hit_j0_s0 = {}",
        atom("success"),
        atom(value)
    )
}

/// 追記した到達可能性検査を1本だけ通した結果から、その検査の真偽を取り出す。
/// NuSMV は検査式を正規化して表示するため、模型自身の性質（`pc_j0` を含まない）と区別する。
fn review(result: &verification::CheckResult) -> bool {
    let hits: Vec<_> = result
        .properties
        .iter()
        .filter(|property| property.expression.contains("pc_j0"))
        .collect();
    assert_eq!(
        hits.len(),
        1,
        "追記検査を1件として取り出せない: {:?}",
        result.properties
    );
    hits[0].value
}

/// member 内容を入れ替えられる entry（どの在庫が選ばれたかを内容で判別するため）。
fn entry_with(
    id: &str,
    scope: Value,
    order: i64,
    version: Option<&str>,
    contents: &str,
    untrusted: bool,
) -> Value {
    let mut value = json!({"id":id,"scope":scope,"key":"test-key","path":"deps-store",
        "created_order":order,"untrusted":untrusted,
        "members":[{"relative_path":"marker.txt","contents":[contents]}]});
    if let Some(version) = version {
        value["version"] = json!(version);
    }
    value
}

/// 復元stepを2つ（`deps-store` と `other`）置く YAML。読み取りは両 path の marker file。
fn two_restore_yaml() -> String {
    "on: [push, pull_request]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/restore@v4\n        with:\n          key: test-key\n          path: deps-store\n      - uses: actions/cache/restore@v4\n        with:\n          key: test-key\n          path: other\n      - run: a=$(cat deps-store/marker.txt)\n      - run: b=$(cat other/marker.txt)\n"
        .to_string()
}

/// file 変数（内容・shared・untrusted）の SMV 名。
fn file_var(path: &str, suffix: &str) -> String {
    format!("file_j0_{}{suffix}", atom(path))
}

/// 対照: 明示して一致させた version では、成功後の復元は hit のみ（miss は混入しない）。
#[test]
fn control_explicit_matching_versions_restore_after_step() {
    let path = dir("control");
    let compiled = compile(
        &path,
        &yaml("deps-store"),
        "push",
        vec![entry("base", json!({"branch": "main"}), 0, Some("v1"))],
        Some("v1"),
    )
    .unwrap();
    let result = check(&path, compiled, &[("hit", hit("true")), ("miss", hit(""))]);
    assert_eq!(result.exit_code, Some(0));
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert!(!value(&result, "= v74727565"));
    assert!(
        value(&result, "= v)"),
        "正常完了した完全一致の復元後にmissが混入"
    );
}

/// CINV-1: 両側 version 未指定でも、一致可能性と不一致可能性の両方を残す。
#[test]
fn both_unknown_versions_preserve_mismatch_after_restore() {
    let path = dir("unknown-both");
    let compiled = compile(
        &path,
        &yaml("deps-store"),
        "push",
        vec![entry("base", json!({"branch": "main"}), 0, None)],
        None,
    )
    .unwrap();
    let result = check(&path, compiled, &[("hit", hit("true")), ("miss", hit(""))]);
    assert_eq!(result.exit_code, Some(0));
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert!(
        !value(&result, "= v74727565"),
        "未確定versionの一致可能性が消失"
    );
    assert!(!value(&result, "= v)"), "未確定versionの不一致可能性が消失");
}

/// CINV-2: base ブランチ在庫と同一PRの merge ref 在庫は別 scope なので併存できる。
#[test]
fn base_and_pr_scope_entries_can_coexist() {
    let path = dir("base-and-pr");
    let entries = vec![
        entry("base", json!({"branch": "main"}), 0, Some("v1")),
        entry("pr", json!({"run": "run0"}), 1, Some("v1")),
    ];
    let compiled = compile(
        &path,
        &yaml("deps-store"),
        "pull_request",
        entries,
        Some("v1"),
    );
    assert!(
        compiled.is_ok(),
        "baseとPR merge refは別scopeなのに拒否: {:?}",
        compiled.err()
    );
}

/// CINV-1: Cache 操作が 0 件でも、未指定 version の在庫だけで NuSMV が読めるモデルになる。
#[test]
fn inventory_without_cache_operations_generates_valid_model() {
    let path = dir("no-cache-operation");
    let compiled = compile(
        &path,
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: a=$(cat deps-store/marker.txt)\n",
        "push",
        vec![entry("base", json!({"branch": "main"}), 0, None)],
        None,
    )
    .unwrap();
    let result = check(&path, compiled, &[]);
    assert_eq!(
        result.exit_code,
        Some(0),
        "Cache操作なし＋version未指定在庫で不正SMV"
    );
    assert_eq!(result.initial_states_nonempty, Some(true));
}

/// CINV-3: 保存側 path と違う consumer path へ、初期在庫の内容を架空に移転しない。
#[test]
fn cache_archive_layout_is_not_relocated_to_consumer_path() {
    let path = dir("saved-layout");
    let compiled = compile(
        &path,
        &yaml("other"),
        "push",
        vec![entry("base", json!({"branch": "main"}), 0, Some("v1"))],
        Some("v1"),
    );
    let Ok(compiled) = compiled else {
        println!("明示したversion/配置前提の不整合を拒否した");
        return;
    };
    let wrong = format!(
        "pc_j0 = s1 & conclusion_j0_s0 = {} & file_j0_{}_content = {}",
        atom("success"),
        atom("/workspace/other/marker.txt"),
        atom("inventory-A\n")
    );
    let result = check(&path, compiled, &[("wrong_layout", wrong)]);
    assert_eq!(result.exit_code, Some(0));
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert!(
        value(
            &result,
            &format!("{}_content", atom("/workspace/other/marker.txt"))
        ),
        "保存側の配置からconsumer側へ架空の移転"
    );
}

/// CINV-3R: 配置が違う restore 点で取得を受理した後も、member は在庫の archive 配置側で追跡する。
/// 「restore 側 root へ書かない」だけでは、復元自体を消した実装も通ってしまうため、
/// archive 配置側の present・内容・shared・由来の到達を同時に要求する。
#[test]
fn differing_restore_path_preserves_saved_archive_layout_and_origin() {
    let path = dir("saved-layout-positive");
    let mut entry = entry("base", json!({"branch": "main"}), 0, Some("v1"));
    entry["untrusted"] = json!(true);
    let compiled = compile(&path, &yaml("other"), "push", vec![entry], Some("v1"))
        .expect("配置が違う restore 点を拒否している");
    // 診断が実装と食い違わないこと（展開先は archive 配置側だと明示させておく）。
    let layout: Vec<String> = compiled
        .manifest
        .ir
        .diagnostics
        .iter()
        .filter(|d| d.code == "cache-inventory-layout")
        .map(|d| d.message.clone())
        .collect();
    assert!(
        layout
            .iter()
            .any(|m| m.contains("other") && m.contains("archive 配置側へ展開")),
        "配置違い restore 点での展開先を診断に残していない: {layout:?}"
    );
    let saved = format!("file_j0_{}", atom("/workspace/deps-store/marker.txt"));
    let wrong = format!("file_j0_{}", atom("/workspace/other/marker.txt"));
    let after = format!("pc_j0 = s1 & conclusion_j0_s0 = {}", atom("success"));
    let present = format!(
        "{after} & {saved} & {saved}_content = {} & {saved}_shared & {saved}_untrusted",
        atom("inventory-A\n")
    );
    let misplaced = format!("{after} & {wrong}_content = {}", atom("inventory-A\n"));
    let result = check(
        &path,
        compiled,
        &[
            ("saved_original_path", present),
            ("wrong_other_path", misplaced),
        ],
    );
    assert_eq!(result.exit_code, Some(0));
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert!(
        value(&result, &format!("{wrong}_content")),
        "consumer 側 root へ架空の移転が混入した"
    );
    assert!(
        !value(&result, &format!("{saved}_content")),
        "保存側配置への復元と由来伝播まで消した（利用可能性の過小評価）"
    );
}

/// 復元stepを2つとも同じ配置（`deps-store`）に置いた YAML。未知versionの独立性を見るため。
fn double_restore_yaml() -> String {
    "on: [push, pull_request]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/restore@v4\n        with:\n          key: test-key\n          path: deps-store\n      - uses: actions/cache/restore@v4\n        with:\n          key: test-key\n          path: deps-store\n      - run: a=$(cat deps-store/marker.txt)\n"
        .to_string()
}

/// CINV-1 要求検査4: 明示して不一致にした version では、成功後の復元は miss のみとなる。
/// （一致させた対照は `control_explicit_matching_versions_restore_after_step`）
#[test]
fn explicit_mismatching_version_never_hits_after_restore() {
    let path = dir("explicit-mismatch");
    let compiled = compile(
        &path,
        &yaml("deps-store"),
        "push",
        vec![entry("base", json!({"branch": "main"}), 0, Some("v1"))],
        Some("v2"),
    )
    .unwrap();
    let result = check(&path, compiled, &[("hit", hit("true")), ("miss", hit(""))]);
    assert_eq!(result.exit_code, Some(0));
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert!(
        value(&result, "= v74727565"),
        "不一致と明示したversionでcache-hitが成立的になった"
    );
    assert!(
        !value(&result, "= v)"),
        "不一致と明示したversionでmissが消えた"
    );
}

/// 2つの復元stepの結果を同じ時点1本で限定する式（片方だけのhitでは両方hitの経路が通る）。
fn joint(step0: &str, step1: &str) -> String {
    format!(
        "pc_j0 = s2 & conclusion_j0_s0 = {} & conclusion_j0_s1 = {} & cache_hit_j0_s0 = {} & cache_hit_j0_s1 = {}",
        atom("success"),
        atom("success"),
        atom(step0),
        atom(step1)
    )
}

/// CINV-1 要求検査3 / CINV-TEST1: 未知versionが複数になっても、一致・不一致の取り得る分割を落とさない。
/// 復元step2つ（未知version 2個）＋未知versionの在庫1件で、hit/miss の4組合せを
/// 同じ時点の joint な式で限定して各経路の到達を確認する（単独hitの到達では両方hitの経路が通る）。
#[test]
fn unknown_two_restores_preserve_all_four_joint_hit_results() {
    for (label, step0, step1) in [
        ("hit-miss", "true", ""),
        ("miss-hit", "", "true"),
        ("hit-hit", "true", "true"),
        ("miss-miss", "", ""),
    ] {
        let path = dir(&format!("unknown-partitions-{label}"));
        let expression = joint(step0, step1);
        let compiled = compile(
            &path,
            &double_restore_yaml(),
            "push",
            vec![entry("base", json!({"branch": "main"}), 0, None)],
            None,
        )
        .unwrap();
        let result = check(&path, compiled, &[(label, expression)]);
        assert_eq!(result.exit_code, Some(0), "{label}: NuSMVが読めない");
        assert_eq!(result.initial_states_nonempty, Some(true));
        assert!(
            !review(&result),
            "未知versionの分割 {label} が模型から欠落した"
        );
    }
}

/// CINV-2 要求検査1: 同key/versionの base 在庫と同一PR在庫が併存し、同一PRの候補が選ばれる。
/// 内容を変えた2件のうち、復元されるのは merge ref 側の在庫だけであることまで確認する。
#[test]
fn same_pr_entry_is_chosen_over_base_entry() {
    let path = dir("base-and-pr-choice");
    let entries = vec![
        entry_with(
            "base",
            json!({"branch": "main"}),
            0,
            Some("v1"),
            "from-base\n",
            false,
        ),
        entry_with(
            "pr",
            json!({"run": "run0"}),
            1,
            Some("v1"),
            "from-pr\n",
            false,
        ),
    ];
    let compiled = compile(
        &path,
        &yaml("deps-store"),
        "pull_request",
        entries,
        Some("v1"),
    )
    .expect("baseとPR merge refは別scopeなのに拒否した");
    let chosen = format!(
        "pc_j0 = s1 & conclusion_j0_s0 = {} & {} = {}",
        atom("success"),
        file_var("/workspace/deps-store/marker.txt", "_content"),
        atom("from-pr\n")
    );
    let shadowed = chosen.replace(&atom("from-pr\n"), &atom("from-base\n"));
    let result = check(
        &path,
        compiled,
        &[("chosen", chosen), ("shadowed", shadowed)],
    );
    assert_eq!(result.exit_code, Some(0));
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert!(
        !value(&result, &atom("from-pr\n")),
        "同一PRの在庫が選ばれず復元されない"
    );
    assert!(
        value(&result, &atom("from-base\n")),
        "同一PRの在庫が base 在庫を優先していない（別scopeの候補が混入）"
    );
}

/// CINV-2 要求検査3: 同じ実scope/key/versionの在庫2件は、引き続き入力エラーで拒否する。
#[test]
fn duplicate_inventory_identity_is_rejected() {
    let path = dir("duplicate-identity");
    let error = compile(
        &path,
        &yaml("deps-store"),
        "push",
        vec![
            entry("first", json!({"branch": "main"}), 0, Some("v1")),
            entry("second", json!({"branch": "main"}), 1, Some("v1")),
        ],
        Some("v1"),
    )
    .err()
    .expect("同一 scope/key/version の在庫2件を拒否しなかった");
    assert!(
        error.contains("同一になり得る"),
        "拒否理由が不明確: {error}"
    );
}

/// CINV-3 要求検査1〜3: 在庫の archive 配置と同じ restore では内容が復元され、
/// 別 path の restore を追加してもその path へ内容・shared・untrusted を架空に現さない。
/// 別 path の restore があることだけで在庫利用全体を拒否していないことも同じ検査で見る。
#[test]
fn matching_layout_supplies_content_and_other_path_stays_unsupplied() {
    let path = dir("saved-layout-mixed");
    let compiled = compile(
        &path,
        &two_restore_yaml(),
        "push",
        vec![entry_with(
            "base",
            json!({"branch": "main"}),
            0,
            Some("v1"),
            "inventory-A\n",
            true,
        )],
        Some("v1"),
    )
    .unwrap();
    let success = format!("pc_j0 = s2 & conclusion_j0_s1 = {}", atom("success"));
    let supplied = format!(
        "{success} & {} = {}",
        file_var("/workspace/deps-store/marker.txt", "_content"),
        atom("inventory-A\n")
    );
    let relocated = supplied.replace(
        &atom("/workspace/deps-store/marker.txt"),
        &atom("/workspace/other/marker.txt"),
    );
    let shared = format!(
        "{success} & {}",
        file_var("/workspace/other/marker.txt", "_shared")
    );
    let origin = format!(
        "{success} & {}",
        file_var("/workspace/other/marker.txt", "_untrusted")
    );
    let result = check(
        &path,
        compiled,
        &[
            ("supplied", supplied),
            ("relocated", relocated),
            ("shared", shared),
            ("origin", origin),
        ],
    );
    assert_eq!(result.exit_code, Some(0));
    assert_eq!(result.initial_states_nonempty, Some(true));
    let other = atom("/workspace/other/marker.txt");
    assert!(
        !value(&result, &atom("/workspace/deps-store/marker.txt")),
        "同じ配置の restore で在庫内容が復元されていない（別 path の restore が供給を止めている）"
    );
    assert!(
        value(&result, &format!("{other}_content")),
        "保存側配置の内容を consumer path へ架空に転写している"
    );
    assert!(
        value(&result, &format!("{other}_shared")),
        "consumer path へ shared 旗が架空に立っている"
    );
    assert!(
        value(&result, &format!("{other}_untrusted")),
        "consumer path へ untrusted 由来が架空に立っている"
    );
}

#[test]
fn dependency_order_and_job_order_preserve_initial_cache_restore() {
    let base = dir("initial-cache-order");
    let compiled = compile(
        &base,
        &yaml("deps-store"),
        "pull_request",
        vec![
            entry("base", json!({"branch":"main"}), 0, Some("v1")),
            entry("pr", json!({"run":"run0"}), 1, Some("v1")),
        ],
        Some("v1"),
    )
    .unwrap();
    let model = base.join("ordered.smv");
    fs::write(&model, &compiled.smv).unwrap();
    fs::write(
        base.join("ordered.smv.map.json"),
        serde_json::to_vec(&compiled.manifest).unwrap(),
    )
    .unwrap();
    let inspect = |name: &str, flags: &[&str]| {
        let log = base.join(format!("{name}.log"));
        let result = std::process::Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
            .arg("verify")
            .arg(&model)
            .args(flags)
            .args(["--answers-only", "--log"])
            .arg(&log)
            .output()
            .unwrap();
        assert!(result.status.success(), "{result:?}");
        let text = fs::read_to_string(&log).unwrap();
        assert_eq!(text.contains("job_order_sha256:"), !flags.is_empty());
        let doc: Value = serde_json::from_slice(&result.stdout).unwrap();
        assert_eq!(doc["initial_states_nonempty"], true);
        assert_eq!(doc["ctl_initial_states_nonempty"], true);
        assert!(doc["properties"].as_array().is_some_and(|p| !p.is_empty()));
        doc["properties"].clone()
    };
    let ordinary = inspect("ordinary", &[]);
    assert_eq!(ordinary, inspect("job", &["--job-order"]));
    assert_eq!(ordinary, inspect("dep", &["--dependency-order"]));
    assert_eq!(compiled.smv, fs::read_to_string(model).unwrap());
}
