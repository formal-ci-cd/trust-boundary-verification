//! `hashFiles()` と `runner.os` を含む Cache key を評価点（run・展開後job・step・input）で
//! 1値へ解決する増分の回帰検査．
//! 規則の出所は `outputs/hashfiles-cache-key-2026-12-04/hashfiles-cache-key-design-v2.md`
//! （判断 D1〜D9・入力schema E1〜E9）と `hashfiles-cache-key-design-review-v2.json`（IMP-1〜IMP-5）．
//! 実workflowや入力Shellは実行せず，生成モデルの構造と診断だけを見る．
//! fixture 実値は `experiments/expected-behavior/fixtures/cache-inventory.md` の EB-CACHE-01 /
//! EB-CACHE-02 の期待 key に揃え，検査側は runner の集約規則を独立に再現して突き合わせる．
//!
//! 検査群の対応は次のとおり．
//! - `derived_key_resolves_from_model_written_file`（EB-CACHE-01相当・derived と runner.os）
//! - `edited_lock_content_gives_the_pr_edited_key`（EB-CACHE-02相当・1変更で別key）
//! - `later_write_does_not_change_earlier_evaluation_point`（評価点以前のみを使う）
//! - `empty_match_gives_empty_aggregate_and_stays_visible`（一致0件は空文字で診断に残す）
//! - `supplied_content_confirms_and_premise_is_labelled`（突合と明示前提の分離）
//! - `supply_cannot_invent_a_missing_file` / `known_content_mismatch_is_a_model_conflict`
//!   / `unknown_file_content_is_not_made_derived_by_supply`（IMP-1）
//! - `checkout_before_evaluation_keeps_key_unknown`（模型が追跡しない生成元）
//! - `restore_keys_resolve_per_element`（IMP-3 要素単位で解決し状態を分ける）
//! - `resolved_key_decides_inventory_matching`（解決後 key で供給在庫との一致・不一致を決める）
//! - `static_and_selector_keys_are_untouched`（IMP-5 既存の意味を変えない）
//! - `malformed_cache_key_inputs_are_rejected`（E1〜E9）
//! - `cli_refuses_bad_cache_keys_before_writing_model`（scenario JSON経由で exit 1）
//! - `omitted_cache_keys_keep_model_bytes`（既定値で従来モデルと byte 同一）
//!
//! 設計 §12.3 の受け入れ条件 5件は名前で対応させる．
//! - `key_eval_point_ordering`（restore／独立 cache／combined の post の評価点順）
//! - `key_writer_skip_or_unknown`（writer の skip・失敗・未知処理で単一値を導出しない）
//! - `key_match_set_boundaries`（検索 root の重複、除外、`..`、兄弟順、一致0件、OS 依存）
//! - `key_supply_rejections`（重複宣言・run・pattern・件数・供給content・供給value の矛盾）
//! - `key_eb_segment_report`（§11 の段1・段2・段3だけ結び、段4・段5は未達として残す）
use super::*;
use sha2::{Digest as _, Sha256};
use workflow_smv::{compiler, ir::Restrictions, parser};

/// EB-CACHE-01 の `Cargo.lock` 内容（`echo` は末尾に改行を付ける）．
const LOCK_A: &str = "lock-content-A\n";
/// EB-CACHE-02 の PR で編集された `Cargo.lock` 内容．
const LOCK_B: &str = "lock-content-B-pr-edited\n";
/// fixture EB-CACHE-01 に書かれた期待 key 実値．
const EXPECTED_KEY_A: &str =
    "Linux-cargo-f8797a6753c79c053a5082ad62b1a7eac71bab6f354324bc77991abd407c0c0a";
/// fixture EB-CACHE-02 の期待 key 実値．
const EXPECTED_KEY_B: &str =
    "Linux-cargo-4db0b153d3f88c0ae56849f20bd1c4272aa131c8c210af732cb8fd7882617a45";
/// EB-CACHE-01 と同じ形の primary key テンプレート．
const KEY_TEMPLATE: &str = "${{ runner.os }}-cargo-${{ hashFiles('**/Cargo.lock') }}";
/// 模型内の書込み（内容が決まる）．
const WRITE_A: &str = "      - run: echo \"lock-content-A\" > Cargo.lock\n";
const WRITE_B: &str = "      - run: echo \"lock-content-B-pr-edited\" > Cargo.lock\n";
/// 到達するとは限らない書込み（内容を決められない）．
const COND_WRITE_A: &str = "      - if: github.event_name == 'pull_request'\n        run: echo \"lock-content-A\" > Cargo.lock\n";
/// 模型が中身を把握できない生成元．
/// 別 path の条件付き書込み（primary の一致集合は閉じたまま、restore-keys 側だけ開く）。
const COND_WRITE_SUB: &str = "      - if: github.event_name == 'pull_request'\n        run: echo \"sub-lock\" > sub/Cargo.lock\n";
/// `**` を使わない primary key（`sub/Cargo.lock` を一致集合に含めない）。
const KEY_ROOT: &str = "${{ runner.os }}-cargo-${{ hashFiles('Cargo.lock') }}";
const CHECKOUT: &str = "      - uses: actions/checkout@v4\n";

/// runner の集約規則 `sha256(concat(inner_i))` を検査側で独立に再現する．
fn aggregate(contents: &[&str]) -> String {
    let joined: Vec<u8> = contents
        .iter()
        .flat_map(|content| Sha256::digest(content.as_bytes()).to_vec())
        .collect();
    let mut hasher = Sha256::new();
    hasher.update(&joined);
    hasher
        .finalize()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}
fn sha256_hex(text: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(text.as_bytes());
    hasher
        .finalize()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}
/// `hashFiles` を含む primary key の cache step。
fn cache_step(key: &str) -> String {
    format!(
        "      - uses: actions/cache@v4\n        with:\n          path: deps-store\n          key: {key}\n"
    )
}
/// `restore-keys` は YAML の block scalar（1行が1候補）で受け取る．
fn cache_step_with_restore(key: &str, restore_block: &str) -> String {
    format!(
        "      - uses: actions/cache@v4\n        with:\n          path: deps-store\n          key: {key}\n{restore_block}"
    )
}
fn workflow(steps: &str, cache: &str) -> String {
    format!(
        "name: HF\non: pull_request\npermissions:\n  contents: read\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n{steps}{cache}"
    )
}
fn compile(f: &Fixture, yaml: &str, restrictions: Restrictions) -> compiler::Compiled {
    let source = f.put("hf.yml", yaml);
    compiler::compile(parser::parse_workflows(&[source]).unwrap(), restrictions).unwrap()
}
fn compile_err(f: &Fixture, yaml: &str, restrictions: Restrictions) -> String {
    let source = f.put("hf.yml", yaml);
    match compiler::compile(parser::parse_workflows(&[source]).unwrap(), restrictions) {
        Err(message) => message.to_string(),
        Ok(_) => panic!("不正入力を拒否した"),
    }
}
fn codes(compiled: &compiler::Compiled) -> Vec<String> {
    let mut out: Vec<String> = compiled
        .manifest
        .ir
        .diagnostics
        .iter()
        .map(|d| d.code.clone())
        .collect();
    out.sort();
    out.dedup();
    out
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
fn object_names(compiled: &compiler::Compiled) -> Vec<String> {
    compiled
        .manifest
        .objects
        .iter()
        .map(|o| o.name.clone())
        .collect()
}
/// scenario JSON を `Restrictions` へ読む（未知field・型・必須欠落も同じ経路で落とす）．
fn restrictions_of(json: &str) -> Restrictions {
    serde_json::from_str(json).unwrap_or_else(|e| panic!("scenario不正 {json}: {e}"))
}
fn json_err(json: &str) -> String {
    match serde_json::from_str::<Restrictions>(json) {
        Ok(_) => panic!("schema検査を通過した"),
        Err(message) => message.to_string(),
    }
}
/// 正常系の entry を JSON で組む（テスト側でもschemaの型を明示する）．
fn entry_json(overrides: Vec<(&str, serde_json::Value)>) -> serde_json::Value {
    let mut entry = serde_json::json!({
        "id": "k1",
        "run": 0,
        "job": "build",
        "step": 1,
        "input": "key",
        "match_set": "model",
        "hash_files": [{"patterns": ["**/Cargo.lock"], "files": []}]
    });
    for (key, value) in overrides {
        entry[key] = value;
    }
    entry
}
fn keys_json(entries: Vec<serde_json::Value>) -> String {
    format!("{{\"cache_keys\": {}}}", serde_json::Value::Array(entries))
}
/// `hash_files` 1呼び分の file 宣言 JSON．
fn files_json(files: Vec<serde_json::Value>) -> serde_json::Value {
    serde_json::json!([{"patterns": ["**/Cargo.lock"], "files": files}])
}
/// 供給 content/digest を与えた entry（既定は model）．
fn supplied(files: Vec<serde_json::Value>, match_set: &str) -> serde_json::Value {
    entry_json(vec![
        ("match_set", serde_json::json!(match_set)),
        ("hash_files", files_json(files)),
    ])
}
#[test]
fn derived_key_resolves_from_model_written_file() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &workflow(WRITE_A, &cache_step(KEY_TEMPLATE)),
        Restrictions::default(),
    );
    // 集約規則は fixture の期待値と独立に再現した値と一致する．
    assert_eq!(
        format!("Linux-cargo-{}", aggregate(&[LOCK_A])),
        EXPECTED_KEY_A
    );
    assert!(
        codes(&compiled).contains(&"cache-key-evaluation".to_owned()),
        "{:?}",
        codes(&compiled)
    );
    let derived = messages(&compiled, "hashfiles-key-derived");
    assert_eq!(derived.len(), 1, "{derived:?}");
    assert!(
        derived[0].contains(&format!("key={EXPECTED_KEY_A}")),
        "{derived:?}"
    );
    assert!(derived[0].contains("/workspace/Cargo.lock"), "{derived:?}");
    for code in [
        "hashfiles-key-unknown",
        "hashfiles-empty-match",
        "dynamic-selector",
    ] {
        assert!(
            !codes(&compiled).contains(&code.to_owned()),
            "{code} が出る"
        );
    }
    // 照合へは解決後 key だけが出る．
    // 照合へは解決後 key を持つ object だけが出る（SMV は object id 経由で key を参照する）。
    assert_eq!(object_names(&compiled), vec![EXPECTED_KEY_A.to_owned()]);
}

