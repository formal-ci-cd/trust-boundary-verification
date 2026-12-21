//! `actions/cache`（save / restore / combined）の path を「改行区切りの2つ以上の静的 path を
//! 1 つの Cache として保存・復元」へ広げた検査。基準版では `workspace_path()` が改行を拒否し、
//! `Operation::Cache.path` も単一文字列だったため、この入力は Unsupported になっていた。
//!
//! 根拠は `actions/cache` v6.1.0 の固定 SHA `55cc8345863c7cc4c66a329aec7e433d2d1c52a9`
//! （`outputs/official-feature-scope-2026-12-03/sources/cache/55cc834.../` の sha256 は
//! `outputs/stage3-cache-path-sets-next/cases/cache-path-sets-expectations.json`）:
//! - `getInputAsArray(Inputs.Path)` は改行で分割し各行を trim・空行を除外（dist L94885-94890）
//! - `resolvePaths` は glob 一致 entry を workspace 相対で並べ（`implicitDescendants: false`）、
//!   `tar -C <workspace> --files-from manifest.txt` がそれを再帰保存する（dist L43308-43335・L94241・L94060-94077）
//! - 復元は `tar -xf <archive> -P -C <同じ workspace>`（dist L94078-94081）＝元の場所へ戻す
//! - `getCacheVersion` は**入力 path 列**を hash へ混ぜる（dist L43408-43422）＝key が同じでも path 列が違えば別 entry
//!
//! 期待表（実装前に固定）: `outputs/stage3-cache-path-sets-next/cases/cache-path-sets-expectations.json`
//! の C1〜C13。EB 原本は使わず inline YAML のみ。実 workflow・実 Shell・実サービスは使わない。
use super::Fixture;
use std::fs;
use workflow_smv::{compiler, ir::Restrictions, parser, verification};

/// actions/cache v6.1.0（固定 SHA）。save / restore / combined を同じ SHA で揃える。
const CACHE: &str = "actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9";
const CACHE_SAVE: &str = "actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9";
const CACHE_RESTORE: &str = "actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9";

fn atom(value: &str) -> String {
    workflow_smv::smv::atom(value)
}

/// job の file 状態名（絶対 path）。
fn file(job: usize, path: &str) -> String {
    format!("file_j{job}_{}", atom(path))
}

fn restrictions() -> Restrictions {
    let json = r#"{"runs":[{"run":"run0","event":"push","base_branch":"main","fork":false}]}"#;
    let mut restrictions: Restrictions = serde_json::from_str(json).unwrap();
    restrictions.trace_uses = true;
    restrictions
}

fn compile(f: &Fixture, yaml: &str) -> compiler::Compiled {
    let path = f.put("wf.yml", yaml);
    compiler::compile(
        parser::parse_workflows(std::slice::from_ref(&path)).unwrap(),
        restrictions(),
    )
    .unwrap()
}

/// probe 式（`AG !(expr)`）の到達可否を NuSMV で読む。
fn reachable(model: &str, f: &Fixture, name: &str, expr: &str) -> bool {
    let path = f.put(
        name,
        &format!("{model}\nCTLSPEC NAME probe := AG !({expr});\n"),
    );
    let log_path = f
        .root
        .join(format!("{}.log", name.trim_end_matches(".smv")));
    let result = verification::verify(&path, &log_path, 120).unwrap();
    if let Ok(out) = std::env::var("SMV_TEST_OUTPUT") {
        let dest = std::path::PathBuf::from(out).join(f.root.file_name().unwrap());
        fs::create_dir_all(&dest).unwrap();
        fs::copy(&path, dest.join(name)).unwrap();
        fs::copy(&log_path, dest.join(log_path.file_name().unwrap())).unwrap();
    }
    let log = fs::read_to_string(&log_path).unwrap();
    assert_eq!(result.exit_code, Some(0), "{log}");
    assert_eq!(result.initial_states_nonempty, Some(true), "{log}");
    assert!(log.contains("No deadlock state exists"), "{log}");
    let normalize = |s: &str| {
        s.chars()
            .filter(|c| !c.is_whitespace() && *c != '(' && *c != ')')
            .collect::<String>()
    };
    // NuSMV は CTLSPEC の別名を echo しないので、式そのもので照会を特定する
    // （upload_availability_cases.rs と同じ規則）。
    let want = normalize(&format!("AG !({expr})"));
    let found: Vec<bool> = result
        .properties
        .iter()
        .filter(|p| normalize(&p.expression) == want)
        .map(|p| p.value)
        .collect();
    assert!(!found.is_empty(), "{:?}", result.properties);
    assert!(
        found.iter().all(|v| *v == found[0]),
        "同じ式の結果が食い違う: {:?}",
        found
    );
    !found[0]
}

/// 行頭スペース付きの行を YAML block scalar のインテキストへ揃える。
fn indented(text: &str, indent: usize) -> String {
    let pad = " ".repeat(indent);
    text.lines()
        .filter(|line| !line.trim().is_empty())
        .map(|line| {
            format!(
                "{pad}{}
",
                line.trim()
            )
        })
        .collect()
}

/// job `build`（gen → save）と job `use`（restore → 読取り）を作る。
/// 読取り step は dist/a.txt・dist/x.txt・vendor/b.txt を別行で cat する（1行に2引数を書くと
/// Shell 追跡が効かず file 状態が作られないため、行を分ける）。
/// `save_paths` / `restore_paths` / `created` は改行区切りの素の指定（ここで YAML 整形する）。
fn two_job_workflow(save_paths: &str, restore_paths: &str, created: &str) -> String {
    two_job_workflow_with_read(
        save_paths,
        restore_paths,
        created,
        "cat dist/a.txt\ncat dist/x.txt\ncat vendor/b.txt",
    )
}

