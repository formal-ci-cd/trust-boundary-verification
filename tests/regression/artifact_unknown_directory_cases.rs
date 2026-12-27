//! Artifact directory 領域の未知ファイルによる保存可能性の回帰検査
//! （`outputs/artifact-directory-study-20261212/report.md` と
//! `outputs/artifact-unknown-save-fix-20261212T004119-codex-review/review.md` の反例を恒久化したもの）。
//!
//! 修正前の候補では、(a) `if: false` の `cat out/x.txt` step があるか `cat tmp/x.txt` かなだけで
//! 保存〜復元〜特権利用の到達が反転し、(b) 唯一の生成元（Checkout・Opaque）自体をスキップしても
//! 未知 member の自由選択で保存が立った。修正後は保存存在条件が未知生成機会（当該 step がこの
//! 実行で success か failure に到達すること。失敗前の書込みを許す）と未知 member 選択の積を、
//! 保存・member 存在/由来の記録・overwrite 旧物削除・artifact-id 発行・if-no-files-found で共有する。
//! 具体名を列挙できない未知領域は診断 `artifact-region-unexpressed` で unknown と明示する。
//!
//! 実行条件の区分（レビュー §3 の指摘に対応。15模型バッテリーは自由入力側で走らせている）:
//! - `scenario()` は `operation_outcome: true` の固定条件。step 成否が式に現れる検査でも、結果だけ
//!   から実行の自由さを結論しない。
//! - `scenario_free()` は `operation_outcome` を省略し、15模型バッテリー（study.py の CLI と同じ）と
//!   同じ自由入力側にする。skipped/成功/失敗の分岐を検査する対照はこちらで立てる。
//!
//! 対照群:
//! - `checkout_directory_reachability_ignores_the_unexecuted_reference`
//!   ／`opaque_directory_reachability_ignores_the_unexecuted_reference`（3形状同一・反転消滅・skipped維持）
//! - `closed_producer_does_not_invent_directory_children`（閉じた生成で勝手に作らない）
//! - `known_regular_file_and_directory_pattern_stay_distinct`（file `out` と directory `out/` の区別）
//! - `skipped_generation_keeps_unknown_save_unreachable`
//!   ／`skipped_generation_reference_variants_agree`（生成元スキップで保存・member・復元・joint 不達）
//! - `free_outcome_generation_separates_skipped_from_joint`（実行時分岐で skipped と joint が同時成立しない）
//! - `known_y_save_does_not_enable_unknown_x`（既知 y.txt の保存で未知 x.txt を作らない）
//! - `unknown_member_choice_is_shared_by_save_snapshot_and_step_conditions`（選択 atom の共有）
//! - `overwrite_keeps_or_deletes_old_object_by_input`（overwrite 旧物保持／削除の直接照会）
//! - `artifact_id_issued_coincides_with_save`（artifact-id 発行の直接照会）
//! - `if_no_files_found_modes_split_empty_runs`（warn／ignore／error の到達条件の直接照会）
//! - `excluded_and_hidden_members_stay_blocked_when_other_children_can_be_saved`（除外指定と隠しファイルの遮断維持）
//! - `only_upload_without_download_reports_unknown`
//!   ／`unrelated_download_name_does_not_move_the_save`（保存単独の unknown 明示と無関係 Download 不変）
//! - `read_only_reader_blocks_privileged_use_of_unknown_member`（読取り専用 reader の特権利用遮断）
//!
//! 実 workflow・実 Shell は実行せず、生成モデルの診断・map 構造・NuSMV 到達性だけを見る。
use super::Fixture;
use workflow_smv::{compiler, ir::Restrictions, parser, smv::atom, verification};

const UPLOAD: &str = "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02";
const DOWNLOAD: &str = "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093";
/// v8 系は `pattern` 集合取得に対応する（d3f86a1 の pattern は Unsupported 診断で弾かれる）。
const DOWNLOAD_V8: &str = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333";

/// 実行条件（固定側）。read site の内容追跡を有効化し、step 成否を固定する。
fn scenario() -> Restrictions {
    build_scenario(true)
}

/// 実行条件（自由側）。15模型バッテリーと同じく operation_outcome を省略する。
fn scenario_free() -> Restrictions {
    build_scenario(false)
}

fn build_scenario(fixed_outcome: bool) -> Restrictions {
    let outcome = if fixed_outcome {
        "\"operation_outcome\": true,"
    } else {
        ""
    };
    let json = format!(
        "{{{outcome}
          \"repository_default_write\": false,
          \"send_write_tokens\": false,
          \"runs\": [{{\"run\": \"run0\", \"event\": \"pull_request\", \"activity\": \"opened\",
                      \"base_branch\": \"main\", \"fork\": false}}]}}"
    );
    let mut restrictions: Restrictions =
        serde_json::from_str(&json).unwrap_or_else(|e| panic!("scenario不正: {e}"));
    restrictions.trace_uses = true;
    restrictions
}

/// 生成 job（head step 1つ・任意の未実行参照 step・upload）と読取り job（download dl・`cat dl/x.txt`）。
/// head は YAML step 本文（`if: false` を付けたいときは "if: false\n        uses: ..." の形で渡す）。
fn fixture(head: &str, reference: Option<&str>, path: &str, permission: &str) -> String {
    let reference = reference.map_or_else(String::new, |r| {
        format!("      - if: false\n        run: cat {r}\n")
    });
    format!(
        "on: pull_request
jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - {head}
{reference}      - uses: {UPLOAD}
        with:
          name: sample
          path: {path}
  reader:
    needs: build
    runs-on: ubuntu-latest
    permissions:
      contents: {permission}
    steps:
      - uses: {DOWNLOAD}
        with:
          name: sample
          path: dl
      - run: cat dl/x.txt
"
    )
}

fn compile(f: &Fixture, yaml: &str) -> compiler::Compiled {
    compile_with(f, yaml, scenario())
}

fn compile_free(f: &Fixture, yaml: &str) -> compiler::Compiled {
    compile_with(f, yaml, scenario_free())
}

fn compile_with(f: &Fixture, yaml: &str, restrictions: Restrictions) -> compiler::Compiled {
    let path = f.put("wf.yml", yaml);
    compiler::compile(
        parser::parse_workflows(std::slice::from_ref(&path)).unwrap(),
        restrictions,
    )
    .unwrap()
}

/// probe 式（`AG !(expr)`）の到達可否。全括弧を除去する式照合はしない（レビュー §3:
/// NuSMV が括弧を再構成して echo するためテキスト一致は使えず、括弧除去は別式と混同し得る）。
/// probe を `DEFINE cfv_probe := (expr)` 経由で立てると NuSMV の回答行は `AG !cfv_probe` に
/// なるので、sentinel 名で回答を一意に識別できる（sentinel はこの probe 専用で模型に存在しない）。
/// さらに応答数がモデル内 CTLSPEC 数+1 と一致する（欠答排除）こと、exit code、初期集合が
/// 空でないこと、deadlock なし、型・構文エラーの無さを毎回検査する。
fn reachable(f: &Fixture, model: &str, name: &str, expr: &str) -> bool {
    let path = f.put(
        name,
        &format!("{model}\nDEFINE cfv_probe := ({expr});\nCTLSPEC AG !(cfv_probe);\n"),
    );
    let log_path = f
        .root
        .join(format!("{}.log", name.trim_end_matches(".smv")));
    let result = verification::verify(&path, &log_path, 120).unwrap();
    let log = std::fs::read_to_string(&log_path).unwrap();
    assert_eq!(result.exit_code, Some(0), "{log}");
    assert_eq!(result.initial_states_nonempty, Some(true), "{log}");
    assert!(log.contains("No deadlock state exists"), "{log}");
    for bad in ["Type error", "SYNTAX ERROR", "syntax error"] {
        assert!(
            !log.to_lowercase().contains(&bad.to_lowercase()),
            "NuSMV 診断 {bad}:\n{log}"
        );
    }
    // 初期集合 probe（FALSE）は verification が別扱いするので、properties はモデルの
    // CTLSPEC と probe の回答だけが並ぶ（数は一致、識別は sentinel 名で行う）。
    let ctlspecs = model.matches("CTLSPEC").count();
    assert_eq!(
        result.properties.len(),
        ctlspecs + 1,
        "回答数が CTLSPEC 数+1 と違う（欠答・重複）: {:?}",
        result.properties
    );
    let found: Vec<bool> = result
        .properties
        .iter()
        .filter(|p| {
            p.expression
                .chars()
                .filter(|c| !c.is_whitespace())
                .collect::<String>()
                == "AG!cfv_probe"
        })
        .map(|p| p.value)
        .collect();
    assert_eq!(
        found.len(),
        1,
        "probe の回答が一意に特定できない: {:?}",
        result.properties
    );
    !found[0]
}