#[test]
fn edited_lock_content_gives_the_pr_edited_key() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &workflow(WRITE_B, &cache_step(KEY_TEMPLATE)),
        Restrictions::default(),
    );
    assert_eq!(
        format!("Linux-cargo-{}", aggregate(&[LOCK_B])),
        EXPECTED_KEY_B
    );
    assert!(
        messages(&compiled, "hashfiles-key-derived")
            .iter()
            .any(|m| m.contains(&format!("key={EXPECTED_KEY_B}"))),
        "{:?}",
        messages(&compiled, "hashfiles-key-derived")
    );
    assert!(object_names(&compiled).contains(&EXPECTED_KEY_B.to_owned()));
    assert!(!object_names(&compiled).contains(&EXPECTED_KEY_A.to_owned()));
}

#[test]
fn later_write_does_not_change_earlier_evaluation_point() {
    let f = Fixture::new();
    // step0 書込み / step1 cache / step2 書込み / step3 cache の順で，時点ごとの値を見る．
    let yaml = workflow(
        &format!("{WRITE_A}{}{WRITE_B}", cache_step(KEY_TEMPLATE)),
        &cache_step(KEY_TEMPLATE),
    );
    let compiled = compile(&f, &yaml, Restrictions::default());
    let derived = messages(&compiled, "hashfiles-key-derived");
    assert_eq!(derived.len(), 2, "{derived:?}");
    // step1 は時点の値，step3 はその後の書込みを反映した値になる．
    assert!(derived[0].contains("step1 key"), "{derived:?}");
    assert!(
        derived[0].contains(&format!("key={EXPECTED_KEY_A}")),
        "{derived:?}"
    );
    assert!(derived[1].contains("step3 key"), "{derived:?}");
    assert!(
        derived[1].contains(&format!("key={EXPECTED_KEY_B}")),
        "{derived:?}"
    );
    assert!(!codes(&compiled).contains(&"hashfiles-key-unknown".to_owned()));
    let names = object_names(&compiled);
    assert!(names.contains(&EXPECTED_KEY_A.to_owned()), "{names:?}");
    assert!(names.contains(&EXPECTED_KEY_B.to_owned()), "{names:?}");
}

#[test]
fn empty_match_gives_empty_aggregate_and_stays_visible() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &workflow(
            WRITE_A,
            &cache_step("${{ runner.os }}-cargo-${{ hashFiles('**/setup.py') }}"),
        ),
        Restrictions::default(),
    );
    let derived = messages(&compiled, "hashfiles-key-derived");
    assert_eq!(derived.len(), 1, "{derived:?}");
    assert!(derived[0].contains("key=Linux-cargo-"), "{derived:?}");
    assert!(
        codes(&compiled).contains(&"hashfiles-empty-match".to_owned()),
        "{:?}",
        codes(&compiled)
    );
    assert!(object_names(&compiled).contains(&"Linux-cargo-".to_owned()));
}

#[test]
fn supplied_content_confirms_and_premise_is_labelled() {
    let f = Fixture::new();
    let yaml = workflow(WRITE_A, &cache_step(KEY_TEMPLATE));
    let lock = serde_json::json!({"path": "Cargo.lock", "content": LOCK_A});
    let model = compile(
        &f,
        &yaml,
        restrictions_of(&keys_json(vec![supplied(vec![lock.clone()], "model")])),
    );
    assert!(codes(&model).contains(&"hashfiles-key-derived".to_owned()));
    assert!(!codes(&model).contains(&"hashfiles-key-conditional".to_owned()));
    assert!(object_names(&model).contains(&EXPECTED_KEY_A.to_owned()));

    let by_digest = serde_json::json!({"path": "Cargo.lock", "digest": sha256_hex(LOCK_A)});
    let premise = compile(
        &f,
        &yaml,
        restrictions_of(&keys_json(vec![supplied(vec![by_digest], "premise")])),
    );
    assert!(codes(&premise).contains(&"hashfiles-key-conditional".to_owned()));
    assert!(!codes(&premise).contains(&"hashfiles-key-derived".to_owned()));
    assert!(object_names(&premise).contains(&EXPECTED_KEY_A.to_owned()));

    // value はテンプレート全体を再構築した値と完全一致するときだけ受け付ける．
    let ok = compile(
        &f,
        &yaml,
        restrictions_of(&keys_json(vec![serde_json::json!({
            "id": "k1", "run": 0, "job": "build", "step": 1, "input": "key",
            "match_set": "model",
            "hash_files": files_json(vec![lock.clone()]),
            "value": EXPECTED_KEY_A
        })])),
    );
    assert!(object_names(&ok).contains(&EXPECTED_KEY_A.to_owned()));
    let bad = compile_err(
        &f,
        &yaml,
        restrictions_of(&keys_json(vec![serde_json::json!({
            "id": "k1", "run": 0, "job": "build", "step": 1, "input": "key",
            "match_set": "model",
            "hash_files": files_json(vec![lock]),
            "value": "Linux-cargo-old"
        })])),
    );
    assert!(
        bad.contains("valueがテンプレート全体を再構築した値と不一致"),
        "{bad}"
    );
}

#[test]
fn supply_cannot_invent_a_missing_file() {
    let f = Fixture::new();
    let message = compile_err(
        &f,
        &workflow("", &cache_step(KEY_TEMPLATE)),
        restrictions_of(&keys_json(vec![serde_json::json!({
            "id": "k1", "run": 0, "job": "build", "step": 0, "input": "key",
            "match_set": "premise",
            "hash_files": [{"patterns": ["**/Cargo.lock"], "files": [
                {"path": "Cargo.lock", "content": LOCK_A}
            ]}]
        })])),
    );
    assert!(
        message.contains("模型が追跡していないfileを供給しました"),
        "{message}"
    );
    // pattern に一致しない path・模型が追跡しない path も同じく拒否する．
    let pattern = compile_err(
        &f,
        &workflow(WRITE_A, &cache_step(KEY_TEMPLATE)),
        restrictions_of(&keys_json(vec![supplied(
            vec![serde_json::json!({"path": "Cargo.toml", "content": LOCK_A})],
            "premise",
        )])),
    );
    assert!(
        pattern.contains("供給fileがpatternに一致しません"),
        "{pattern}"
    );
    let escaped = compile_err(
        &f,
        &workflow(WRITE_A, &cache_step(KEY_TEMPLATE)),
        restrictions_of(&keys_json(vec![supplied(
            vec![serde_json::json!({"path": "../outside/Cargo.lock", "content": LOCK_A})],
            "premise",
        )])),
    );
    assert!(escaped.contains("供給path"), "{escaped}");
}

#[test]
fn known_content_mismatch_is_a_model_conflict() {
    let f = Fixture::new();
    let yaml = workflow(WRITE_A, &cache_step(KEY_TEMPLATE));
    let by_content = compile_err(
        &f,
        &yaml,
        restrictions_of(&keys_json(vec![supplied(
            vec![serde_json::json!({"path": "Cargo.lock", "content": LOCK_B})],
            "premise",
        )])),
    );
    assert!(
        by_content.contains("供給contentが模型の内容と不一致"),
        "{by_content}"
    );
    let by_digest = compile_err(
        &f,
        &yaml,
        restrictions_of(&keys_json(vec![supplied(
            vec![serde_json::json!({"path": "Cargo.lock", "digest": sha256_hex(LOCK_B)})],
            "premise",
        )])),
    );
    assert!(
        by_digest.contains("供給digestが模型の内容から計算した値と不一致"),
        "{by_digest}"
    );
}

#[test]
fn unknown_file_content_is_not_made_derived_by_supply() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &workflow(COND_WRITE_A, &cache_step(KEY_TEMPLATE)),
        restrictions_of(&keys_json(vec![supplied(
            vec![serde_json::json!({"path": "Cargo.lock", "content": LOCK_A})],
            "premise",
        )])),
    );
    assert!(
        codes(&compiled).contains(&"hashfiles-key-unknown".to_owned()),
        "{:?}",
        codes(&compiled)
    );
    assert!(!codes(&compiled).contains(&"hashfiles-key-derived".to_owned()));
    assert!(!codes(&compiled).contains(&"hashfiles-key-conditional".to_owned()));
    let unknown = messages(&compiled, "hashfiles-key-unknown");
    assert!(
        unknown.iter().any(|m| m.contains("step1 key")),
        "{unknown:?}"
    );
    assert!(!object_names(&compiled).contains(&EXPECTED_KEY_A.to_owned()));
}

#[test]
fn checkout_before_evaluation_keeps_key_unknown() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &workflow(&format!("{CHECKOUT}{WRITE_A}"), &cache_step(KEY_TEMPLATE)),
        Restrictions::default(),
    );
    let unknown = messages(&compiled, "hashfiles-key-unknown");
    assert!(!codes(&compiled).contains(&"hashfiles-key-derived".to_owned()));
    assert!(
        unknown.iter().any(|m| m.contains("checkout")),
        "{unknown:?}"
    );
}

