//! 初期 remote Cache 在庫（scenario 入力 `cache_inventory`）の回帰検査。
//! 規則の出所は `outputs/expected-vs-rust-2026-12-04/initial-cache-design-review.json`
//! （判断 D1〜D4・不変条件 I1〜I7・検査群 T1〜T10）。
//! 実workflowや入力Shellは実行せず、NuSMV 2系統での到達可能性と生成モデルの構造だけを見る。
//! 在庫の key・path・格納file・内容は `experiments/expected-behavior/fixtures/cache-inventory.md`
//! の EB-CACHE-01 / EB-RKEY-01 の実値に揃え、2件並べる組み合わせだけ制御用の合成値を使う。
//!
//! 検査群の対応は次のとおり。T10（20 scenario の再変換と不足情報の報告継続）は変換実行側で
//! 扱うため、ここでは同一入力の byte 同一性（T9）と診断保持だけを受け持つ。
//! - T1 `supplied_inventory_gives_exact_prefix_and_miss_outputs`
//! - T2 `inventory_scope_visibility_follows_branch_and_pr_merge_ref`
//! - T3 `initial_inventory_untrusted_flag_propagates_to_restored_file_origin`
//! - T4 `created_order_selects_only_the_newest_initial_entry` /
//!   `repeated_restores_without_save_pick_the_same_entry` /
//!   `in_run_save_epoch_is_newer_than_initial_inventory`
//! - T5 `same_identity_inventory_blocks_overwrite_save`
//! - T6 `initial_member_contents_are_chosen_once_with_matching_digest` /
//!   `omitted_inventory_version_keeps_both_possibilities_and_diagnostic`
//! - T7 `malformed_inventory_inputs_are_rejected` / `inventory_schema_fields_are_required` /
//!   `display_ids_never_become_smv_symbols`
//! - T8 `open_inventory_keeps_diagnostic_and_closed_inventory_states_the_premise`
//! - T9 `omitted_inventory_keeps_pre_inventory_model_bytes` /
//!   `nonempty_inventory_with_saturation_is_refused` /
//!   `restore_only_inventory_has_nonempty_initial_states_and_bounded_epochs`
use super::*;
use sha2::{Digest as _, Sha256};
use workflow_smv::{compiler, ir::Restrictions, parser, verification};

/// fixture EB-CACHE-01 の保存済み primary key 実値。
const KEY: &str = "Linux-cargo-f8797a6753c79c053a5082ad62b1a7eac71bab6f354324bc77991abd407c0c0a";
/// EB-RKEY-01 の prefix 一致 key 実値。
const PREFIX_KEY: &str = "Linux-cargo-old";
/// 復元先（`path: deps-store` は workspace 配下へ正規化される）。
const REGION: &str = "/workspace/deps-store";
/// 追跡する member file。
const MARKER: &str = "/workspace/deps-store/marker.txt";
/// 実行内保存にだけ含める file（epoch の新旧を contents 之外でも区別するため）。
const EXTRA: &str = "/workspace/deps-store/extra.txt";
/// EB-CACHE-01 の格納内容。
const CONTENT_A: &str = "inventory-A\n";
/// EB-RKEY-01 の格納内容。
const CONTENT_OLD: &str = "inventory-old\n";
/// 上の値を scenario JSON の文字列として書いた形（source 上は `\` と `n` の 2 文字）。
const CONTENT_A_JSON: &str = "inventory-A\\n";
const CONTENT_OLD_JSON: &str = "inventory-old\\n";
/// 復元 step（job 0 step 0）の hit 記号。
const HIT: &str = "cache_hit_j0_s0";