/// 標準照会式（study.py と同じ(saved・empty・download・restored・used・boundary と member・joint）。
/// reader の dl/x.txt 読取り位置から式を組み、別 step のフラグを混ぜない。
fn standard_expressions(compiled: &compiler::Compiled) -> Vec<(String, String)> {
    let site = compiled
        .manifest
        .use_sites
        .iter()
        .find(|s| {
            s.job == 1
                && s.step == 1
                && s.content_flag.is_some()
                && s.file.as_deref() == Some("/workspace/dl/x.txt")
        })
        .expect("dl/x.txt の内容観測 site");
    let file = format!("file_j1_{}", atom("/workspace/dl/x.txt"));
    let restored = format!("transfer & {file} & {file}_shared & {file}_untrusted");
    let used = format!(
        "{restored} & {} & {}",
        site.content_flag.clone().unwrap(),
        site.symbol
    );
    let boundary = format!(
        "{used} & {} & ({})",
        site.privileged_symbol, site.privilege_guard
    );
    let mut tests = vec![
        ("saved", "pc_j0 = done & object_0".to_string()),
        ("empty", "pc_j0 = done & !object_0".to_string()),
        ("download", "transfer".to_string()),
        ("restored", restored),
        ("used", used.clone()),
        ("boundary", boundary.clone()),
    ];
    if let Some(member) = compiled
        .manifest
        .members
        .iter()
        .find(|m| m.object == "object_0" && m.relative_path == "x.txt")
    {
        tests.push((
            "member",
            format!("object_0 & {} & {}", member.presence, member.origin),
        ));
        tests.push((
            "joint",
            format!(
                "object_0 & {} & {} & {boundary}",
                member.presence, member.origin
            ),
        ));
    }
    tests
        .into_iter()
        .map(|(name, expr)| (name.to_string(), expr))
        .collect()
}

fn battery(f: &Fixture, compiled: &compiler::Compiled) -> Vec<(String, bool)> {
    standard_expressions(compiled)
        .into_iter()
        .map(|(name, expr)| {
            let ok = reachable(f, &compiled.smv, &format!("{name}.smv"), &expr);
            (name, ok)
        })
        .collect()
}

fn set(rows: &[(String, bool)]) -> String {
    let mut names: Vec<&str> = rows
        .iter()
        .filter(|(_, ok)| *ok)
        .map(|(n, _)| n.as_str())
        .collect();
    names.sort_unstable();
    names.join(",")
}

fn reference_outcome(f: &Fixture, compiled: &compiler::Compiled) -> (bool, bool) {
    let model = &compiled.smv;
    let executed = reachable(
        f,
        model,
        "ref_executed.smv",
        &format!(
            "outcome_j0_s1 = {} | outcome_j0_s1 = {}",
            atom("success"),
            atom("failure")
        ),
    );
    let skipped = reachable(
        f,
        model,
        "ref_skipped.smv",
        &format!("pc_j0 = done & outcome_j0_s1 = {}", atom("skipped")),
    );
    (executed, skipped)
}

fn has(rows: &[(String, bool)], name: &str) -> bool {
    rows.iter().any(|(n, ok)| n == name && *ok)
}