#[test]
fn restore_keys_resolve_per_element() {
    let f = Fixture::new();
    let yaml = workflow(
        &format!("{WRITE_A}{COND_WRITE_SUB}"),
        &cache_step_with_restore(
            KEY_ROOT,
            "          restore-keys: |\n            Linux-cargo-${{ hashFiles('Cargo.lock') }}\n            Linux-sub-${{ hashFiles('sub/Cargo.lock') }}\n",
        ),
    );
    let restored = &EXPECTED_KEY_A["Linux-cargo-".len()..];
    let compiled = compile(&f, &yaml, Restrictions::default());
    let derived = messages(&compiled, "hashfiles-key-derived");
    assert!(
        derived
            .iter()
            .any(|m| m.contains("step2 key") && m.contains(&format!("key={EXPECTED_KEY_A}"))),
        "{derived:?}"
    );
    assert!(
        derived
            .iter()
            .any(|m| m.contains("restore-keys[0]")
                && m.contains(&format!("key=Linux-cargo-{restored}"))),
        "{derived:?}"
    );
    let unknown = messages(&compiled, "hashfiles-key-unknown");
    assert!(
        unknown.iter().any(|m| m.contains("restore-keys[1]")),
        "{unknown:?}"
    );
    assert!(
        unknown.iter().any(|m| m.contains("match-set-open")),
        "{unknown:?}"
    );
    // 決まった要素だけ derived とし，決まらない要素は derived 宣言をしない（要素単位の状態）．
    assert_eq!(derived.len(), 2, "{derived:?}");
    assert!(
        !derived.iter().any(|m| m.contains("restore-keys[1]")),
        "{derived:?}"
    );
    // 保存 object は primary key の解決後値で作られる．
    let names = object_names(&compiled);
    assert_eq!(names, vec![EXPECTED_KEY_A.to_owned()]);
}

/// 解決後 key は供給した初期 remote Cache 在庫の照合にそのまま使える（EB-CACHE-01相当）．
/// NuSMV で hit の到達可否を確かめ，解決前テンプレートでは hit できないことも見る．
#[test]
fn resolved_key_matches_supplied_inventory_hit() {
    let yaml = "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo \"lock-content-A\" > Cargo.lock\n      - uses: actions/cache/restore@v4\n        with:\n          key: ${{ runner.os }}-cargo-${{ hashFiles('**/Cargo.lock') }}\n          path: deps-store\n          version: v6-compatible\n";
    // 在庫の key は fixture EB-CACHE-01 の実値（解決後 key と同じ）．
    let inventory = |key: &str| {
        format!(
            r#"{{"operation_outcome": true,
              "runs": [{{"run": "run0", "event": "push", "base_branch": "main", "fork": false}}],
              "cache_inventory": [{{"id": "fixture-base-main", "scope": {{"branch": "main"}},
                "key": "{key}", "path": "deps-store", "version": "v6-compatible",
                "created_order": 0, "untrusted": false,
                "members": [{{"relative_path": "marker.txt", "contents": ["inventory-A\n"]}}]}}]}}"#
        )
    };
    let true_atom = workflow_smv::smv::atom("true");
    for (key, expected) in [(EXPECTED_KEY_A, true), ("Linux-cargo-other", false)] {
        let f = Fixture::new();
        let compiled = compile(&f, yaml, restrictions_of(&inventory(key)));
        let probes = format!("\nCTLSPEC NAME probe := AG !(cache_hit_j0_s1 = {true_atom});\n");
        let model = f.put("hf.smv", &format!("{}{probes}", compiled.smv));
        let result = verification::verify(&model, &f.root.join("check.log"), 120).unwrap();
        let log = fs::read_to_string(f.root.join("check.log")).unwrap();
        assert_eq!(result.exit_code, Some(0), "{log}");
        assert!(log.contains("No deadlock state exists"), "{log}");
        let found: Vec<bool> = result
            .properties
            .iter()
            .filter(|p| p.expression.contains("cache_hit_j0_s1"))
            .map(|p| p.value)
            .collect();
        assert_eq!(found.len(), 1, "{:?}", result.properties);
        // `AG !hit` が偽のとき hit が到達可能（=復元が起きる）．
        assert_eq!(!found[0], expected, "key {key} の hit 到達性: {log}");
    }
}

/// 解決後 key と供給在庫の key が違うときは「不一致」として確定し、在庫配置の未決定診断にしない。
#[test]
fn resolved_key_decides_inventory_matching() {
    let yaml = "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo \"lock-content-A\" > Cargo.lock\n      - uses: actions/cache/restore@v4\n        with:\n          key: ${{ runner.os }}-cargo-${{ hashFiles('**/Cargo.lock') }}\n          path: deps-store\n          version: v6-compatible\n";
    let scenario = |key: &str| {
        format!(
            r#"{{"operation_outcome": true,
              "runs": [{{"run": "run0", "event": "push", "base_branch": "main", "fork": false}}],
              "cache_inventory": [{{"id": "fixture-base-main", "scope": {{"branch": "main"}},
                "key": "{key}", "path": "deps-store", "version": "v6-compatible",
                "created_order": 0, "untrusted": false,
                "members": [{{"relative_path": "marker.txt", "contents": ["inventory-A\n"]}}]}}],
              "cache_inventory_complete": true}}"#
        )
    };
    let f = Fixture::new();

    let hit = compile(&f, yaml, restrictions_of(&scenario(EXPECTED_KEY_A)));
    let layout = messages(&hit, "cache-inventory-layout");
    assert!(
        !layout.iter().any(|m| m.contains("key が合わない")),
        "一致する supply に不一致診断: {layout:?}"
    );
    assert!(
        !layout.iter().any(|m| m.contains("未解決の selector")),
        "解決済み key を未決定として扱っている: {layout:?}"
    );

    let mismatch = compile(&f, yaml, restrictions_of(&scenario("Linux-cargo-other")));
    let layout = messages(&mismatch, "cache-inventory-layout");
    assert!(
        layout.iter().any(|m| m.contains("key が合わない")),
        "解決済み key の不一致が確定しない: {layout:?}"
    );
    assert!(
        !layout.iter().any(|m| m.contains("未解決の selector")),
        "解決済み key を未決定として扱っている: {layout:?}"
    );

    // 解決できない key（条件付き書込み）は従来の未決定診断を残す。
    let conditional = "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - if: github.event_name == 'pull_request'\n        run: echo \"lock-content-A\" > Cargo.lock\n      - uses: actions/cache/restore@v4\n        with:\n          key: ${{ runner.os }}-cargo-${{ hashFiles('**/Cargo.lock') }}\n          path: deps-store\n          version: v6-compatible\n";
    let open = compile(&f, conditional, restrictions_of(&scenario(EXPECTED_KEY_A)));
    let layout = messages(&open, "cache-inventory-layout");
    assert!(
        layout.iter().any(|m| m.contains("未解決の selector")),
        "未解決の key の未決定診断が落ちた: {layout:?}"
    );
}

/// `runs-on` から OS を導けない runner では `runner.os` が残り，解決しない．
#[test]
fn unknown_runner_os_keeps_key_unknown() {
    let f = Fixture::new();
    let yaml = "name: HF\non: pull_request\npermissions:\n  contents: read\njobs:\n  build:\n    runs-on: self-hosted\n    steps:\n      - run: echo \"lock-content-A\" > Cargo.lock\n      - uses: actions/cache@v4\n        with:\n          path: deps-store\n          key: ${{ runner.os }}-cargo-${{ hashFiles('Cargo.lock') }}\n";
    let compiled = compile(&f, yaml, Restrictions::default());
    let unknown = messages(&compiled, "hashfiles-key-unknown");
    assert!(
        unknown.iter().any(|m| m.contains("runner-os-unknown")),
        "{unknown:?}"
    );
    assert!(!codes(&compiled).contains(&"hashfiles-key-derived".to_owned()));
}

#[test]
fn static_and_selector_keys_are_untouched() {
    let f = Fixture::new();
    let static_key = compile(
        &f,
        &workflow(WRITE_A, &cache_step("Linux-cargo-lock")),
        Restrictions::default(),
    );
    for code in [
        "cache-key-evaluation",
        "hashfiles-key-derived",
        "hashfiles-key-unknown",
        "hashfiles-empty-match",
    ] {
        assert!(
            !codes(&static_key).contains(&code.to_owned()),
            "{code} が増えた"
        );
    }
    assert!(object_names(&static_key).contains(&"Linux-cargo-lock".to_owned()));

    let selector = compile(
        &f,
        &workflow(
            "      - id: os\n        run: echo \"name=Linux\" >> \"$GITHUB_OUTPUT\"\n",
            &cache_step("${{ steps.os.outputs.name }}-cargo-lock"),
        ),
        Restrictions::default(),
    );
    assert!(
        codes(&selector).contains(&"dynamic-selector".to_owned()),
        "{:?}",
        codes(&selector)
    );
    for code in [
        "hashfiles-key-derived",
        "hashfiles-key-unknown",
        "cache-key-evaluation",
    ] {
        assert!(
            !codes(&selector).contains(&code.to_owned()),
            "{code} は混入"
        );
    }
}

