//! EV-1 恒久対照: NuSMV の CTL は初期状態全体で全量詞化される（公式 FAQ #006/#007）。
//!
//! 旧提出の「NuSMV 2.7.0 は EF p を誤って false にする」という診断
//! （harness/run_setup_expectations.py:366-374, report.md:102,115）は
//! outputs/stage3-two-day-3bb550a-work-20261210T094740Z/group1/ev1-retraction.md
//! で撤回した。本テストはその撤回の事実基盤を恒久化する:
//! seed 未固定／true固定／false固定 の3対照で (EF p, AG !p) =
//! (false,false) / (true,false) / (false,true)。
//! NuSMV 2.7.0（Mac）と 2.6.0（Xeon、レビュー ctl-initial-state-check）で同一。
//! 旧一時再現物（sncache/t2.smv）は回収未成功。ここの模型は新規の独立再現であり、
//! 「旧原本を復元したもの」ではない。
//!
//! FAQ #007 の整合: 複数初期状態では EF p=false ∧ AG !p=false は矛盾ではない。
//! EF p は初期状態 seed=FALSE から反証され（p に到達できない初期状態），
//! AG !p は seed=TRUE → p=TRUE のトレースで反証される（到達できる初期状態）。

use super::*;
use std::io::Write;
use std::process::{Command, Stdio};

/// probe.py（sha256 a2e5c3fe5dbf310308bb9379ffa8250b7a97f2dcf8a50904d97ce75d5df48479）
/// と同じコマンド列（read_model; go; check_fsm; pick_state -v; check_ctlspec; quit）を
/// NuSMV -int に与え、(終了コード, 統合ログ) を返す。
fn run_ctl_control(f: &Fixture, name: &str, init: &str) -> (i32, String) {
    let model = f.put(
        &format!("{name}.smv"),
        &format!(
            "MODULE main\nFROZENVAR seed : boolean;\nVAR p : boolean;\n{init}ASSIGN\n init(p) := FALSE;\n next(p) := seed;\nCTLSPEC NAME q_0 := EF p\nCTLSPEC NAME q_1 := AG !p\n"
        ),
    );
    let commands = format!(
        "read_model -i {}\ngo\ncheck_fsm\npick_state -v\ncheck_ctlspec\nquit\n",
        model.display()
    );
    let mut child = Command::new("NuSMV")
        .arg("-int")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("NuSMV起動失敗");
    {
        let stdin = child.stdin.as_mut().unwrap();
        stdin.write_all(commands.as_bytes()).unwrap();
    }
    let out = child.wait_with_output().unwrap();
    (
        out.status.code().unwrap_or(-1),
        format!(
            "{}{}",
            String::from_utf8_lossy(&out.stdout),
            String::from_utf8_lossy(&out.stderr)
        ),
    )
}

/// `-- specification <expr>  is true|false` 行を返す（手動パース）。
/// 対話プロンプトが同行の先に入ることがある（`NuSMV > -- specification ...`）ので、
/// 行頭固定でなくマーカー位置で分割する（probe.py の findall と同じ意味）。
fn spec_answers(log: &str) -> Vec<(String, bool)> {
    log.lines()
        .filter_map(|line| line.split_once("-- specification ").map(|(_, rest)| rest))
        .filter_map(|rest| rest.rsplit_once(" is "))
        .filter_map(|(expr, ans)| match ans.trim() {
            "true" => Some((expr.trim().to_string(), true)),
            "false" => Some((expr.trim().to_string(), false)),
            _ => None,
        })
        .collect()
}