/// next(target) の case 節テキスト（構造共有の確認用。到達性は個別 probe で直接照会する）。
fn next_case(compiled: &compiler::Compiled, target: &str) -> String {
    compiled
        .smv
        .lines()
        .skip_while(|l| !l.trim_start().starts_with(&format!("next({target})")))
        .take_while(|l| !l.trim_start().starts_with("esac"))
        .collect::<Vec<_>>()
        .join("\n")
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

// —— 依頼1: 未実行参照の反転（修正前の主反例を恒久化）と生成元スキップ ——

/// 主反例（Checkout）: `cat out/x.txt`・`cat tmp/x.txt`・参照なしの3形状で到達集合が同一で、
/// 保存あり・なしの両経路と x.txt の保存〜特権利用が同時に成立する。修正前は tmp 形状と
/// 参照なしで saved 以下がすべて不達だった（report.md 表1）。
#[test]
fn checkout_directory_reachability_ignores_the_unexecuted_reference() {
    let head = "uses: actions/checkout@v4";
    let out = Fixture::new();
    let tmp = Fixture::new();
    let none = Fixture::new();
    let a = compile(&out, &fixture(head, Some("out/x.txt"), "out/", "write"));
    let b = compile(&tmp, &fixture(head, Some("tmp/x.txt"), "out/", "write"));
    let c = compile(&none, &fixture(head, None, "out/", "write"));
    let ra = battery(&out, &a);
    let rb = battery(&tmp, &b);
    let rc = battery(&none, &c);
    assert_eq!(set(&ra), set(&rb), "out参照とtmp参照で到達集合が違う");
    assert_eq!(set(&ra), set(&rc), "参照stepの有無で到達集合が違う");
    for name in [
        "saved", "empty", "download", "restored", "used", "boundary", "member", "joint",
    ] {
        assert!(has(&ra, name), "{name} が不達: {ra:?}");
    }
    let (executed, skipped) = reference_outcome(&out, &a);
    assert!(!executed && skipped);
    let (executed, skipped) = reference_outcome(&tmp, &b);
    assert!(!executed && skipped);
}

/// 主反例（Opaque）: 解析できない生成処理でも Checkout と同じ。
#[test]
fn opaque_directory_reachability_ignores_the_unexecuted_reference() {
    let head = "run: make demo";
    let out = Fixture::new();
    let tmp = Fixture::new();
    let a = compile(&out, &fixture(head, Some("out/x.txt"), "out/", "write"));
    let b = compile(&tmp, &fixture(head, Some("tmp/x.txt"), "out/", "write"));
    let ra = battery(&out, &a);
    let rb = battery(&tmp, &b);
    assert_eq!(set(&ra), set(&rb));
    for name in ["saved", "empty", "restored", "used", "boundary", "member"] {
        assert!(has(&ra, name), "{name} が不達: {ra:?}");
    }
}

/// レビュー post-skip 対照（Checkout）: 唯一の生成元を `if: false` でスキップし、初期子ファイルも
/// 無ければ、保存・member・復元・利用・joint は不達で、正常終了での保存なし（empty）だけが立つ。
#[test]
fn skipped_generation_keeps_unknown_save_unreachable() {
    for head in [
        "if: false\n        uses: actions/checkout@v4",
        "if: false\n        run: make demo",
    ] {
        let f = Fixture::new();
        let compiled = compile(&f, &fixture(head, None, "out/", "write"));
        let rows = battery(&f, &compiled);
        assert_eq!(
            set(&rows),
            "empty",
            "生成元スキップで保存が立った: {rows:?}"
        );
        let skipped = reachable(
            &f,
            &compiled.smv,
            "gen_skipped.smv",
            &format!("pc_j0 = done & outcome_j0_s0 = {}", atom("skipped")),
        );
        assert!(skipped, "生成元 skipped の実行が立たない");
    }
}

/// 生成元スキップでも未実行参照（out/x.txt・tmp/x.txt）の有無で結果が変わらない。
/// 修正前はこの入力で「保存なしのみ」が正しかったが、修正第1版では参照なし側だけ保存が
/// 立っており、参照への依存が残っていた（レビュー P1-1 の表の全4行）。
#[test]
fn skipped_generation_reference_variants_agree() {
    let head = "if: false\n        uses: actions/checkout@v4";
    let mut sets = Vec::new();
    for reference in [None, Some("out/x.txt"), Some("tmp/x.txt")] {
        let f = Fixture::new();
        let compiled = compile(&f, &fixture(head, reference, "out/", "write"));
        let rows = battery(&f, &compiled);
        assert_eq!(set(&rows), "empty", "{reference:?} で結果が違う: {rows:?}");
        sets.push(rows);
    }
}

/// 実行時に真偽が分かれる条件（free 入力側）: skipped と joint は同時に成立せず、生成処理が
/// 実行された（success か failure）実行では joint が成立する。15模型バッテリーと同じ自由入力。
#[test]
fn free_outcome_generation_separates_skipped_from_joint() {
    let f = Fixture::new();
    let compiled = compile_free(
        &f,
        &fixture("uses: actions/checkout@v4", None, "out/", "write"),
    );
    let boundary = standard_expressions(&compiled)
        .into_iter()
        .find(|(n, _)| n == "boundary")
        .map(|(_, e)| e)
        .unwrap();
    let skipped_joint = reachable(
        &f,
        &compiled.smv,
        "skipped_joint.smv",
        &format!("(outcome_j0_s0 = {}) & {boundary}", atom("skipped")),
    );
    assert!(!skipped_joint, "生成元 skipped の実行で特権利用が立った");
    let executed_joint = reachable(
        &f,
        &compiled.smv,
        "executed_joint.smv",
        &format!(
            "(outcome_j0_s0 = {} | outcome_j0_s0 = {}) & {boundary}",
            atom("success"),
            atom("failure")
        ),
    );
    assert!(executed_joint, "生成元実行実行で特権利用が立たない");
}

/// 既知 y.txt だけで保存が立つ入力でも、スキップされた生成処理から未知 x.txt を作らない。
/// x.txt は候補として立つが member・復元とも不達、y.txt は保存〜復元が成立する。
#[test]
fn known_y_save_does_not_enable_unknown_x() {
    let f = Fixture::new();
    let head = "if: false\n        uses: actions/checkout@v4";
    let yaml = fixture(head, None, "out/", "write").replace(
        &format!("      - {head}\n"),
        &format!("      - {head}\n      - run: mkdir -p out && echo \"y\" > out/y.txt\n"),
    );
    let yaml = yaml.replace(
        "      - run: cat dl/x.txt\n",
        "      - run: cat dl/y.txt\n      - run: cat dl/x.txt\n",
    );
    let compiled = compile(&f, &yaml);
    assert!(
        reachable(&f, &compiled.smv, "y_saved.smv", "pc_j0 = done & object_0"),
        "既知 y.txt で保存が立たない"
    );
    let y = compiled
        .manifest
        .members
        .iter()
        .find(|m| m.relative_path == "y.txt")
        .expect("既知 member y.txt");
    assert!(reachable(
        &f,
        &compiled.smv,
        "y_member.smv",
        &format!("object_0 & {} & {}", y.presence, y.origin)
    ));
    let x = compiled
        .manifest
        .members
        .iter()
        .find(|m| m.relative_path == "x.txt")
        .expect("未知 member 候補 x.txt");
    assert!(
        !reachable(
            &f,
            &compiled.smv,
            "x_member.smv",
            &format!("object_0 & {} & {}", x.presence, x.origin)
        ),
        "スキップ生成から未知 x.txt が生じた"
    );
    let fx = format!("file_j1_{}", atom("/workspace/dl/x.txt"));
    assert!(
        !reachable(
            &f,
            &compiled.smv,
            "x_restored.smv",
            &format!("{fx} & {fx}_shared & {fx}_untrusted")
        ),
        "未知 x.txt が復元された"
    );
    let fy = format!("file_j1_{}", atom("/workspace/dl/y.txt"));
    assert!(
        reachable(
            &f,
            &compiled.smv,
            "y_restored.smv",
            &format!("transfer & {fy} & {fy}_shared & {fy}_untrusted")
        ),
        "既知 y.txt が復元されない"
    );
}

// —— 依頼2の条件整合（4条件の共有と直接照会） ——

/// 保存存在条件・member 記録・step 成功条件が同じ選択 atom を共有する。
#[test]
fn unknown_member_choice_is_shared_by_save_snapshot_and_step_conditions() {
    let f = Fixture::new();
    // artifact-id 参照は同一 job 内の step 出力だけ（公式の steps 領域）。よってこの検査だけ
    // reader を含まない単一 job の形にする。ID 受理は登録済み upload/download SHA 対に限る。
    let yaml = "on: pull_request
jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: actions/checkout@v4
      - id: up
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        with:
          name: sample
          path: out/
          if-no-files-found: error
      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333
        with:
          artifact-ids: \"${{ steps.up.outputs.artifact-id }}\"
          path: dl
      - run: cat dl/x.txt
";
    let compiled = compile(&f, yaml);
    let member = compiled
        .manifest
        .members
        .iter()
        .find(|m| m.object == "object_0" && m.relative_path == "x.txt")
        .expect("未知 member 候補 x.txt");
    assert!(
        member.source_file.is_none(),
        "既知 file に結ばれている: {member:?}"
    );
    // 第4回レビュー P1 で Artifact の保存時 IVAR（`<presence>_save_choice`）は廃止し、所有者 job の
    // ws file 状態が選択を兼ねる。save/member 存在/step 成功/artifact-id が同じ状態式を共有する。
    let choice = member
        .ws_file
        .clone()
        .expect("生成機会ある Artifact 未知 member は ws file 状態を持つ");
    assert!(
        next_case(&compiled, "object_0").contains(&choice),
        "object 保存に ws 状態が無い"
    );
    assert!(
        next_case(&compiled, &member.presence).contains(&choice),
        "member 存在の更新に ws 状態が無い"
    );
    let outcome = next_case(&compiled, "outcome_j0_s1");
    assert!(
        outcome.contains(&choice),
        "error モードの step 成功に ws 状態が無い"
    );
    let issued = next_case(&compiled, "artifact_id_issued_j0_s1");
    assert!(issued.contains(&choice), "artifact-id 発行に ws 状態が無い");
    assert!(
        !compiled.smv.contains("_save_choice"),
        "Artifact の模型に保存時 IVAR が残った"
    );

    // error モードでも「中身あり成功」と「0件失敗」が両方到達可能（条件の整合）。
    let saved_success = reachable(
        &f,
        &compiled.smv,
        "err_success.smv",
        &format!("outcome_j0_s1 = {} & object_0", atom("success")),
    );
    let empty_failure = reachable(
        &f,
        &compiled.smv,
        "err_failure.smv",
        &format!("outcome_j0_s1 = {} & !object_0", atom("failure")),
    );
    assert!(saved_success, "error モードで中身あり成功が立たない");
    assert!(empty_failure, "error モードで0件失敗が立たない");
}

/// overwrite の旧物保持／削除を直接照会する（レビュー §3: 旧物削除の直接照会が無かった）。
/// 同一 name の2回目 upload は自由入力 artifact_delete で旧物を削除する。削除入力が立たない
/// 実行は旧物を保持し、両 object の同時成立は立たない。未知 member 保存からの overwrite でも同じ。
/// 第4回レビュー P1 の共有状態後は「save1 が file あり成功 & save2 が file なし成功」は成立し得ない
/// （同じ元ファイルの実行なので存在値は保存間で一致する）。旧物保持は save2 が継続付きで失敗した
/// 実行で立てる（失敗 step は job を done にし、success でなければ object_1 は作られない）。
#[test]
fn overwrite_keeps_or_deletes_old_object_by_input() {
    let f = Fixture::new();
    let head = "uses: actions/checkout@v4";
    let yaml = fixture(head, None, "out/", "write").replace(
        &format!("      - uses: {UPLOAD}\n        with:\n          name: sample\n          path: out/\n"),
        &format!("      - uses: {UPLOAD}\n        with:\n          name: sample\n          path: out/\n      - uses: {UPLOAD}\n        continue-on-error: true\n        with:\n          name: sample\n          path: out/\n          overwrite: true\n"),
    );
    let compiled = compile_free(&f, &yaml);
    assert_eq!(
        compiled.manifest.objects.len(),
        2,
        "upload 2件の object が無い"
    );
    let retained = reachable(
        &f,
        &compiled.smv,
        "ov_retained.smv",
        &format!(
            "pc_j0 = done & outcome_j0_s2 = {} & object_0 & !object_1",
            atom("failure")
        ),
    );
    let replaced = reachable(
        &f,
        &compiled.smv,
        "ov_replaced.smv",
        &format!(
            "pc_j0 = done & outcome_j0_s2 = {} & object_1 & !object_0",
            atom("success")
        ),
    );
    let both = reachable(&f, &compiled.smv, "ov_both.smv", "object_0 & object_1");
    let inconsistent = reachable(
        &f,
        &compiled.smv,
        "ov_inconsistent.smv",
        &format!(
            "pc_j0 = done & outcome_j0_s2 = {} & object_0 & !object_1",
            atom("success")
        ),
    );
    assert!(retained, "削除入力なし実行で旧物が保持されない");
    assert!(replaced, "削除入力で旧物置換が立たない");
    assert!(!both, "同名 artifact が併存した");
    assert!(
        !inconsistent,
        "save2 成功で object_1 を作らない保存（元ファイル存在の食い違い）が立った"
    );
}

/// artifact-id 発行の直接照会: 発行は保存と同一実行でのみ立ち、保存なし発行・発行なし保存は
/// 立たない（未実行 upload は出力未設定＝発行なし）。
#[test]
fn artifact_id_issued_coincides_with_save() {
    let f = Fixture::new();
    let yaml = "on: pull_request
jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: actions/checkout@v4
      - id: up
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        with:
          name: sample
          path: out/
      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333
        with:
          artifact-ids: \"${{ steps.up.outputs.artifact-id }}\"
          path: dl
      - run: cat dl/x.txt
";
    let compiled = compile(&f, yaml);
    let issued = reachable(
        &f,
        &compiled.smv,
        "id_issued.smv",
        "artifact_id_issued_j0_s1",
    );
    let issued_without_object = reachable(
        &f,
        &compiled.smv,
        "id_without_object.smv",
        "artifact_id_issued_j0_s1 & !object_0",
    );
    let object_without_id = reachable(
        &f,
        &compiled.smv,
        "object_without_id.smv",
        "object_0 & !artifact_id_issued_j0_s1",
    );
    assert!(issued, "未知 member 保存で artifact-id が発行されない");
    assert!(
        !issued_without_object,
        "保存なしで artifact-id が発行された"
    );
    assert!(!object_without_id, "発行なしで保存が立った");
}

/// if-no-files-found の warn／ignore／error を到達条件で直接照会する（レビュー §3）。
/// step 成否を固定した入力（`operation_outcome: true`）で走らせ、失敗がモード由来だけで立つ
/// ことを見る（自由入力側では失敗入力が他経路でも立つため、この照会では混同する）。未知 member
/// の選択が FALSE（実0件）の実行では warn/ignore は成功・error は失敗、選択 TRUE の実行は全モードで成功。
#[test]
fn if_no_files_found_modes_split_empty_runs() {
    let head = "uses: actions/checkout@v4";
    for mode in ["warn", "ignore", "error"] {
        let f = Fixture::new();
        let yaml = fixture(head, None, "out/", "write").replace(
            "          path: out/\n",
            &format!("          path: out/\n          if-no-files-found: {mode}\n"),
        );
        let compiled = compile(&f, &yaml);
        let success_saved = reachable(
            &f,
            &compiled.smv,
            "mode_success_saved.smv",
            &format!("outcome_j0_s1 = {} & object_0", atom("success")),
        );
        let success_empty = reachable(
            &f,
            &compiled.smv,
            "mode_success_empty.smv",
            &format!(
                "outcome_j0_s1 = {} & pc_j0 = done & !object_0",
                atom("success")
            ),
        );
        let failure_empty = reachable(
            &f,
            &compiled.smv,
            "mode_failure_empty.smv",
            &format!("outcome_j0_s1 = {} & !object_0", atom("failure")),
        );
        assert!(success_saved, "{mode}: 中身あり成功が立たない");
        if mode == "error" {
            assert!(!success_empty, "{mode}: 0件成功が立った");
            assert!(failure_empty, "{mode}: 0件失敗が立たない");
        } else {
            assert!(success_empty, "{mode}: 0件警告成功が立たない");
            assert!(!failure_empty, "{mode}: 0件失敗が立った");
        }
    }
}

// —— 依頼3: 保存単独の unknown 明示と無関係 Download ——

/// Download が無い保存単独の入力でも、具体名を列挙できない未知領域は黙って保存不達にしない。
/// 診断 `artifact-region-unexpressed` が unknown を明示し、保存なし（empty）は到達可能のまま。
#[test]
fn only_upload_without_download_reports_unknown() {
    let f = Fixture::new();
    let yaml = "on: pull_request\njobs:\n  build:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: read\n    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02\n        with:\n          name: sample\n          path: out/\n";
    let compiled = compile(&f, yaml);
    assert!(
        codes(&compiled).contains(&"artifact-region-unexpressed".to_string()),
        "保存単独で unknown 診断が無い: {:?}",
        codes(&compiled)
    );
    assert!(reachable(
        &f,
        &compiled.smv,
        "solo_saved.smv",
        "pc_j0 = done & object_0"
    ));
    assert!(reachable(
        &f,
        &compiled.smv,
        "solo_empty.smv",
        "pc_j0 = done & !object_0"
    ));
}

/// 別名 Artifact の Download は同じ保存元（name: sample）の候補を作らず、保存可否・診断を
/// 無関係 Download の有無で変化させない（レビュー P1-2 の unrelated 対照）。具体名を指す
/// 同一 name の Download がある対照では候補が立ち、診断は消えて保存が到達可になる。
#[test]
fn unrelated_download_name_does_not_move_the_save() {
    let unrelated = Fixture::new();
    let yaml = fixture("uses: actions/checkout@v4", None, "out/", "write").replace(
        "          name: sample\n          path: dl\n",
        "          name: other\n          path: dl\n",
    );
    let compiled = compile(&unrelated, &yaml);
    assert!(
        !compiled
            .manifest
            .members
            .iter()
            .any(|m| m.object == "object_0" && m.relative_path == "x.txt"),
        "無関係 Download から候補が立った"
    );
    assert!(
        reachable(
            &unrelated,
            &compiled.smv,
            "unrel_saved.smv",
            "pc_j0 = done & object_0"
        ),
        "無関係 Download で列挙外の保存が消えた"
    );
    assert!(
        codes(&compiled).contains(&"artifact-region-unexpressed".to_string()),
        "無関係 Download で診断が消えた: {:?}",
        codes(&compiled)
    );
}

// —— 維持する既存対照（第1ラウンド） ——

/// 閉じた生成（Checkout も Opaque も無い）では未実行参照が `out/x.txt` を指していても
/// ファイルを勝手に作らず、保存は不達のまま（empty のみ）。
/// continue-on-error で失敗する生成元でも、未知 member を立てる可否は操作別に既存の追跡
/// file 抽象へそろえる（第3回レビュー P1）。Checkout は追跡 file を成功時にだけ更新するため
/// failure の実行では member・joint 不達。Opaque は失敗前の書込みを表すため failure でも立つ。
/// いずれも failure 自体と正常終了が到達できることを前提照査してから判定する（条件不達を
/// 遮断成功に数えない）。
#[test]
fn failed_checkout_generation_blocks_unknown_member_but_failed_opaque_allows_it() {
    let f = Fixture::new();
    for (i, (head, want_failure_joint)) in [
        (
            "uses: actions/checkout@v4\n        continue-on-error: true",
            false,
        ),
        ("run: make demo\n        continue-on-error: true", true),
    ]
    .into_iter()
    .enumerate()
    {
        let compiled = compile_free(&f, &fixture(head, None, "out/", "write"));
        let boundary = standard_expressions(&compiled)
            .into_iter()
            .find(|(n, _)| n == "boundary")
            .map(|(_, e)| e)
            .unwrap();
        let failure_done = reachable(
            &f,
            &compiled.smv,
            &format!("failure_done{i}.smv"),
            &format!("outcome_j0_s0 = {} & pc_j0 = done", atom("failure")),
        );
        assert!(
            failure_done,
            "{head}: 生成元 failure 自体が不達（遮断の空振り）"
        );
        let failure_joint = reachable(
            &f,
            &compiled.smv,
            &format!("failure_joint{i}.smv"),
            &format!("(outcome_j0_s0 = {}) & {boundary}", atom("failure")),
        );
        assert_eq!(
            failure_joint, want_failure_joint,
            "{head}: failure 時の joint"
        );
        let success_joint = reachable(
            &f,
            &compiled.smv,
            &format!("success_joint{i}.smv"),
            &format!("(outcome_j0_s0 = {}) & {boundary}", atom("success")),
        );
        assert!(success_joint, "{head}: 成功時の joint が不達");
    }
}

/// 候補列挙は取得側の選択規則とそろえる（第3回レビュー P1/P2）。同じ step 出力 `sample` を
/// 固定名と動的名のどちらで取得しても member 候補・joint が同じになり、出力値が一致しない
/// 動的名と、pattern 不一致（`zzz*`）は候補を立てず unknown 診断へ回る。
#[test]
fn dynamic_and_pattern_download_names_match_the_fetch_side_candidates() {
    let f = Fixture::new();
    let dynamic = |value: &str| {
        fixture("uses: actions/checkout@v4", None, "out/", "write")
            .replace(
                &format!("      - uses: {DOWNLOAD}\n"),
                &format!("      - id: pick\n        run: echo 'key={value}' >> \"$GITHUB_OUTPUT\"\n      - uses: {DOWNLOAD}\n"),
            )
            .replace(
                "          name: sample\n          path: dl\n",
                "          name: ${{ steps.pick.outputs.key }}\n          path: dl\n",
            )
    };
    let pattern = |p: &str| {
        fixture("uses: actions/checkout@v4", None, "out/", "write")
            .replace(
                &format!("      - uses: {DOWNLOAD}\n"),
                &format!("      - uses: {DOWNLOAD_V8}\n"),
            )
            .replace(
                "          name: sample\n          path: dl\n",
                &format!("          pattern: {p}\n          path: dl\n"),
            )
    };
    let candidates = |compiled: &compiler::Compiled| -> Vec<String> {
        compiled
            .manifest
            .members
            .iter()
            .filter(|m| m.object == "object_0")
            .map(|m| m.relative_path.clone())
            .collect()
    };
    // 動的名・一致: 固定名と同じく x.txt 候補が立ち、joint まで届く。
    let hit = compile(&f, &dynamic("sample"));
    assert_eq!(
        candidates(&hit),
        ["x.txt".to_string()],
        "動的名一致で候補が消えた"
    );
    // reader に pick step が先頭で入るため site の step が標準形と違う。file で引いて組む。
    let site = hit
        .manifest
        .use_sites
        .iter()
        .find(|s| {
            s.job == 1
                && s.content_flag.is_some()
                && s.file.as_deref() == Some("/workspace/dl/x.txt")
        })
        .expect("dl/x.txt の内容観測 site");
    let file = format!("file_j1_{}", atom("/workspace/dl/x.txt"));
    let joint = format!(
        "object_0 & {} & {} & transfer & {file} & {file}_shared & {file}_untrusted & {} & {} & {} & ({})",
        hit.manifest
            .members
            .iter()
            .find(|m| m.object == "object_0" && m.relative_path == "x.txt")
            .unwrap()
            .presence,
        hit.manifest
            .members
            .iter()
            .find(|m| m.object == "object_0" && m.relative_path == "x.txt")
            .unwrap()
            .origin,
        site.content_flag.clone().unwrap(),
        site.symbol,
        site.privileged_symbol,
        site.privilege_guard,
    );
    assert!(
        reachable(&f, &hit.smv, "dynamic_joint.smv", &joint),
        "動的名一致で joint が立たない"
    );
    // 動的名・不一致（出力値が object 名と違う）: 候補を立てず unknown 診断。
    let miss = compile(&f, &dynamic("nope"));
    assert!(
        candidates(&miss).is_empty(),
        "一致しない動的名から候補が立った"
    );
    assert!(codes(&miss).contains(&"artifact-region-unexpressed".to_string()));
    // pattern 一致／不一致（v8 系の実測と同じ規則。取得側 artifact_name::matches と対称）。
    let pat_hit = compile(&f, &pattern("sam*"));
    assert_eq!(candidates(&pat_hit), ["x.txt".to_string()]);
    let pat_miss = compile(&f, &pattern("zzz*"));
    assert!(
        candidates(&pat_miss).is_empty(),
        "不一致 pattern から候補が立った"
    );
    assert!(codes(&pat_miss).contains(&"artifact-region-unexpressed".to_string()));
}

#[test]
fn closed_producer_does_not_invent_directory_children() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &fixture(
            "run: echo x > other.txt",
            Some("out/x.txt"),
            "out/",
            "write",
        ),
    );
    let rows = battery(&f, &compiled);
    assert_eq!(set(&rows), "empty", "閉じた生成で保存が立った: {rows:?}");
    assert!(
        compiled
            .manifest
            .members
            .iter()
            .all(|m| m.source_file.is_some())
    );
}