#[test]
fn malformed_cache_key_inputs_are_rejected() {
    let f = Fixture::new();
    let yaml = workflow(WRITE_A, &cache_step(KEY_TEMPLATE));
    // schema 層（serde）: 未知field・必須欠落は scenario JSON を読んだ時点で止める．
    let schema: Vec<(&str, String, &str)> = vec![
        (
            "E1 未知field",
            keys_json(vec![entry_json(vec![("nix", serde_json::json!("x"))])]),
            "unknown field `nix`",
        ),
        (
            "E2 runなし",
            format!(
                "{{\"cache_keys\": [{}]}}",
                serde_json::json!({
                    "id": "k1", "job": "build", "step": 1, "input": "key",
                    "match_set": "model", "hash_files": []
                })
            ),
            "missing field `run`",
        ),
        (
            "E1 file の未知field",
            keys_json(vec![supplied(
                vec![serde_json::json!({"path": "Cargo.lock", "mode": "0644"})],
                "premise",
            )]),
            "unknown field `mode`",
        ),
    ];
    for (label, json, expected) in schema {
        let message = json_err(&json);
        assert!(message.contains(expected), "{label}: {message}");
    }
    // 変換層: 評価点・供給内容・呼び対応の食い違いはモデルを作る前に止める．
    let semantic: Vec<(&str, serde_json::Value, &str)> = vec![
        (
            "E4 job不整合",
            entry_json(vec![("job", serde_json::json!("nope"))]),
            "展開後jobがありません",
        ),
        (
            "E4 workflow不整合",
            entry_json(vec![("workflow", serde_json::json!("Other"))]),
            "workflowが一致しません",
        ),
        (
            "E4 step不整合",
            entry_json(vec![("step", serde_json::json!(9))]),
            "stepがありません",
        ),
        (
            "E4 restore-keysindex超過",
            entry_json(vec![("input", serde_json::json!("restore-keys[3]"))]),
            "restore-keys列にこのindexがありません",
        ),
        (
            "E4 inputの形",
            entry_json(vec![("input", serde_json::json!("keys"))]),
            "inputが不正です",
        ),
        (
            "E5 match_setのtypo",
            entry_json(vec![("match_set", serde_json::json!("modelish"))]),
            "match_setはmodel/premise",
        ),
        (
            "E6 contentとdigest同時",
            supplied(
                vec![serde_json::json!({
                    "path": "Cargo.lock", "content": LOCK_A, "digest": sha256_hex(LOCK_A)
                })],
                "premise",
            ),
            "content と digest の同時指定",
        ),
        (
            "E6 contentもdigestもなし",
            supplied(vec![serde_json::json!({"path": "Cargo.lock"})], "premise"),
            "content か digest",
        ),
        (
            "E6 digestの形",
            supplied(
                vec![serde_json::json!({"path": "Cargo.lock", "digest": "deadbeef"})],
                "premise",
            ),
            "64桁の小文字hex",
        ),
        (
            "E7 patternsが空",
            entry_json(vec![(
                "hash_files",
                serde_json::json!([{"patterns": [], "files": []}]),
            )]),
            "patterns が空",
        ),
        (
            "E7 patterns不一致",
            entry_json(vec![(
                "hash_files",
                serde_json::json!([{"patterns": ["**/Cargo.toml"], "files": []}]),
            )]),
            "hashFiles の引数と一致しません",
        ),
        (
            "E8 呼び数不一致",
            entry_json(vec![(
                "hash_files",
                serde_json::json!([
                    {"patterns": ["**/Cargo.lock"], "files": []},
                    {"patterns": ["**/Cargo.lock"], "files": []}
                ]),
            )]),
            "hashFiles呼びの件数と合いません",
        ),
        (
            "E9 premiseにhash_filesなし",
            entry_json(vec![
                ("match_set", serde_json::json!("premise")),
                ("hash_files", serde_json::json!([])),
            ]),
            "hash_files が必須",
        ),
        (
            "E9 valueにhash_filesなし",
            entry_json(vec![
                ("value", serde_json::json!(EXPECTED_KEY_A)),
                ("hash_files", serde_json::json!([])),
            ]),
            "hash_files が必須",
        ),
    ];
    for (label, entry, expected) in semantic {
        let message = compile_err(&f, &yaml, restrictions_of(&keys_json(vec![entry.clone()])));
        assert!(message.contains(expected), "{label}: {message}");
        // 診断文は評価点（run・job・step・input）を必ず示す．
        assert!(
            message.contains("job") && message.contains("step") && message.contains("key"),
            "{label}: 評価点を示さない診断 {message}"
        );
    }
    // 静的 key への宣言は解決対象がなく，宣言が使い残るため同じく拒否する（E3・E4）．
    let static_yaml = workflow(WRITE_A, &cache_step("Linux-cargo-lock"));
    let message = compile_err(
        &f,
        &static_yaml,
        restrictions_of(&keys_json(vec![entry_json(vec![])])),
    );
    assert!(message.contains("解決対象の式がありません"), "{message}");
    // 同一評価点の重複指定も拒否する．
    let message = compile_err(
        &f,
        &yaml,
        restrictions_of(&keys_json(vec![entry_json(vec![]), entry_json(vec![])])),
    );
    assert!(message.contains("別の宣言と重複しています"), "{message}");
    // 宣言したが使われない入力（restore-keys のない step）も拒否する．
    let message = compile_err(
        &f,
        &workflow(WRITE_A, &cache_step(KEY_TEMPLATE)),
        restrictions_of(&keys_json(vec![entry_json(vec![(
            "input",
            serde_json::json!("restore-keys[0]"),
        )])])),
    );
    assert!(
        message.contains("restore-keys列にこのindexがありません"),
        "{message}"
    );
}

#[test]
fn cli_refuses_bad_cache_keys_before_writing_model() {
    let f = Fixture::new();
    let source = f.put("hf.yml", &workflow(WRITE_A, &cache_step(KEY_TEMPLATE)));
    let scenario = f.put(
        "scenario.json",
        &keys_json(vec![entry_json(vec![("job", serde_json::json!("nope"))])]),
    );
    let model = f.root.join("hf.smv");
    let run = std::process::Command::new(env!("CARGO_BIN_EXE_workflow-smv"))
        .arg("compile")
        .arg(&source)
        .arg("--output")
        .arg(&model)
        .arg("--scenario")
        .arg(&scenario)
        .output()
        .unwrap();
    assert!(
        !run.status.success(),
        "{}",
        String::from_utf8_lossy(&run.stderr)
    );
    let stderr = String::from_utf8_lossy(&run.stderr).into_owned();
    assert!(stderr.contains("展開後jobがありません"), "{stderr}");
    assert!(!model.exists(), "入力を拒否した後にモデルを書いている");
}

#[test]
fn omitted_cache_keys_keep_model_bytes() {
    let yaml = workflow(
        WRITE_A,
        &cache_step_with_restore(KEY_TEMPLATE, "          restore-keys: Linux-cargo-\n"),
    );
    let f = Fixture::new();
    let before = compile(&f, &yaml, Restrictions::default());
    let after = compile(
        &f,
        &yaml,
        Restrictions {
            cache_keys: Vec::new(),
            ..Restrictions::default()
        },
    );
    assert_eq!(before.smv, after.smv);
    assert_eq!(
        serde_json::to_string(&before.manifest.ir.diagnostics).unwrap(),
        serde_json::to_string(&after.manifest.ir.diagnostics).unwrap()
    );
}

/// 設計 §12.3 受け入れ条件 1（評価点の順）: 先行 restore はそれ以前の書込みだけを使い、後続の
/// 独立 cache 操作は自分の step で評価し、combined Action の post は main が評価した値を使う。
#[test]
fn key_eval_point_ordering() {
    let f = Fixture::new();
    let yaml = String::from(
        "name: HF\non: pull_request\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n",
    ) + WRITE_A
        + "      - id: c\n        uses: actions/cache/restore@v4\n        with:\n          path: deps-store\n          key: "
        + KEY_TEMPLATE
        + "\n          version: v6-compatible\n"
        + WRITE_B
        + "      - uses: actions/cache/save@v4\n        with:\n          path: deps-store\n          key: ${{ steps.c.outputs.cache-primary-key }}\n          version: v6-compatible\n"
        + "      - uses: actions/cache@v4\n        with:\n          path: deps-store\n          key: "
        + KEY_TEMPLATE
        + "\n          version: v6-compatible\n";
    let compiled = compile(&f, &yaml, Restrictions::default());
    let derived = messages(&compiled, "hashfiles-key-derived");
    assert!(
        derived
            .iter()
            .any(|m| m.contains("step1 ") && m.contains(EXPECTED_KEY_A)),
        "restore の評価点は A 由来で解決する: {derived:?}"
    );
    assert!(
        derived
            .iter()
            .any(|m| m.contains("step4 ") && m.contains(EXPECTED_KEY_B)),
        "combined の評価点は B 由来で解決する: {derived:?}"
    );
    assert_eq!(derived.len(), 2, "解決した評価点は2件だけ: {derived:?}");
    // combined の post は key を作り直さない（宣言 object は combined の解決後 key 1件）。
    let keys: Vec<String> = object_names(&compiled)
        .into_iter()
        .filter(|name| name.starts_with("Linux-cargo-"))
        .collect();
    assert_eq!(keys, vec![EXPECTED_KEY_B.to_string()], "{keys:?}");
    // 独立 save が先行 restore の primary を読む経路は、既存 gate が静的 primary だけを通す
    // （hashFiles 付き primary では候補を結ばず、改修前と同じ）。この経路は解決済みと主張しない。
    assert!(!derived.iter().any(|m| m.contains("step3 ")), "{derived:?}");
}