/// [`two_job_workflow`] の読み取り行を差し替えた形。job の file 状態は静的に参照された path
/// しか作られないので、workspace 外の path（`/tmp/runner/vendor/b.txt` 等）を復元する検査では
/// その path を `cat` する行をこちらで立てる。
fn two_job_workflow_with_read(
    save_paths: &str,
    restore_paths: &str,
    created: &str,
    read: &str,
) -> String {
    format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      \
- id: gen\n        run: |\n{}      \
- uses: {CACHE_SAVE}\n        with:\n          key: k1\n          path: |\n{}  \
use:\n    needs: build\n    runs-on: ubuntu-latest\n    steps:\n      \
- uses: {CACHE_RESTORE}\n        with:\n          key: k1\n          path: |\n{}      \
- id: read\n        run: |\n{}",
        indented(created, 10),
        indented(save_paths, 12),
        indented(restore_paths, 12),
        indented(read, 10),
    )
}

/// 単一 job の combined `actions/cache`（main=restore, post=save）で path 列を使う。
fn combined_workflow(paths: &str, created: &str) -> String {
    format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      \
- id: gen\n        run: |\n{}      \
- uses: {CACHE}\n        with:\n          key: k1\n          path: |\n{}      \
- id: read\n        run: |\n          cat dist/a.txt\n          cat dist/x.txt\n          cat vendor/b.txt\n",
        indented(created, 10),
        indented(paths, 12),
    )
}

/// job `build`（gen → save）だけで、単一 path 指定の形を固定するための最小 workflow。
fn single_job_single_path(cache: &str, path: &str) -> String {
    format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      \
- id: gen\n        run: |\n          echo alpha > out.txt\n      \
- uses: {cache}\n        with:\n          key: k1\n          path: {path}\n"
    )
}

const TWO_PATHS: &str = "dist\nvendor";
const ONE_PATH_DIST: &str = "dist";
const CREATED_BOTH: &str =
    "mkdir -p dist vendor\necho alpha > dist/a.txt\necho beta > vendor/b.txt";

/// job の PC 位置（`waiting`→`s0`→…→`done`）で、指定 step を実行し終えた位置名。
fn after(step: usize) -> String {
    format!("s{step}")
}

#[test]
fn two_static_paths_form_one_cache_object_holding_both_paths() {
    // C1: 改行区切り2 path は path ごとに別 Cache にならず、1 件の Cache object へ
    // pattern 列として揃って残る（member 名は workspace 相対で dist/… と vendor/…）。
    let f = Fixture::new();
    let compiled = compile(&f, &two_job_workflow(TWO_PATHS, TWO_PATHS, CREATED_BOTH));
    let objects: Vec<_> = compiled
        .manifest
        .objects
        .iter()
        .filter(|obj| obj.cache)
        .collect();
    assert_eq!(
        objects.len(),
        1,
        "2 path を別 Cache に分割したか、想定外の object 数: {:?}",
        objects
            .iter()
            .map(|o| (&o.id, &o.name, &o.patterns))
            .collect::<Vec<_>>()
    );
    let obj = &objects[0];
    assert_eq!(obj.name, "k1");
    assert_eq!(
        obj.patterns,
        vec![
            "/workspace/dist".to_string(),
            "/workspace/vendor".to_string()
        ],
        "公式の path 列（getInputAsArray の解決結果）が順付きで保持されていない"
    );
    // 検索 root は共通祖先で、これは member 名の基準に過ぎない（配置そのものは公式に無い）。
    assert_eq!(obj.path, "/workspace");
    let names: Vec<&str> = compiled
        .manifest
        .members
        .iter()
        .filter(|m| m.object == obj.id)
        .map(|m| m.relative_path.as_str())
        .collect();
    assert_eq!(
        names,
        vec!["dist/a.txt", "vendor/b.txt"],
        "member が manifest.txt と同じ workspace 相対の和集合になっていない"
    );
}

#[test]
fn two_saved_paths_are_restored_to_their_own_places_together() {
    // C1+C2: 保存→（別 job なので file 状態は別）→復元で、両 path が**元の場所**へ戻る。
    // 存在 flag だけでなく、片方だけ立つ組合せが到達不能＝1 つの Cache として対応していること。
    let f = Fixture::new();
    let compiled = compile(&f, &two_job_workflow(TWO_PATHS, TWO_PATHS, CREATED_BOTH));
    let at = format!("pc_j1 = {}", after(1));
    let both = format!(
        "{at} & {} & {}",
        file(1, "/workspace/dist/a.txt"),
        file(1, "/workspace/vendor/b.txt")
    );
    assert!(
        reachable(&compiled.smv, &f, "both.smv", &both),
        "2 path が元の場所へ同時に復元される実行が立たない: {:?}",
        compiled
            .manifest
            .ir
            .diagnostics
            .iter()
            .map(|d| &d.code)
            .collect::<Vec<_>>()
    );
    let half = format!(
        "{at} & {} & !{}",
        file(1, "/workspace/dist/a.txt"),
        file(1, "/workspace/vendor/b.txt")
    );
    assert!(
        !reachable(&compiled.smv, &f, "half.smv", &half),
        "1 つの Cache の片方だけが復元される（対応が壊れた）実行が立つ"
    );
    // 由来: 復元した file は object 由来（shared）として立つ。
    let origin = format!(
        "{at} & {}_shared & {}_shared",
        file(1, "/workspace/dist/a.txt"),
        file(1, "/workspace/vendor/b.txt")
    );
    assert!(
        reachable(&compiled.smv, &f, "origin.smv", &origin),
        "復元した file が object 由来として結ばれていない"
    );
}