/// 既知の通常ファイル `out` を directory pattern `out/` で拾わない区別を維持する
/// （既知 child の `out/x.txt` + `out/` は保存成立）。未知領域の選択追加で
/// `out/` を `out` に潰さないことの対照。
#[test]
fn known_regular_file_and_directory_pattern_stay_distinct() {
    let regular = Fixture::new();
    let a = compile(
        &regular,
        &fixture("run: echo x > out", None, "out/", "write"),
    );
    let ra = battery(&regular, &a);
    assert_eq!(
        set(&ra),
        "empty",
        "既知 file out が out/ で保存された: {ra:?}"
    );

    let known = Fixture::new();
    let b = compile(
        &known,
        &fixture(
            "run: mkdir -p out && echo \"x\" > out/x.txt",
            None,
            "out/",
            "write",
        ),
    );
    let rb = battery(&known, &b);
    assert!(has(&rb, "saved"), "既知 child が保存不可: {rb:?}");
}

/// 除外指定（`!out/x.txt`）と隠しファイル名は未知 member 候補にしない。
/// 除外した具体名の復元は遮断し，別の子による保存可能性は維持する．
#[test]
fn excluded_and_hidden_members_stay_blocked_when_other_children_can_be_saved() {
    let excluded = Fixture::new();
    let yaml = fixture("uses: actions/checkout@v4", None, "out/", "write").replace(
        "          path: out/\n",
        "          path: |\n            out/\n            !out/x.txt\n",
    );
    let a = compile(&excluded, &yaml);
    let ra = battery(&excluded, &a);
    assert!(
        has(&ra, "saved") && has(&ra, "empty") && !has(&ra, "restored"),
        "{ra:?}"
    );
    assert!(
        !a.manifest
            .members
            .iter()
            .any(|m| m.relative_path == "x.txt")
    );

    let hidden = Fixture::new();
    let yaml = "on: pull_request\njobs:\n  build:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: read\n    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02\n        with:\n          name: sample\n          path: out/\n  reader:\n    needs: build\n    runs-on: ubuntu-latest\n    permissions:\n      contents: write\n    steps:\n      - uses: actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093\n        with:\n          name: sample\n          path: dl\n      - run: cat dl/.hidden\n";
    let b = compile(&hidden, yaml);
    assert!(
        !b.manifest
            .members
            .iter()
            .any(|m| m.relative_path == ".hidden"),
        "隠しファイルが member 候補になった"
    );
    let rb = reachable(
        &hidden,
        &b.smv,
        "hidden_saved.smv",
        "pc_j0 = done & object_0",
    );
    assert!(rb);
    assert!(!reachable(
        &hidden,
        &b.smv,
        "hidden_restored.smv",
        &format!("file_j1_{}_shared", atom("/workspace/dl/.hidden"))
    ));
}