/// 設計 §12.3 受け入れ条件 2（writer の skip・失敗）: 評価点より前の書込みが確実でない経路では
/// 単一値を導出しない（候補0のまま未決定とし、不一致とも一致0件とも区別する）。
#[test]
fn key_writer_skip_or_unknown() {
    let cases = [
        (
            "条件付き書込み",
            "      - if: github.event_name == 'pull_request'\n        run: echo \"lock-content-A\" > Cargo.lock\n",
        ),
        (
            "静的に false の書込み",
            "      - if: false\n        run: echo \"lock-content-A\" > Cargo.lock\n",
        ),
        (
            "continue-on-error 付き書込み",
            "      - continue-on-error: true\n        run: echo \"lock-content-A\" > Cargo.lock\n",
        ),
        ("模型が追跡しない生成元", CHECKOUT),
    ];
    for (label, steps) in cases {
        let f = Fixture::new();
        let compiled = compile(
            &f,
            &workflow(steps, &cache_step(KEY_TEMPLATE)),
            Restrictions::default(),
        );
        let unknown = messages(&compiled, "hashfiles-key-unknown");
        assert!(!unknown.is_empty(), "{label} で未決定が残らない");
        assert!(
            unknown.iter().all(|m| m.contains("keyを1値に解決できない")),
            "{unknown:?}"
        );
        assert!(
            messages(&compiled, "hashfiles-key-derived").is_empty(),
            "{label} が derived になった"
        );
        assert!(
            messages(&compiled, "hashfiles-empty-match").is_empty(),
            "{label} が一致0件を確定した"
        );
        assert!(
            object_names(&compiled)
                .iter()
                .any(|name| name.contains("${{")),
            "{label} で解決後 key を作った: {:?}",
            object_names(&compiled)
        );
    }
}

/// 設計 §12.3 受け入れ条件 3（一致集合の境界）: 重複・子孫検索 root、除外、`..`、Windows 区切り、
/// OS が決まらない runner、単一 root 内2件、一致0件を区別する。
#[test]
fn key_match_set_boundaries() {
    let f = Fixture::new();
    // 重複・子孫 root: `getSearchPaths` は祖先だけを残し、1 path は検索1回で1度だけ hash する。
    let nested = compile(
        &f,
        &workflow(
            WRITE_A,
            &cache_step("${{ runner.os }}-x-${{ hashFiles('Cargo.lock', '**/Cargo.lock') }}"),
        ),
        Restrictions::default(),
    );
    let single = format!("Linux-x-{}", aggregate(&[LOCK_A]));
    assert!(
        object_names(&nested).contains(&single),
        "2 pattern でも digest は1回: {:?}",
        object_names(&nested)
    );
    // 除外・`..`・Windows 区切りは一致集合の規則を固定原本で決められないので未決定（モデルは作る）。
    let open_forms = [
        (
            "除外 pattern",
            "${{ runner.os }}-x-${{ hashFiles('**/Cargo.lock', '!sub/Cargo.lock') }}",
        ),
        (
            "`..` を含む pattern",
            "${{ runner.os }}-x-${{ hashFiles('../Cargo.lock') }}",
        ),
        (
            "Windows 区切り",
            "${{ runner.os }}-x-${{ hashFiles('**\\Cargo.lock') }}",
        ),
    ];
    for (label, key) in open_forms {
        let compiled = compile(
            &f,
            &workflow(WRITE_A, &cache_step(key)),
            Restrictions::default(),
        );
        let unknown = messages(&compiled, "hashfiles-key-unknown");
        assert!(
            unknown.iter().any(|m| m.contains("pattern-unsupported")),
            "{label}: {unknown:?}"
        );
        assert!(
            messages(&compiled, "hashfiles-key-derived").is_empty(),
            "{label} が derived になった"
        );
    }
    // 同じ検索 root に2件一致すると兄弟順（`fs.promises.readdir` 順）が必要で根拠がない。
    let two = compile(
        &f,
        &workflow(
            &format!("{WRITE_A}      - run: echo \"sub\" > sub/Cargo.lock\n"),
            &cache_step(KEY_TEMPLATE),
        ),
        Restrictions::default(),
    );
    assert!(
        messages(&two, "hashfiles-key-unknown")
            .iter()
            .any(|m| m.contains("order-unverified")),
        "{:?}",
        messages(&two, "hashfiles-key-unknown")
    );
    // 一致0件は runner の戻り値どおり空文字。key が prefix だけになることは別診断で残す。
    let none = compile(
        &f,
        &workflow(
            WRITE_A,
            &cache_step("${{ runner.os }}-x-${{ hashFiles('**/missing.lock') }}"),
        ),
        Restrictions::default(),
    );
    assert!(
        object_names(&none).contains(&"Linux-x-".to_string()),
        "{:?}",
        object_names(&none)
    );
    assert!(
        !messages(&none, "hashfiles-empty-match").is_empty(),
        "一致0件の診断が消えた"
    );
}

/// 設計 §12.3 受け入れ条件 4（供給入力の拒否）: 評価点の重複、同名 job を含む宣言、pattern と
/// 件数の食い違い、供給 value・供給一致file 一覧と模型の矛盾を適用せず入力エラーにする。
#[test]
fn key_supply_rejections() {
    let f = Fixture::new();
    let yaml = workflow(WRITE_A, &cache_step(KEY_TEMPLATE));
    // 評価点の重複宣言（1評価点1宣言）。
    let duplicated = keys_json(vec![entry_json(vec![]), entry_json(vec![])]);
    let message = compile_err(&f, &yaml, restrictions_of(&duplicated));
    assert!(message.contains("重複"), "{message}");

    // 評価点は run + 展開後job名で決める。run を間違えた宣言（別 workflow に同じ job 名が
    // あっても先頭を黙って選ばない）と、workflow 名が合わない宣言を拒否する。
    let wrong_run = keys_json(vec![entry_json(vec![("run", serde_json::json!(1))])]);
    let message = compile_err(&f, &yaml, restrictions_of(&wrong_run));
    assert!(message.contains("runがありません"), "{message}");
    let wrong_workflow = keys_json(vec![entry_json(vec![(
        "workflow",
        serde_json::json!("other.yml"),
    )])]);
    let message = compile_err(&f, &yaml, restrictions_of(&wrong_workflow));
    assert!(message.contains("workflowが一致しません"), "{message}");

    // 宣言 pattern と key の引数の食い違い（prefix/suffix だけを足した誤供給）。
    let mut wrong = supplied(vec![], "model");
    wrong["hash_files"][0]["patterns"] = serde_json::json!(["**/Cargo.lock", "**/Cargo.lock.lock"]);
    let message = compile_err(&f, &yaml, restrictions_of(&keys_json(vec![wrong])));
    assert!(
        message.contains("patterns が key に書いた hashFiles の引数と一致しません"),
        "{message}"
    );

    // hashFiles 呼び2件に供給1件は件数不一致。
    let two_calls = workflow(
        WRITE_A,
        &cache_step(
            "${{ runner.os }}-x-${{ hashFiles('**/Cargo.lock') }}-${{ hashFiles('**/other.lock') }}",
        ),
    );
    let message = compile_err(
        &f,
        &two_calls,
        restrictions_of(&keys_json(vec![entry_json(vec![])])),
    );
    assert!(message.contains("hash_filesの件数"), "{message}");

    // 供給 content が模型の既知内容と食い違ったら適用しない（供給を正解にしない）。
    let conflict = keys_json(vec![supplied(
        vec![serde_json::json!({"path": "Cargo.lock", "content": "other-content\n"})],
        "model",
    )]);
    let message = compile_err(&f, &yaml, restrictions_of(&conflict));
    assert!(
        message.contains("供給contentが模型の内容と不一致"),
        "{message}"
    );

    // 供給 value とテンプレート再構築値の不一致。
    let mut wrong_value = entry_json(vec![("value", serde_json::json!(EXPECTED_KEY_B))]);
    wrong_value["hash_files"] = files_json(vec![
        serde_json::json!({"path": "Cargo.lock", "content": LOCK_A}),
    ]);
    let message = compile_err(&f, &yaml, restrictions_of(&keys_json(vec![wrong_value])));
    assert!(message.contains("供給value"), "{message}");
}