fn hex(value: &str) -> String {
    workflow_smv::smv::atom(value)
}
fn file_var(path: &str) -> String {
    format!("file_j0_{}", hex(path))
}
fn content_var(path: &str) -> String {
    format!("{}_content", file_var(path))
}
fn digest_var(path: &str) -> String {
    format!("{}_digest", file_var(path))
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
/// SMV の式は NuSMV が括弧を正規化して表示するため、検査式の検索は needle（一意な断片）で行う。
/// `!` は比較より強く結合するので、検査式全体は常に括弧で包む。
fn content_is(path: &str, value: &str) -> String {
    format!("({} = {})", content_var(path), hex(value))
}
fn digest_is(path: &str, value: &str) -> String {
    format!("({} = {})", digest_var(path), hex(&sha256_hex(value)))
}
/// program counter で観測時点を絞る（到達可能性が trace 全体から見えないようにする）。
fn at_pc(step: &str, body: &str) -> String {
    format!("(pc_j0 = {step} & {body})")
}
/// 復元手順の hit 出力。`site` は `j0_s0` のような job/step 対応。
fn hit_is(site: &str, value: &str) -> String {
    format!("(cache_hit_{site} = {})", hex(value))
}
/// 検査式と、NuSMV 表示からそれを引くための needle。
struct Probe {
    expression: String,
    needle: String,
}
fn probe(expression: String, needle: &str) -> Probe {
    Probe {
        expression,
        needle: needle.into(),
    }
}
/// 追加の `AG !expr` を書いたモデルを NuSMV で実行し、結果を返す。
fn inspect(
    f: &Fixture,
    mut compiled: compiler::Compiled,
    probes: &[Probe],
) -> verification::CheckResult {
    for item in probes {
        compiled.smv.push_str(&format!(
            "\nCTLSPEC NAME check_{} := AG !{};\n",
            hex(&item.needle),
            item.expression
        ));
    }
    let model = f.put("cache.smv", &compiled.smv);
    if let Ok(out) = std::env::var("SMV_TEST_OUTPUT") {
        let dest = PathBuf::from(out).join(f.root.file_name().unwrap());
        fs::create_dir_all(&dest).unwrap();
        let _ = fs::copy(&model, dest.join("cache.smv"));
    }
    let result = verification::verify(&model, &f.root.join("check.log"), 120).unwrap();
    let log = fs::read_to_string(f.root.join("check.log")).unwrap();
    // NuSMV の構文・型エラーを「不成立」と取り違えない。
    assert_eq!(result.exit_code, Some(0), "{log}");
    assert_eq!(result.initial_states_nonempty, Some(true), "{log}");
    assert!(log.contains("No deadlock state exists"), "{log}");
    if let Ok(out) = std::env::var("SMV_TEST_OUTPUT") {
        let dest = PathBuf::from(out).join(f.root.file_name().unwrap());
        fs::create_dir_all(&dest).unwrap();
        for name in ["cache.smv", "check.log"] {
            let _ = fs::copy(f.root.join(name), dest.join(name));
        }
    }
    result
}
/// needle を含む検査式が到達可能か（`AG !expr` が偽であること）。
/// 同じ式を追加したときに重複しても値は一致するはずなので、一致が複数でも許す。
fn reaches(result: &verification::CheckResult, item: &Probe) -> bool {
    let found: Vec<bool> = result
        .properties
        .iter()
        .filter(|p| p.expression.contains(&item.needle))
        .map(|p| p.value)
        .collect();
    assert_eq!(
        found.len(),
        1,
        "needle {:?} の検査式が {} 件: {:?}",
        item.needle,
        found.len(),
        result.properties
    );
    !found[0]
}
/// compile が必ず出力する性質（transfer など）の到達可否。
fn reaches_named(result: &verification::CheckResult, name: &str) -> bool {
    let found: Vec<bool> = result
        .properties
        .iter()
        .filter(|p| p.expression == format!("AG !{name}"))
        .map(|p| p.value)
        .collect();
    assert!(!found.is_empty(), "性質がありません: {name}");
    assert!(
        found.windows(2).all(|pair| pair[0] == pair[1]),
        "同一式の性質が食い違った: {name}"
    );
    !found[0]
}
/// `field` の INIT 値（初期在庫の epoch・由來などの初期化検査用）。
fn init_value(smv: &str, field: &str) -> Option<String> {
    let marker = format!("init({field}) := ");
    let begin = smv.find(&marker)?;
    let rest = &smv[begin + marker.len()..];
    Some(rest.split(';').next().unwrap().trim().to_owned())
}
fn declared_var(smv: &str, name: &str) -> Option<String> {
    let prefix = format!("{name} :");
    Some(
        smv.lines()
            .find(|line| line.trim_start().starts_with(&prefix))?
            .trim()
            .to_owned(),
    )
}
fn diagnostics(compiled: &compiler::Compiled, code: &str) -> Vec<String> {
    compiled
        .manifest
        .ir
        .diagnostics
        .iter()
        .filter(|d| d.code == code)
        .map(|d| d.message.clone())
        .collect()
}
fn compile(f: &Fixture, yaml: &str, restrictions: Restrictions) -> compiler::Compiled {
    let source = f.put("cache.yml", yaml);
    compiler::compile(parser::parse_workflows(&[source]).unwrap(), restrictions).unwrap()
}
fn compile_err(f: &Fixture, yaml: &str, restrictions: Restrictions) -> String {
    let source = f.put("cache.yml", yaml);
    match compiler::compile(parser::parse_workflows(&[source]).unwrap(), restrictions) {
        Err(message) => message,
        Ok(_) => panic!("不正入力を拒否しなかった"),
    }
}
fn baseline_yaml(rel: &str) -> PathBuf {
    PathBuf::from("benchmarks/corpus-sat").join(rel)
}
/// 在庫なしの scenario JSON（`cache_inventory` 省略形）を JSON 経由で読む。
/// `deny_unknown_fields` と既定値の検査も兼ねる。
fn scenario(inventory: &str) -> Restrictions {
    let text = format!(
        r#"{{"operation_outcome": true,
            "runs": [{{"run": "run0", "event": "push", "base_branch": "main", "fork": false}}]
            {inventory}}}"#
    );
    serde_json::from_str(&text).unwrap_or_else(|e| panic!("scenario不正 {text}: {e}"))
}
/// base branch が main と release の PR run を 1 つずつ（T2 の可視性検査用）。
fn pr_scenario(inventory: &str) -> Restrictions {
    let text = format!(
        r#"{{"operation_outcome": true,
            "runs": [
              {{"run": "run0", "event": "pull_request", "base_branch": "main", "fork": false, "default_branch": "main"}},
              {{"run": "run1", "event": "pull_request", "base_branch": "release", "fork": false, "default_branch": "main", "workflow_present": true}}
            ]
            {inventory}}}"#
    );
    serde_json::from_str(&text).unwrap_or_else(|e| panic!("scenario不正 {text}: {e}"))
}
/// 在庫 1 件の JSON（EB-CACHE-01 の格納内容 1 件）。
fn entry(id: &str, scope: &str, key: &str, version: &str, order: i64, untrusted: &str) -> String {
    entry_with(
        id,
        scope,
        key,
        version,
        order,
        untrusted,
        &[("marker.txt", &[CONTENT_A_JSON])],
    )
}
/// 汎用の在庫 1 件。contents を複数渡すと「選び取り候補」になる。
fn entry_with(
    id: &str,
    scope: &str,
    key: &str,
    version: &str,
    order: i64,
    untrusted: &str,
    members: &[(&str, &[&str])],
) -> String {
    let members_json = members
        .iter()
        .map(|(path, contents)| {
            let values = contents
                .iter()
                .map(|value| format!("\"{value}\""))
                .collect::<Vec<_>>()
                .join(",");
            format!(r#"{{"relative_path": "{path}", "contents": [{values}]}}"#)
        })
        .collect::<Vec<_>>()
        .join(",");
    format!(
        r#"{{"id": "{id}", "scope": {scope}, "key": "{key}", "path": "deps-store", {version}
            "created_order": {order}, "untrusted": {untrusted}, "members": [{members_json}]}}"#
    )
}
fn inventory_of(entries: &[String]) -> String {
    format!(", \"cache_inventory\": [{}]", entries.join(","))
}
fn complete(flag: bool) -> String {
    format!(", \"cache_inventory_complete\": {flag}")
}
/// 復元手順と file 読取りだけの workflow（restore-only。宣言 cache 保存 object は 0 件）。
fn restore_yaml(key: &str, restore_keys: &str, version: &str, reads: &str) -> String {
    format!(
        r#"
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with:
          key: {key}
          path: deps-store
{restore_keys}{version}{reads}"#
    )
}
/// `cat` を代入の形で読み、file と member の内容状態を有効化する手順。
const READ: &str = "      - run: a=$(cat deps-store/marker.txt)\n";
const VERSION: &str = "          version: v6-compatible\n";

/// EB-RKEY-01 の primary key に相当させる合成値（fixture は prefix 一致のみ実値で定義）。
const NEW_KEY: &str = "Linux-cargo-unresolved-primarykey";

