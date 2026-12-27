//! CLIの入力検査とfile保存を担当する．変換規則はlibraryへ分離する．
//! compileはYAMLと条件からSMV/manifestを保存し，verifyは生成済みSMVから検証logを保存する．
// 条件判定と値の取出しを分けて読めるよう，入れ子のifを許す．
#![allow(clippy::collapsible_if)]
use std::{
    env,
    fs::{self, OpenOptions},
    io::Write,
    path::{Path, PathBuf},
    process::ExitCode,
};
use workflow_smv::{
    compiler, conditional,
    ir::{OpaqueFlow, PrPlacement, Restrictions, RunRestriction},
    parser, simulation, verification,
};
fn boolean(s: &str) -> Result<bool, String> {
    // 文字列falseを「空ではないのでtrue」と扱わず，指定されたBooleanとして厳密に読む．
    match s {
        "true" => Ok(true),
        "false" => Ok(false),
        _ => Err(format!("true/falseで指定してください: {s}")),
    }
}
fn save(path: &Path, bytes: &[u8]) -> Result<(), String> {
    // 出力先の親だけを作成する．既存の検証結果を削除する処理は行わない．
    if let Some(parent) = path.parent() {
        if !parent.as_os_str().is_empty() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
    }
    // create_newは既存fileもsymlinkも上書きせず，事前確認との時間差による上書きを防ぐ．
    let mut f = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)
        .map_err(|e| format!("{}: {e}", path.display()))?;
    f.write_all(bytes).map_err(|e| e.to_string())
}
fn main() -> ExitCode {
    // 入力不正や検証失敗は非0で終了し，正常終了と区別する．
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("エラー: {e}");
            ExitCode::FAILURE
        }
    }
}
/// 引数を変換用と検証用に分け，不正入力・I/O失敗を呼出し元へ返す．
fn run() -> Result<(), String> {
    // 実行ファイル名を除く引数を配列へ集め，compileとverifyの入口を選ぶ．
    let args: Vec<_> = env::args().skip(1).collect();
    if args.is_empty() || args[0] == "--help" {
        println!(
            "workflow-smv compile PRODUCER.yml [CONSUMER.yml ...] --output /out/model.smv\n  --assume-overwrite-delete （感度比較．上書き削除に成功する場合に限定．新規作成は保証しない）\n  --require-successful-ancestors （jobの暗黙の成功条件とsuccess()に間接の依存先も含める）\n  --split-artifact-overwrite （実験用．固定名の上書きの削除と作成を別遷移にする）\n  --disable-cancel-input （全jobへの外部取消し入力を0に固定）\n  --classify-receipts （boundaryで世代ごとに権限差あり・なしの復元と未復元を区別）\n  --exact-receipt-outcomes （boundaryで各進入点から可能な終了の組合せを検査．--classify-receiptsを含む）\n  --classify-completions （outcomesまたはboundaryで保存直後と以後の終端を区別）\n  --compare-initial-outcomes （同じ初期状態からの復元あり・なしをoutcomesで検査．boundaryと--classify-receiptsでは各世代の権限差あり・なしの復元を比較）\n  --require-artifact-selection （通常成功・認可済みの単一名取得で実在候補の選択を要求）\n  --trace-run-pair FROM:TO （別run間の具体メンバー配置を主照会にする．0始まり）\n  --trace-pr-placement any|contents-write|stages|objects|boundary|generations|outcomes （外部fork PR由来の配置．stagesは個別メンバー，objectsは保存物の4段階，boundaryはArtifact復元時のcontents書込み権限差，generationsはArtifactの世代別検査，outcomesは保存後の復元有無の分岐を追加．trace-run-pair必須）\n  --observe-member object_N:relative/path （未知領域の観測名，複数指定可）\n  --path-value VALUE （記号比較の有限値域，複数指定可）\n  --path-model producer|external （値の不明なパスを仮定付きで記号化）\n  --abstract-cache-dirs （ディレクトリ照会結果を未知の領域として仮定）\n  --matrix-domain FILE （不透明な生成stepの出力候補を仮定．複数の入力ではJSONにinput_index（ファイル順で0始まり）が必須）\n  --scenario conditions.json --run run0 --event pull_request --fork true\n  --activity opened --base-branch release --head-branch topic --default-branch main\n  --workflow-present true --runner-os Linux --repository-default-write false\n  --repository-visibility public|private|internal\n  --send-write-tokens false --operation-outcome true\n  --step-limit N （展開後のjobごとのstep数上限，既定64）\n  --no-job-limit （job数・静的matrix候補数の上限32を解除）\n  --export-transitions （可視化用の更新規則を別JSONへ出力）\n  --trace-write-scope contents|pull-requests|issues|packages|actions|checks|statuses （複数指定可）\n  --trace-checkout-inputs （checkoutのrefとメタデータ候補を観測）\n  --lineage-require-untrusted （trace-lineage の起点自体が未信頼のときだけ由来を追う）\n  --group-opaque-edges （per-edgeの依存を同じ寄与ごとにまとめる）\n  --match-cache-demands （取得できるCacheに限り未知の子の名前を逆引きする）\n  --branch-cache-kind （単独Cacheの受信名を通常ファイル仮説の下で観測する）\n  --branch-upload-kind （単一Artifactパスが通常ファイルである仮説をSMV上で分ける）\n  --lineage-destination PATH （lineage-receiptの配置先を対応表の絶対パスで限定）\n  --l2-site JOB:STEP （指定受信後の明示読取りを主判定にする．trace-lineage・lineage-receipt・trace-write-scope各1件が必要）\n  --lineage-receipt JOB:STEP （trace-lineageの起点から受信する地点を0始まりで1つ選択）\n  --trace-lineage object_N:relative/path （再保存後も指定したメンバーの由来を追う．単一Cacheファイルは object_N:.）\n  --trace-object-receipts （保存物単位の復元を記録）\n  --trace-member-receipts （取得地点ごとに名前のあるメンバーの復元を記録）\n  --trace-cache-sources （復元したCacheの選択番号を記録）\n  --share-cache-save-guards （Cache保存条件の重複をDEFINEで削減）\n  --constrain-cache-priority （最大epochを遷移制約で共有）\n  --compact-cache-priority （Cache候補の同順位内の最大epochを共有）\n  --share-cache-guards （Cache選択条件の重複をDEFINEで削減）\n  --trace-upload-presence （upload直前の非空性・未解決・実行を観測）\n  --assume-upload-input （名前解決済みuploadの入力が存在すると仮定．除外後の空集合は許す）\n  --assume-upload-present （より強い対照．除外後の非空性を仮定．両方式とも観測を含む）\n  --trace-artifact-origins （読取り候補の直接のArtifact由来を記録．trace-usesを含む）\n  --opaque-flow all|per-output|per-edge （未知処理の生成先へ伝える共有由来の範囲．trace-received-readsを含む）\n  --per-path-opaque-reads （未知処理の読取りを追跡パスごとに選択．trace-received-readsを含む）\n  --track-received-paths （復元候補の具体名も追跡する別モデル．trace-received-readsを含む）\n  --trace-cache-residuals （未列挙の一致物を含んだCacheの受信直後も観測）\n  --trace-receipt-windows （受信直後と途中のスキップを許した場合の読取り選択を観測）\n  --trace-received-reads （共有由来の明示読取りと未知処理の両分岐．trace-lineage併用で由来を限定）\n  --trace-opaque-reads （未知処理による共有由来の読取り／非読取りを観測．trace-usesを含む）\n  --no-opaque-reads （比較用．未知処理による読取りを禁止し，両分岐の観測を有効化）\n  --trace-uses （利用箇所ごとの性質と元YAML位置を追加）\n  --composite-sources FILE （SHA固定のComposite Action定義．ローカル参照は明示の作業領域仮定が必要）\n  --external-call-control-only （原本のない外部workflowを成否だけに限定し，安全性照会を無効化）\n  --workflow-source REF=PATH （外部再利用workflowの保存済み原本）\n  --saturation （restore点飽和モデル M_sat^(pt,(i)+) を生成．既定OFFで出力は現状と同一）\n  scenario JSONのcache_inventory/cache_inventory_completeで初期remote Cache在庫を供給する．網羅性は明示値のみ根拠にし，saturationとは併用不可
  scenario JSONのdenied_artifact_routeで1経路の受入れを禁止する主式を指定（trace-pr-placement outcomes専用）\n  scenario JSONのcache_keysでhashFiles/runner.osを含むCache keyの評価点（run・展開後job・step・input）を指定する．未指定でも変換器が模型の構造から解決できるものはderivedとして解決し，根拠が足りないものは未決定のまま残す\nworkflow-smv simulate /out/model.smv --log /out/simulation.log --steps 40 --timeout 30\nworkflow-smv verify model.smv --log path --ctl-decision NAME [--ctl-forward] [--ctl-static-domain] （初期点と全域性を確認後，指定したCTL式だけをCOIで検査．反例出力なし）\nworkflow-smv verify model.smv --log path [--dynamic-reordering] [--no-forward] [--job-order | --dependency-order] [--monolithic] [--property NAME ...] [--ag-only [--ag-pin-actor] | [--large-bdd-tables] [--answers-only]] （--answers-onlyは対応表を照合し初期点と全域性の確認を残して反例出力だけを省く．--large-bdd-tablesはBDDの表を拡大．--ag-onlyは選択した AG !状態名 に限定．--ag-pin-actor は反例で進行位置が1個だけ変化したとき，SAT補完の操作主体を固定．初期点・全域性と全式を検査．--propertyの反復指定で検査する式を限定．--no-forwardは事前の到達集合計算を省く）\nworkflow-smv verify model.smv --log [path] --safety-only bdd|sat|bdd-stages [--sat-bound N] （前2者は主式のみ，SAT上限は既定32，bdd-stagesは外部PRの4式．全域性の検査なし）\nworkflow-smv verify /out/model.smv --log /out/check.log --timeout 300\n  --condition run0.fork  （true/falseの両側を同じモデルで再検査）\n  --cache-policyはcompileでgithub-current-2026-11-14またはgithub-historical-2025を指定"
        );
        return Ok(());
    }
    if args[0] == "simulate" {
        let model = PathBuf::from(args.get(1).ok_or("SMVのpathが必要です")?);
        let (mut log, mut steps, mut timeout) = (None, 40, 30);
        let mut i = 2;
        while i < args.len() {
            let value = args.get(i + 1).ok_or("オプションの値が必要です")?;
            match args[i].as_str() {
                "--log" => log = Some(PathBuf::from(value)),
                "--steps" => steps = value.parse::<usize>().map_err(|_| "stepsが不正です")?,
                "--timeout" => timeout = value.parse::<u64>().map_err(|_| "timeoutが不正です")?,
                _ => return Err(format!("未知の引数: {}", args[i])),
            }
            i += 2;
        }
        let result = simulation::simulate(&model, &log.ok_or("--logが必要です")?, steps, timeout)?;
        println!(
            "{}",
            serde_json::to_string_pretty(&result).map_err(|e| e.to_string())?
        );
        if result.status != "completed-model-simulation" {
            return Err(result.status);
        }
        return Ok(());
    }
    if args[0] == "verify" {
        // verifyは生成済みSMVを入力とし，YAMLの解析をやり直さない．
        let model = PathBuf::from(args.get(1).ok_or("SMVのpathが必要です")?);
        let mut log = None;
        // NuSMVの既定上限は300秒とし，--timeoutで秒数を指定できるようにする．
        let mut timeout = 300;
        let mut condition = None;
        let mut safety = None;
        let mut decision = None;
        let mut ctl_forward = false;
        let mut ctl_static_domain = false;
        let mut sat_bound = None;
        let mut dynamic = false;
        let mut no_forward = false;
        let mut layout = verification::BddEncoding::default();
        let mut names = Vec::new();
        let mut search = verification::Search::Standard;
        let mut answers_only = false;
        let mut pin_actor = false;
        let mut i = 2;
        // オプション名と次の値を1組ずつ読み，値が欠けていればエラーを返す．
        while i < args.len() {
            if matches!(args[i].as_str(), "--ag-only" | "--large-bdd-tables") {
                if search != verification::Search::Standard {
                    return Err(
                        "--ag-only と --large-bdd-tables はいずれか一度だけ指定できます".into(),
                    );
                }
                search = if args[i] == "--ag-only" {
                    verification::Search::AgOnly
                } else {
                    verification::Search::LargeTables
                };
                i += 1;
                continue;
            }
            if args[i] == "--ag-pin-actor" {
                if pin_actor {
                    return Err("--ag-pin-actor の指定が重複しています".into());
                }
                pin_actor = true;
                i += 1;
                continue;
            }
            if args[i] == "--answers-only" {
                if answers_only {
                    return Err("--answers-only の指定が重複しています".into());
                }
                answers_only = true;
                i += 1;
                continue;
            }
            if args[i] == "--ctl-static-domain" {
                if ctl_static_domain {
                    return Err("--ctl-static-domainの指定が重複しています".into());
                }
                ctl_static_domain = true;
                i += 1;
                continue;
            }
            if args[i] == "--ctl-forward" {
                if ctl_forward {
                    return Err("--ctl-forwardの指定が重複しています".into());
                }
                ctl_forward = true;
                i += 1;
                continue;
            }
            if matches!(args[i].as_str(), "--job-order" | "--dependency-order") {
                if layout.order != verification::BddOrder::Solver {
                    return Err(
                        "--job-order と --dependency-order はいずれか一度だけ指定できます".into(),
                    );
                }
                layout.order = if args[i] == "--job-order" {
                    verification::BddOrder::Job
                } else {
                    verification::BddOrder::Dependency
                };
                i += 1;
                continue;
            }
            if args[i] == "--monolithic" {
                if layout.monolithic {
                    return Err("--monolithicの指定が重複しています".into());
                }
                layout.monolithic = true;
                i += 1;
                continue;
            }
            if args[i] == "--no-forward" {
                if no_forward {
                    return Err("--no-forwardの指定が重複しています".into());
                }
                no_forward = true;
                i += 1;
                continue;
            }
            if args[i] == "--dynamic-reordering" && !dynamic {
                dynamic = true;
                i += 1;
                continue;
            }
            let value = args.get(i + 1).ok_or("オプションの値が必要です")?;
            match args[i].as_str() {
                "--log" => log = Some(PathBuf::from(value)),
                // 条件の完全名を受け，通常検証の代わりにtrue/falseの両側検査へ進める．
                "--condition" => condition = Some(value.clone()),
                "--property" => names.push(value.clone()),
                "--ctl-decision" if decision.is_none() => decision = Some(value.clone()),
                "--safety-only" if safety.is_none() => safety = Some(value.clone()),
                "--sat-bound" if sat_bound.is_none() => {
                    sat_bound = Some(value.parse::<u32>().map_err(|_| "--sat-bound が不正です")?);
                }
                "--timeout" => {
                    timeout = value
                        .parse::<u64>()
                        .map_err(|_| "timeoutは秒数を指定してください")?
                }
                _ => return Err(format!("未知の引数: {}", args[i])),
            }
            i += 2;
        }
        if timeout == 0 {
            return Err("timeoutは1秒以上にしてください".into());
        }
        let log = log.ok_or("--logが必要です")?;
        if sat_bound.is_some() && safety.as_deref() != Some("sat") {
            return Err("--sat-bound は --safety-only sat 専用です".into());
        }
        if ctl_forward && decision.is_none() {
            return Err("--ctl-forward は --ctl-decision 専用です".into());
        }
        if ctl_static_domain && decision.is_none() {
            return Err("--ctl-static-domain は --ctl-decision 専用です".into());
        }
        if answers_only {
            if condition.is_some()
                || safety.is_some()
                || decision.is_some()
                || search == verification::Search::AgOnly
            {
                return Err("--answers-only は通常CTL検査専用です".into());
            }
            search = verification::Search::AnswersOnly {
                large_tables: search == verification::Search::LargeTables,
            };
        }
        if search == verification::Search::LargeTables
            && (condition.is_some() || safety.is_some() || decision.is_some())
        {
            return Err("--large-bdd-tables は通常検査専用です".into());
        }
        if search == verification::Search::AgOnly && names.is_empty() {
            return Err("--ag-only には --property が必要です".into());
        }
        if pin_actor {
            if search != verification::Search::AgOnly {
                return Err("--ag-pin-actor は --ag-only 専用です".into());
            }
            search = verification::Search::AgWithPinnedActor;
        }
        if !names.is_empty() && (decision.is_some() || condition.is_some() || safety.is_some()) {
            return Err("--property は通常検査専用です".into());
        }
        if (layout.order != verification::BddOrder::Solver || layout.monolithic)
            && (decision.is_some() || condition.is_some() || safety.is_some())
        {
            return Err(
                "--job-order，--dependency-order と --monolithic は通常検査専用です".into(),
            );
        }
        if let Some(name) = decision {
            if condition.is_some() || safety.is_some() || dynamic || no_forward {
                return Err("--ctl-decisionは検査方式の他の指定と併用できません".into());
            }
            let report = verification::decision::verify_with_options(
                &model,
                &log,
                timeout,
                &name,
                verification::decision::Options {
                    ctl_forward,
                    ctl_static_domain,
                },
            )?;
            println!(
                "{}",
                serde_json::to_string_pretty(&report).map_err(|e| e.to_string())?
            );
            if !report.status.starts_with("completed-") {
                return Err(report.status);
            }
            return Ok(());
        }
        if no_forward && (safety.is_some() || condition.is_some()) {
            return Err("--no-forward は通常検査のみで使用できます".into());
        }
        if dynamic && (safety.is_some() || condition.is_some()) {
            return Err("--dynamic-reordering は通常検査のみで使用できます".into());
        }
        if let Some(mode) = safety {
            if condition.is_some() {
                return Err("--safety-only と --condition は併用できません".into());
            }
            let report =
                verification::safety::verify_with_bound(&model, &log, timeout, &mode, sat_bound)?;
            println!(
                "{}",
                serde_json::to_string_pretty(&report).map_err(|e| e.to_string())?
            );
            if report["status"] != "completed-safety-only" {
                return Err(report["status"].to_string());
            }
            return Ok(());
        }
        if let Some(condition) = condition {
            let report = conditional::verify_condition(&model, &log, timeout, &condition)?;
            println!(
                "{}",
                serde_json::to_string_pretty(&report).map_err(|e| e.to_string())?
            );
            if report
                .checks
                .iter()
                .any(|c| !c.result.status.starts_with("completed-"))
            {
                return Err("条件別の検査が未完了または初期集合が空です".into());
            }
            return Ok(());
        }
        let result = verification::verify_with_encoding(
            &model,
            &log,
            timeout,
            verification::CtlOptions {
                dynamic,
                no_forward,
            },
            layout,
            &names,
            search,
        )?;
        println!(
            "{}",
            serde_json::to_string_pretty(&result).map_err(|e| e.to_string())?
        );
        if !result.status.starts_with("completed-") {
            return Err(result.status);
        }
        return Ok(());
    }
    if args[0] != "compile" {
        return Err("compileまたはverifyを指定してください".into());
    }
    let (mut inputs, mut output, mut scenario) = (vec![], None, None);
    // run指定がなければ最初の入力run0を制約する．他runの条件を暗黙に一緒に固定しない．
    let mut cli = RunRestriction {
        run: "run0".into(),
        ..Default::default()
    };
    let mut restrictions = Restrictions::default();
    let mut job_limit = Some(workflow_smv::ir::DEFAULT_JOB_LIMIT);
    let mut composites = None;
    let mut path_model = None;
    let mut abstract_cache_dirs = false;
    let mut matrix_domain = None;
    let mut control_only = false;
    let mut workflow_sources = std::collections::BTreeMap::new();
    let mut cli_used = false;
    let mut export_transitions = false;
    let mut i = 1;
    while i < args.len() {
        // オプションでない引数はYAMLの入力pathとして順番を保持する．
        if !args[i].starts_with('-') {
            inputs.push(PathBuf::from(&args[i]));
            i += 1;
            continue;
        }
        // 同じフラグの再指定は従来どおり冪等．値付きオプションは下の分岐で扱う．
        let switch = match args[i].as_str() {
            "--external-call-control-only" => Some(&mut control_only),
            "--saturation" => Some(&mut restrictions.saturation),
            "--trace-checkout-inputs" => Some(&mut restrictions.trace_checkout_inputs),
            "--require-successful-ancestors" => {
                Some(&mut restrictions.require_successful_ancestors)
            }
            "--split-artifact-overwrite" => Some(&mut restrictions.split_artifact_overwrite),
            "--assume-overwrite-delete" => Some(&mut restrictions.assume_overwrite_delete),
            "--disable-cancel-input" => Some(&mut restrictions.disable_cancel_input),
            "--require-artifact-selection" => Some(&mut restrictions.require_artifact_selection),
            "--compare-initial-outcomes" => Some(&mut restrictions.compare_initial_outcomes),
            "--classify-receipts" => Some(&mut restrictions.classify_receipts),
            "--exact-receipt-outcomes" => Some(&mut restrictions.exact_receipt_outcomes),
            "--classify-completions" => Some(&mut restrictions.classify_completions),
            "--trace-object-receipts" => Some(&mut restrictions.trace_object_receipts),
            "--trace-member-receipts" => Some(&mut restrictions.trace_member_receipts),
            "--trace-cache-sources" => Some(&mut restrictions.trace_cache_sources),
            "--share-cache-save-guards" => Some(&mut restrictions.share_cache_save_guards),
            "--constrain-cache-priority" => Some(&mut restrictions.constrain_cache_priority),
            "--compact-cache-priority" => Some(&mut restrictions.compact_cache_priority),
            "--share-cache-guards" => Some(&mut restrictions.share_cache_guards),
            "--group-opaque-edges" => Some(&mut restrictions.group_opaque_edges),
            "--match-cache-demands" => Some(&mut restrictions.match_cache_demands),
            "--branch-cache-kind" => Some(&mut restrictions.branch_cache_kind),
            "--branch-upload-kind" => Some(&mut restrictions.branch_upload_kind),
            "--assume-upload-input" => Some(&mut restrictions.assume_upload_input),
            "--assume-upload-present" => Some(&mut restrictions.assume_upload_present),
            "--trace-upload-presence" => Some(&mut restrictions.trace_upload_presence),
            "--trace-artifact-origins" => Some(&mut restrictions.trace_artifact_origins),
            "--lineage-require-untrusted" => Some(&mut restrictions.lineage_require_untrusted),
            "--per-path-opaque-reads" => Some(&mut restrictions.per_path_opaque_reads),
            "--track-received-paths" => Some(&mut restrictions.track_received_paths),
            "--trace-cache-residuals" => Some(&mut restrictions.trace_cache_residuals),
            "--trace-receipt-windows" => Some(&mut restrictions.trace_receipt_windows),
            "--trace-received-reads" => Some(&mut restrictions.trace_received_reads),
            "--trace-opaque-reads" => Some(&mut restrictions.trace_opaque_reads),
            "--no-opaque-reads" => Some(&mut restrictions.no_opaque_reads),
            "--trace-uses" => Some(&mut restrictions.trace_uses),
            "--abstract-cache-dirs" => Some(&mut abstract_cache_dirs),
            "--export-transitions" => Some(&mut export_transitions),
            "--no-job-limit" => {
                job_limit = None;
                i += 1;
                continue;
            }
            _ => None,
        };
        if let Some(flag) = switch {
            *flag = true;
            i += 1;
            continue;
        }
        let value = args.get(i + 1).ok_or("オプションの値が必要です")?;
        match args[i].as_str() {
            "--step-limit" if restrictions.step_limit.is_none() => {
                restrictions.step_limit = Some(
                    value
                        .parse()
                        .map_err(|_| "--step-limit は正の整数を指定してください")?,
                );
            }
            "--observe-member" => restrictions.observe_members.push(value.clone()),
            "--path-value" => {
                restrictions.path_values.insert(value.clone());
            }
            "--path-model" => {
                if path_model.is_some() {
                    return Err("--path-model が重複しています".into());
                }
                path_model = Some(match value.as_str() {
                    "producer" => parser::PathModel::Producer,
                    "external" => parser::PathModel::External,
                    _ => return Err("--path-model はproducerまたはexternal".into()),
                });
            }
            "--matrix-domain" => {
                if matrix_domain.replace(PathBuf::from(value)).is_some() {
                    return Err("--matrix-domain が重複しています".into());
                }
            }
            "--composite-sources" => {
                if composites.replace(PathBuf::from(value)).is_some() {
                    return Err("--composite-sources が重複しています".into());
                }
            }
            "--workflow-source" => {
                let (reference, path) = value
                    .split_once('=')
                    .ok_or("--workflow-source REF=PATHが必要です")?;
                if workflow_sources
                    .insert(reference.to_string(), PathBuf::from(path))
                    .is_some()
                {
                    return Err("workflow-sourceの参照が重複しています".into());
                }
            }
            "--output" => output = Some(PathBuf::from(value)),
            // 部分条件JSONのpathを受け取る．この時点ではSMVを書き換えない．
            "--scenario" => scenario = Some(PathBuf::from(value)),
            "--opaque-flow" => {
                if restrictions.opaque_flow.is_some() {
                    return Err("--opaque-flow が重複しています".into());
                }
                restrictions.opaque_flow = Some(match value.as_str() {
                    "all" => OpaqueFlow::All,
                    "per-output" => OpaqueFlow::PerOutput,
                    "per-edge" => OpaqueFlow::PerEdge,
                    _ => {
                        return Err(
                            "--opaque-flow は all, per-output, per-edge のいずれかです".into()
                        );
                    }
                });
            }
            "--trace-pr-placement" => {
                if restrictions.trace_pr_placement.is_some() {
                    return Err("trace-pr-placementの指定が重複しています".into());
                }
                restrictions.trace_pr_placement = Some(match value.as_str() {
                    "any" => PrPlacement::Any,
                    "contents-write" => PrPlacement::ContentsWrite,
                    "stages" => PrPlacement::Stages,
                    "objects" => PrPlacement::Objects,
                    "boundary" => PrPlacement::Boundary,
                    "generations" => PrPlacement::Generations,
                    "outcomes" => PrPlacement::Outcomes,
                    _ => {
                        return Err(
                            "--trace-pr-placement は any, contents-write, stages, objects, boundary, generations, outcomes のいずれかです"
                                .into(),
                        );
                    }
                });
            }
            "--trace-lineage" => {
                if restrictions.trace_lineage.replace(value.clone()).is_some() {
                    return Err("trace-lineageは1回の変換につき1件です".into());
                }
            }
            "--lineage-destination" => {
                if restrictions
                    .lineage_destination
                    .replace(value.clone())
                    .is_some()
                {
                    return Err("lineage-destinationの指定が重複しています".into());
                }
            }
            "--trace-run-pair" | "--lineage-receipt" | "--l2-site" => {
                let flag = args[i].as_str();
                let format = if flag == "--trace-run-pair" {
                    "FROM:TO"
                } else {
                    "JOB:STEP"
                };
                let message = || format!("{flag} は {format}（0始まりの番号）で指定してください");
                let (j, s) = value.split_once(':').ok_or_else(message)?;
                let indices = [
                    j.parse().map_err(|_| message())?,
                    s.parse().map_err(|_| message())?,
                ];
                let slot = match flag {
                    "--trace-run-pair" => &mut restrictions.trace_run_pair,
                    "--l2-site" => &mut restrictions.l2_site,
                    _ => &mut restrictions.lineage_receipt,
                };
                if slot.replace(indices).is_some() {
                    return Err(format!("{flag}の指定が重複しています"));
                }
            }
            "--trace-write-scope" => restrictions.trace_write_scopes.push(value.clone()),
            "--run" => cli.run = value.clone(),
            // --runで選んだrunの宣言event候補を制約する．
            "--event" => {
                cli.event = Some(value.clone());
                cli_used = true
            }
            // eventに対応するactivity候補を，指定値へ制限する．
            "--activity" => {
                cli.activity = Some(value.clone());
                cli_used = true
            }
            // true/falseを厳密に読み，forkとeventの整合性はcompilerで検査する．
            "--fork" => {
                cli.fork = Some(boolean(value)?);
                cli_used = true
            }
            // PR baseまたはrunのbranch条件を制約する．全runを同じbranchにする指定ではない．
            "--base-branch" => {
                cli.base_branch = Some(value.clone());
                cli_used = true
            }
            // PR headとworkflow_runの上流branchの候補を制約する．
            "--head-branch" => {
                cli.head_branch = Some(value.clone());
                cli_used = true
            }
            // repositoryで共有するdefault branchを制約する．他runの指定と矛盾すれば拒否する．
            "--default-branch" => {
                cli.default_branch = Some(value.clone());
                cli_used = true
            }
            // 後続workflowがdefault branch上に存在するかを制約する．
            "--workflow-present" => {
                cli.workflow_present = Some(boolean(value)?);
                cli_used = true
            }
            "--runner-os" => {
                cli.runner_os = Some(value.clone());
                cli_used = true
            }
            // YAMLのpermissionsが未指定の場合に参照する，共有のrepository既定値を制約する．
            "--repository-default-write" => {
                restrictions.repository_default_write = Some(boolean(value)?)
            }
            "--repository-visibility" => restrictions.repository_visibility = Some(value.clone()),
            // fork PRへのwrite token提供設定を制約する．
            "--send-write-tokens" => restrictions.send_write_tokens = Some(boolean(value)?),
            "--operation-outcome" => restrictions.operation_outcome = Some(boolean(value)?),
            // 履歴版のCache規則か現行mode規則かを選び，異なる時期の仮定を混ぜない．
            "--cache-policy" => restrictions.cache_policy = Some(value.clone()),
            // setup Action の restore API 失敗事象を立てるかどうか（既定 off＝模型 bytes 不変）。
            "--setup-restore-failure" => restrictions.setup_restore_failure = boolean(value)?,
            "--observe-restore-placement" => {
                restrictions.observe_restore_placement = boolean(value)?;
            }
            "--setup-post-save-failure" => {
                restrictions.setup_post_save_failure = boolean(value)?;
            }
            _ => return Err(format!("未知の引数: {}", args[i])),
        }
        i += 2;
    }
    if let Some(path) = scenario {
        // scenarioの未知キーはdeny_unknown_fieldsで拒否し，誤字を無視した解析を避ける．
        let loaded: Restrictions =
            serde_json::from_str(&fs::read_to_string(&path).map_err(|e| e.to_string())?)
                .map_err(|e| format!("scenario: {e}"))?;
        // JSONとCLIの競合は，暗黙の優先順位で上書きせず入力エラーにする．
        if (loaded.repository_default_write.is_some()
            && restrictions.repository_default_write.is_some())
            || (loaded.repository_visibility.is_some()
                && restrictions.repository_visibility.is_some())
            || (loaded.send_write_tokens.is_some() && restrictions.send_write_tokens.is_some())
            || (loaded.operation_outcome.is_some() && restrictions.operation_outcome.is_some())
        {
            return Err("JSONとCLIのrepository/成否条件が重複しています".into());
        }
        if loaded.cache_policy.is_some() && restrictions.cache_policy.is_some() {
            return Err("JSONとCLIのcache_policyが重複しています".into());
        }
        restrictions.cache_policy = restrictions.cache_policy.or(loaded.cache_policy);
        restrictions.repository_default_write = restrictions
            .repository_default_write
            .or(loaded.repository_default_write);
        restrictions.repository_visibility = restrictions
            .repository_visibility
            .or(loaded.repository_visibility);
        restrictions.send_write_tokens =
            restrictions.send_write_tokens.or(loaded.send_write_tokens);
        restrictions.operation_outcome =
            restrictions.operation_outcome.or(loaded.operation_outcome);
        restrictions.branch_upload_kind |= loaded.branch_upload_kind;
        restrictions.branch_cache_kind |= loaded.branch_cache_kind;
        restrictions.match_cache_demands |= loaded.match_cache_demands;
        restrictions.upload_file_roots = loaded.upload_file_roots;
        restrictions.assume_upload_present |= loaded.assume_upload_present;
        restrictions.assume_upload_input |= loaded.assume_upload_input;
        restrictions.assume_upload_input_at = loaded.assume_upload_input_at;
        restrictions.trace_upload_presence |= loaded.trace_upload_presence;
        if loaded.opaque_flow.is_some() && restrictions.opaque_flow.is_some() {
            return Err("JSONとCLIのopaque_flowが重複しています".into());
        }
        restrictions.opaque_flow = restrictions.opaque_flow.or(loaded.opaque_flow);
        restrictions.group_opaque_edges |= loaded.group_opaque_edges;
        restrictions.per_path_opaque_reads |= loaded.per_path_opaque_reads;
        restrictions.track_received_paths |= loaded.track_received_paths;
        restrictions.trace_cache_residuals |= loaded.trace_cache_residuals;
        restrictions.trace_receipt_windows |= loaded.trace_receipt_windows;
        restrictions.trace_received_reads |= loaded.trace_received_reads;
        restrictions.trace_opaque_reads |= loaded.trace_opaque_reads;
        restrictions.no_opaque_reads |= loaded.no_opaque_reads;
        restrictions.trace_uses |= loaded.trace_uses;
        restrictions.trace_artifact_origins |= loaded.trace_artifact_origins;
        restrictions.trace_cache_sources |= loaded.trace_cache_sources;
        restrictions.trace_member_receipts |= loaded.trace_member_receipts;
        restrictions.observe_members.extend(loaded.observe_members);
        if !restrictions.path_values.is_empty() && !loaded.path_values.is_empty() {
            return Err("path-valueの指定が重複しています".into());
        }
        restrictions.path_values.extend(loaded.path_values);
        restrictions.trace_object_receipts |= loaded.trace_object_receipts;
        restrictions.require_artifact_selection |= loaded.require_artifact_selection;
        restrictions.compare_initial_outcomes |= loaded.compare_initial_outcomes;
        restrictions.classify_completions |= loaded.classify_completions;
        restrictions.classify_receipts |= loaded.classify_receipts;
        restrictions.exact_receipt_outcomes |= loaded.exact_receipt_outcomes;
        restrictions.disable_cancel_input |= loaded.disable_cancel_input;
        restrictions.denied_artifact_route = loaded.denied_artifact_route;
        restrictions.require_successful_ancestors |= loaded.require_successful_ancestors;
        restrictions.split_artifact_overwrite |= loaded.split_artifact_overwrite;
        restrictions.assume_overwrite_delete |= loaded.assume_overwrite_delete;
        if loaded.trace_run_pair.is_some() && restrictions.trace_run_pair.is_some() {
            return Err("trace-run-pairの指定が重複しています".into());
        }
        restrictions.trace_run_pair = restrictions.trace_run_pair.or(loaded.trace_run_pair);
        if loaded.trace_pr_placement.is_some() && restrictions.trace_pr_placement.is_some() {
            return Err("trace-pr-placementの指定が重複しています".into());
        }
        restrictions.trace_pr_placement = restrictions
            .trace_pr_placement
            .or(loaded.trace_pr_placement);
        if loaded.trace_lineage.is_some() && restrictions.trace_lineage.is_some() {
            return Err("trace-lineageの指定が重複しています".into());
        }
        restrictions.trace_lineage = restrictions.trace_lineage.or(loaded.trace_lineage);
        if loaded.lineage_receipt.is_some() && restrictions.lineage_receipt.is_some() {
            return Err("lineage-receiptの指定が重複しています".into());
        }
        restrictions.lineage_receipt = restrictions.lineage_receipt.or(loaded.lineage_receipt);
        if loaded.lineage_destination.is_some() && restrictions.lineage_destination.is_some() {
            return Err("lineage-destinationの指定が重複しています".into());
        }
        restrictions.lineage_destination = restrictions
            .lineage_destination
            .or(loaded.lineage_destination);
        if loaded.l2_site.is_some() && restrictions.l2_site.is_some() {
            return Err("l2-siteの指定が重複しています".into());
        }
        restrictions.l2_site = restrictions.l2_site.or(loaded.l2_site);
        restrictions.lineage_require_untrusted |= loaded.lineage_require_untrusted;
        restrictions.trace_checkout_inputs |= loaded.trace_checkout_inputs;
        restrictions
            .trace_write_scopes
            .extend(loaded.trace_write_scopes);
        restrictions.share_cache_guards |= loaded.share_cache_guards;
        restrictions.compact_cache_priority |= loaded.compact_cache_priority;
        restrictions.constrain_cache_priority |= loaded.constrain_cache_priority;
        restrictions.share_cache_save_guards |= loaded.share_cache_save_guards;
        restrictions.setup_restore_failure |= loaded.setup_restore_failure;
        restrictions.setup_post_save_failure |= loaded.setup_post_save_failure;
        restrictions.observe_restore_placement |= loaded.observe_restore_placement;
        restrictions.assume_pr_merge_checkout = loaded.assume_pr_merge_checkout;
        restrictions.artifact_assumptions = loaded.artifact_assumptions;
        restrictions.files = loaded.files;
        // scenario 入力だけで供給する初期 remote Cache 在庫。フィールド毎コピーを忘れると黙って
        // 無視されるため、files と同じ列で明示的に移す。
        restrictions.cache_inventory = loaded.cache_inventory;
        restrictions.cache_inventory_complete |= loaded.cache_inventory_complete;
        // hashFiles/runner.os を含む key の評価点指定も、files と同じ列で明示的に移す。
        restrictions.cache_keys = loaded.cache_keys;
        restrictions.github_repository = loaded.github_repository;
        restrictions.runs = loaded.runs;
        restrictions.setup_cache_bindings = loaded.setup_cache_bindings;
    }
    // 実際にrun条件が指定された場合だけ追加し，空のrun指定でJSON条件を上書きしない．
    if cli_used {
        restrictions.runs.push(cli);
    }
    let output = output.ok_or("--outputが必要です")?;
    // SMVの隣に同名.map.jsonを置き，検証時に条件・診断・元YAMLの対応を読めるようにする．
    let map = PathBuf::from(format!("{}.map.json", output.display()));
    let transitions = PathBuf::from(format!("{}.transitions.json", output.display()));
    let mut destinations = vec![&output, &map];
    if export_transitions {
        destinations.push(&transitions);
    }
    for p in destinations {
        if fs::symlink_metadata(p).is_ok() {
            return Err(format!("出力先が既に存在します: {}", p.display()));
        }
    }
    // YAML読込みとIR→SMV変換を共通libraryへ委ね，CLI内へ変換規則を重複実装しない．
    let model = parser::parse_with_upload_roots(
        &inputs,
        job_limit,
        &workflow_sources,
        composites.as_deref(),
        control_only,
        matrix_domain.as_deref(),
        parser::PathOptions {
            abstract_cache_dirs,
            path_model,
        },
        &restrictions.upload_file_roots,
    )?;
    let compiled = if export_transitions {
        compiler::compile_with_transitions(model, restrictions, job_limit)?
    } else {
        compiler::compile_with_job_limit(model, restrictions, job_limit)?
    };
    let manifest = serde_json::to_vec_pretty(&compiled.manifest).map_err(|e| e.to_string())?;
    // 両方の生成が成功した後に新規保存し，I/O失敗も?で正常終了へ紛れ込ませない．
    save(&map, &manifest)?;
    save(&output, compiled.smv.as_bytes())?;
    if let Some(rules) = &compiled.transitions {
        save(
            &transitions,
            &serde_json::to_vec_pretty(rules).map_err(|e| e.to_string())?,
        )?;
    }
    println!(
        "SMV: {}\nIR・条件・診断: {}\n主判定: {}\n範囲: {}",
        output.display(),
        map.display(),
        compiled.manifest.primary_property,
        compiled.manifest.verdict
    );
    Ok(())
}