#[test]
fn a_cache_saved_with_one_missing_path_restores_only_what_existed() {
    // C3: 2 path のうち 1 つしか存在しなくても保存は行われ（resolvePaths は存在する
    // search path だけ降ろす）、member は実在分だけ。restore で不在 path の file は作らない。
    let f = Fixture::new();
    let created = "mkdir -p dist\necho alpha > dist/a.txt";
    let compiled = compile(&f, &two_job_workflow(TWO_PATHS, TWO_PATHS, created));
    let at = format!("pc_j1 = {}", after(1));
    let one_only = format!(
        "{at} & {} & !{}",
        file(1, "/workspace/dist/a.txt"),
        file(1, "/workspace/vendor/b.txt")
    );
    assert!(
        reachable(&compiled.smv, &f, "one-path.smv", &one_only),
        "存在した path だけが復元される実行が立たない（保存自体が取りこぼされている可能性）"
    );
    let both = format!(
        "{at} & {} & {}",
        file(1, "/workspace/dist/a.txt"),
        file(1, "/workspace/vendor/b.txt")
    );
    assert!(
        !reachable(&compiled.smv, &f, "one-path-both.smv", &both),
        "保存していない vendor/b.txt まで復元される実行が立つ"
    );
}

#[test]
fn a_restore_with_a_different_path_list_does_not_match_the_saved_cache() {
    // C4: `getCacheVersion` は入力 path 列を hash へ入れる（dist L43408-43422）。
    // 保存 [dist, vendor] に対し復元が [dist] だけなら version が違うので復元できない
    // （key が同じという理由だけで互換と断定しない）。
    let f = Fixture::new();
    let compiled = compile(
        &f,
        &two_job_workflow(TWO_PATHS, ONE_PATH_DIST, CREATED_BOTH),
    );
    let at = format!("pc_j1 = {}", after(1));
    let restored = format!("{at} & {}", file(1, "/workspace/dist/a.txt"));
    assert!(
        !reachable(&compiled.smv, &f, "path-mismatch.smv", &restored),
        "path 列が違うのに version が一致して復元される実行が立つ（version に path 列が入っていない）"
    );
    // 対照: 同じ path 列なら復元される（上の検査が単なる候補集合の破損でないことを示す）。
    let control = compile(&f, &two_job_workflow(TWO_PATHS, TWO_PATHS, CREATED_BOTH));
    assert!(
        reachable(&control.smv, &f, "path-match.smv", &restored),
        "同じ path 列の対照が復元できない（検査の切り分けが壊れている）"
    );
}

#[test]
fn a_static_glob_path_saves_the_same_contents_but_forms_its_own_version() {
    // C8: 静的 glob（`dist/**`）を path 列へ交ぜた保存は、公式の 2 段構え（glob 一致 entry を
    // tar が再帰保存）なので `dist` を直呼びしたときと**保存対象集合は同じ**になる。
    // 一方で `getCacheVersion` は**入力された pattern 列**を hash へ入れる（dist L43408-43422）ので、
    // 保存 `dist/**` と復元 `dist` は別 version になる（同じ内容でも key 一致だけでは復元できない）。
    let f = Fixture::new();
    let bare = compile(&f, &two_job_workflow(TWO_PATHS, TWO_PATHS, CREATED_BOTH));
    let globbed = compile(
        &f,
        &two_job_workflow("dist/**\nvendor", TWO_PATHS, CREATED_BOTH),
    );
    let members = |compiled: &compiler::Compiled| {
        let mut names: Vec<String> = compiled
            .manifest
            .members
            .iter()
            .map(|m| m.relative_path.clone())
            .collect();
        names.sort();
        names
    };
    assert_eq!(
        members(&globbed),
        members(&bare),
        "静的 glob と directory 直呼びで保存対象（member 集合）が食い違った"
    );
    // 保存側 `dist/**` に対し復元側は `dist`（上の globbed）なので version が違い復元できない。
    let at = format!("pc_j1 = {}", after(1));
    let both = format!(
        "{at} & {} & {}",
        file(1, "/workspace/dist/a.txt"),
        file(1, "/workspace/vendor/b.txt")
    );
    assert!(
        !reachable(&globbed.smv, &f, "glob-form-mismatch.smv", &both),
        "pattern 列が違うのに（`dist/**` 保存 → `dist` 復元）version が一致して復元された"
    );
    // 対照: 同じ pattern 列（`dist/**` 同士）なら復元できる。
    let same_form = compile(
        &f,
        &two_job_workflow("dist/**\nvendor", "dist/**\nvendor", CREATED_BOTH),
    );
    assert!(
        reachable(&same_form.smv, &f, "glob-form-match.smv", &both),
        "同じ pattern 列（静的 glob 同士）で復元できない"
    );
}

#[test]
fn a_single_path_cache_keeps_the_previously_compiled_shape() {
    // C7: 旧単一 path の意味と形を維持する。単一指定では pattern 列を出力せず、
    // path がそのまま検索 root で、member は従来どおり（1 件の Cache object）。
    let f = Fixture::new();
    let compiled = compile(&f, &single_job_single_path(CACHE_SAVE, "out.txt"));
    let obj = compiled
        .manifest
        .objects
        .iter()
        .find(|obj| obj.cache)
        .expect("単一 path の Cache object");
    assert_eq!(obj.path, "/workspace/out.txt");
    assert_eq!(obj.patterns, vec!["/workspace/out.txt".to_string()]);
    // IR へ pattern 列を増やしたことで、単一指定の出力に新 field が出ないこと（schema 互換）。
    let ir = serde_json::to_value(&compiled.manifest.ir).unwrap();
    let text = ir.to_string();
    assert!(
        !text.contains("cache_paths"),
        "単一 path 指定でも cache_paths が出力され、IR schema が変わった"
    );
}