/// 復元先が具体名を指さず（`ls dl`）member 候補が空の対照。未知生成の可能性は
/// 別の子による保存として表し，具体名の不明は診断に残す．
#[test]
fn restore_without_concrete_name_is_reported_as_unknown() {
    let f = Fixture::new();
    let yaml = "on: pull_request\njobs:\n  build:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: read\n    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02\n        with:\n          name: sample\n          path: out/\n  reader:\n    needs: build\n    runs-on: ubuntu-latest\n    permissions:\n      contents: write\n    steps:\n      - uses: actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093\n        with:\n          name: sample\n          path: dl\n      - run: ls dl\n";
    let compiled = compile(&f, yaml);
    assert!(
        codes(&compiled).contains(&"artifact-region-unexpressed".to_string()),
        "unknown 診断がない: {:?}",
        codes(&compiled)
    );
    assert!(reachable(
        &f,
        &compiled.smv,
        "unexpressed_saved.smv",
        "pc_j0 = done & object_0"
    ));
    // 同じ入力で具体名参照にすると診断は消え、候補が保存を表現できる。
    let named = Fixture::new();
    let b = compile(
        &named,
        &fixture("uses: actions/checkout@v4", None, "out/", "write"),
    );
    assert!(
        !codes(&b).contains(&"artifact-region-unexpressed".to_string()),
        "候補があるのに診断: {:?}",
        codes(&b)
    );
}

/// 未知 member の保存・復元が成立しても、reader が contents: read なら特権利用は不達
/// （読取り専用遮断は新経路でも維持される）。
#[test]
fn read_only_reader_blocks_privileged_use_of_unknown_member() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &fixture(
            "uses: actions/checkout@v4",
            Some("out/x.txt"),
            "out/",
            "read",
        ),
    );
    let rows = battery(&f, &compiled);
    assert!(has(&rows, "used"), "復元〜内容利用が立たない: {rows:?}");
    assert!(
        !has(&rows, "boundary"),
        "read 専用で特権利用が立った: {rows:?}"
    );
}

/// 2回保存 fixture（レビュー R/run-6jjmcn18/twice-none の自走コピー）。build の checkout と
/// 別名2回の upload の間に書込み step は無い。reference は未実行参照（none/out/tmp の3形状）、
/// extra は upload 間に挿入する step（A5 の変更操作・対照用）。
fn twice_yaml(head: &str, reference: Option<&str>, extra: Option<&str>) -> String {
    let reference = reference.map_or_else(String::new, |r| {
        format!("      - if: false\n        run: cat {r}\n")
    });
    let extra = extra.map_or_else(String::new, |e| format!("      - {e}\n"));
    format!(
        "on: pull_request
jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - {head}
{reference}      - uses: {UPLOAD}
        with:
          name: sample
          path: out/
{extra}      - uses: {UPLOAD}
        with:
          name: sample2
          path: out/
  reader:
    needs: build
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: {DOWNLOAD}
        with:
          name: sample
          path: dl1
      - uses: {DOWNLOAD}
        with:
          name: sample2
          path: dl2
      - run: cat dl1/x.txt
      - run: cat dl2/x.txt
"
    )
}

/// 第4回レビュー P1（同じ元ファイルの2回保存）: checkout が x.txt を作り得る状態で別名2回保存し、
/// 変更操作が無い区間では存在・内容が保存間で共有される。first_only・second_only・
/// both_different（両方にあって内容値が違う）は3形状すべて不達、both と neither は残る。
/// 併せて ws 状態の共有構造（同一 object 群の未知 member が同じ ws file 変数／内容を指す）を検査する。
#[test]
fn twice_saved_unknown_source_is_shared_across_reference_shapes() {
    for reference in [None, Some("out/x.txt"), Some("tmp/x.txt")] {
        let f = Fixture::new();
        let yaml = twice_yaml("uses: actions/checkout@v4", reference, None);
        let compiled = compile_free(&f, &yaml);
        let shift = usize::from(reference.is_some());
        let (u1, u2) = (1 + shift, 2 + shift);
        let members: Vec<_> = compiled
            .manifest
            .members
            .iter()
            .filter(|m| m.relative_path == "x.txt")
            .collect();
        assert_eq!(members.len(), 2, "両 object の未知 member x.txt が無い");
        let (m0, m1) = (members[0].clone(), members[1].clone());
        assert_eq!(
            m0.ws_file, m1.ws_file,
            "同じ (job, out/x.txt) の未知 member が別 ws 状態に結ばれた"
        );
        // out 形状（`cat out/x.txt` 参照）では x.txt が既知 member になり、共有先は source_file 側。
        // 参照の有無にかかわらず両 object が同じ file 状態を指すことが性質なので、共有変数は
        // source_file ∪ ws_file で取る。
        let ws = m0
            .source_file
            .clone()
            .or(m0.ws_file.clone())
            .expect("未知 member が file 状態に結ばれていない");
        let tag = match reference {
            Some(r) => r.replace('/', "_"),
            None => "none".into(),
        };
        let base = format!(
            "outcome_j0_s0 = {s} & outcome_j0_s{u1} = {s} & outcome_j0_s{u2} = {s} & pc_j0 = done",
            s = atom("success")
        );
        let both = format!(
            "{base} & object_0 & {} & object_1 & {}",
            m0.presence, m1.presence
        );
        let first_only = format!(
            "{base} & object_0 & {} & !(object_1 & {})",
            m0.presence, m1.presence
        );
        let second_only = format!(
            "{base} & object_1 & {} & !(object_0 & {})",
            m1.presence, m0.presence
        );
        let both_different = format!(
            "{base} & object_0 & {} & object_1 & {} & !({}_content = {}_content)",
            m0.presence, m1.presence, m0.presence, m1.presence
        );
        let neither = format!("{base} & !object_0 & !object_1");
        let suffix = format!("_{tag}");
        assert!(
            reachable(&f, &compiled.smv, &format!("twice_both{suffix}.smv"), &both),
            "twice-{tag}: 両方保存の実行が消えた"
        );
        assert!(
            reachable(
                &f,
                &compiled.smv,
                &format!("twice_neither{suffix}.smv"),
                &neither
            ),
            "twice-{tag}: どちらも保存なしの実行が消えた"
        );
        for (name, expr) in [
            ("first_only", first_only),
            ("second_only", second_only),
            ("both_different", both_different),
        ] {
            assert!(
                !reachable(
                    &f,
                    &compiled.smv,
                    &format!("twice_{name}{suffix}.smv"),
                    &expr
                ),
                "twice-{tag}: 変更なし区間で {name} が立った（保存間の共有が無い）"
            );
        }
        // 保存時点の内容/digest は ws file 状態からの写し（追跡時の digest 対応を含む）。
        let c0 = format!("{}_content", m0.presence);
        assert!(
            next_case(&compiled, &c0).contains(&format!("{ws}_content")),
            "save snapshot の内容が ws 状態を指さない"
        );
        // digest 追跡は内容消費（hashFiles 等）がある model だけで有効。有効時の結線は
        // `unknown_ws_digest_binds_content_at_save` で立て、ここでは非追跡時の無害性を確認する。
    }
}

