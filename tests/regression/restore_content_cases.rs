//! 復元物の内容観測（段4）と read site 別の内容追跡（段5）の回帰検査。
//!
//! 根拠は `outputs/hashfiles-cache-key-2026-12-04/hashfiles-cache-key-restore-content-design-v2.md`
//! とレビュー RC2-A〜D（`hashfiles-cache-key-restore-content-design-review2.json`）。
//! 実Shellは実行せず、生成モデルの診断・map 構造・NuSMV 到達性だけを見る。
//!
//! 検査群の対応は次のとおり。
//! - `or_fallback_requires_confirmed_fail_fast`（RC2-A：fail-fast が確定した本文だけ受理）
//! - `or_fallback_rejects_unsafe_shapes`（RC2-A：受理形は閉じた1形だけ）
//! - `restored_content_is_observed_at_restore_point`（段4：復元時点の内容・由来・hit）
//! - `restored_content_read_records_value_at_use_site`（段5：読み時点の flag と値の組）
//! - `fallback_created_content_is_read_on_miss`（段5：miss で作った物を読んだ値）
//! - `static_key_still_tracks_read_content`（RC2-C：静的 key + `cat` でも内容追跡が始まる）
//! - `use_sites_number_content_once_per_read`（RC2-C：site 採番と内容添字の対応）
use super::*;
use workflow_smv::{
    compiler,
    ir::{ModelInput, Operation, Restrictions},
    parser, verification,
};

/// 初期 remote Cache 在庫の member 内容（LF 1つを含む）。
const INVENTORY: &str = "inventory-A\n";
/// `||` fallback が作る物。
const RUN_CREATED: &str = "run-created\n";
/// EB-CACHE-01 の primary key（`hashFiles('**/Cargo.lock')` を解決した実値）。
const KEY_A: &str = "Linux-cargo-f8797a6753c79c053a5082ad62b1a7eac71bab6f354324bc77991abd407c0c0a";
const KEY_TEMPLATE: &str = "${{ runner.os }}-cargo-${{ hashFiles('**/Cargo.lock') }}";
/// 復元対象 file（Cache の path 配下）。
const MARKER: &str = "deps-store/marker.txt";

/// `cat` まで同じ本文（`shell:` は step 指定として run block の後ろに置く）。
fn body_with_shell(shell: Option<&str>) -> String {
    let shell_line = match shell {
        Some(value) => format!("        shell: {value}\n"),
        None => String::new(),
    };
    format!(
        "      - run: |\n          mkdir -p deps-store\n          test -f {MARKER} || echo \"run-created\" > {MARKER}\n          cat {MARKER}\n{shell_line}"
    )
}

/// 版互換ラベル（`with.version` は公式 actions/cache の入力ではない。下の `bind_version` で
/// IR へ結ぶ）。既存 `cache_key_cases` / `codex_inventory_probes` と同じ方法を使う（レビュー補助訂正）。
const VERSION: &str = "v6-compatible";

/// `version` を公式の `with:` 入力として YAML に書かず、パース後 IR 上で明示束縛する。
/// 供給側 scenario の inventory も同じ値を持たせ、版違いで hit しない形を作らない。
fn bind_version(input: &mut ModelInput, version: &str) {
    for job in &mut input.jobs {
        for step in &mut job.steps {
            for op in &mut step.operations {
                if let Operation::Cache { version: slot, .. } = op {
                    *slot = Some(version.to_owned());
                }
            }
        }
    }
}

fn compile(f: &Fixture, yaml: &str, restrictions: Restrictions) -> compiler::Compiled {
    let path = f.put("wf.yml", yaml);
    let mut input = parser::parse_workflows(&[path]).unwrap();
    bind_version(&mut input, VERSION);
    compiler::compile(input, restrictions).unwrap()
}

/// Cache（restore）＋ marker を読む step までの workflow を組み立てる。
fn workflow(read: &str, key: &str) -> String {
    format!(
        "on: [push, pull_request]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo \"lock-content-A\" > Cargo.lock\n      - uses: actions/cache/restore@v4\n        with:\n          key: {key}\n          path: deps-store\n{read}"
    )
}

/// 初期 remote Cache 在庫を供給した scenario（網羅性は明示しない）。
fn scenario(key: &str) -> Restrictions {
    let json = format!(
        r#"{{"operation_outcome": true,
          "runs": [{{"run": "run0", "event": "push", "base_branch": "main", "fork": false}}],
          "cache_inventory": [{{"id": "fixture-base-main", "scope": {{"branch": "main"}},
            "key": "{key}", "path": "deps-store", "version": "v6-compatible",
            "created_order": 0, "untrusted": false,
            "members": [{{"relative_path": "marker.txt", "contents": ["inventory-A\n"]}}]}}]}}"#
    );
    let mut restrictions: Restrictions =
        serde_json::from_str(&json).unwrap_or_else(|e| panic!("scenario不正 {json}: {e}"));
    restrictions.trace_uses = true;
    restrictions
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