#[test]
fn combined_cache_and_setup_free_paths_share_the_same_path_set_and_layout() {
    // C13: combined `actions/cache`（main=restore + post=save）でも path 列が同じ保存対象と
    // 配置へ接続される（post で保存する object と restore が同じ pattern 列・同じ version 記号）。
    let f = Fixture::new();
    let compiled = compile(&f, &combined_workflow(TWO_PATHS, CREATED_BOTH));
    let objects: Vec<_> = compiled
        .manifest
        .objects
        .iter()
        .filter(|obj| obj.cache)
        .collect();
    assert_eq!(
        objects.len(),
        1,
        "combined Action で path 列が別 object に割れた: {:?}",
        objects
            .iter()
            .map(|o| (&o.id, &o.patterns))
            .collect::<Vec<_>>()
    );
    assert_eq!(
        objects[0].patterns,
        vec![
            "/workspace/dist".to_string(),
            "/workspace/vendor".to_string()
        ]
    );
    assert!(
        objects[0].post,
        "combined Action の post-save 登録が外れている"
    );
}

#[test]
fn a_negation_drops_only_what_the_manifest_does_not_re_include() {
    // C9: `!` 除外を含む path 列の「含む/除外」単一変更対照。
    // 公式は resolvePaths の glob 一致 entry だけを manifest へ載せ、tar はその entry を再帰保存する
    // （dist L43308-43335・L94241・L94060-94077）。よって
    //   - `dist/*` + `!dist/x.txt` : `dist/x.txt` は glob 一致 entry だが negation で消える。
    //    祖先 `dist` は glob 一致しないので再帰でも戻らない → 保存対象から落ちる。
    //   - `dist` + `!dist/x.txt`   : manifest へは `dist`（directory）だけが入るので、
    //     tar の再帰は除外を知らず `dist/x.txt` を含む → 除外しても保存される。
    // globstar（`!dist/sub/**`）との交互は原本で閉じていないため別の ignore 検査に分離した。
    let f = Fixture::new();
    let created = "mkdir -p dist vendor\necho alpha > dist/a.txt\necho dropme > dist/x.txt\necho beta > vendor/b.txt";
    let names = |c: &compiler::Compiled| {
        let mut v: Vec<String> = c
            .manifest
            .members
            .iter()
            .map(|m| m.relative_path.clone())
            .collect();
        v.sort();
        v
    };
    // (1) `dist/*` に対する `!dist/x.txt` は効く（単一変更で保存対象から落ちる）
    let included = compile(
        &f,
        &two_job_workflow("dist/*\nvendor", "dist/*\nvendor", created),
    );
    let excluded = compile(
        &f,
        &two_job_workflow(
            "dist/*\n!dist/x.txt\nvendor",
            "dist/*\n!dist/x.txt\nvendor",
            created,
        ),
    );
    assert!(
        names(&included).contains(&"dist/x.txt".to_string()),
        "対照（除外なし）に dist/x.txt が無い: {:?}",
        names(&included)
    );
    let saved = names(&excluded);
    assert!(
        !saved.contains(&"dist/x.txt".to_string()),
        "`!dist/x.txt` を含んでも dist/x.txt が保存対象に残る: {saved:?}"
    );
    assert!(
        saved.contains(&"dist/a.txt".to_string()) && saved.contains(&"vendor/b.txt".to_string()),
        "除外していない file まで落ちた: {saved:?}"
    );
    // 復元: 残った file は元の場所へ戻り、除外した file は戻らない。
    let at = format!("pc_j1 = {}", after(1));
    let kept = format!(
        "{at} & {} & !{}",
        file(1, "/workspace/dist/a.txt"),
        file(1, "/workspace/dist/x.txt")
    );
    assert!(
        reachable(&excluded.smv, &f, "negate-restore.smv", &kept),
        "除外を含む path 列で、除外していない file が元の場所へ復元されない"
    );
    // (2) `dist`（directory 直呼び）に対する `!dist/x.txt` は効かない（tar の再帰が除外を知らない）
    let dir_excluded = compile(
        &f,
        &two_job_workflow("dist\n!dist/x.txt\nvendor", TWO_PATHS, created),
    );
    assert!(
        names(&dir_excluded).contains(&"dist/x.txt".to_string()),
        "directory 直呼びの tar 再帰で戻るはずの dist/x.txt が保存対象から落ちた（公式の 2 段構えと違う）: {:?}",
        names(&dir_excluded)
    );
}

#[test]
fn multiple_paths_together_with_saturation_are_rejected_explicitly() {
    // C12: 飽和モデルの SaveSig・exact^dec は単一 path の宣言保存で再検証済み。
    // 複数 path との併用は黙って片方を無効化せず、明示拒否する（単一 path の飽和は動く）。
    let f = Fixture::new();
    let path = f.put("wf.yml", &combined_workflow(TWO_PATHS, CREATED_BOTH));
    let mut restrictions = restrictions();
    restrictions.saturation = true;
    let error = match compiler::compile(
        parser::parse_workflows(std::slice::from_ref(&path)).unwrap(),
        restrictions,
    ) {
        Ok(_) => panic!("飽和と複数 path の併用が通ってしまった"),
        Err(error) => error,
    };
    assert!(
        error.contains("--saturation と Cache の複数 path 指定"),
        "拒否理由が特定できない: {error}"
    );
}