/// T1: CLI scenario 入力を読み、整合する scope/version と通常の操作成否の下で
/// exact / prefix / miss を区別する。exact は hit=true、prefix は hit=false（空文字ではない）で
/// 実際に復元が起き、miss は hit が空のまま復元が起きない。
/// prefix を「false でも空でもなければ成立」扱いにしないため、期待値を 1 つずつ固定する。
#[test]
fn supplied_inventory_gives_exact_prefix_and_miss_outputs() {
    let exact = inventory_of(&[entry(
        "fixture-base-main",
        r#"{"branch": "main"}"#,
        KEY,
        r#""version": "v6-compatible","#,
        0,
        "false",
    )]);
    let prefix = inventory_of(&[entry_with(
        "fixture-base-main-prefix",
        r#"{"branch": "main"}"#,
        PREFIX_KEY,
        r#""version": "v6-compatible","#,
        0,
        "false",
        &[("marker.txt", &[CONTENT_OLD_JSON])],
    )]);
    let other_version = inventory_of(&[entry(
        "fixture-other-version",
        r#"{"branch": "main"}"#,
        KEY,
        r#""version": "v5-legacy","#,
        0,
        "false",
    )]);
    let other_key = inventory_of(&[entry(
        "fixture-other-key",
        r#"{"branch": "main"}"#,
        "Linux-npm-unrelated",
        r#""version": "v6-compatible","#,
        0,
        "false",
    )]);
    for (label, key, restore_keys, inventory, supplied, content, expected_hit, restored) in [
        (
            "exact hit",
            KEY,
            "",
            exact.clone(),
            true,
            CONTENT_A,
            "true",
            true,
        ),
        (
            "prefix hit through restore-keys",
            NEW_KEY,
            "          restore-keys: Linux-cargo-\n",
            prefix,
            true,
            CONTENT_OLD,
            "false",
            true,
        ),
        (
            "version mismatch keeps miss",
            KEY,
            "",
            other_version,
            true,
            CONTENT_A,
            "",
            false,
        ),
        (
            "key mismatch keeps miss",
            KEY,
            "",
            other_key,
            true,
            CONTENT_A,
            "",
            false,
        ),
        (
            "empty inventory keeps miss",
            KEY,
            "",
            ", \"cache_inventory\": []".into(),
            false,
            CONTENT_A,
            "",
            false,
        ),
        (
            "omitted inventory keeps miss",
            KEY,
            "",
            String::new(),
            false,
            CONTENT_A,
            "",
            false,
        ),
    ] {
        let f = Fixture::new();
        let compiled = compile(
            &f,
            &restore_yaml(key, restore_keys, VERSION, READ),
            scenario(&inventory),
        );
        // 供給した contents は有限 domain に入り、未供給の値は domain 外のままなので
        // 内容の到達可能性を検査できるのは供給時だけである。
        let mut probes = vec![probe(hit_is("j0_s0", expected_hit), HIT)];
        if supplied {
            probes.push(probe(content_is(MARKER, content), &hex(content)));
        }
        let result = inspect(&f, compiled, &probes);
        assert!(
            reaches(&result, &probes[0]),
            "{label}: cache_hit={expected_hit:?} が到達不能"
        );
        assert_eq!(
            reaches_named(&result, "transfer"),
            restored,
            "{label}: 復元 transfer の到達可能性が期待と違う"
        );
        if supplied {
            assert_eq!(
                reaches(&result, &probes[1]),
                restored,
                "{label}: 復元内容の到達可能性が期待と違う"
            );
        }
    }
}