/// digest 追跡を入力（cache key の hashFiles）で有効にした 2回保存 model で、ws file の digest が
/// 内容と対応し（`digest_expr`）、保存 snapshot へ写ることを検査する（A3「追跡時の digest」）。
#[test]
fn unknown_ws_digest_binds_content_at_save() {
    let f = Fixture::new();
    // digest 追跡は `sha256sum` のような Digest 命令で有効化する（対象は別 file。x.txt は未知のまま）。
    let yaml = twice_yaml(
        "uses: actions/checkout@v4",
        None,
        Some("run: d=$(sha256sum out/other.txt | cut -d ' ' -f 1)"),
    );
    let compiled = compile_free(&f, &yaml);
    let members: Vec<_> = compiled
        .manifest
        .members
        .iter()
        .filter(|m| m.relative_path == "x.txt")
        .cloned()
        .collect();
    let ws = members[0]
        .ws_file
        .clone()
        .expect("生成機会ある未知 member の ws 状態");
    // `unknown_contents` は同じ遷移の content_choice IVAR を内容更新と digest 式（case 節）で
    // 共有する。digest 側に立つ content_choice_* が内容更新側にも現れることを対応の検査とする。
    let digest_case = next_case(&compiled, &format!("{ws}_digest"));
    let content_case = next_case(&compiled, &format!("{ws}_content"));
    let mut bound = None;
    for token in digest_case.split(|c: char| !(c.is_alphanumeric() || c == '_')) {
        if token.starts_with("content_choice_") && content_case.contains(token) {
            bound = Some(token.to_owned());
            break;
        }
    }
    assert!(
        bound.is_some(),
        "ws digest が内容と対応していない（digest_expr 結線）:\n{digest_case}\n---\n{content_case}"
    );
    for m in &members {
        assert!(
            next_case(&compiled, &format!("{}_digest", m.presence))
                .contains(&format!("{ws}_digest")),
            "保存 snapshot の digest が ws 由来でない: {}",
            m.object
        );
    }
}

/// 2回保存でも第3版の生成機会改善は維持される: 生成元をスキップすれば member は立たず、
/// continue-on-error の失敗 Checkout も未知 member を作らない。失敗 Opaque は失敗前書込みを
/// 認めるので両 object に立ち、しかも同じ元ファイル状態を共有する（both_different は不達）。
#[test]
fn two_save_generation_gates_keep_single_save_improvements() {
    let skipped = "if: false\n        uses: actions/checkout@v4";
    let f = Fixture::new();
    let compiled = compile_free(&f, &twice_yaml(skipped, None, None));
    let members: Vec<_> = compiled
        .manifest
        .members
        .iter()
        .filter(|m| m.relative_path == "x.txt")
        .collect();
    let both = format!(
        "object_0 & {} & object_1 & {}",
        members[0].presence, members[1].presence
    );
    assert!(
        !reachable(&f, &compiled.smv, "twice_skipped_gen.smv", &both),
        "生成元スキップで未知 member が立った"
    );

    let f = Fixture::new();
    let compiled = compile_free(
        &f,
        &twice_yaml(
            "uses: actions/checkout@v4\n        continue-on-error: true",
            None,
            None,
        ),
    );
    let members: Vec<_> = compiled
        .manifest
        .members
        .iter()
        .filter(|m| m.relative_path == "x.txt")
        .collect();
    let failed_checkout_member = format!(
        "pc_j0 = done & outcome_j0_s0 = {} & object_0 & {}",
        atom("failure"),
        members[0].presence
    );
    assert!(
        !reachable(
            &f,
            &compiled.smv,
            "twice_failed_checkout.smv",
            &failed_checkout_member
        ),
        "失敗 Checkout が未知 member を生成した"
    );

    let f = Fixture::new();
    let compiled = compile_free(
        &f,
        &twice_yaml(
            "run: make demo\n        continue-on-error: true",
            None,
            None,
        ),
    );
    let members: Vec<_> = compiled
        .manifest
        .members
        .iter()
        .filter(|m| m.relative_path == "x.txt")
        .collect();
    let failed_opaque_both = format!(
        "pc_j0 = done & outcome_j0_s0 = {} & object_0 & {} & object_1 & {}",
        atom("failure"),
        members[0].presence,
        members[1].presence
    );
    assert!(
        reachable(
            &f,
            &compiled.smv,
            "twice_failed_opaque.smv",
            &failed_opaque_both
        ),
        "失敗 Opaque の失敗前書込みが両保存から消えた"
    );
    let opaque_diverge = format!(
        "{failed_opaque_both} & !({}_content = {}_content)",
        members[0].presence, members[1].presence
    );
    assert!(
        !reachable(
            &f,
            &compiled.smv,
            "twice_failed_opaque_diverge.smv",
            &opaque_diverge
        ),
        "変更なし区間（Opaque 実行後の2保存）で内容値が分かれた"
    );
}

/// A5: 2回保存の間に挟む操作の種類で「後の保存だけ更新され得る」境界を検査する。
/// - 実行された未知処理（opaque）の後は内容差が到達可（変更機会あり）。
/// - 既知の書込み（echo > out/x.txt）の後は後続 snapshot が書込み値になり、先行 snapshot は
///   遡って変わらない（内容差が到達可・後続は書込み値固定で到達可）。
/// - 無関係 file への書込みと未実行（if: false）の書込みでは内容差は不達のまま。
#[test]
fn interleaved_operations_bound_when_later_save_may_diverge() {
    // (a) opaque 変更: 内容差が立つ
    let f = Fixture::new();
    let compiled = compile_free(
        &f,
        &twice_yaml("uses: actions/checkout@v4", None, Some("run: make demo")),
    );
    let (m0, m1, diverge) = twice_member_diverge(&compiled);
    assert!(
        m0.ws_file.is_some() && m1.ws_file.is_some(),
        "opaque 挿入後も未知 member の ws 状態が消えた"
    );
    let base3 = format!(
        "outcome_j0_s0 = {s} & outcome_j0_s1 = {s} & outcome_j0_s2 = {s} & outcome_j0_s3 = {s} & pc_j0 = done & object_0 & {p0} & object_1 & {p1}",
        s = atom("success"),
        p0 = m0.presence,
        p1 = m1.presence,
    );
    assert!(
        reachable(
            &f,
            &compiled.smv,
            "twice_opaque_mid.smv",
            &format!("{base3} & {diverge}")
        ),
        "実行された未知処理の後の内容差が立たない（更新され得ない側へ過小）"
    );

    // (b) 既知書込み: 先行 snapshot は遡らず、後続は書込み値
    let f = Fixture::new();
    let compiled = compile_free(
        &f,
        &twice_yaml(
            "uses: actions/checkout@v4",
            None,
            Some("run: echo v1 > out/x.txt"),
        ),
    );
    let members: Vec<_> = compiled
        .manifest
        .members
        .iter()
        .filter(|m| m.relative_path == "x.txt")
        .collect();
    let (m0, m1) = (members[0].clone(), members[1].clone());
    let base3 = format!(
        "outcome_j0_s0 = {s} & outcome_j0_s1 = {s} & outcome_j0_s2 = {s} & outcome_j0_s3 = {s} & pc_j0 = done & object_0 & {p0} & object_1 & {p1}",
        s = atom("success"),
        p0 = m0.presence,
        p1 = m1.presence,
    );
    // 既知書込みの内容値は抽象（`content_changed` で再抽選域）。先行 snapshot が ws の現在値から
    // 遡って更新されないこと（save1 時点の値のまま）を、ws 現在値との差の到達で立てる。
    let ws = m0
        .source_file
        .clone()
        .or(m0.ws_file.clone())
        .expect("file 状態");
    assert!(
        reachable(
            &f,
            &compiled.smv,
            "twice_write_snapshot_stays.smv",
            &format!("{base3} & !({}_content = {}_content)", m0.presence, ws)
        ),
        "先行 snapshot が書込みで遡って更新された（ws 現在値へ引きずられた）"
    );
    assert!(
        reachable(
            &f,
            &compiled.smv,
            "twice_write_diverge.smv",
            &format!(
                "{base3} & !({}_content = {}_content)",
                m0.presence, m1.presence
            )
        ),
        "書込みを挟んだ2保存の内容差が立たない（先行 snapshot が遡って固定された）"
    );

    // (c) 対照: 無関係 file 書込み・未実行書込みでは内容差不立
    for (tag, extra) in [
        ("unrelated", "run: echo z > out/other.txt"),
        ("unexecuted", "if: false\n        run: echo z > out/x.txt"),
    ] {
        let f = Fixture::new();
        let compiled = compile_free(
            &f,
            &twice_yaml("uses: actions/checkout@v4", None, Some(extra)),
        );
        let (m0, m1, diverge) = twice_member_diverge(&compiled);
        let base3 = format!(
            "outcome_j0_s0 = {s} & outcome_j0_s1 = {s} & outcome_j0_s2 = {s} & outcome_j0_s3 = {s} & pc_j0 = done & object_0 & {p0} & object_1 & {p1}",
            s = atom("success"),
            p0 = m0.presence,
            p1 = m1.presence,
        );
        assert!(
            !reachable(
                &f,
                &compiled.smv,
                &format!("twice_mid_{tag}.smv"),
                &format!("{base3} & {diverge}")
            ),
            "{tag} な区間で内容差が立った（変更機会なしなのに共有が壊れた）"
        );
    }
}