/// probe（レビュー CPS-1〜3 の再検証手順）と同じ CLI 条件。未知処理（解決できない run）の
/// 保存可能性は操作成否と既定 write 権限に依存するので、再検証と同じ値を明示する。
fn probe_restrictions() -> Restrictions {
    let json = r#"{"runs":[{"run":"run0","event":"push","base_branch":"main","fork":false}],
        "operation_outcome": true, "repository_default_write": true}"#;
    let mut restrictions: Restrictions = serde_json::from_str(json).unwrap();
    restrictions.trace_uses = true;
    restrictions
}

fn compile_probe(f: &Fixture, yaml: &str) -> compiler::Compiled {
    let path = f.put("wf.yml", yaml);
    compiler::compile(
        parser::parse_workflows(std::slice::from_ref(&path)).unwrap(),
        probe_restrictions(),
    )
    .unwrap()
}

fn member_names(compiled: &compiler::Compiled) -> Vec<String> {
    let mut names: Vec<String> = compiled
        .manifest
        .members
        .iter()
        .map(|m| m.relative_path.clone())
        .collect();
    names.sort();
    names
}

#[test]
fn a_cache_rooted_at_the_filesystem_root_restores_each_member_to_its_own_place() {
    // CPS-1: 保存対象に workspace 外（`/tmp/runner/vendor`）を混ぜると search root が `/` になる。
    // 旧実装は相対名を `path[destination.len() + 1..]` の手スライスで作り、root=`/` では先頭1文字を
    // 過剰に削った。その結果 member 名は `workspace/dist/a.txt` で正しいのに復元先が対応せず、
    // hit だけ立って復元・内容・由来がすべて立たなかった（レビュー CPS-1 の実測）。
    // 相対名は `artifact_path::relative_to` 1本に統一し、root=`/` でも対応がずれないことを固定する。
    let f = Fixture::new();
    let both = "/workspace/dist\n/tmp/runner/vendor";
    let created = "mkdir -p /workspace/dist /tmp/runner/vendor\n\
                   echo ALPHA > /workspace/dist/a.txt\n\
                   echo BETA > /tmp/runner/vendor/b.txt";
    let read = "cat /workspace/dist/a.txt\ncat /tmp/runner/vendor/b.txt";
    let compiled = compile_probe(&f, &two_job_workflow_with_read(both, both, created, read));
    let names = member_names(&compiled);
    for want in ["workspace/dist/a.txt", "tmp/runner/vendor/b.txt"] {
        assert!(
            names.iter().any(|name| name == want),
            "root=`/` の member 名が相対名規則と違う（先頭1文字が削れている）: {names:?}"
        );
    }
    let at = format!("pc_j1 = {}", after(1));
    let first = file(1, "/workspace/dist/a.txt");
    let second = file(1, "/tmp/runner/vendor/b.txt");
    assert!(
        reachable(&compiled.smv, &f, "cross-root-save.smv", "object_0"),
        "root=`/` の Cache が保存されない実行すら立たない: {names:?}"
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "cross-root-restore.smv",
            &format!("{at} & {first} & {second}")
        ),
        "root=`/` で hit のみが立ち、2 file が元の場所へ復元される実行が立たない（CPS-1 の退歩）"
    );
    let content = format!(
        "{at} & {first}_content = {} & {second}_content = {}",
        atom("ALPHA\n"),
        atom("BETA\n")
    );
    assert!(
        reachable(&compiled.smv, &f, "cross-root-content.smv", &content),
        "復元された file の内容が保存時の member 内容（ALPHA/BETA）と結ばれていない"
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "cross-root-origin.smv",
            &format!("{at} & {first}_shared & {second}_shared")
        ),
        "復元された file が Cache object 由来として結ばれていない"
    );
}

#[test]
fn a_workspace_relative_alias_saves_the_same_files_but_never_shares_a_version() {
    // CPS-2: `getCacheVersion` が入力へ取るのは filesystem 解決**前**の `getInputAsArray` 生列
    // （dist L43408-43432）。`./dist` と `dist` は解決後の保存対象が同じでも生列が違うので別 version。
    // 旧実装は解決後の pattern 列を比べ、しかも片方が1件だと比較を省略していたため復元できていた。
    let f = Fixture::new();
    let aliased = compile_probe(
        &f,
        &two_job_workflow("./dist\n./vendor", TWO_PATHS, CREATED_BOTH),
    );
    assert!(
        reachable(&aliased.smv, &f, "alias-save.smv", "object_0"),
        "path 列の書き方が違うだけの保存物が存在しない実行になった（保存自体は行われる）: {:?}",
        member_names(&aliased)
    );
    let at = format!("pc_j1 = {}", after(1));
    let both = format!(
        "{at} & {} & {}",
        file(1, "/workspace/dist/a.txt"),
        file(1, "/workspace/vendor/b.txt")
    );
    assert!(
        !reachable(&aliased.smv, &f, "alias-restore.smv", &both),
        "`./dist` 保存 → `dist` 復元（解決後は同じ対象）が version 一致で復元された（CPS-2 の退歩）"
    );
    // 対照: 同じ生列なら復元できる（上の検査が候補集合の破損でないことを切り分ける）。
    let control = compile_probe(&f, &two_job_workflow(TWO_PATHS, TWO_PATHS, CREATED_BOTH));
    assert!(
        reachable(&control.smv, &f, "alias-control.smv", &both),
        "同じ生列の対照が復元できない（検査の切り分けが壊れている）"
    );
}