/// T2: branch 直値・base branch・default branch と run 参照（PR merge ref）の可視性。
/// 同一 PR の過去実行が残した在庫はその PR に見え、base branch 在庫は base が同じ PR にだけ見え、
/// 別 base branch の PR には見えない。
#[test]
fn inventory_scope_visibility_follows_branch_and_pr_merge_ref() {
    let yaml = restore_yaml(KEY, "", VERSION, READ);
    for (scope, visible_to_run0, visible_to_run1) in [
        (r#"{"branch": "main"}"#, true, true),
        (r#"{"branch": "release"}"#, false, true),
        (r#"{"run": "run0"}"#, true, false),
        (r#"{"run": "run1"}"#, false, true),
    ] {
        let f = Fixture::new();
        let paths = vec![
            f.put(
                "p.yml",
                &yaml.replace("on: push", "name: P\non: pull_request"),
            ),
            f.put("c.yml", &yaml.replace("on: push", "on: pull_request")),
        ];
        let compiled = compiler::compile(
            parser::parse_workflows(&paths).unwrap(),
            pr_scenario(&inventory_of(&[entry(
                "scoped",
                scope,
                KEY,
                r#""version": "v6-compatible","#,
                0,
                "false",
            )])),
        )
        .unwrap();
        let probes = vec![
            probe(hit_is("j0_s0", "true"), "cache_hit_j0_s0"),
            probe(hit_is("j1_s0", "true"), "cache_hit_j1_s0"),
        ];
        let result = inspect(&f, compiled, &probes);
        assert_eq!(
            reaches(&result, &probes[0]),
            visible_to_run0,
            "scope {scope}: run0（base main）の可視性が期待と違う"
        );
        assert_eq!(
            reaches(&result, &probes[1]),
            visible_to_run1,
            "scope {scope}: run1（base release）の可視性が期待と違う"
        );
    }
}

/// T3: 初期在庫の `untrusted` は member 由来・object 由来・復元 file の由來と shared 旗へ伝播し、
/// 権限を持つ利用箇所の性質を成立させる。同じ内容で trusted な在庫では成立しない。
/// 由來 flag は入力の明示前提であり、branch や key から導かない。
#[test]
fn initial_inventory_untrusted_flag_propagates_to_restored_file_origin() {
    for (untrusted, expected) in [("true", true), ("false", false)] {
        let f = Fixture::new();
        let compiled = compile(
            &f,
            &restore_yaml(
                KEY,
                "",
                VERSION,
                "      - run: a=$(cat deps-store/marker.txt)\n      - run: cat deps-store/marker.txt\n",
            ),
            scenario(&inventory_of(&[entry(
                "fixture-base-main",
                r#"{"branch": "main"}"#,
                KEY,
                r#""version": "v6-compatible","#,
                0,
                untrusted,
            )])),
        );
        // 構造: 在庫の flag が member と object の初期値へ直接現れる。
        for field in [
            format!("object_0_member_{}_untrusted", hex("marker.txt")),
            "object_0_untrusted".into(),
        ] {
            assert_eq!(
                init_value(&compiled.smv, &field).as_deref(),
                Some(if expected { "TRUE" } else { "FALSE" }),
                "在庫の untrusted={untrusted} が {field} の初期値へ反映されていない"
            );
        }
        let result = inspect(&f, compiled, &[]);
        // 挙動: 復元された file が shared（他所から来た）かつ未信頼として読まれ、
        // 権限を持つ job で利用される経路が untrusted=true のときだけ開く。
        for name in [
            "privileged_untrusted_use",
            "untrusted_transfer",
            "untrusted_use",
        ] {
            assert_eq!(
                reaches_named(&result, name),
                expected,
                "untrusted={untrusted} で {name} の到達性が期待と違う"
            );
        }
    }
}

/// 2 件の在庫（prefix 一致・created_order 違い）を組む。contents は fixture の 2 実値を使い、
/// key だけ prefix を共有する合成値にする。
fn order_pair(low: i64, high: i64) -> Vec<String> {
    vec![
        entry_with(
            "order-low",
            r#"{"branch": "main"}"#,
            "Linux-cargo-low",
            r#""version": "v6-compatible","#,
            low,
            "false",
            &[("marker.txt", &[CONTENT_OLD_JSON])],
        ),
        entry_with(
            "order-high",
            r#"{"branch": "main"}"#,
            "Linux-cargo-high",
            r#""version": "v6-compatible","#,
            high,
            "false",
            &[("marker.txt", &[CONTENT_A_JSON])],
        ),
    ]
}
const PREFIX_LINE: &str = "          restore-keys: Linux-cargo-\n";

/// T4(a): prefix に一致する初期在庫が 2 件あるとき `created_order` の新しい方だけを選ぶ。
/// 数値そのものは使わず序号へ正規化すること、入力の配列順ではなく created_order が根拠であることを
/// 入れ替え対照で確認する。
#[test]
fn created_order_selects_only_the_newest_initial_entry() {
    let yaml = restore_yaml(NEW_KEY, PREFIX_LINE, VERSION, READ);
    for (low, high, chosen, rejected) in [
        (3, 7, CONTENT_A, CONTENT_OLD),
        // created_order だけ入れ替えると選ばれる contents も入れ替わる。
        (7, 3, CONTENT_OLD, CONTENT_A),
    ] {
        let f = Fixture::new();
        let compiled = compile(&f, &yaml, scenario(&inventory_of(&order_pair(low, high))));
        // 宣言 cache 保存 object が無いので、在庫が入力順に object_0・object_1 を取る。
        let objects: Vec<(&str, Option<&str>, bool)> = compiled
            .manifest
            .objects
            .iter()
            .map(|o| (o.id.as_str(), o.inventory_id.as_deref(), o.initial))
            .collect();
        assert_eq!(
            objects,
            [
                ("object_0", Some("order-low"), true),
                ("object_1", Some("order-high"), true),
            ],
            "object 番号は入力の配列順であり created_order 順ではない"
        );
        let actual: Vec<String> = ["object_0", "object_1"]
            .iter()
            .map(|id| {
                init_value(&compiled.smv, &format!("{id}_epoch"))
                    .expect("初期在庫の epoch 初期化が無い")
            })
            .collect();
        // 正規化序号は created_order の昇順。0 は object 未存在を表す値として空ける。
        let expected: Vec<String> = [low, high]
            .iter()
            .map(|order| if *order == low.min(high) { "1" } else { "2" }.to_owned())
            .collect();
        assert_eq!(
            actual, expected,
            "created_order を正規化した初期 epoch が昇順になっていない"
        );
        let probes = vec![
            probe(content_is(MARKER, chosen), &hex(chosen)),
            probe(content_is(MARKER, rejected), &hex(rejected)),
        ];
        let result = inspect(&f, compiled, &probes);
        assert!(
            reaches(&result, &probes[0]),
            "created_order {high}/({low},{high}) の contents が選ばれない"
        );
        assert!(
            !reaches(&result, &probes[1]),
            "created_order の古い contents が復元された"
        );
    }
}

/// T4(b): 保存を挟まない 2 回の復元は同じ entry・同じ内容を選ぶ。
/// 2 回目も hit（prefix 一致）になり、観測時点の内容が最初の選択と食い違わないことを見る。
#[test]
fn repeated_restores_without_save_pick_the_same_entry() {
    let f = Fixture::new();
    let yaml = format!(
        r#"
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with:
          key: {NEW_KEY}
          path: deps-store
{PREFIX_LINE}{VERSION}      - uses: actions/cache/restore@v4
        with:
          key: {NEW_KEY}
          path: deps-store
{PREFIX_LINE}{VERSION}{READ}"#
    );
    let compiled = compile(&f, &yaml, scenario(&inventory_of(&order_pair(3, 7))));
    assert_eq!(
        compiled.manifest.objects.len(),
        2,
        "在庫以外に object がある"
    );
    let probes = vec![
        probe(hit_is("j0_s1", "false"), "AG !(cache_hit_j0_s1"),
        // 2 回とも prefix hit した経路では、最後の read 時点の内容が新しい方の contents のまま
        // （＝反復復元で同じ entry・同じ内容を選ぶ）。cancel・失敗経路は hit しないので除外される。
        probe(
            format!(
                "(pc_j0 = s2 & {} & {} & !{})",
                hit_is("j0_s0", "false"),
                hit_is("j0_s1", "false"),
                content_is(MARKER, CONTENT_A)
            ),
            &hex(CONTENT_A),
        ),
    ];
    let result = inspect(&f, compiled, &probes);
    assert!(
        reaches(&result, &probes[0]),
        "2 回目の復元が hit しなくなった"
    );
    assert!(
        !reaches(&result, &probes[1]),
        "反復復元で選択 entry・内容が食い違った"
    );
}

/// T4(c): 実行中に保存が成功すると、その epoch は初期在庫より新しい。
/// 実行内保存にだけ含まれる file が後続復元で現れることをもって、保存側が選ばれた証拠にする。
#[test]
fn in_run_save_epoch_is_newer_than_initial_inventory() {
    let f = Fixture::new();
    let yaml = format!(
        r#"
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo save-content > deps-store/marker.txt
      - run: echo extra-text > deps-store/extra.txt
      - uses: actions/cache/save@v4
        with:
          key: Linux-cargo-inrun
          path: deps-store
{VERSION}      - uses: actions/cache/restore@v4
        with:
          key: {NEW_KEY}
          path: deps-store
{PREFIX_LINE}{VERSION}      - run: c=$(cat deps-store/marker.txt)
"#
    );
    let compiled = compile(
        &f,
        &yaml,
        scenario(&inventory_of(&[entry(
            "fixture-base-main",
            r#"{"branch": "main"}"#,
            "Linux-cargo-inventory",
            r#""version": "v6-compatible","#,
            0,
            "false",
        )])),
    );
    // 宣言 cache 保存 object が object_0、初期在庫が object_1。初期在庫 1 件ぶん epoch を
    // 読み増すので、保存成功時の epoch は 2（在庫の初期 epoch より新しい）。
    assert_eq!(
        (
            compiled.manifest.objects[0].inventory_id.as_ref(),
            compiled.manifest.objects[1].inventory_id.as_deref(),
        ),
        (None, Some("fixture-base-main")),
        "object 番号の割当て順"
    );
    assert_eq!(
        init_value(&compiled.smv, "object_1_epoch").as_deref(),
        Some("1"),
        "初期在庫の初期 epoch"
    );
    assert_eq!(
        declared_var(&compiled.smv, "object_0_epoch").as_deref(),
        Some("object_0_epoch : 0..2;"),
        "宣言保存 object の epoch 宣言域が在庫分だけ扩大していない"
    );
    assert!(
        compiled.smv.contains(" : 2;"),
        "保存成功時に epoch を 2 へ読み増す更新が存在しない"
    );
    // cache_clock は宣言保存の分だけ進む（在庫では進まない）。
    assert_eq!(
        declared_var(&compiled.smv, "cache_clock").as_deref(),
        Some("cache_clock : 0..1;"),
        "保存 clock の宣言域が在庫の影響を受けた"
    );
    let extra = file_var(EXTRA);
    let probes = vec![
        probe(at_pc("s4", &extra), &extra),
        probe(at_pc("s4", &content_is(MARKER, CONTENT_A)), &hex(CONTENT_A)),
    ];
    let result = inspect(&f, compiled, &probes);
    assert!(
        reaches(&result, &probes[0]),
        "実行内保存の file が後続復元で復元されない＝epoch が初期在庫より新しくない"
    );
    assert!(
        !reaches(&result, &probes[1]),
        "初期在庫の contents が後続復元で選ばれた（epoch 順が逆）"
    );
}

/// T5: 同じ scope/key/version の初期在庫があるとき、実行中の保存は内容を上書きしない。
/// key が本当に違うなら保存できる。初期 object は post hook を宣言せず、偽の作成者にも保存されない。
#[test]
fn same_identity_inventory_blocks_overwrite_save() {
    for (label, save_key, saved_expected) in [
        ("same identity", KEY, false),
        ("distinct key", "Linux-cargo-unrelated", true),
    ] {
        let yaml = format!(
            r#"
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache@v4
        with:
          key: {KEY}
          path: deps-store
{VERSION}      - uses: actions/cache/save@v4
        with:
          key: {save_key}
          path: deps-store
{VERSION}{READ}"#
        );
        let f = Fixture::new();
        let compiled = compile(
            &f,
            &yaml,
            scenario(&inventory_of(&[entry(
                "fixture-base-main",
                r#"{"branch": "main"}"#,
                KEY,
                r#""version": "v6-compatible","#,
                0,
                "false",
            )])),
        );
        // 初期 object は 1 件。path は配置 metadata として保持する（Cache 同一性の選別には使わない）。
        let initial: Vec<_> = compiled
            .manifest
            .objects
            .iter()
            .filter(|o| o.initial)
            .collect();
        assert_eq!(initial.len(), 1, "初期在庫 object 一覧");
        assert_eq!(
            initial[0].inventory_id.as_deref(),
            Some("fixture-base-main")
        );
        assert_eq!(initial[0].patterns, vec![REGION.to_owned()]);
        assert_eq!(initial[0].job, None, "初期 object に作成 job を与えている");
        assert_eq!(
            initial[0].step, None,
            "初期 object に作成 step を与えている"
        );
        let id = initial[0].id.as_str();
        // post hook（armed）も保存遷移も初期 object へは配線しない＝自己保持だけ。
        assert!(
            !compiled.smv.contains(&format!("{id}_armed")),
            "{id} に armed（post hook）が配線されている"
        );
        assert!(
            compiled.smv.contains(&format!("  next({id}) := {id};\n")),
            "{id} が自己保持だけになっていない（保存配線が入った）"
        );
        // 保存 clock は宣言操作の数だけで決まる（在庫では進まない）。
        let without = compile(&Fixture::new(), &yaml, scenario(""));
        assert_eq!(
            declared_var(&compiled.smv, "cache_clock"),
            declared_var(&without.smv, "cache_clock"),
            "保存 clock の宣言域が在庫の影響を受けた"
        );
        // combined action の post hook ではなく、明示的な save 手順 (step 1) の object を見る。
        let declared = compiled
            .manifest
            .objects
            .iter()
            .find(|o| !o.initial && !o.post && o.step == Some(1))
            .map(|o| o.id.clone())
            .expect("宣言 cache 保存 object");
        let result = inspect(&f, compiled, &[probe(format!("({declared})"), &declared)]);
        assert_eq!(
            reaches_named(&result, &declared),
            saved_expected,
            "{label}: 宣言保存 object の到達可能性が期待と違う"
        );
    }
}

/// T6: contents に複数候補を与えた member は、1 度の初期化で 1 つを選び、対応する digest と結ばれ、
/// 後の読取りで値と digest が食い違わない。
#[test]
fn initial_member_contents_are_chosen_once_with_matching_digest() {
    let f = Fixture::new();
    let yaml = format!(
        r#"{}      - run: d=$(sha256sum deps-store/marker.txt | cut -d ' ' -f 1)
"#,
        restore_yaml(KEY, "", VERSION, READ)
    );
    let compiled = compile(
        &f,
        &yaml,
        scenario(&inventory_of(&[entry_with(
            "two-contents",
            r#"{"branch": "main"}"#,
            KEY,
            r#""version": "v6-compatible","#,
            0,
            "false",
            &[("marker.txt", &[CONTENT_A_JSON, CONTENT_OLD_JSON])],
        )])),
    );
    // digest 追跡が入ったときだけ、初期在庫 member も digest を初期状態で 1 度選ぶ。
    assert!(
        declared_var(&compiled.smv, &digest_var(MARKER)).is_some(),
        "digest を追跡する入力で file digest が宣言されていない"
    );
    assert!(
        compiled.smv.contains(&format!(
            "INIT object_0_member_{}_present_digest = ",
            hex("marker.txt")
        )),
        "初期在庫 member の digest を初期状態で選ぶ制約が無い"
    );
    let probes = vec![
        probe(
            content_is(MARKER, CONTENT_A),
            &format!("= {})", hex(CONTENT_A)),
        ),
        probe(
            content_is(MARKER, CONTENT_OLD),
            &format!("= {})", hex(CONTENT_OLD)),
        ),
        // 選んだ内容と対応する digest 以外の組は作れない（選び取りは 1 度きり）。
        probe(
            format!(
                "({} & !{})",
                content_is(MARKER, CONTENT_A),
                digest_is(MARKER, CONTENT_A)
            ),
            &hex(&sha256_hex(CONTENT_A)),
        ),
        probe(
            format!(
                "({} & !{})",
                content_is(MARKER, CONTENT_OLD),
                digest_is(MARKER, CONTENT_OLD)
            ),
            &hex(&sha256_hex(CONTENT_OLD)),
        ),
    ];
    let result = inspect(&f, compiled, &probes);
    assert!(
        reaches(&result, &probes[0]),
        "contents 候補 1 つ目が選ばれない"
    );
    assert!(
        reaches(&result, &probes[1]),
        "contents 候補 2 つ目が選ばれない"
    );
    assert!(
        !reaches(&result, &probes[2]),
        "contents と対応しない digest が結ばれた（A 側）"
    );
    assert!(
        !reaches(&result, &probes[3]),
        "contents と対応しない digest が結ばれた（old 側）"
    );
}

/// T6: 在庫の version を省略すると、consumer の version と一致する候補と不一致の候補を
/// 初期状態で確定せず、hit=true と hit=false の両方が残る。省略には診断を残す（I4）。
#[test]
fn omitted_inventory_version_keeps_both_possibilities_and_diagnostic() {
    let unknown = format!(
        r#"{{"id": "unknown-version", "scope": {{"branch": "main"}}, "key": "{KEY}",
            "path": "deps-store", "created_order": 0, "untrusted": false,
            "members": [{{"relative_path": "marker.txt", "contents": ["{CONTENT_A_JSON}"]}}]}}"#
    );
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &restore_yaml(KEY, "", VERSION, READ),
        scenario(&inventory_of(&[unknown])),
    );
    assert_eq!(diagnostics(&compiled, "cache-inventory-version").len(), 1);
    // version を省略した在庫は初期値を確定しない（候補のまま残す）。
    assert!(
        !compiled.smv.contains("INIT object_0_inventory_version"),
        "version 省略時に初期値を確定してしまっている"
    );
    let probes = vec![
        probe(hit_is("j0_s0", "true"), "= v74727565)"),
        probe(hit_is("j0_s0", ""), "= v)"),
    ];
    let result = inspect(&f, compiled, &probes);
    assert!(
        reaches(&result, &probes[0]),
        "version 未確定で一致する候補が消えた"
    );
    assert!(
        reaches(&result, &probes[1]),
        "version 未確定で不一致（この形では候補なし＝hit 空）の経路が消えた"
    );
    // 明示したときは初期状態で 1 つに決まる。
    let fixed = compile(
        &Fixture::new(),
        &restore_yaml(KEY, "", VERSION, READ),
        scenario(&inventory_of(&[entry(
            "fixed-version",
            r#"{"branch": "main"}"#,
            KEY,
            r#""version": "v6-compatible","#,
            0,
            "false",
        )])),
    );
    assert!(diagnostics(&fixed, "cache-inventory-version").is_empty());
    let fixed_version = hex("v6-compatible");
    assert!(
        fixed.smv.contains(&format!(
            "INIT object_0_inventory_version = {fixed_version}"
        )),
        "version 明示時に初期値が 1 つへ確定していない"
    );
}

/// T7: 不正な id・scope・member path・contents・重複・順序/由來 flag 欠落は入力検証で拒否する。
/// 表示用の安全な id（hyphen 付き）は SMV 記号にしないため壊れない。
#[test]
fn malformed_inventory_inputs_are_rejected() {
    let yaml = restore_yaml(KEY, "", VERSION, READ);
    let long_key = "k".repeat(513);
    let long_content = "x".repeat(65537);
    for (label, json) in [
        (
            "id が空",
            entry(
                " ",
                r#"{"branch": "main"}"#,
                KEY,
                r#""version": "v7","#,
                0,
                "false",
            ),
        ),
        (
            "id が重複",
            format!(
                "{good},{good}",
                good = entry(
                    "dup",
                    r#"{"branch": "main"}"#,
                    KEY,
                    r#""version": "v7","#,
                    0,
                    "false"
                )
            ),
        ),
        (
            "scope が branch と run 両方",
            entry(
                "both",
                r#"{"branch": "main", "run": "run0"}"#,
                KEY,
                r#""version": "v7","#,
                0,
                "false",
            ),
        ),
        (
            "scope がどちらも無し",
            entry("none", r#"{}"#, KEY, r#""version": "v7","#, 0, "false"),
        ),
        (
            "scope.branch が空",
            entry(
                "empty-branch",
                r#"{"branch": " "}"#,
                KEY,
                r#""version": "v7","#,
                0,
                "false",
            ),
        ),
        (
            "scope.branch が内部表現と衝突",
            entry(
                "internal",
                r#"{"branch": "pr-scope-run0"}"#,
                KEY,
                r#""version": "v7","#,
                0,
                "false",
            ),
        ),
        (
            "scope.run が未定義",
            entry(
                "bad-run",
                r#"{"run": "nope"}"#,
                KEY,
                r#""version": "v7","#,
                0,
                "false",
            ),
        ),
        (
            "key が空",
            entry(
                "empty-key",
                r#"{"branch": "main"}"#,
                " ",
                r#""version": "v7","#,
                0,
                "false",
            ),
        ),
        (
            "key に未解決の式",
            entry(
                "dynamic-key",
                r#"{"branch": "main"}"#,
                "Linux-cargo-${{ runner.os }}",
                r#""version": "v7","#,
                0,
                "false",
            ),
        ),
        (
            "key が公式上限を超えます",
            entry(
                "long-key",
                r#"{"branch": "main"}"#,
                &long_key,
                r#""version": "v7","#,
                0,
                "false",
            ),
        ),
        (
            "path が研究範囲外",
            format!(
                r#"{{"id": "bad-path", "scope": {{"branch": "main"}}, "key": "{KEY}", "path": "/etc/ssl",
                  "created_order": 0, "untrusted": false,
                  "members": [{{"relative_path": "marker.txt", "contents": ["a"]}}]}}"#
            ),
        ),
        (
            "members が空",
            format!(
                r#"{{"id": "no-members", "scope": {{"branch": "main"}}, "key": "{KEY}", "path": "deps-store",
                  "created_order": 0, "untrusted": false, "members": []}}"#
            ),
        ),
        (
            "member contents が空",
            format!(
                r#"{{"id": "no-contents", "scope": {{"branch": "main"}}, "key": "{KEY}", "path": "deps-store",
                  "created_order": 0, "untrusted": false,
                  "members": [{{"relative_path": "marker.txt", "contents": []}}]}}"#
            ),
        ),
        (
            "relative_path が `..` を含む",
            entry_with(
                "escape",
                r#"{"branch": "main"}"#,
                KEY,
                r#""version": "v7","#,
                0,
                "false",
                &[("../secret", &["a"])],
            ),
        ),
        (
            "relative_path が絶対 path",
            entry_with(
                "absolute",
                r#"{"branch": "main"}"#,
                KEY,
                r#""version": "v7","#,
                0,
                "false",
                &[("/etc/passwd", &["a"])],
            ),
        ),
        (
            "relative_path が重複",
            entry_with(
                "dup-member",
                r#"{"branch": "main"}"#,
                KEY,
                r#""version": "v7","#,
                0,
                "false",
                &[("marker.txt", &["a"]), ("marker.txt", &["b"])],
            ),
        ),
        (
            "contents が内部の other 記号",
            entry_with(
                "other-content",
                r#"{"branch": "main"}"#,
                KEY,
                r#""version": "v7","#,
                0,
                "false",
                &[("marker.txt", &["__unrepresented_content__"])],
            ),
        ),
        (
            "contents が上限超過",
            entry_with(
                "big-content",
                r#"{"branch": "main"}"#,
                KEY,
                r#""version": "v7","#,
                0,
                "false",
                &[("marker.txt", &[&long_content])],
            ),
        ),
    ] {
        // 同じ created_order を使うので、1 件ずつ供給して id・field 検査だけを見せる。
        let inventory = inventory_of(&[json]);
        let parsed: Result<Restrictions, String> = serde_json::from_str(&format!(
            r#"{{"operation_outcome": true,
                 "runs": [{{"run": "run0", "event": "push", "base_branch": "main", "fork": false}}]{inventory}}}"#
        ))
        .map_err(|e| e.to_string());
        let restrictions = match parsed {
            Ok(restrictions) => restrictions,
            Err(message) => panic!("{label}: scenario 読み込みで失敗しました: {message}"),
        };
        let f = Fixture::new();
        let error = compile_err(&f, &yaml, restrictions);
        assert!(
            error.contains("cache_inventory"),
            "{label}: 拒否理由が在庫の入力検査だと分からない: {error}"
        );
    }
}