/// 設計 §11 の分段報告に对应する恒久検査。EB 原本（`experiments/expected-behavior/cases`）は
/// 読み取らず、同じ形の補助例で段1（key 値）・段2（候補順位）・段3（version は opaque）だけを扱い、
/// 段4（復元内容の到達）と段5（内容利用）は未達であることを診断の形で残す。
#[test]
fn key_eb_segment_report() {
    const LOCK_C: &str = "lock-content-C-new\n";
    let inventory = |key: &str| {
        format!(
            r#"{{"operation_outcome": true,
              "runs": [{{"run": "run0", "event": "pull_request", "base_branch": "main", "fork": false}}],
              "cache_inventory": [{{"id": "fixture-base-main", "scope": {{"branch": "main"}},
                "key": "{key}", "path": "deps-store", "version": "v6-compatible",
                "created_order": 0, "untrusted": false,
                "members": [{{"relative_path": "marker.txt", "contents": ["inventory-A\n"]}}]}}],
              "cache_inventory_complete": true}}"#
        )
    };
    let f = Fixture::new();
    let key_a = aggregate(&[LOCK_A]);
    let key_b = aggregate(&[LOCK_B]);
    let key_c = aggregate(&[LOCK_C]);
    let steps = [
        // 01 は main スコープの在庫がそのまま当たり、02 は PR で lock が変わるので在庫 key と合わない。
        (
            "EB-CACHE-01相当",
            WRITE_A,
            key_a.as_str(),
            key_a.as_str(),
            "一致",
        ),
        (
            "EB-CACHE-02相当",
            WRITE_B,
            key_b.as_str(),
            key_a.as_str(),
            "key が合わない",
        ),
    ];
    for (label, write, digest, supplied_key, expect) in steps {
        // 在庫の version と揃えた明示 version つき（version 未 specified は別診断で未対応）。
        let cache = format!(
            "      - uses: actions/cache/restore@v4\n        with:\n          key: {KEY_TEMPLATE}\n          path: deps-store\n          version: v6-compatible\n"
        );
        let compiled = compile(
            &f,
            &workflow(write, &cache),
            restrictions_of(&inventory(&format!("Linux-cargo-{supplied_key}"))),
        );
        let derived = messages(&compiled, "hashfiles-key-derived");
        assert!(
            derived
                .iter()
                .any(|m| m.contains(&format!("Linux-cargo-{digest}"))),
            "{label} の段1（key 値）: {derived:?}"
        );
        let layout = messages(&compiled, "cache-inventory-layout");
        if expect == "一致" {
            assert!(
                !layout
                    .iter()
                    .any(|m| m.contains("key が合わない") || m.contains("未解決の selector")),
                "{label} の段2: {layout:?}"
            );
        } else {
            assert!(
                layout.iter().any(|m| m.contains(expect)),
                "{label} の段2: {layout:?}"
            );
        }
        // 段4: member の内容・由来が観測されるのは restore 成功後だけで、この検査では結ばない。
        assert!(
            layout.iter().any(|m| m.contains("marker.txt")),
            "{label} の段4の範囲: {layout:?}"
        );
    }
    // 段3: version を明示しない step では version 同値性が有限候補（opaque）のまま残り、key が
    // 決まっても version 一致は断定しない。key 解決はこの段と独立に進む。
    let opaque_version = compile(
        &f,
        &workflow(WRITE_A, &cache_step(KEY_TEMPLATE)),
        restrictions_of(&inventory(&format!("Linux-cargo-{key_a}"))),
    );
    assert!(
        codes(&opaque_version).contains(&"cache-version".to_string()),
        "{:?}",
        codes(&opaque_version)
    );
    assert!(
        messages(&opaque_version, "hashfiles-key-derived")
            .iter()
            .any(|m| m.contains(&format!("Linux-cargo-{key_a}"))),
        "version が未明示でも key 解決は進む: {:?}",
        messages(&opaque_version, "hashfiles-key-derived")
    );
    // 段2 の prefix 候補: primary は合わなくても restore-keys が接頭辞として残る形。
    let prefix = compile(
        &f,
        &workflow(
            &format!("      - run: echo \"{}\" > Cargo.lock\n", LOCK_C.trim_end()),
            &cache_step_with_restore(
                KEY_TEMPLATE,
                "          restore-keys: |\n            Linux-cargo-\n",
            ),
        ),
        restrictions_of(&inventory("Linux-cargo-old")),
    );
    let layout = messages(&prefix, "cache-inventory-layout");
    assert!(
        !layout.iter().any(|m| m.contains("key が合わない")),
        "restore-keys が接頭辞の在庫を不一致にしない: {layout:?}"
    );
    assert!(
        messages(&prefix, "hashfiles-key-derived")
            .iter()
            .any(|m| m.contains(&format!("Linux-cargo-{key_c}"))),
        "{:?}",
        messages(&prefix, "hashfiles-key-derived")
    );
}
/// 以下はレビュー HK-1〜HK-5 の回帰検査（hashfiles-cache-key-implementation-review.json の
/// must-fix に対応させる）。
fn save_step(key: &str) -> String {
    format!(
        "      - uses: actions/cache/save@v4\n        with:\n          path: deps-store\n          key: {key}\n"
    )
}
fn restore_step(key: &str, path: &str) -> String {
    format!(
        "      - uses: actions/cache/restore@v4\n        with:\n          path: {path}\n          key: {key}\n"
    )
}

/// HK-1: 引用符付き literal 引数だけを受け取り、glob は残りの成分を最後まで照合する。
#[test]
fn hk_one_literal_arguments_and_component_wide_glob() {
    let f = Fixture::new();
    // 不一致例: `?` は1文字の名前だけ。Cargo.lock は一致せず、A 由来の key にならない。
    let question = KEY_TEMPLATE.replace("**/Cargo.lock", "?");
    let one_char = compile(
        &f,
        &workflow(WRITE_A, &cache_step(&question)),
        Restrictions::default(),
    );
    assert!(
        !object_names(&one_char)
            .iter()
            .any(|n| n.ends_with(&aggregate(&[LOCK_A]))),
        "? が複数文字の Cargo.lock へ一致している: {:?}",
        object_names(&one_char)
    );
    // 一致例: 1文字の名前 x には当たる。
    let one_char_hit = compile(
        &f,
        &workflow(
            "      - run: echo a > x\n",
            &cache_step("${{ runner.os }}-cargo-${{ hashFiles('?') }}"),
        ),
        Restrictions::default(),
    );
    assert!(
        object_names(&one_char_hit)
            .iter()
            .any(|n| n.ends_with(&aggregate(&["a\n"]))),
        "? が1文字の file へ当たらない: {:?}",
        object_names(&one_char_hit)
    );
    // 不一致例: literal prefix が一致しても、残り成分を最後まで照合する。
    let prefix_only = compile(
        &f,
        &workflow(
            "      - run: echo A > locks/other.txt\n",
            &cache_step("${{ runner.os }}-cargo-${{ hashFiles('locks/*/Cargo.lock') }}"),
        ),
        Restrictions::default(),
    );
    assert!(
        !object_names(&prefix_only)
            .iter()
            .any(|n| n.ends_with(&aggregate(&["A\n"]))),
        "先頭の locks だけで一致した: {:?}",
        object_names(&prefix_only)
    );
    // 一致例: 同じ pattern が正しい階層では1件一致する。
    let full_path = compile(
        &f,
        &workflow(
            "      - run: echo A > locks/sub/Cargo.lock\n",
            &cache_step("${{ runner.os }}-cargo-${{ hashFiles('locks/*/Cargo.lock') }}"),
        ),
        Restrictions::default(),
    );
    assert!(
        object_names(&full_path)
            .iter()
            .any(|n| n.ends_with(&aggregate(&["A\n"]))),
        "階層を揃えた一致が解決しない: {:?}",
        object_names(&full_path)
    );
    // 非 literal 引数は file 名として推測せず、未決定として理由を残す。
    let expression_arg = compile(
        &f,
        &workflow(
            WRITE_A,
            &cache_step("${{ runner.os }}-cargo-${{ hashFiles(env.LOCK) }}"),
        ),
        Restrictions::default(),
    );
    assert!(
        messages(&expression_arg, "hashfiles-key-unknown")
            .iter()
            .any(|m| m.contains("expression-unsupported")),
        "{:?}",
        messages(&expression_arg, "hashfiles-key-unknown")
    );
    assert!(!codes(&expression_arg).contains(&"hashfiles-key-derived".to_owned()));
}

/// HK-2: 復元領域に存在し得る member を不在と数えない。交差しない解決は閉じたまま残す。
#[test]
fn hk_two_restore_region_members_are_not_absent() {
    let scenario = serde_json::json!({
        "operation_outcome": true,
        "runs": [{"run": "run0", "event": "pull_request", "base_branch": "main", "fork": false}],
        "cache_inventory": [{
            "id": "hk2-seed", "scope": {"branch": "main"},
            "key": "seed", "path": "incoming", "version": "v1",
            "created_order": 0, "untrusted": false,
            "members": [{"relative_path": "Cargo.lock", "contents": [LOCK_A]}]
        }]
    });
    let f = Fixture::new();
    let yaml = workflow(
        &format!("{WRITE_A}{}", restore_step("seed", "incoming")),
        &cache_step(KEY_TEMPLATE),
    );
    let compiled = compile(&f, &yaml, restrictions_of(&scenario.to_string()));
    let unknown = messages(&compiled, "hashfiles-key-unknown");
    assert!(
        unknown.iter().any(|m| m.contains("restore-open-member")),
        "復元され得る incoming/Cargo.lock を無視した: {unknown:?}"
    );
    assert!(!codes(&compiled).contains(&"hashfiles-key-derived".to_owned()));
    assert!(
        !object_names(&compiled)
            .iter()
            .any(|n| n.ends_with(&aggregate(&[]))),
        "空一致を derived にしている: {:?}",
        object_names(&compiled)
    );
    // 対照: 取得領域と交差しない pattern は閉じたまま解決する。
    let disjoint = compile(
        &f,
        &workflow(
            &format!("{WRITE_A}{}", restore_step("seed", "incoming")),
            &cache_step("${{ runner.os }}-cargo-${{ hashFiles('locks/*/Cargo.lock') }}"),
        ),
        restrictions_of(&scenario.to_string()),
    );
    assert!(
        messages(&disjoint, "hashfiles-key-derived")
            .iter()
            .any(|m| m.contains("一致file 0件")),
        "交差しない領域まで未決定にした: {:?}",
        messages(&disjoint, "hashfiles-key-derived")
    );
}

/// HK-3: 飽和モデルは未解決の保存 key を拒否し、解決済みと非空在庫の扱いは対照的に保つ。
#[test]
fn hk_three_saturation_requires_resolved_save_keys() {
    let scenario = r#"{"operation_outcome": true, "saturation": true,
        "runs": [{"run": "run0", "event": "pull_request", "base_branch": "main", "fork": false}]}"#;
    let f = Fixture::new();
    let unresolved = compile_err(
        &f,
        &workflow(&format!("{CHECKOUT}{WRITE_A}"), &save_step(KEY_TEMPLATE)),
        restrictions_of(scenario),
    );
    assert!(
        unresolved.contains("--saturation") && unresolved.contains("未解決"),
        "未解決の保存 key を受理した: {unresolved}"
    );
    // 対照: 同じ key を静的に解ける入力は飽和モデルを作れ、署名は解決後 key を使う。
    let resolved = compile(
        &f,
        &workflow(WRITE_A, &save_step(KEY_TEMPLATE)),
        restrictions_of(scenario),
    );
    assert!(
        messages(&resolved, "hashfiles-key-derived")
            .iter()
            .any(|m| m.contains(&format!("key=Linux-cargo-{}", aggregate(&[LOCK_A])))),
        "{:?}",
        messages(&resolved, "hashfiles-key-derived")
    );
    // 非空在庫との併用拒否は維持する（レビュー HK-3 受理条件3）。
    let refused = compile_err(
        &f,
        &workflow(WRITE_A, &save_step(KEY_TEMPLATE)),
        restrictions_of(
            r#"{"operation_outcome": true, "saturation": true,
                "runs": [{"run": "run0", "event": "pull_request", "base_branch": "main", "fork": false}],
                "cache_inventory": [{"id": "x", "scope": {"branch": "main"}, "key": "k",
                  "path": "deps-store", "created_order": 0, "untrusted": false, "members": []}]}"#,
        ),
    );
    assert!(
        refused.contains("--saturation と非空 cache_inventory"),
        "在庫との併用拒否が消えた: {refused}"
    );
}