/// twice fixture の (object_0/member, object_1/member, 内容差式) を返す補助。
fn twice_member_diverge(
    compiled: &compiler::Compiled,
) -> (compiler::MemberSnapshot, compiler::MemberSnapshot, String) {
    let members: Vec<_> = compiled
        .manifest
        .members
        .iter()
        .filter(|m| m.relative_path == "x.txt")
        .cloned()
        .collect();
    assert_eq!(members.len(), 2, "両 object の member x.txt が無い");
    let diverge = format!(
        "object_0 & {} & object_1 & {} & !({}_content = {}_content)",
        members[0].presence, members[1].presence, members[0].presence, members[1].presence
    );
    (members[0].clone(), members[1].clone(), diverge)
}

/// 別 job・別 directory・同一 object 内複数 member は別々の元ファイルなので共有しない
/// （片方だけ存在／内容差が立つ）。ws file 状態の key が (job, 正規化パス) 単位であることの検査。
#[test]
fn separate_workspaces_and_paths_do_not_share_unknown_state() {
    // 別 job 同名パス
    let f = Fixture::new();
    let yaml = format!(
        "on: pull_request
jobs:
  p1:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v4
      - uses: {UPLOAD}
        with:
          name: a
          path: out/
  p2:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v4
      - uses: {UPLOAD}
        with:
          name: b
          path: out/
  reader:
    needs: [p1, p2]
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: {DOWNLOAD}
        with:
          name: a
          path: dl1
      - uses: {DOWNLOAD}
        with:
          name: b
          path: dl2
      - run: cat dl1/x.txt
      - run: cat dl2/x.txt
"
    );
    let compiled = compile_free(&f, &yaml);
    let members: Vec<_> = compiled
        .manifest
        .members
        .iter()
        .filter(|m| m.relative_path == "x.txt")
        .cloned()
        .collect();
    assert_eq!(members.len(), 2, "object 群の未知 member x.txt が無い");
    assert_ne!(
        members[0].ws_file, members[1].ws_file,
        "別 job の同名パスが同じ ws 状態を共有した"
    );
    let one_sided = format!(
        "object_{} & {} & !(object_{} & {})",
        members[0].object.trim_start_matches("object_"),
        members[0].presence,
        members[1].object.trim_start_matches("object_"),
        members[1].presence
    );
    assert!(
        reachable(&f, &compiled.smv, "separate_jobs_onesided.smv", &one_sided),
        "別 job の workspace で片方だけ存在が立たない（過大な共有）"
    );

    // 同一 job・別 directory: out/x.txt と other/x.txt
    let f = Fixture::new();
    let yaml = format!(
        "on: pull_request
jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v4
      - uses: {UPLOAD}
        with:
          name: a
          path: out/
      - uses: {UPLOAD}
        with:
          name: b
          path: other/
  reader:
    needs: build
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: {DOWNLOAD}
        with:
          name: a
          path: dl1
      - uses: {DOWNLOAD}
        with:
          name: b
          path: dl2
      - run: cat dl1/x.txt
      - run: cat dl2/x.txt
"
    );
    let compiled = compile_free(&f, &yaml);
    let members: Vec<_> = compiled
        .manifest
        .members
        .iter()
        .filter(|m| m.relative_path == "x.txt")
        .cloned()
        .collect();
    assert_eq!(
        members.len(),
        2,
        "out/ と other/ の未知 member x.txt が無い"
    );
    assert_ne!(
        members[0].ws_file, members[1].ws_file,
        "別 directory の同名 file が同じ ws 状態を共有した"
    );

    // 同一 object 内の複数 member（x.txt と sub/y.txt）は独立
    let f = Fixture::new();
    let yaml = format!(
        "on: pull_request
jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v4
      - uses: {UPLOAD}
        with:
          name: sample
          path: out/
  reader:
    needs: build
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: {DOWNLOAD}
        with:
          name: sample
          path: dl
      - run: cat dl/x.txt
      - run: cat dl/sub/y.txt
"
    );
    let compiled = compile_free(&f, &yaml);
    let x = compiled
        .manifest
        .members
        .iter()
        .find(|m| m.relative_path == "x.txt")
        .expect("member x.txt");
    let y = compiled
        .manifest
        .members
        .iter()
        .find(|m| m.relative_path == "sub/y.txt")
        .expect("member sub/y.txt");
    let x_only = format!("object_0 & {} & !{}", x.presence, y.presence);
    assert!(
        reachable(&f, &compiled.smv, "same_object_x_only.smv", &x_only),
        "同一 object 内の別 member が束縛された（誤結合）"
    );
}

#[test]
fn wildcard_does_not_save_the_regular_search_root() {
    let f = Fixture::new();
    let c = compile(
        &f,
        &fixture("run: echo x > out", None, "out/*.txt", "write"),
    );
    assert_eq!(set(&battery(&f, &c)), "empty");
}

#[test]
fn missing_rm_blocks_upload_but_a_prior_write_allows_removal() {
    for (run, success) in [("rm x", false), ("echo x > x && rm x", true)] {
        let f = Fixture::new();
        let c = compile(&f, &fixture(&format!("run: {run}"), None, "out/", "write"));
        for (state, want) in [("success", success), ("failure", !success)] {
            assert_eq!(
                reachable(
                    &f,
                    &c.smv,
                    &format!("{state}.smv"),
                    &format!("outcome_j0_s0 = {}", atom(state))
                ),
                want,
                "{run} {state}"
            );
        }
    }
}

fn region_pair(f: &Fixture, path: &str, write: bool) -> (Vec<super::PathBuf>, Restrictions) {
    let paths = f.pair("pull_request", "echo done", write);
    let producer = super::fs::read_to_string(&paths[0])
        .unwrap()
        .replace("result.txt", path);
    super::fs::write(&paths[0], producer).unwrap();
    let mut opts = super::fixed("pull_request");
    opts.runs[0].fork = Some(true);
    opts.runs[1].event = Some("workflow_run".into());
    opts.trace_run_pair = Some([0, 1]);
    opts.trace_pr_placement = Some(workflow_smv::ir::PrPlacement::Boundary);
    opts.assume_upload_input = true;
    opts.disable_cancel_input = true;
    opts.require_artifact_selection = true;
    (paths, opts)
}

#[test]
fn unnamed_artifact_preserves_generation_without_inventing_members() {
    for pattern in [
        "dist",
        "dist/",
        "dist/*.txt",
        "dist/?.txt",
        "dist/[ab].txt",
        "dist/**/?*.txt",
        "dist/[0-9][A-Z].txt",
    ] {
        let f = Fixture::new();
        let (pair, opts) = region_pair(&f, pattern, true);
        let (c, r) = f.check(&pair, opts);
        let run = c.manifest.run_pair.as_ref().unwrap();
        assert_eq!(run.without_named_member, run.object_receipts);
        assert_eq!(run.assumed_artifact_regions.len(), 1);
        let receipt = &run.object_receipts[0];
        assert!(!run.assumed_artifact_regions[receipt].is_empty());
        assert!(
            run.assumed_artifact_regions[receipt]
                .iter()
                .all(|x| c.manifest.variables.contains_key(x))
        );
        assert!(c.manifest.members.is_empty());
        assert!(codes(&c).iter().any(|k| k == "artifact-region-unexpressed"));
        assert!(!c.manifest.properties.contains_key("no_pr_placement"));
        for name in [
            "pr_unnamed_artifact_restored",
            "pr_unnamed_artifact_boundary",
            "pr_artifact_boundary",
        ] {
            assert!(!super::property(&r, name), "{pattern}, {name}");
        }
    }
}

#[test]
fn unnamed_artifact_observations_do_not_bypass_gates() {
    for (fork, generate, download, write) in [
        (false, true, true, true),
        (true, false, true, true),
        (true, true, false, true),
        (true, true, true, false),
    ] {
        let f = Fixture::new();
        let (pair, mut opts) = region_pair(&f, "dist/?.txt", write);
        opts.runs[0].fork = Some(fork);
        for (path, token, enabled) in [
            (&pair[0], "run: python", generate),
            (&pair[1], "uses: actions/download", download),
        ] {
            if !enabled {
                let raw = super::fs::read_to_string(path).unwrap();
                super::fs::write(
                    path,
                    raw.replace(
                        &format!("- {token}"),
                        &format!("- if: false\n        {token}"),
                    ),
                )
                .unwrap();
            }
        }
        let (_, r) = f.check(&pair, opts);
        assert_eq!(
            !super::property(&r, "pr_unnamed_artifact_restored"),
            fork && generate && download
        );
        assert!(super::property(&r, "pr_unnamed_artifact_boundary"));
    }
}