/// T7: 必須 field 欠落と未知 field は JSON 段階で拒否する（黙って既定値に落さない）。
#[test]
fn inventory_schema_fields_are_required() {
    let body = r#""id": "case", "scope": {"branch": "main"}, "key": "k", "path": "deps-store",
                   "members": [{"relative_path": "marker.txt", "contents": ["a"]}], "untrusted": false"#;
    for (label, fields) in [
        ("created_order が無い", body.to_owned()),
        (
            "untrusted が無い",
            body.replace(r#""untrusted": false, "#, "")
                .replace(", \"untrusted\": false", ""),
        ),
        ("未知の field", format!("{body}, \"restore_only\": true")),
    ] {
        let text = format!(
            r#"{{"operation_outcome": true,
                 "runs": [{{"run": "run0", "event": "push", "fork": false}}],
                 "cache_inventory": [{{{fields}}}]}}"#
        );
        let error = match serde_json::from_str::<Restrictions>(&text) {
            Ok(_) => panic!("{label}: 受け付けてしまった: {text}"),
            Err(error) => error.to_string(),
        };
        assert!(
            error.contains("created_order")
                || error.contains("untrusted")
                || error.contains("restore_only"),
            "{label}: 拒否理由が field を指していない: {error}"
        );
    }
}

/// T7: hyphen を含む表示用 id は SMV 記号にしないので壊れない（I3）。
#[test]
fn display_ids_never_become_smv_symbols() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &restore_yaml(KEY, "", VERSION, READ),
        scenario(&inventory_of(&[entry(
            "fixture-base-main-prefix",
            r#"{"branch": "main"}"#,
            KEY,
            r#""version": "v6-compatible","#,
            0,
            "false",
        )])),
    );
    assert!(
        !compiled.smv.contains("fixture-base-main-prefix"),
        "表示用 id が SMV 記式へそのまま現れた"
    );
    assert!(compiled.smv.contains("object_0_scope := v6d61696e;"));
    assert_eq!(
        compiled.manifest.objects[0].inventory_id.as_deref(),
        Some("fixture-base-main-prefix")
    );
}