#[test]
fn a_single_glob_and_a_single_static_path_never_share_a_version() {
    // CPS-2: 双方が1件の指定（単一 glob `dist/**` と単一静的 `dist`）は、旧実装では
    // `a.len() > 1 || b.len() > 1` の条件で比較そのものを省略していた。公式は生列を hash へ入れるので
    // この組も別 version。2件組の検査（上記と `a_static_glob_path_…`）ではこの差が出ない。
    let f = Fixture::new();
    let created = "mkdir -p dist\necho ALPHA > dist/a.txt\necho BETA > dist/b.txt";
    let read = "cat dist/a.txt\ncat dist/b.txt";
    let globbed = compile_probe(
        &f,
        &two_job_workflow_with_read("dist/**", "dist", created, read),
    );
    assert!(
        reachable(&globbed.smv, &f, "single-glob-save.smv", "object_0"),
        "単一 glob 保存物自体が存在しない実行になった: {:?}",
        member_names(&globbed)
    );
    let at = format!("pc_j1 = {}", after(1));
    let both = format!(
        "{at} & {} & {}",
        file(1, "/workspace/dist/a.txt"),
        file(1, "/workspace/dist/b.txt")
    );
    assert!(
        !reachable(&globbed.smv, &f, "single-glob-restore.smv", &both),
        "`dist/**` 保存 → `dist` 復元（単一指定同士）が version 一致で復元された（CPS-2 の退歩）"
    );
    // 対照: 同じ生列（`dist/**` 同士）なら復元できる。
    let control = compile_probe(
        &f,
        &two_job_workflow_with_read("dist/**", "dist/**", created, read),
    );
    assert!(
        reachable(&control.smv, &f, "single-glob-control.smv", &both),
        "同じ生列（単一 glob 同士）の対照が復元できない"
    );
}

#[test]
fn a_cache_of_a_region_only_an_unresolved_step_could_fill_is_savable_and_restorable() {
    // CPS-3: 生成 step が解決できない（Opaque）とき、既知の追跡fileは1つも選ばれない。
    // 旧実装は `object_files` の有限集合だけを見て保存存在条件を FALSE にし、保存・hit・復元が
    // すべて立たなかった（レビュー CPS-3 の実測: 4式すべて NOT-reachable）。
    // 有限の追跡fileが無いことは公式の「実際に対象0件」の証明にならないので、未知処理が
    // pattern 領域へ書く可能性（未知 member 候補）を保存存在条件へ繋ぐ。
    let f = Fixture::new();
    let read = "cat dist/a.txt\ncat vendor/b.txt";
    let compiled = compile_probe(
        &f,
        &two_job_workflow_with_read(TWO_PATHS, TWO_PATHS, "node generate.js", read),
    );
    assert!(
        reachable(&compiled.smv, &f, "opaque-save.smv", "object_0"),
        "未知処理が領域を満たす可能性がある Cache が保存されない（対象0件と誤った）: {:?}",
        member_names(&compiled)
    );
    let at = format!("pc_j1 = {}", after(1));
    let both = format!(
        "{at} & {} & {}",
        file(1, "/workspace/dist/a.txt"),
        file(1, "/workspace/vendor/b.txt")
    );
    assert!(
        reachable(&compiled.smv, &f, "opaque-restore.smv", &both),
        "未知 member を保存した Cache から復元される実行が立たない"
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "opaque-origin.smv",
            &format!(
                "{at} & {}_shared & {}_shared",
                file(1, "/workspace/dist/a.txt"),
                file(1, "/workspace/vendor/b.txt")
            )
        ),
        "復元した file が Cache object 由来として結ばれていない"
    );
    // 内容（ALPHA 等）は既知 literal でないので照会しない（Opaque 領域の内容は主張しない）。
}

#[test]
fn a_cache_with_no_file_and_no_unresolved_write_is_not_savable() {
    // 上記の対照（CPS-3）: 生成 step が閉じている（解決できる Shell 契約だけ、または file を作らない）
    // なら、pattern 領域に対象が1件も無いので保存しない。未知可能性を保存条件へ足す実装でも、
    // 閉じた入力の「保存不可」は変わらないことを固定する。
    // 閉じた形を2つ並べ（生成 step なし／対象外 file だけ生成）、領域状態の違いに関わらず
    // 保存不可であることを見る（公式の resolvePaths は存在する search path だけを降ろす）。
    for (label, created, out_of_scope_file) in [
        ("生成 step なし", "echo nothing", false),
        (
            "対象外 file だけ生成",
            "mkdir -p other\necho x > other/x.txt",
            true,
        ),
    ] {
        let f = Fixture::new();
        let compiled = compile_probe(
            &f,
            &two_job_workflow_with_read(
                TWO_PATHS,
                TWO_PATHS,
                created,
                "cat dist/a.txt\ncat vendor/b.txt",
            ),
        );
        assert!(
            !reachable(&compiled.smv, &f, "closed-empty-save.smv", "object_0"),
            "{label}: 閉じた入力で pattern 領域が空なのに Cache が保存される（対象0件の検査が退歩した）: {:?}",
            member_names(&compiled)
        );
        // 2つの対照は領域状態が違うこと自体は区別する（対象外 file の追跡有無）。保存不可の理由は
        // どちらでも「pattern 領域に既知対象が無く、未知処理もない」こと。
        assert_eq!(
            compiled.smv.contains(&file(0, "/workspace/other/x.txt")),
            out_of_scope_file,
            "{label}: 対象外 file の追跡状態が区別されていない"
        );
    }
}