#[test]
fn unnamed_artifact_no_observation_for_absent_evidence_or_unassumed_input() {
    for (pattern, assume) in [
        ("dist/?.txt", false),
        (
            "|\n            dist/[ab].txt\n            !dist/*.txt",
            true,
        ),
        ("dist/.?.txt", true),
    ] {
        let f = Fixture::new();
        let (pair, mut opts) = region_pair(&f, pattern, true);
        opts.assume_upload_input = assume;
        let (c, r) = f.check(&pair, opts);
        assert!(
            c.manifest
                .run_pair
                .as_ref()
                .unwrap()
                .assumed_artifact_regions
                .is_empty()
        );
        assert!(
            !c.manifest
                .properties
                .contains_key("no_pr_unnamed_artifact_restored")
        );
        assert_eq!(super::property(&r, "pr_artifact_boundary"), assume);
    }
}

#[test]
fn unnamed_artifact_does_not_borrow_write_from_a_different_generation() {
    let f = Fixture::new();
    let (pair, opts) = region_pair(&f, "dist/", false);
    let mut src = super::fs::read_to_string(&pair[0]).unwrap();
    src.push_str("      - run: echo known > known.txt\n      - uses: actions/upload-artifact@v4\n        with: {name: report, path: known.txt}\n");
    super::fs::write(&pair[0], src).unwrap();
    let mut dst = super::fs::read_to_string(&pair[1]).unwrap();
    let second = dst
        .split_once("  use:\n")
        .unwrap()
        .1
        .replace("name: result", "name: report");
    dst.push_str(&format!(
        "  publish:\n    permissions: {{actions: read, contents: write}}\n{second}"
    ));
    super::fs::write(&pair[1], dst).unwrap();
    let (c, r) = f.check(&pair, opts);
    assert_eq!(
        c.manifest
            .run_pair
            .as_ref()
            .unwrap()
            .assumed_artifact_regions
            .len(),
        1
    );
    assert!(!super::property(&r, "pr_artifact_boundary"));
    assert!(!super::property(&r, "pr_unnamed_artifact_restored"));
    assert!(super::property(&r, "pr_unnamed_artifact_boundary"));
}

#[test]
fn unnamed_artifact_never_reuses_a_reverse_mapped_name_as_an_extra_file() {
    let f = Fixture::new();
    let (pair, opts) = region_pair(&f, "dist/[a].txt", true);
    let raw = super::fs::read_to_string(&pair[1]).unwrap();
    super::fs::write(&pair[1], raw.replace("echo done", "cat payload/a.txt")).unwrap();
    let (c, r) = f.check(&pair, opts);
    assert_eq!(c.manifest.members[0].relative_path, "a.txt");
    assert!(
        c.manifest
            .run_pair
            .as_ref()
            .unwrap()
            .assumed_artifact_regions
            .is_empty()
    );
    assert!(
        !c.manifest
            .variables
            .keys()
            .any(|n| n.starts_with("artifact_other_j0_"))
    );
    assert!(!super::property(&r, "pr_artifact_boundary"));
}

#[test]
fn checkout_does_not_produce_a_residual_outside_the_workspace() {
    for (generator, exclude, expected) in [
        ("uses: actions/checkout@v4", true, false),
        ("uses: actions/checkout@v4", false, true),
        ("run: python build.py", true, true),
    ] {
        let f = Fixture::new();
        let mut pattern = "|\n            dist/*\n            /tmp/build/*".to_owned();
        if exclude {
            pattern.push_str("\n            !dist/*");
        }
        let (pair, opts) = region_pair(&f, &pattern, true);
        let raw = super::fs::read_to_string(&pair[0]).unwrap();
        super::fs::write(&pair[0], raw.replace("run: python build.py", generator)).unwrap();
        let (_, r) = f.check(&pair, opts);
        assert_eq!(
            !super::property(&r, "pr_artifact_boundary"),
            expected,
            "{generator}, exclude={exclude}"
        );
    }
}

#[test]
fn hidden_selection_depends_on_the_search_start_not_consumer_references() {
    for (path, visible) in [
        ("pkg/.hidden/sub/*/*.bin", true),
        ("pkg/.hidden/*/*.bin", false),
    ] {
        for include in [false, true] {
            for observe in [false, true] {
                let f = Fixture::new();
                let pattern = format!("{path}\n          include-hidden-files: {include}");
                let (pair, opts) = region_pair(&f, &pattern, true);
                if observe {
                    let raw = super::fs::read_to_string(&pair[1]).unwrap();
                    super::fs::write(&pair[1], raw.replace("echo done", "cat payload/x/a.bin"))
                        .unwrap();
                }
                let (c, r) = f.check(&pair, opts);
                assert_eq!(
                    !super::property(&r, "pr_artifact_boundary"),
                    include || visible,
                    "{path} include={include}, observe={observe}"
                );
                assert_eq!(
                    !c.manifest.members.is_empty(),
                    (include || visible) && observe
                );
            }
        }
    }
}

#[test]
fn unnamed_artifact_exclusions_respect_classes_ranges_and_implicit_depth() {
    for path in [
        "[cd].txt\n!dist/c.txt",
        "[dc].txt\n!dist/c.txt",
        "[c-e].txt\n!dist/c.txt",
        "[!xab0A.].txt",
        "[cd][ef].txt\n!dist/ce.txt",
        "**/?.txt\n!dist/*/*",
        "*.txt\n!dist/[_]*",
        "c?.txt\n!dist/c[xab0A.].txt",
        "????.txt\n!dist/??!!.txt",
        "[cd].txt\n!dist/c.txt\n!dist/d.txt\ndist/[d].txt",
    ] {
        let yaml = format!(
            "|\n            dist/{}",
            path.replace('\n', "\n            ")
        );
        for assume in [false, true] {
            let f = Fixture::new();
            let (pair, mut opts) = region_pair(&f, &yaml, true);
            opts.assume_upload_input = assume;
            let (c, r) = f.check(&pair, opts);
            assert!(
                !super::property(&r, "pr_artifact_boundary"),
                "{path}: {assume}"
            );
            assert!(c.manifest.members.is_empty());
        }
    }
}

#[test]
fn unnamed_artifact_distinguishes_empty_from_unresolved() {
    let too_long = format!("dist/{}?", "x".repeat(252));
    for (pattern, code) in [
        (
            "|\n            dist/*.txt\n            !dist/*.txt",
            "artifact-region-excluded",
        ),
        (
            "|\n            dist/[c-e].txt\n            !dist/[edc].txt",
            "artifact-region-excluded",
        ),
        (
            "|\n            dist/[cd].txt\n            !dist/c.txt\n            !dist/d.txt",
            "artifact-region-empty",
        ),
        ("dist/.?.txt", "artifact-region-empty"),
        (too_long.as_str(), "artifact-region-witness-unresolved"),
    ] {
        let f = Fixture::new();
        let (pair, opts) = region_pair(&f, pattern, true);
        let c = compiler::compile(parser::parse_workflows(&pair).unwrap(), opts).unwrap();
        assert!(codes(&c).iter().any(|s| s == code), "{:?}", codes(&c));
        assert!(
            !c.manifest
                .variables
                .keys()
                .any(|key| key.starts_with("artifact_other_j0_"))
        );
        if code == "artifact-region-witness-unresolved" {
            // 既存の追跡名の選択自体は，照合範囲外では保守的に可能と扱う．
            continue;
        }
        assert!(
            c.manifest
                .run_pair
                .as_ref()
                .unwrap()
                .assumed_artifact_regions
                .is_empty()
        );
        assert!(
            !c.manifest
                .properties
                .contains_key("no_pr_unnamed_artifact_boundary")
        );
    }
}

#[test]
fn unnamed_artifact_equivalent_character_classes_share_one_save_condition() {
    for (one, two) in [("cd", "dc"), ("!cd", "!dc"), ("c-e", "edc"), ("-cd", "dc-")] {
        for assume in [false, true] {
            let f = Fixture::new();
            let p = format!("|\n            dist/[{one}].txt\n            !dist/c.txt");
            let (pair, mut opts) = region_pair(&f, &p, true);
            opts.assume_upload_input = assume;
            let mut src = super::fs::read_to_string(&pair[0]).unwrap();
            src.push_str(&format!("      - uses: actions/upload-artifact@v4\n        with:\n          name: next\n          if-no-files-found: error\n          path: |\n            dist/[{two}].txt\n            !dist/c.txt\n"));
            super::fs::write(&pair[0], src).unwrap();
            let dst = super::fs::read_to_string(&pair[1]).unwrap().replace(
                "  use:\n",
                "  use:\n    if: github.event.workflow_run.conclusion == 'failure'\n",
            );
            super::fs::write(&pair[1], dst).unwrap();
            let (c, r) = f.check(&pair, opts);
            assert_eq!(
                c.manifest
                    .variables
                    .keys()
                    .filter(|x| x.starts_with("artifact_other_j0_"))
                    .count(),
                1
            );
            assert!(super::property(&r, "pr_artifact_boundary"));
            assert!(reachable(&f, &c.smv, "both_issued", "object_0 & object_1"));
        }
    }
}