/// T8: 非空の在庫で網羅性を省略（既定 false）すると open 診断を残し、miss を実環境の欠如と解釈させない。
/// 明示的に closed へ切り替えると closed 診断だけが出る。空リストでも明示すれば closed として残る。
#[test]
fn open_inventory_keeps_diagnostic_and_closed_inventory_states_the_premise() {
    let yaml = restore_yaml(KEY, "", VERSION, READ);
    let one = inventory_of(&[entry(
        "fixture-base-main",
        r#"{"branch": "main"}"#,
        KEY,
        r#""version": "v6-compatible","#,
        0,
        "false",
    )]);
    for (label, inventory, open, closed) in [
        ("在庫 1 件・網羅性省略", one.clone(), true, false),
        (
            "在庫 1 件・complete=false",
            format!("{one}{}", complete(false)),
            true,
            false,
        ),
        (
            "在庫 1 件・complete=true",
            format!("{one}{}", complete(true)),
            false,
            true,
        ),
        (
            "在庫なし・complete=true",
            format!(", \"cache_inventory\": []{}", complete(true)),
            false,
            true,
        ),
        ("在庫なし・省略", String::new(), false, false),
    ] {
        let f = Fixture::new();
        let compiled = compile(&f, &yaml, scenario(&inventory));
        assert_eq!(
            !diagnostics(&compiled, "cache-inventory-open").is_empty(),
            open,
            "{label}: open 診断の有無"
        );
        assert_eq!(
            !diagnostics(&compiled, "cache-inventory-closed").is_empty(),
            closed,
            "{label}: closed 診断の有無"
        );
        if open {
            // open の診断は「供給外の実在・不在を主張しない」ことを必ず書く（miss の実環境解釈を禁じる）。
            let message = diagnostics(&compiled, "cache-inventory-open").remove(0);
            assert!(
                message.contains("cache_inventory_complete=false"),
                "{message}"
            );
            assert!(message.contains("miss"), "{message}");
        }
    }
}