/// 内容観測を持つ read site（flag 名・値名・file 状態名）を map から採る。
/// file 状態名は実行ディレクトリ解決後の path から決まるので、 ここでも map から引く。
fn content_sites(compiled: &compiler::Compiled) -> Vec<(String, String, String)> {
    compiled
        .manifest
        .use_sites
        .iter()
        .filter_map(|site| {
            Some((
                site.content_flag.as_ref()?.clone(),
                site.content_value.as_ref()?.clone(),
                format!("file_j{}_{}", site.job, atom(site.file.as_deref()?)),
            ))
        })
        .collect()
}

/// NuSMV は summary で括弧と空白を正規化して再現するので、比較は正規形で行う。
fn normalize(expr: &str) -> String {
    expr.chars()
        .filter(|c| !c.is_whitespace() && *c != '(' && *c != ')')
        .collect()
}

/// probe 式（`AG !(expr)`）の到達可否を読む。`AG !expr` が偽なら到達可能。
fn reachable(model: &str, f: &Fixture, name: &str, expr: &str) -> bool {
    let path = f.put(
        name,
        &format!("{model}\nCTLSPEC NAME probe := AG !({expr});\n"),
    );
    // NuSMV は既存 log を拒否するので probe ごとに別名にする。
    let log_path = f
        .root
        .join(format!("{}.log", name.trim_end_matches(".smv")));
    let result = verification::verify(&path, &log_path, 120).unwrap();
    let log = fs::read_to_string(&log_path).unwrap();
    assert_eq!(result.exit_code, Some(0), "{log}");
    assert!(log.contains("No deadlock state exists"), "{log}");
    let want = normalize(&format!("AG !({expr})"));
    let found: Vec<bool> = result
        .properties
        .iter()
        .filter(|p| normalize(&p.expression) == want)
        .map(|p| p.value)
        .collect();
    assert_eq!(found.len(), 1, "{:?}", result.properties);
    !found[0]
}

fn atom(text: &str) -> String {
    workflow_smv::smv::atom(text)
}

#[test]
fn or_fallback_requires_confirmed_fail_fast() {
    let f = Fixture::new();
    let read = body_with_shell(None);

    // runner 既定（Linux = bash）だけ fail-fast を Enabled と解釈して受理する。
    let accepted = compile(&f, &workflow(&read, KEY_TEMPLATE), Restrictions::default());
    assert!(
        messages(&accepted, "shell-fail-fast")
            .iter()
            .any(|m| m.contains("を受理")),
        "受理根拠の診断が無い: {:?}",
        messages(&accepted, "shell-fail-fast")
    );
    assert!(
        !codes(&accepted).contains(&"shell-contract".to_owned()),
        "受理したのに opaque 近似診断: {:?}",
        codes(&accepted)
    );
    let manifest = serde_json::to_string(&accepted.manifest).unwrap();
    assert!(
        manifest.contains("WriteIfAbsent"),
        "fallback を専用命令へ落としていない"
    );

    // step で bash を明示した場合も受理。
    let explicit = compile(
        &f,
        &workflow(&body_with_shell(Some("bash")), KEY_TEMPLATE),
        Restrictions::default(),
    );
    assert!(
        serde_json::to_string(&explicit.manifest)
            .unwrap()
            .contains("WriteIfAbsent"),
        "bash 指定で受理していない: {:?}",
        codes(&explicit)
    );

    // 引数を足した形は runner が渡す flag を確定できないので Unknown のまま不受理。
    // cmd（fail-fast 不可）と pwsh（docs 上是否が可能性側の記述）も不受理。
    for shell in ["bash {0}", "cmd", "pwsh", "powershell"] {
        let refused = compile(
            &f,
            &workflow(&body_with_shell(Some(shell)), KEY_TEMPLATE),
            Restrictions::default(),
        );
        assert!(
            !serde_json::to_string(&refused.manifest)
                .unwrap()
                .contains("WriteIfAbsent"),
            "{shell} で fallback を受理した: {:?}",
            codes(&refused)
        );
        assert!(
            messages(&refused, "shell-fail-fast")
                .iter()
                .any(|m| m.contains("fail-fastを確定できない")),
            "{shell}: 不受理の根拠が診断に残らない: {:?}",
            messages(&refused, "shell-fail-fast")
        );
    }
}