/// HK-4: `hashFiles` だけを内容消費者とする入力でも内容状態を宣言する。
#[test]
fn hk_four_hashfiles_declares_content_state() {
    use workflow_smv::smv::atom;
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &workflow(WRITE_A, &cache_step(KEY_TEMPLATE)),
        Restrictions::default(),
    );
    let expected = format!("file_j0_{}_content :", atom("/workspace/Cargo.lock"));
    assert!(
        compiled.smv.contains(&expected),
        "hashFiles が内容消費者なのに content 変数が未宣言"
    );
}

/// HK-5: 明示的な空の全一致一覧は矛盾として拒否し、真に0件と供給なしは受理する。
#[test]
fn hk_five_empty_supplied_match_list_is_a_conflict() {
    let scenario = |files: &str| {
        format!(
            r#"{{"operation_outcome": true,
              "runs": [{{"run": "run0", "event": "pull_request", "base_branch": "main", "fork": false}}],
              "cache_keys": [{{"id": "hk5", "run": 0, "job": "build", "step": 1, "input": "key",
                "match_set": "premise",
                "hash_files": [{{"patterns": ["**/Cargo.lock"], "files": {files}}}]}}]}}"#
        )
    };
    let f = Fixture::new();
    // 矛盾: 模型では Cargo.lock が一致するのに、全一致一覧を空と供給している。
    let conflict = compile_err(
        &f,
        &workflow(WRITE_A, &cache_step(KEY_TEMPLATE)),
        restrictions_of(&scenario("[]")),
    );
    assert!(
        conflict.contains("files が空") && conflict.contains("/workspace/Cargo.lock"),
        "空の全一致一覧を無視した: {conflict}"
    );
    // 対照1: 真に一致0件の入力は空一覧を受理する。
    let really_empty = compile(
        &f,
        &workflow(
            "      - run: echo A > other.txt\n",
            &cache_step(KEY_TEMPLATE),
        ),
        restrictions_of(&scenario("[]")),
    );
    assert!(
        codes(&really_empty).contains(&"hashfiles-key-conditional".to_owned()),
        "{:?}",
        codes(&really_empty)
    );
    // 対照2: 供給なしの自動導出は derived のまま。
    let auto = compile(
        &f,
        &workflow(WRITE_A, &cache_step(KEY_TEMPLATE)),
        Restrictions::default(),
    );
    assert!(
        codes(&auto).contains(&"hashfiles-key-derived".to_owned()),
        "{:?}",
        codes(&auto)
    );
}

/// HK-4 の補助検査（EB とは別建ての最小例）: 在庫から復元した内容と由来が模型状態として
/// 到達し、後続 step の読取りが同じ file identity の内容変数を読む。EB fixture の期待値は転記しない。
#[test]
fn hk_four_aux_restored_content_and_origin_are_reachable() {
    use workflow_smv::{smv::atom, verification};
    const RESTORED: &str = "restored-by-hk4-aux\n";
    const MARKER: &str = "/workspace/deps-store/marker.txt";
    let scenario = serde_json::json!({
        "operation_outcome": true,
        "runs": [{"run": "run0", "event": "push", "base_branch": "main", "fork": false}],
        "cache_inventory": [{
            "id": "hk4-aux", "scope": {"branch": "main"},
            "key": "seed", "path": "deps-store", "version": "v1",
            "created_order": 0, "untrusted": true,
            "members": [{"relative_path": "marker.txt", "contents": [RESTORED]}]
        }]
    });
    let yaml = [
        "on: push",
        "jobs:",
        "  build:",
        "    runs-on: ubuntu-latest",
        "    steps:",
        "      - uses: actions/cache/restore@v4",
        "        with:",
        "          key: seed",
        "          path: deps-store",
        "      - run: a=$(cat deps-store/marker.txt)",
        "",
    ]
    .join("\n");
    let f = Fixture::new();
    // 在庫との version 対応はモデル独自の互換性指定なので、公式 Action 入力ではない行を YAML に
    // 足さず、独立検査と同じ形（IR 上の Operation::Cache.version への束縛）で結ぶ
    // （レビュー other_review_notes）。
    let source = f.put("hk4.yml", &yaml);
    let mut input = parser::parse_workflows(&[source]).unwrap();
    for job in &mut input.jobs {
        for step in &mut job.steps {
            for op in &mut step.operations {
                if let workflow_smv::ir::Operation::Cache { version, .. } = op {
                    *version = Some("v1".to_owned());
                }
            }
        }
    }
    let compiled = compiler::compile(input, restrictions_of(&scenario.to_string())).unwrap();
    let content = format!("file_j0_{}_content", atom(MARKER));
    let untrusted = format!("file_j0_{}_untrusted", atom(MARKER));
    assert!(
        compiled.smv.contains(&format!("{content} :")),
        "復元対象の内容変数が未宣言"
    );
    // 読取り（cat）が同じ内容変数を読む式になっていること（別系統の file 状態を作っていないこと）。
    assert!(
        compiled.smv.contains(&format!("case {content} = ")),
        "読取りが復元fileの内容変数を読まない"
    );
    // 既存検査と同じ流儀で「起きない」を問う形で書き、偽なら到達可能と読む。
    let needle = format!("{content} = {}", atom(RESTORED));
    let probes = format!("\nCTLSPEC NAME hk4_origin := AG !({needle} & {untrusted} = TRUE);\n");
    let model = f.put("hk4.smv", &format!("{}{}", compiled.smv, probes));
    let result = verification::verify(&model, &f.root.join("hk4.log"), 120).unwrap();
    let log = fs::read_to_string(f.root.join("hk4.log")).unwrap();
    assert_eq!(result.exit_code, Some(0), "{log}");
    assert!(log.contains("No deadlock state exists"), "{log}");
    let found: Vec<bool> = result
        .properties
        .iter()
        .filter(|item| item.expression.contains(&needle))
        .map(|item| item.value)
        .collect();
    assert_eq!(found.len(), 1, "{:?}", result.properties);
    // 偽 = 到達可能（復元された内容と、その由来 flag が同時に観測できる）。
    assert!(!found[0], "復元内容と由来が同時に到達しない: {log}");
}

/// HK-2 の受理条件2: Artifact download の配下は member 列を列挙できないので、領域と交差する
/// pattern は一致0件を確定しない。交差しない pattern は従来どおり閉じる。
#[test]
fn hk_two_artifact_download_region_stays_open() {
    let download = concat!(
        "      - uses: actions/download-artifact@v4\n",
        "        with:\n",
        "          name: pkg\n",
        "          path: incoming\n"
    );
    let f = Fixture::new();
    let intersecting = compile(
        &f,
        &workflow(download, &cache_step(KEY_TEMPLATE)),
        Restrictions::default(),
    );
    let unknown = messages(&intersecting, "hashfiles-key-unknown");
    assert!(
        unknown.iter().any(|m| m.contains("restore-open-region")),
        "取得領域の配下を列挙済みとみなした: {unknown:?}"
    );
    assert!(
        !codes(&intersecting).contains(&"hashfiles-key-derived".to_owned()),
        "{:?}",
        codes(&intersecting)
    );
    // 対照: 取得領域と交差しない pattern は 0 件一致を確定できる。
    let disjoint = compile(
        &f,
        &workflow(
            download,
            &cache_step("${{ runner.os }}-cargo-${{ hashFiles('locks/*/Cargo.lock') }}"),
        ),
        Restrictions::default(),
    );
    assert!(
        messages(&disjoint, "hashfiles-key-derived")
            .iter()
            .any(|m| m.contains("一致file 0件")),
        "{:?}",
        messages(&disjoint, "hashfiles-key-derived")
    );
}