/// T9: 在庫を省略（既定空）した入力は、在庫導入前の HEAD fc5d60f と SMV・map.json が byte 同一。
/// digest は HEAD worktree の CLI を package root から実行した実測値で、`cache_inventory` を
/// 書かない scenario JSON をそのまま読む。saturation を明示した組合せも同じ byte のまま。
#[test]
fn omitted_inventory_keeps_pre_inventory_model_bytes() {
    // v5: 空相対名のCache領域を保存時に再抽選しない．旧pinと新pinの差分は
    // experiments/provenance/v5/pin_audit.py で更新式と不要IVARの除去だけと確認．
    // saturation は scenario JSON では受け取らず CLI flag で立てる運用なので、ここで同じ形にする。
    // 2026-12-09（CPS-3R）: Cache 保存存在条件が「既知追跡file集合が空か」で未知 member 候補を
    // 落としていた規則を直し、未知 member の保存時選択（`object_N_member_v_present_save_choice`）を
    // 常に論理和へ足した。SMV の digest は 4 ケースとも変わった（追加はその disjunct のみ。
    // 追加分を落とすと before（fix1 実装）と byte 同一であることを diff で実測し、差分原本は
    // outputs/stage3-cache-path-sets-next-fix2/evidence/model-diff-cps3r/ に保存）。
    // map.json の digest は 4 ケースとも不変。
    // 2026-12-12（fix5・Cache 未知 member の保存時結線）: 保存存在条件を選択 IVAR 単体から
    // `and(選択, 未知生成機会の実行)` へ結線したため a16 の SMV digest のみ変化
    // （b69a93d→81988cee。差分は save_choice の結線行だけであり map.json は 4 ケース不変。
    // fix4/fix5 バイナリ実測の原本は /Users/bob/stage3-fix5-run/fix5-model-diff/（a16.diff・
    // a20 の runs 指定も同結線分で b69a93d…とは別系統 9048107→e9dc6b6 の 2ケース更新）。
    for (label, inputs, scenario, saturate, smv_digest, map_digest) in [
        (
            "a16 2 workflow・scenario 空",
            vec![
                baseline_yaml("a16-w-pr.yml"),
                baseline_yaml("a16-w-consume.yml"),
            ],
            "{}",
            false,
            "aee8359824fe1b777fa7410751a756380445952d9abea668f45d2412af304dc0",
            "b260e00dd50435b81d380c4ff380160d2ac7d6be033af422b33610f8de0342e4",
        ),
        (
            "a20 combined・runs 指定",
            vec![baseline_yaml("a20-combined.yml")],
            r#"{"operation_outcome": true, "runs": [{"run": "run0", "event": "pull_request", "fork": false, "base_branch": "main", "default_branch": "main"}]}"#,
            false,
            "386e29b58d54600af960096f575cd9d4f4c19e21482aafc9f4c0a00a26e3ab36",
            "18b801e025be69e49e2668c709c2616fa2990d8b55a871726c886e2357722cf5",
        ),
        (
            "a20 combined・saturation ON（在庫空）",
            vec![baseline_yaml("a20-combined.yml")],
            r#"{"operation_outcome": true, "runs": [{"run": "run0", "event": "pull_request", "fork": false, "base_branch": "main", "default_branch": "main"}]}"#,
            true,
            "7f74a21aa5b30e1fd8d80e0c05c54a91ced2fc54ce81333a667902eac9f317fb",
            "c0a113eff1321be07ff42238bfe646bfa3d2de7acfffa95e097fe45ead431b15",
        ),
        (
            "placement-edge・runs 指定",
            vec![baseline_yaml("placement-edge.yml")],
            r#"{"operation_outcome": true, "runs": [{"run": "run0", "event": "push", "fork": false}]}"#,
            false,
            "479317730dcdb0af337a8dde4c22cc77e94ef41431d4b6557c65725567785ec0",
            "f286bc722fa120c8fd754867da9cfc4adcc5bb2709ecc59a3d1fa620abbb60f7",
        ),
    ] {
        let mut restrictions: Restrictions = serde_json::from_str(scenario)
            .unwrap_or_else(|e| panic!("{label}: scenario が読めない: {e}"));
        restrictions.saturation = saturate;
        let compiled = compiler::compile(parser::parse_workflows(&inputs).unwrap(), restrictions)
            .unwrap_or_else(|e| panic!("{label}: compile 失敗: {e}"));
        assert_eq!(
            sha256_hex(&compiled.smv),
            smv_digest,
            "{label}: SMV が変化した"
        );
        let map =
            String::from_utf8(serde_json::to_vec_pretty(&compiled.manifest).unwrap()).unwrap();
        assert_eq!(sha256_hex(&map), map_digest, "{label}: map.json が変化した");
    }
}