#[test]
fn ev1_ctl_initial_state_quantification_controls() {
    let f = Fixture::new();
    let cases = [
        // (name, seed INIT, EF p の期待値, AG !p の期待値)
        ("mixed-init", "", false, false),
        ("seed-true", "INIT seed = TRUE\n", true, false),
        ("seed-false", "INIT seed = FALSE\n", false, true),
    ];
    for (name, init, ef_expected, ag_not_expected) in cases {
        let (exit, log) = run_ctl_control(&f, name, init);
        assert_eq!(exit, 0, "{name}: NuSMV 終了コードが0でない");
        // 全域性（レビュー EV-1: 「遷移は全域」）。
        assert!(
            log.contains("The transition relation is total"),
            "{name}: 全域性が確認できない"
        );
        // 初期状態非空の正の証拠: pick_state の Simulation トレース。
        // 初期状態が空なら NuSMV は "The set of initial states is EMPTY" を出しトレースを作らない。
        assert!(
            log.contains("Trace Type: Simulation"),
            "{name}: pick_state のシミュレーショントレースが無い（初期状態非空の証拠）"
        );
        assert!(
            !log.contains("initial states set of the finite state machine is empty")
                && !log.contains("The set of initial states is EMPTY"),
            "{name}: 初期状態が空（vacuous な true を受け入れていないか）"
        );
        // 予定照会と回答の一対一。
        let answers = spec_answers(&log);
        assert_eq!(answers.len(), 2, "{name}: 回答数が2でない: {answers:?}");
        let ef = answers
            .iter()
            .find(|(e, _)| e == "EF p")
            .map(|(_, v)| *v)
            .unwrap_or_else(|| panic!("{name}: EF p の回答が無い"));
        let ag_not = answers
            .iter()
            .find(|(e, _)| e == "AG !p")
            .map(|(_, v)| *v)
            .unwrap_or_else(|| panic!("{name}: AG !p の回答が無い"));
        assert_eq!(ef, ef_expected, "{name}: EF p の回答");
        assert_eq!(ag_not, ag_not_expected, "{name}: AG !p の回答");
    }
}

#[test]
fn verification_checks_the_declared_queries_not_only_their_count() {
    // 同じ問合せ数を保ったまま，宣言の式や照会名だけを入れ替える．
    let mut wrong = Vec::new();
    for (first, second, expected) in [
        (
            "safe_p := AG !p",
            "safe_q := AG !q",
            "completed-within-finite-model",
        ),
        (
            "safe_q := AG !q",
            "safe_p := AG !p",
            "completed-within-finite-model",
        ),
        ("safe_p := AG !p", "safe_q := AG !p", "verification-failed"),
        ("safe_p := AG !q", "safe_q := AG !p", "verification-failed"),
    ] {
        let f = Fixture::new();
        let model = f.put("test.smv", &format!(
            "MODULE main\nVAR p : boolean; q : boolean;\nASSIGN\n  init(p) := FALSE;\n  init(q) := TRUE;\n  next(p) := p;\n  next(q) := q;\nCTLSPEC NAME {first};\nCTLSPEC NAME {second};\n"));
        f.put(
            "test.smv.map.json",
            r#"{"ir":{"diagnostics":[]},"properties":{"safe_p":"AG !p","safe_q":"AG !q"}}"#,
        );
        let r = verification::verify(&model, &f.root.join("check.log"), 40).unwrap();
        assert_eq!(r.exit_code, Some(0));
        assert_eq!(r.initial_states_nonempty, Some(true));
        assert_eq!(r.properties.len(), 2);
        if r.status != expected {
            wrong.push((first, second, r.status));
        }
    }
    assert!(wrong.is_empty(), "{wrong:?}");
}

#[test]
fn broken_sidecar_is_not_treated_as_an_unmapped_model() {
    let f = Fixture::new();
    let model = f.put(
        "standalone.smv",
        "MODULE main\nVAR p : boolean;\nASSIGN init(p) := FALSE; next(p) := p;\nCTLSPEC NAME safe_p := AG !p;\n",
    );
    let r = verification::verify(&model, &f.root.join("standalone.log"), 40).unwrap();
    assert_eq!(r.status, "completed-with-unknown-coverage");
    f.put("standalone.smv.map.json", "{");
    let err = verification::verify(&model, &f.root.join("broken.log"), 40).unwrap_err();
    assert!(err.contains("standalone.smv.map.json"));
    assert!(!f.root.join("broken.log").exists());
}