#[test]
fn or_fallback_rejects_unsafe_shapes() {
    let f = Fixture::new();
    // path が左右で違う、append、別のコマンド、command substitution、引用なし payload など。
    let unsafe_bodies = [
        "          test -f deps-store/marker.txt || echo x > deps-store/other.txt\n",
        "          test -f deps-store/marker.txt || echo x >> deps-store/marker.txt\n",
        "          test -f deps-store/marker.txt || cat other > deps-store/marker.txt\n",
        "          test -f deps-store/marker.txt || echo \"$(whoami)\" > deps-store/marker.txt\n",
        "          test -f deps-store/marker.txt || echo `id` > deps-store/marker.txt\n",
        "          test -f deps-store/marker.txt && echo x > deps-store/marker.txt\n",
        "          test -f $MARKER || echo x > $MARKER\n",
        "          test -f deps-store/marker.txt || echo x > deps-store/marker.txt && rm -f deps-store/marker.txt\n",
    ];
    for body in unsafe_bodies {
        let read = format!("      - run: |\n{body}          cat deps-store/marker.txt\n");
        let compiled = compile(&f, &workflow(&read, KEY_TEMPLATE), Restrictions::default());
        assert!(
            codes(&compiled).contains(&"shell-contract".to_owned()),
            "受理してはいけない形を通した: {body:?}\n{:?}",
            codes(&compiled)
        );
        assert!(
            !serde_json::to_string(&compiled.manifest)
                .unwrap()
                .contains("WriteIfAbsent"),
            "{body:?} で fallback を受理した"
        );
    }
}

#[test]
fn restored_content_is_observed_at_restore_point() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &workflow(&body_with_shell(None), KEY_TEMPLATE),
        scenario(KEY_A),
    );
    let sites = content_sites(&compiled);
    assert_eq!(sites.len(), 1, "{sites:?}");
    let (flag, value, marker) = sites[0].clone();
    let hit = format!("cache_hit_j0_s1 = {}", atom("true"));
    // 制御位置: cache step の遷移が適用済みで、読み step 还未実行。
    let at_restore = "pc_j0 = s2";

    // 段4: 復元時点で marker 存在・共有物経由・在庫内容が同じ状態に揃う。
    let restored = format!(
        "{at_restore} & {marker} & {marker}_shared & {marker}_content = {}",
        atom(INVENTORY)
    );
    assert!(
        reachable(&compiled.smv, &f, "restore.smv", &restored),
        "復元時点で在庫内容が観測できない"
    );
    // 段4: hit の値（exact hit = "true"）が同じ制御位置で立つ。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "hit.smv",
            &format!("{at_restore} & {hit}")
        ),
        "exact hit が復元時点で観測できない"
    );
    // 段4: 復元物を未信頼flag付きで読む経路は無い（在庫は PR 由来ではない）。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "untrusted.smv",
            &format!("{restored} & {marker}_untrusted")
        ),
        "復元物が未信頼由来で立つ"
    );
    // 段4: hit が決まった制御位置で file が不在のまま残らない（restore 選択を曖昧にしない）。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "absent.smv",
            &format!("{at_restore} & {hit} & !{marker}")
        ),
        "hit の制御位置で file が不在"
    );
    assert_eq!(flag, "content_use_2", "{sites:?}");
    assert_eq!(value, "content_value_2", "{sites:?}");
}

#[test]
fn restored_content_read_records_value_at_use_site() {
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &workflow(&body_with_shell(None), KEY_TEMPLATE),
        scenario(KEY_A),
    );
    let sites = content_sites(&compiled);
    assert_eq!(sites.len(), 1, "{sites:?}");
    let (flag, value, marker) = sites[0].clone();

    // 段5: 「読んだ」flag と「読んだ値」が同じ CTL 状態に揃う（初期 atom("") では成立させない）。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "read.smv",
            &format!("{flag} & {value} = {}", atom(INVENTORY))
        ),
        "読取りsiteに在庫内容が残らない"
    );
    // 段5: 空文字だけを根拠にした利用は到達しない。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "empty.smv",
            &format!("{flag} & {value} = {}", atom(""))
        ),
        "空の初期値だけで利用が成立した"
    );
    // 段5: hit した経路で run-created を読むことはない（`||` の右側が発火しない）。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "fallback.smv",
            &format!("{flag} & {value} = {}", atom(RUN_CREATED))
        ),
        "hit 時に fallback 内容を読んだ"
    );
    // 段5: 復元物を読んだ時点で未信頼flagが立つ経路は無い。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "untrusted.smv",
            &format!(
                "{flag} & {value} = {} & {marker}_untrusted",
                atom(INVENTORY)
            )
        ),
        "復元物の読取りが未信頼利用になった"
    );
}