/// HK-1R: 受理した directory pattern は暗黙子孫（`implicitDescendants`）を含み、末尾 slash は
/// directory 限定として regular file を拾わない。
#[test]
fn hk_one_r_implicit_descendants_and_directory_only() {
    let f = Fixture::new();
    // `locks` は検索 root になり、配下の a.txt を暗黙子孫 pattern `locks/**` で拾う。
    let directory = compile(
        &f,
        &workflow(
            "      - run: echo A > locks/a.txt\n",
            &cache_step("${{ runner.os }}-x-${{ hashFiles('locks') }}"),
        ),
        Restrictions::default(),
    );
    let expected = format!("Linux-x-{}", aggregate(&["A\n"]));
    assert!(
        object_names(&directory).contains(&expected),
        "暗黙子孫が含まれない: {:?}",
        object_names(&directory)
    );
    // `*` に一致する directory a を経由して a/b.txt も拾う。
    let wildcard = compile(
        &f,
        &workflow(
            "      - run: echo A > a/b.txt\n",
            &cache_step("${{ runner.os }}-x-${{ hashFiles('*') }}"),
        ),
        Restrictions::default(),
    );
    assert!(
        object_names(&wildcard).contains(&expected),
        "`*` の暗黙子孫が含まれない: {:?}",
        object_names(&wildcard)
    );
    // 末尾 slash は directory 限定なので、`locks` という名前の regular file は一致しない。
    let slashed = compile(
        &f,
        &workflow(
            "      - run: echo A > locks\n",
            &cache_step("${{ runner.os }}-x-${{ hashFiles('locks/') }}"),
        ),
        Restrictions::default(),
    );
    assert!(
        messages(&slashed, "hashfiles-key-derived")
            .iter()
            .any(|m| m.contains("一致file 0件")),
        "directory 限定 pattern が regular file を拾った: {:?}",
        messages(&slashed, "hashfiles-key-derived")
    );
    assert!(
        !object_names(&slashed)
            .iter()
            .any(|name| name.ends_with(&aggregate(&["A\n"]))),
        "{:?}",
        object_names(&slashed)
    );
    // 暗黙子孫と明示 `**` が同じ file に当たっても、集計は1回（2回なら digest が変わる）。
    let twice = compile(
        &f,
        &workflow(
            "      - run: echo A > locks/a.txt\n",
            &cache_step("${{ runner.os }}-x-${{ hashFiles('locks', 'locks/**') }}"),
        ),
        Restrictions::default(),
    );
    assert!(
        object_names(&twice).contains(&expected),
        "同じ file を重複集計した: {:?}",
        object_names(&twice)
    );
    // 同じ検索 root に複数 file が並ぶ場合は、兄弟順の根拠がないので従来どおり unknown。
    let siblings = compile(
        &f,
        &workflow(
            "      - run: echo A > locks/a.txt\n      - run: echo B > locks/b.txt\n",
            &cache_step("${{ runner.os }}-x-${{ hashFiles('locks') }}"),
        ),
        Restrictions::default(),
    );
    assert!(
        messages(&siblings, "hashfiles-key-unknown")
            .iter()
            .any(|m| m.contains("order-unverified")),
        "{:?}",
        messages(&siblings, "hashfiles-key-unknown")
    );
}

/// HK-2R: 初期 remote Cache 在庫が空でも、同一runの別jobで保存した Cache の member は
/// restore 先に現れ得る。空一致を derived にしない。
#[test]
fn hk_two_r_in_run_cache_transfer_is_not_absent() {
    let cross_job = |pattern: &str| {
        let key_line = format!("          key: key-${{{{ hashFiles('{pattern}') }}}}");
        [
            "on: pull_request",
            "jobs:",
            "  producer:",
            "    runs-on: ubuntu-latest",
            "    steps:",
            "      - run: echo A > payload/Cargo.lock",
            "      - uses: actions/cache/save@v4",
            "        with:",
            "          path: payload",
            "          key: seed",
            "  consumer:",
            "    needs: producer",
            "    runs-on: ubuntu-latest",
            "    steps:",
            "      - uses: actions/cache/restore@v4",
            "        with:",
            "          path: payload",
            "          key: seed",
            "      - uses: actions/cache/save@v4",
            "        with:",
            "          path: deps-store",
            key_line.as_str(),
            "",
        ]
        .join("\n")
    };
    let f = Fixture::new();
    let transfer = compile(&f, &cross_job("**/Cargo.lock"), Restrictions::default());
    let unknown = messages(&transfer, "hashfiles-key-unknown");
    assert!(
        unknown
            .iter()
            .any(|m| m.contains("restore-open-region") || m.contains("restore-open-member")),
        "実行内 Cache 移転を無視した: {unknown:?}"
    );
    assert!(
        !codes(&transfer).contains(&"hashfiles-key-derived".to_owned()),
        "{:?}",
        codes(&transfer)
    );
    assert!(
        !object_names(&transfer).iter().any(|name| name == "key-"),
        "空一致を derived にした: {:?}",
        object_names(&transfer)
    );
    // 対照: 取得領域と交差しない pattern は閉じたまま解決する。
    let disjoint = compile(
        &f,
        &cross_job("locks/*/Cargo.lock"),
        Restrictions::default(),
    );
    assert!(
        messages(&disjoint, "hashfiles-key-derived")
            .iter()
            .any(|m| m.contains("一致file 0件")),
        "{:?}",
        messages(&disjoint, "hashfiles-key-derived")
    );
    // 併存: 初期在庫の member が既知でも、実行内保存が取得元になり得るなら閉じない。
    let scenario = serde_json::json!({
        "operation_outcome": true,
        "runs": [{"run": "run0", "event": "pull_request", "base_branch": "main", "fork": false}],
        "cache_inventory": [{
            "id": "hk2r-seed", "scope": {"branch": "main"},
            "key": "seed", "path": "payload", "version": "v1",
            "created_order": 0, "untrusted": false,
            "members": [{"relative_path": "Cargo.lock", "contents": ["inventory-side\n"]}]
        }]
    });
    let both = compile(
        &f,
        &cross_job("**/Cargo.lock"),
        restrictions_of(&scenario.to_string()),
    );
    assert!(
        !codes(&both).contains(&"hashfiles-key-derived".to_owned()),
        "初期在庫だけを根拠に閉じた: {:?}",
        codes(&both)
    );
    assert!(
        codes(&both).contains(&"hashfiles-key-unknown".to_owned()),
        "{:?}",
        codes(&both)
    );
}

/// HK-2R-KEY: 保存側 key が式（`${{ }}` を含む）のとき、その未解任性を「取得元が無い」根拠に
/// 使わない。保存側が同じ値へ解ける式でも literal でも、下流の 0 件一致を誤確定しないこと、
/// 保存側が解けない場合も未取得元として閉じないこと、取得領域と交差しない pattern の対照が
/// 閉じたまま残ることを対で検査する（審査者11検査 `resolved_save_key_is_not_compared_as_raw_template` 対応）。
#[test]
fn hk_two_r_key_expression_save_key_is_not_a_missing_source() {
    let seed_value = format!("Linux-seed-{}", aggregate(&["A\n"]));
    let cross_job = |save_key: &str, restore_key: &str, pattern: &str| -> String {
        let lines: Vec<String> = vec![
            "on: pull_request".to_owned(),
            "jobs:".to_owned(),
            "  producer:".to_owned(),
            "    runs-on: ubuntu-latest".to_owned(),
            "    steps:".to_owned(),
            "      - run: echo A > payload/Cargo.lock".to_owned(),
            "      - uses: actions/cache/save@v4".to_owned(),
            "        with:".to_owned(),
            "          path: payload".to_owned(),
            format!("          key: {save_key}"),
            "  consumer:".to_owned(),
            "    needs: producer".to_owned(),
            "    runs-on: ubuntu-latest".to_owned(),
            "    steps:".to_owned(),
            "      - uses: actions/cache/restore@v4".to_owned(),
            "        with:".to_owned(),
            "          path: payload".to_owned(),
            format!("          key: {restore_key}"),
            "      - uses: actions/cache/save@v4".to_owned(),
            "        with:".to_owned(),
            "          path: deps-store".to_owned(),
            format!("          key: key-${{{{ hashFiles('{pattern}') }}}}"),
            String::new(),
        ];
        lines.join("\n")
    };
    let expression = "${{ runner.os }}-seed-${{ hashFiles('payload/Cargo.lock') }}";
    let f = Fixture::new();

    // 式で保存した key は導出済みで、consumer の restore 要求と同じ値になる。
    let derived_save = compile(
        &f,
        &cross_job(expression, &seed_value, "**/Cargo.lock"),
        Restrictions::default(),
    );
    assert!(
        object_names(&derived_save).contains(&seed_value),
        "保存側 key の導出自体に失敗: {:?}",
        object_names(&derived_save)
    );
    assert!(
        messages(&derived_save, "hashfiles-key-unknown")
            .iter()
            .any(|m| m.contains("jobconsumer")
                && (m.contains("restore-open-region") || m.contains("restore-open-member"))),
        "解決済みの保存 Cache を取得元から落とした: {:?}",
        messages(&derived_save, "hashfiles-key-unknown")
    );
    assert!(
        !object_names(&derived_save)
            .iter()
            .any(|name| name == "key-"),
        "consumer の key を空一致へ確定した: {:?}",
        object_names(&derived_save)
    );

    // 同じ値を名指しする literal 保存でも挙動は同じ（式だけを特別扱いしない）。
    let literal_save = compile(
        &f,
        &cross_job(&seed_value, &seed_value, "**/Cargo.lock"),
        Restrictions::default(),
    );
    assert!(
        messages(&literal_save, "hashfiles-key-unknown")
            .iter()
            .any(|m| m.contains("jobconsumer")),
        "literal 保存 key の対照が閉じている: {:?}",
        messages(&literal_save, "hashfiles-key-unknown")
    );
    assert!(
        !object_names(&literal_save)
            .iter()
            .any(|name| name == "key-"),
        "{:?}",
        object_names(&literal_save)
    );

    // 保存側 key が解けない場合も、照合不能を不一致へ変えない。
    let unresolved_save = compile(
        &f,
        &cross_job(
            "${{ runner.os }}-seed-${{ hashFiles(env.LOCK) }}",
            &seed_value,
            "**/Cargo.lock",
        ),
        Restrictions::default(),
    );
    assert!(
        messages(&unresolved_save, "hashfiles-key-unknown")
            .iter()
            .any(|m| m.contains("jobconsumer")),
        "保存側 key の未解任性を不在の根拠にした: {:?}",
        codes(&unresolved_save)
    );
    assert!(
        !object_names(&unresolved_save)
            .iter()
            .any(|name| name == "key-"),
        "{:?}",
        object_names(&unresolved_save)
    );

    // 対照: 取得領域と交差しない pattern は閉じたまま 0 件一致を解決する。
    let disjoint = compile(
        &f,
        &cross_job(expression, &seed_value, "locks/*/Cargo.lock"),
        Restrictions::default(),
    );
    assert!(
        messages(&disjoint, "hashfiles-key-derived")
            .iter()
            .any(|m| m.contains("jobconsumer") && m.contains("一致file 0件")),
        "交差しない pattern まで開いた: {:?}",
        messages(&disjoint, "hashfiles-key-derived")
    );
}