/// job `build` の生成側 step を複数の `run`（各要素が1 step）へ増やした形。
/// 生成 → 未知処理 → 削除 の順を固定して、保存時の file 存在値を見る（CPS-3R）。
fn workflow_with_runs(
    build_runs: &[&str],
    save_paths: &str,
    restore_paths: &str,
    read: &str,
) -> String {
    let steps: String = build_runs
        .iter()
        .map(|run| format!("      - run: |\n{}", indented(run, 10)))
        .collect();
    format!(
        "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n{steps}      \
- uses: {CACHE_SAVE}\n        with:\n          key: k1\n          path: |\n{}  \
use:\n    needs: build\n    runs-on: ubuntu-latest\n    steps:\n      \
- uses: {CACHE_RESTORE}\n        with:\n          key: k1\n          path: |\n{}      \
- id: read\n        run: |\n{}",
        indented(save_paths, 12),
        indented(restore_paths, 12),
        indented(read, 10),
    )
}

#[test]
fn an_exclusion_written_with_a_space_after_the_bang_shares_the_same_version() {
    // CPS-2R: `getInputAsArray` は行頭 `!` 直後の空白を行 trim より先に落とす
    // （dist/restore/index.js L94885-94890）。保存側 `! dist/x.txt` と復元側 `!dist/x.txt` は
    // 公式では同じ列なので同じ version。旧実装（Artifact と同じ行 trim だけ）は version 列に
    // 空白を残し、実際に有効な候補を除外していた（レビュー実測: hit・共有由来・内容が不達）。
    let f = Fixture::new();
    let spaced = "dist/*\n! dist/x.txt\nvendor";
    let plain = "dist/*\n!dist/x.txt\nvendor";
    let created = "mkdir -p dist vendor\necho ALPHA > dist/a.txt\necho BETA > vendor/b.txt";
    let read = "cat dist/a.txt\ncat vendor/b.txt";
    let aliased = compile_probe(&f, &workflow_with_runs(&[created], spaced, plain, read));
    // 公式の整形結果は両側同じ列。version 入力も解決済み pattern も同じ helper の結果から来る。
    let control = compile_probe(&f, &workflow_with_runs(&[created], plain, plain, read));
    let versions = |c: &compiler::Compiled| -> Vec<Vec<String>> {
        c.manifest
            .objects
            .iter()
            .map(|o| o.cache_version_paths.clone())
            .collect()
    };
    assert_eq!(
        versions(&aliased),
        versions(&control),
        "`! dist/x.txt` と `!dist/x.txt` の version 入力列が食い違う（getInputAsArray の \
         `!` 直後空白除去が接続されていない）: {:?} vs {:?}",
        versions(&aliased),
        versions(&control)
    );
    assert_eq!(
        member_names(&aliased),
        member_names(&control),
        "表記ゆれで member 集合が変わった（解決済み pattern が別の列から来ている）"
    );
    assert!(
        reachable(&aliased.smv, &f, "bang-space-save.smv", "object_0"),
        "除外の表記ゆれがある Cache が保存されない: {:?}",
        member_names(&aliased)
    );
    let at = format!("pc_j1 = {}", after(1));
    let first = file(1, "/workspace/dist/a.txt");
    let second = file(1, "/workspace/vendor/b.txt");
    assert!(
        reachable(
            &aliased.smv,
            &f,
            "bang-space-hit.smv",
            &format!("{at} & cache_hit_j1_s0 = {}", atom("true"))
        ),
        "`! dist/x.txt` 保存 → `!dist/x.txt` 復元が hit しない（公式では同じ version。CPS-2R の退歩）"
    );
    assert!(
        reachable(
            &aliased.smv,
            &f,
            "bang-space-restore.smv",
            &format!("{at} & {second} & {second}_shared")
        ),
        "hit しても vendor/b.txt が共有由来で復元されない（同表記対照では立つ）"
    );
    assert!(
        reachable(
            &aliased.smv,
            &f,
            "bang-space-content.smv",
            &format!(
                "{at} & {first}_content = {} & {second}_content = {}",
                atom("ALPHA\n"),
                atom("BETA\n")
            )
        ),
        "復元内容が保存時の ALPHA/BETA と結ばれない（除外の表記ゆれだけで落ちている）"
    );
    // 対照（同じ表記同士）も同じ結果であること。上の検査が候補集合の破損でないことを切り分ける。
    assert!(
        reachable(
            &control.smv,
            &f,
            "bang-space-control.smv",
            &format!("{at} & {second} & {second}_shared")
        ),
        "同表記の対照が復元できない（検査の切り分けが壊れている）"
    );
}