#[test]
fn fallback_created_content_is_read_on_miss() {
    let f = Fixture::new();
    // 在庫 key をずらして miss にする（`||` の右側だけが発火）。
    // run 由来の未信頼flagは PR 実行で立つので、この検査は pull_request で見る。
    let mut restrictions = scenario("Linux-cargo-other");
    restrictions.runs[0].event = Some("pull_request".into());
    let compiled = compile(
        &f,
        &workflow(&body_with_shell(None), KEY_TEMPLATE),
        restrictions,
    );
    let sites = content_sites(&compiled);
    assert_eq!(sites.len(), 1, "{sites:?}");
    let (flag, value, marker) = sites[0].clone();

    assert!(
        reachable(
            &compiled.smv,
            &f,
            "miss.smv",
            &format!("{flag} & {value} = {}", atom(RUN_CREATED))
        ),
        "miss で作った物を読んだ値として残さない"
    );
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "inv.smv",
            &format!("{flag} & {value} = {}", atom(INVENTORY))
        ),
        "miss なのに在庫内容を読んだ"
    );
    // run 自身の書込みなので未信頼flagが立つ（安全扱いしない）。
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "own.smv",
            &format!(
                "{flag} & {value} = {} & {marker}_untrusted",
                atom(RUN_CREATED)
            )
        ),
        "run自身の書込みが未信頼として残らない"
    );
    // miss では hit 値が空文字（"restoreしなかった" と "hitしたが空" を混ぜない）。
    assert!(reachable(
        &compiled.smv,
        &f,
        "miss-hit.smv",
        &format!("pc_j0 = s2 & cache_hit_j0_s1 = {}", atom(""))
    ));
}

#[test]
fn static_key_still_tracks_read_content() {
    let f = Fixture::new();
    let yaml = workflow(&body_with_shell(None), "Linux-cargo-static");
    let restrictions = scenario("Linux-cargo-static");
    // `--trace-uses` を外した既定動作は従来どおり read site を作らない。
    let mut off = restrictions.clone();
    off.trace_uses = false;
    let without = compile(&f, &yaml, off);
    assert!(
        content_sites(&without).is_empty(),
        "{:?}",
        content_sites(&without)
    );

    // `hashFiles` を含まない key でも、`cat` があれば内容追跡が始まる（RC2-C）。
    let on = compile(&f, &yaml, restrictions.clone());
    let sites = content_sites(&on);
    assert_eq!(sites.len(), 1, "{:?}", codes(&on));
    let (flag, value, _) = sites[0].clone();
    assert!(
        reachable(
            &on.smv,
            &f,
            "static.smv",
            &format!("{flag} & {value} = {}", atom(INVENTORY))
        ),
        "静的 key で内容値が読取りsiteに残らない"
    );
}

#[test]
fn use_sites_number_content_once_per_read() {
    let f = Fixture::new();
    // 同じ step で 2回読む。site 採番と内容添字が 1:1 対応していること。
    let read = format!(
        "      - run: |\n          mkdir -p deps-store\n          test -f {MARKER} || echo \"run-created\" > {MARKER}\n          cat {MARKER}\n          cat {MARKER}\n"
    );
    let compiled = compile(&f, &workflow(&read, KEY_TEMPLATE), scenario(KEY_A));
    let sites = content_sites(&compiled);
    assert_eq!(sites.len(), 2, "{sites:?}");
    let names: Vec<(String, String)> = sites
        .iter()
        .map(|(flag, value, _)| (flag.clone(), value.clone()))
        .collect();
    assert_eq!(
        names,
        vec![
            ("content_use_2".into(), "content_value_2".into()),
            ("content_use_3".into(), "content_value_3".into()),
        ],
        "site 採番と内容添字が対応していない"
    );
    // 内容観測を付けない site（value や control の利用）には key を出さない。
    let manifest = serde_json::to_value(&compiled.manifest).unwrap();
    let observed = manifest["use_sites"].as_array().unwrap();
    let with_keys = observed
        .iter()
        .filter(|site| site.get("content_flag").is_some())
        .count();
    assert_eq!(with_keys, sites.len(), "{observed:?}");
    assert!(
        observed
            .iter()
            .all(|site| !site.to_string().contains("null") || site.get("content_flag").is_none()),
        "null 項目が map に出た: {observed:?}"
    );
    // 2つの read site は同じ在庫内容を読む（片方の値を他方に混入させない）。
    for (flag, value, _) in sites {
        assert!(
            reachable(
                &compiled.smv,
                &f,
                &format!("{flag}.smv"),
                &format!("{flag} & {value} = {}", atom(INVENTORY))
            ),
            "{flag} に内容が残らない"
        );
    }
}