/// T9: 非空の在庫と飽和モデルの併用は、モデル生成前に入力エラーで拒否する（判断 D4）。
/// 黙ってどちらかを無効化しない。在庫が空なら従来の飽和挙動を通す。
#[test]
fn nonempty_inventory_with_saturation_is_refused() {
    let yaml = format!(
        r#"
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/save@v4
        with:
          key: Linux-cargo-save
          path: deps-store
{VERSION}{READ}"#
    );
    let mut restrictions = scenario(&inventory_of(&[entry(
        "fixture-base-main",
        r#"{"branch": "main"}"#,
        KEY,
        r#""version": "v6-compatible","#,
        0,
        "false",
    )]));
    restrictions.saturation = true;
    let error = compile_err(&Fixture::new(), &yaml, restrictions);
    assert!(
        error.contains("saturation") && error.contains("cache_inventory"),
        "併用拒否の理由が読み取れない: {error}"
    );
    // 在庫が空なら飽和は従来どおり通る。
    let mut without = scenario("");
    without.saturation = true;
    let compiled = compile(&Fixture::new(), &yaml, without);
    assert_eq!(
        compiled.manifest.objects.len(),
        1,
        "宣言保存 object だけのはず"
    );
}

/// T9: 宣言 cache 保存 object が 0 件の restore-only workflow でも、在庫だけで復元候補が
/// 作れて初期状態は非空・epoch 宣言域は在庫件数の有界値になる。
#[test]
fn restore_only_inventory_has_nonempty_initial_states_and_bounded_epochs() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &restore_yaml(KEY, "", VERSION, READ),
        scenario(&inventory_of(&[entry(
            "fixture-base-main",
            r#"{"branch": "main"}"#,
            KEY,
            r#""version": "v6-compatible","#,
            0,
            "false",
        )])),
    );
    // 宣言保存が無いので保存 clock は宣言されない（在庫では進まない）。
    assert!(
        declared_var(&compiled.smv, "cache_clock").is_none(),
        "宣言保存が無いモデルで cache_clock が宣言されている"
    );
    assert_eq!(
        declared_var(&compiled.smv, "object_0_epoch").as_deref(),
        Some("object_0_epoch : 0..1;"),
        "epoch 宣言域が在庫件数の有界値になっていない"
    );
    // inspect が「初期状態非空・デッドロック無し・NuSMV 正常終了」を検証する。
    // compiled を移動するので、診断の確認は先に済ませる。
    assert!(
        diagnostics(&compiled, "NoModeledSharedObject").is_empty(),
        "在庫があるのに宣言 object 無し診断が残った"
    );
    let result = inspect(&f, compiled, &[]);
    assert!(
        reaches_named(&result, "transfer"),
        "在庫からの復元が到達不能"
    );
}

#[test]
fn cache_source_number_uses_the_winning_restore_not_an_arbitrary_choice() {
    for (low, high, source) in [(2, 8, 2), (8, 2, 1)] {
        for compact in [false, true] {
            let f = Fixture::new();
            let mut r = scenario(&inventory_of(&order_pair(low, high)));
            r.trace_cache_sources = true;
            r.share_cache_guards = compact;
            let mut c = compile(&f, &restore_yaml(NEW_KEY, PREFIX_LINE, VERSION, READ), r);
            assert_eq!(c.smv.contains("cache_guard_"), compact);
            let expected = if source == 2 { CONTENT_A } else { CONTENT_OLD };
            // s1に進んでも中止ならs0がskippedになる．成功と非成功を別々に調べる．
            let success = hex("success");
            c.smv.push_str(&format!(
                r#"
DEFINE
  restored := outcome_j0_s0 = {success};
  correct_history := pc_j0 = s1 & restored & cache_source_j0_s0 = {source} & {};
  wrong_history := pc_j0 = s1 & restored & cache_source_j0_s0 != {source};
  stale_history := pc_j0 = s1 & !restored & cache_source_j0_s0 != 0;
CTLSPEC AG !correct_history;
CTLSPEC AG !wrong_history;
CTLSPEC AG !stale_history;
"#,
                content_is(MARKER, expected)
            ));
            let result = inspect(&f, c, &[]);
            assert!(reaches_named(&result, "correct_history"));
            assert!(!reaches_named(&result, "wrong_history"));
            assert!(!reaches_named(&result, "stale_history"));
        }
    }
}

#[test]
fn cache_source_is_never_fabricated_on_skip_failure_miss_or_lookup() {
    for mode in ["skip", "failure", "miss", "lookup"] {
        let f = Fixture::new();
        let mut r = scenario(&inventory_of(&order_pair(1, 2)));
        r.trace_cache_sources = true;
        r.share_cache_guards = true;
        let mut yaml = restore_yaml(
            NEW_KEY,
            if mode == "miss" { "" } else { PREFIX_LINE },
            VERSION,
            "",
        );
        match mode {
            "skip" => yaml = yaml.replace("- uses:", "- if: false\n        uses:"),
            "lookup" => yaml.push_str("          lookup-only: true\n"),
            "failure" => r.operation_outcome = Some(false),
            _ => {}
        }
        let mut c = compile(&f, &yaml, r);
        if mode == "lookup" {
            assert!(!c.smv.contains("cache_source_j0_s0"));
        } else {
            c.smv.push_str("\nDEFINE\n  observed_source := cache_source_j0_s0 != 0;\nCTLSPEC AG !observed_source;\n");
        }
        let result = inspect(&f, c, &[]);
        assert!(!reaches_named(&result, "transfer"), "{mode}");
        if mode != "lookup" {
            assert!(!reaches_named(&result, "observed_source"), "{mode}");
        }
    }
}