#[test]
fn a_deleted_tracked_file_still_leaves_the_unknown_member_as_a_save_choice() {
    // CPS-3R: 既知の追跡file（dist/a.txt）を持つ Cache でも、保存時にその存在値が FALSE なら
    // 未知 member の選択による保存が残る。前段に未知処理（node generate.js）があるので
    // vendor/b.txt を得て保存され、hit と共有由来つき復元が立つ
    // （旧実装は `files.is_empty()` が偽なので未知 member を存在条件から外し、3式とも不達だった）。
    let f = Fixture::new();
    let compiled = compile_probe(
        &f,
        &workflow_with_runs(
            &[
                "mkdir -p dist\necho ALPHA > dist/a.txt",
                "node generate.js",
                "rm dist/a.txt",
            ],
            TWO_PATHS,
            TWO_PATHS,
            "cat dist/a.txt\ncat vendor/b.txt",
        ),
    );
    assert!(
        reachable(&compiled.smv, &f, "known-absent-save.smv", "object_0"),
        "追跡fileを rm 済み（保存時に存在値 FALSE）の Cache が保存されない。未知 member 候補が\
         保存存在条件から落ちている: {:?}",
        member_names(&compiled)
    );
    let at = format!("pc_j1 = {}", after(1));
    let first = file(1, "/workspace/dist/a.txt");
    let second = file(1, "/workspace/vendor/b.txt");
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "known-absent-hit.smv",
            &format!("{at} & cache_hit_j1_s0 = {}", atom("true"))
        ),
        "未知 member で保存した Cache が hit しない"
    );
    assert!(
        reachable(
            &compiled.smv,
            &f,
            "known-absent-restore.smv",
            &format!("{at} & {second} & {second}_shared")
        ),
        "vendor/b.txt が Cache 由来（共有由来）で復元されない"
    );
    // 合格のために削除した dist/a.txt を復活させていないこと: 既知 member の保存は実行時の
    // 存在値がそのまま条件なので、rm 済みの file は archive に入らない。
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "known-absent-no-resurrect.smv",
            &format!("{at} & {first}")
        ),
        "rm した dist/a.txt が復元された（未知 member 経由で存在を復活させている）"
    );
    // 保存時に再抽選すると同一 workspace からの反復保存で内容が分岐する．
    let member = compiled
        .manifest
        .members
        .iter()
        .find(|m| m.object == "object_0" && m.relative_path == "vendor/b.txt")
        .unwrap();
    assert_eq!(member.ws_file, Some(file(0, "/workspace/vendor/b.txt")));
    assert!(
        !compiled
            .smv
            .contains(&format!("{}_save_choice", member.presence))
    );
}

#[test]
fn empty_directory_after_removal_can_be_cached_without_reviving_the_file() {
    // 第128回 h000: dist と vendor を選ぶと，rm 後の dist 自体は
    // resolvePaths に残る。通常ファイルはアーカイブに残らない。
    let f = Fixture::new();
    let compiled = compile_probe(
        &f,
        &workflow_with_runs(
            &["mkdir -p dist\necho ALPHA > dist/a.txt", "rm dist/a.txt"],
            TWO_PATHS,
            TWO_PATHS,
            "cat dist/a.txt\ncat vendor/b.txt",
        ),
    );
    assert!(
        reachable(&compiled.smv, &f, "closed-absent-save.smv", "object_0"),
        "空ディレクトリが保存候補から漏れた: {:?}",
        member_names(&compiled)
    );
    let at = format!("pc_j1 = {}", after(1));
    let first = file(1, "/workspace/dist/a.txt");
    let second = file(1, "/workspace/vendor/b.txt");
    assert!(
        !reachable(
            &compiled.smv,
            &f,
            "closed-absent-restore.smv",
            &format!("{at} & ({first} | {second} | {first}_shared | {second}_shared)")
        ),
        "空ディレクトリだけの Cache から通常ファイルが復元された"
    );
    assert!(reachable(
        &compiled.smv,
        &f,
        "closed-empty-reader.smv",
        &format!("{at} & object_0")
    ));
    // 未知処理の有無という意図した差だけが現れていること（上の検査が model 破損でないことを見る）。
    assert!(
        !compiled.smv.contains("_save_choice"),
        "閉じた入力に未知 member の保存時選択が配線されている（前段未知処理の判定が効いていない）"
    );
}

/// 第124回 s2, p12–p14。resolvePaths が dist を選ぶと tar の再帰で
/// dist/sub/c.txt も格納される。p11 は親自体を選ばない対照。
#[test]
fn globstar_exclusion_against_tar_recursion() {
    let f = Fixture::new();
    // dist/a.txt と dist/sub/c.txt を作る。vendor は作らない（除外の成否だけを見る）。
    let created = "mkdir -p dist/sub\necho alpha > dist/a.txt\necho gamma > dist/sub/c.txt";
    let names = |c: &compiler::Compiled| {
        let mut v: Vec<String> = c
            .manifest
            .members
            .iter()
            .map(|m| m.relative_path.clone())
            .collect();
        v.sort();
        v
    };
    for (label, path) in [
        ("dist/**（除外なし）", "dist/**\nvendor"),
        ("dist/** + !dist/sub/**", "dist/**\n!dist/sub/**\nvendor"),
        (
            "dist（directory 直呼び）+ !dist/sub/**",
            "dist\n!dist/sub/**\nvendor",
        ),
    ] {
        let compiled = compile(&f, &two_job_workflow(path, path, created));
        assert_eq!(
            names(&compiled),
            ["dist/a.txt", "dist/sub/c.txt"],
            "{label}"
        );
    }
    let path = "dist/*\n!dist/sub/**\nvendor";
    assert_eq!(
        names(&compile(&f, &two_job_workflow(path, path, created))),
        ["dist/a.txt"]
    );
}

#[test]
fn projected_sources_do_not_become_new_restore_requests() {
    let f = Fixture::new();
    let compiled = compile_probe(
        &f,
        &format!(
            "on: push
jobs:
  copy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: {CACHE_SAVE}
        with: {{key: a, path: base/n}}
      - uses: {CACHE_SAVE}
        with: {{key: b, path: base/n}}
      - uses: {CACHE_RESTORE}
        with: {{key: b, path: base}}
      - run: cat base/x
"
        ),
    );
    let names = |object: &str| {
        compiled
            .manifest
            .members
            .iter()
            .filter(|m| m.object == object)
            .map(|m| m.relative_path.as_str())
            .collect::<Vec<_>>()
    };
    assert!(names("object_0").contains(&"x"));
    assert!(!names("object_0").contains(&"n/x"));
    assert_eq!(names("object_0"), names("object_1"));
}
