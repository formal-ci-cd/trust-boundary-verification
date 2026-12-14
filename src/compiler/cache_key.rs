//! `hashFiles()` と `runner.os` を含む Cache key を，評価点（run・job・step・input）ごとに1つの値へ解決する．
//! 解決の根拠は次の3つだけにする．1つでも欠ければ未決定とし，候補0と未決定診断を保つ．
//!
//! 1. 固定した runner の `hashFiles.ts`（`ff017d18`）と `@actions/glob` 0.7.0 で確認した集約・列挙規則
//! 2. 評価点までに生成・変更された file を模型内で把握できていること（IMP-1）
//! 3. 一致集合が模型内の追跡pathに対して閉じていること（同じ検索root内の兄弟順は保留）
//!
//! 照合へは解決した文字列だけを渡し，未決定のときは従来どおり元テンプレートをそのまま使う．

use super::Compiler;
use crate::{
    expansion,
    ir::{CacheKeyAssumption, Operation},
    parser::workspace_path,
    shell::{Instruction as I, Value},
};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};

/// 解決済み key の根拠レベル．derived は模型自身の構造から閉じた場合だけを使う．
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Level {
    /// 模型内の初期状態と評価点以前の全変更を把握した．実環境の workspace は主張しない．
    Derived,
    /// 一致集合の完全性を入力側の明示前提に依存した．derived とは診断・manifestで分ける．
    Conditional,
}

/// 評価点1つ分の解決状態．静的・解決済み・未決定を1つの型で区別する（レビューHF-3）．
#[derive(Debug, Clone)]
pub(crate) enum KeyState {
    /// hashFiles も runner.os も含まない．触れずに従来経路へ戻す（診断も増やさない）．
    Untouched,
    /// `runner.os` と `hashFiles` を評価点で1値へ解決した．template との一致を確認してから使う．
    Resolved {
        template: String,
        text: String,
        level: Level,
        note: String,
        /// いずれかの `hashFiles()` が一致0件だった．集約値が空文字で，key が prefix だけになり得る．
        empty: bool,
    },
    /// 解決できない．元テンプレートをそのまま使い，候補0と未決定を保つ．
    Unresolved {
        template: String,
        reason: &'static str,
    },
}

/// 1つの `hashFiles()` 呼び．pattern は YAML に書かれた literal 列を書かれた順に保つ．
#[derive(Debug, Clone)]
struct Call {
    patterns: Vec<String>,
}

/// key テンプレートを構成する要素．静的部分・runner.os・hashFiles・未対応式を分ける．
#[derive(Debug, Clone)]
enum Piece {
    Literal(String),
    RunnerOs,
    HashFiles(Call),
    /// `hashFiles(` だが引数を解读できない（context 参照・演算子・引用符外の語・不正な token）。
    /// 支持外 pattern と違い，key 解決側の未決定として理由を残す（レビュー HK-1）。
    HashFilesInvalid,
    /// steps outputs など既存の動的 selector．解決を試みず従来経路へ戻す．
    Dynamic,
    /// 認識できない式．未決定として理由を残す．
    Unsupported,
}

/// `@actions/glob` の pattern。file を選ぶ照合自体は `crate::artifact_path::selects` の共通実装へ
/// 委譲する（レビュー HK-1R: 同じ glob を別の場当たり的な照合で評価させない）。ここでは受理する
/// 構文の限定と、検索 root の導出、内容追跡に使える literal 指定だけを保持する。
#[derive(Debug, Clone)]
struct Pattern {
    /// `artifact_path::selects` へ渡す pattern 本文（workspace 相対）。末尾 `/` は意味なので残す。
    text: String,
    /// 検索 root（`@actions/glob` の searchPath 対応）。
    root: String,
    /// 全成分が literal で末尾 `/` を持たないときのみ、名指しした file path が入る（レビュー HK-4）。
    literal: Option<String>,
}

impl Pattern {
    /// `@actions/glob` が searchPath と segments へ分ける形に寄せる。未対応記法は None。
    /// 末尾 separator は directory 限定の印（`internal-pattern.js` 42-43）なので本文に保存する。
    fn parse(raw: &str) -> Option<Self> {
        let raw = raw.trim();
        // 長さ上限は `artifact_path::selects` の guard と揃える（超えると照合不能＝未対応）。
        if raw.is_empty()
            || raw.len() > 256
            || raw.starts_with('!')
            || raw.contains(['{', '}', '(', ')', '\\'])
        {
            return None;
        }
        let trailing_separator = raw.ends_with('/');
        let mut components: Vec<&str> = Vec::new();
        let mut literal = true;
        for part in raw
            .split('/')
            .filter(|part| !part.is_empty() && *part != ".")
        {
            if part == ".." {
                // `internal-pattern.js fixupPattern` が `..` 成分を assert で弾く（"Relative pathing
                // '.' and '..' is not allowed"）。runner 側は失敗するので一致集合を作らない。
                return None;
            }
            if part == "**" {
                literal = false;
                components.push(part);
                continue;
            }
            if part.contains("**") {
                // 成分内に `**` を含む形（`a**b`）は確認済み原本で意味を固定できない。
                return None;
            }
            if part == "*" || part == "?" {
                literal = false;
                components.push(part);
                continue;
            }
            // 字符クラス・除外記号・Brace 系は固定原本で規則を決めきれていないので受理しない
            // （`artifact_path` は Artifact 名側で字符クラスを確認済みだが、hashFiles 側は
            // 同じ原本系でも未確認のため、unknown を残す側で揃える）。
            if part.contains(['*', '?', '[', ']', '!']) {
                return None;
            }
            components.push(part);
        }
        if components.is_empty() {
            return None;
        }
        let mut text = components.join("/");
        if trailing_separator {
            text.push('/');
        }
        // 検索 root は最初の wildcard 成分まで（`artifact_path::search_path` と同じ規則）。
        // cache key 側は先頭から wildcard でも workspace 全体を列挙できるので root を落とさない。
        let mut root_parts: Vec<&str> = Vec::new();
        for component in &components {
            if component.contains(['*', '?']) {
                break;
            }
            root_parts.push(component);
        }
        let root = if root_parts.is_empty() {
            "/workspace".to_owned()
        } else {
            format!("/workspace/{}", root_parts.join("/"))
        };
        let literal = (literal && !trailing_separator)
            .then(|| format!("/workspace/{}", components.join("/")));
        Some(Self {
            text,
            root,
            literal,
        })
    }

    /// 検索 root（runner の cwd からの絶対表現）。
    fn search_root(&self) -> String {
        self.root.clone()
    }
}

/// pattern 集合が workspace 配下の path を file として選ぶかを共通実装で判定する。
/// `artifact_path::selects` は (1) `implicitDescendants` による暗黙 `/**`（`internal-globber.js`
/// 79-83）、(2) 末尾 separator は directory 限定なので regular file を選ばない
/// （`internal-pattern.js` 90）、(3) 末尾 `**` が directory 自身を当てる分は file にしない
/// （`internal-pattern.js` 72-86 と search.ts の directory 除外）を 1 箇手で実装しているため、
/// Cache key と Artifact path で file 集合の意味を共有できる（レビュー HK-1R）。
fn selects_file(patterns: &[Pattern], path: &str) -> Result<bool, Gap> {
    let relative = relative_segments(path).join("/");
    for pattern in patterns {
        match crate::artifact_path::selects(std::slice::from_ref(&pattern.text), &relative) {
            Some(true) => return Ok(true),
            Some(false) => {}
            None => return Err(Gap::Unproven("pattern-unsupported")),
        }
    }
    Ok(false)
}

/// file の評価点での状態．模型の初期状態は全て不在（file 変数の初期値が不在なのと同じ）．
#[derive(Debug, Clone, PartialEq, Eq)]
enum FileState {
    Absent,
    Known(String),
    /// 存在するか，または内容が一意に決まらない．
    Open,
}

/// job の workspace を模型内で追跡した範囲．`taint` は一致集合を閉じられない理由を持つ．
#[derive(Debug, Clone)]
struct Workspace {
    files: BTreeMap<String, FileState>,
    /// restore などで評価点より後に現れ得る path．`files` と違い，無いとは断定しない（レビュー HK-2）．
    /// 値は一意に決まる内容（無ければ未定）．
    possible: BTreeMap<String, Option<String>>,
    /// 配下の file 列を列挙できない取得領域（member 列が動的な restore 配下など）．
    /// pattern と交差する範囲だけ未決定にするために使う．
    regions: BTreeSet<String>,
    taint: Option<&'static str>,
}

impl Workspace {
    fn merge_file(current: &FileState, other: &FileState) -> FileState {
        use FileState::{Absent, Known, Open};
        match (current, other) {
            (Open, _) | (_, Open) => Open,
            (Known(a), Known(b)) if a == b => Known(a.clone()),
            (Known(a), Absent) | (Absent, Known(a)) => Known(a.clone()),
            (Absent, Absent) => Absent,
            (Known(a), Known(b)) => {
                let _ = (a, b);
                Open
            }
        }
    }

    fn set(&mut self, path: &str, state: FileState) {
        let path = match workspace_path(path) {
            Some(path) => path,
            // 模型が追跡しないpath（`..` 脱出・Shell記号付き）はworkspace全体を開いて扱う．
            None => {
                self.taint.get_or_insert("unresolved-path");
                return;
            }
        };
        let current = self.files.entry(path).or_insert(FileState::Absent);
        *current = Workspace::merge_file(current, &state);
    }

    /// 配下を含むpathを開く．restore が領域へ書き込む効果を表す．
    fn open_subtree(&mut self, root: &str) {
        let Some(root) = workspace_path(root) else {
            self.taint.get_or_insert("unresolved-path");
            return;
        };
        for (path, state) in &mut self.files {
            if path == &root || path.starts_with(&format!("{root}/")) {
                *state = FileState::Open;
            }
        }
    }

    fn open_all(&mut self, reason: &'static str) {
        self.taint.get_or_insert(reason);
        for state in self.files.values_mut() {
            *state = FileState::Open;
        }
    }

    /// 評価点より後に現れ得る path を登録する（レビュー HK-2）．存在を断定しないので，
    /// pattern と交差するまで一致集合には数えない．
    fn add_possible(&mut self, path: &str, content: Option<String>) {
        let Some(path) = workspace_path(path) else {
            self.taint.get_or_insert("unresolved-path");
            return;
        };
        let entry = self.possible.entry(path).or_insert_with(|| content.clone());
        if entry.is_none() {
            *entry = content;
        }
    }

    /// 配下を列挙できない取得領域を開く（レビュー HK-2）．`match_call` が pattern と交差する
    /// 検索 root に対してだけ未決定へ落とすので，交差しない領域の解決は閉じたまま保つ．
    fn open_region(&mut self, root: &str) {
        let Some(root) = workspace_path(root) else {
            self.taint.get_or_insert("unresolved-path");
            return;
        };
        self.regions.insert(root.clone());
        self.open_subtree(&root);
    }

    /// restore の効果を workspace へ加える（レビュー HK-2・HK-2R）。
    /// 初期 remote Cache 在庫が由来の restore は，member が作る path を「存在し得る」状態として
    /// 置き，配下を閉じた集合にはしない．保存側の配置は restore 入力の path ではなく在庫側の
    /// path なので，在庫の path を使って置く。member 列が確定できない（動的・空）ときは領域自体を
    /// 開く。
    /// HK-2R: `inventory.is_empty()` を閉じた集合の根拠にしない。同一runの別job（または同一jobの
    /// 先行 step）に宣言保存があれば，その member 列は追跡していないので取得先領域を開く。
    /// 初期在庫が非空で member が既知でも，実行内保存が併存する場合は同じく開く（片方だけを閉包の
    /// 根拠にしない）。`match_call` は pattern と交差する領域だけ未決定へ落とすので，交差しない
    /// 既知 file の解決は閉じたまま残る。
    fn restore_region(
        &mut self,
        path: &str,
        key: &str,
        restore_keys: &[String],
        inventory: &[crate::ir::CacheInventoryEntry],
        saves: &[SaveSource],
        at: (usize, usize),
    ) {
        // 既知 path（同一実行内の保存で追跡済みの file）は領域配下として開く．
        self.open_subtree(path);
        // 実行内保存が取得元になり得るか（自分自身・自分より後の step は除く）。
        let in_run_source = saves.iter().any(|save| {
            !(save.job == at.0 && save.step >= at.1) && could_restore(key, restore_keys, &save.key)
        });
        let mut untracked_inventory = false;
        for entry in inventory {
            if !could_restore(key, restore_keys, &entry.key) {
                continue;
            }
            if entry.members.is_empty() {
                self.open_region(&entry.path);
                untracked_inventory = true;
                continue;
            }
            for member in &entry.members {
                let relative = member.relative_path.trim().trim_matches('/');
                if relative.contains('$')
                    || relative.contains("..")
                    || relative.contains(['*', '?', '[', '\\'])
                {
                    // member 配置が静的に決まらない在庫は，領域配下を列挙できない．
                    self.open_region(&entry.path);
                    untracked_inventory = true;
                    continue;
                }
                let joined = if relative.is_empty() {
                    entry.path.clone()
                } else {
                    format!("{}/{}", entry.path.trim_end_matches('/'), relative)
                };
                let content = if member.contents.len() == 1 {
                    member.contents.first().cloned()
                } else {
                    None
                };
                self.add_possible(&joined, content);
            }
        }
        if in_run_source || untracked_inventory {
            self.open_region(path);
        }
    }

    fn taint(&mut self, reason: &'static str) {
        self.taint.get_or_insert(reason);
    }
}

/// Shell 値を宣言時点で確定する文字列へ落とす．`$` を含む値は内容を決められない．
fn literal_text(value: &Value) -> Option<&str> {
    let text = match value {
        Value::Literal(text) | Value::Template(text) => text.as_str(),
    };
    (!text.contains('$') && !text.contains("${{")).then_some(text)
}

/// `programs.rs` の `run_path` と同じ規則で，run 相対pathを作業directoryへ結ぶ．
fn resolved_path(value: &Value, directory: Option<&str>) -> Option<String> {
    let raw = literal_text(value)?.trim();
    if raw.is_empty() {
        return None;
    }
    let joined = match directory {
        Some(directory) if !raw.starts_with('/') => format!("{directory}/{raw}"),
        _ => raw.to_owned(),
    };
    workspace_path(&joined)
}

/// 命令列を評価点まで適用して file 状態を重ねる．`conditional` は到達しない経路がある意味．
fn apply_program(items: &[I], conditional: bool, directory: Option<&str>, ws: &mut Workspace) {
    let mut after_exit = false;
    for item in items {
        let conditional = conditional || after_exit;
        match item {
            I::Write { path, value } => {
                let Some(path) = resolved_path(path, directory) else {
                    ws.taint("unresolved-path");
                    continue;
                };
                let state = match (conditional, literal_text(value)) {
                    (true, _) | (_, None) => FileState::Open,
                    (false, Some(text)) => FileState::Known(text.to_owned()),
                };
                ws.files.insert(path, state);
            }
            I::Copy { from, to } => {
                let (Some(from), Some(to)) =
                    (resolved_path(from, directory), resolved_path(to, directory))
                else {
                    ws.taint("unresolved-path");
                    continue;
                };
                let copied = match ws.files.get(&from) {
                    Some(FileState::Known(text)) if !conditional => FileState::Known(text.clone()),
                    _ => FileState::Open,
                };
                ws.files.insert(to, copied);
            }
            I::Remove { path, .. } => {
                let Some(path) = resolved_path(path, directory) else {
                    ws.taint("unresolved-path");
                    continue;
                };
                ws.files.insert(
                    path,
                    if conditional {
                        FileState::Open
                    } else {
                        FileState::Absent
                    },
                );
            }
            I::WriteIfAbsent { path, value } => {
                // `test -f P` が失敗したときだけ書く（レビュー RCI-1）。書込まない経路を作らないと
                // hashFiles が0件一致へ落ちるので、ここを通さない命令は扱わない。
                let Some(path) = resolved_path(path, directory) else {
                    ws.taint("unresolved-path");
                    continue;
                };
                let literal = literal_text(value).map(str::to_owned);
                let current = ws.files.get(&path).cloned();
                // 存在が既知なら fallback は発火せず内容も変わらない。存在も内容も未定なら未定のまま。
                // 不在が既知なら fallback が発火し、literal が決まる。
                let mut reason = None;
                let next = match (current, conditional) {
                    (Some(FileState::Known(text)), _) => FileState::Known(text),
                    (Some(FileState::Open), _) => FileState::Open,
                    (Some(FileState::Absent) | None, true) => {
                        // 条件付きで実行されない経路が残るので「書かれない」状態を除外できない。
                        reason = Some("conditional-or-fallback");
                        FileState::Open
                    }
                    (Some(FileState::Absent) | None, false) => match literal {
                        Some(text) => FileState::Known(text),
                        None => {
                            reason = Some("fallback-content-unresolved");
                            FileState::Open
                        }
                    },
                };
                if let Some(reason) = reason {
                    ws.taint(reason);
                }
                ws.files.insert(path, next);
            }
            I::Branch { yes, no, .. } => {
                let mut left = ws.clone();
                let mut right = ws.clone();
                apply_program(yes, true, directory, &mut left);
                apply_program(no, true, directory, &mut right);
                let paths: BTreeSet<String> = left
                    .files
                    .keys()
                    .chain(right.files.keys())
                    .cloned()
                    .collect();
                for path in paths {
                    let merged = Workspace::merge_file(
                        left.files.get(&path).unwrap_or(&FileState::Absent),
                        right.files.get(&path).unwrap_or(&FileState::Absent),
                    );
                    ws.files.insert(path, merged);
                }
            }
            I::Exit { .. } => {
                // 以降の命令は失敗経路では実行されない．到達性を条件なしには证明できない．
                after_exit = true;
            }
            // `mkdir -p` の directory は regular file でないので workspace の file 状態を作らない。
            // `cat … 2>/dev/null || true` は読みだけなので file 状態を変えない。
            I::MakeDir { .. } | I::ObserveExisting { .. } => {}
            // Read・Observe・Assert系・代入・output/env・表示は file を変更しない．
            _ => {}
        }
    }
}

/// job 全体で追跡し得る path を先に集める（過大に取ることで，見落としによる閉包を避ける）．
fn job_universe(job: &crate::ir::Job) -> BTreeSet<String> {
    let mut out = BTreeSet::new();
    for step in &job.steps {
        let directory = step.working_directory.as_deref();
        for op in &step.operations {
            match op {
                Operation::Write { path }
                | Operation::Remove { path }
                | Operation::Read { path } => {
                    out.insert(path.clone());
                }
                Operation::Copy { from, to } => {
                    out.extend([from.clone(), to.clone()]);
                }
                Operation::Download { path, .. } => {
                    out.insert(path.clone());
                }
                Operation::Cache { path, .. } => {
                    out.insert(path.clone());
                }
                Operation::Upload { paths, .. } => {
                    out.extend(paths.iter().cloned());
                }
                Operation::Program { program } => {
                    collect_program_paths(&program.instructions, directory, &mut out);
                }
                _ => {}
            }
        }
    }
    out.iter()
        .filter_map(|p| workspace_path(p))
        // root そのものは file ではないので一致集合から除く．
        .filter(|p| p != "/workspace")
        .collect()
}

fn collect_program_paths(items: &[I], directory: Option<&str>, out: &mut BTreeSet<String>) {
    for item in items {
        match item {
            I::Write { path, .. }
            | I::WriteIfAbsent { path, .. }
            | I::Read { path, .. }
            | I::Digest { path, .. }
            | I::Observe { path }
            | I::Remove { path, .. }
            | I::AssertFile { path, .. }
            | I::AssertRegex { path, .. } => {
                // 静的に決まらないpathも，閉包を主張する妨げとして素の文字列で残す．
                out.insert(match resolved_path(path, directory) {
                    Some(path) => path,
                    None => format!("UNRESOLVED:{path:?}"),
                });
            }
            // `cat … 2>/dev/null || true` の引数も job の追跡 universe へ含める（読んでいないpathを
            // 見落としにして hashFiles の閉包を主張しない）．`MakeDir` の directory は file でないので
            // 含めない．
            I::ObserveExisting { paths } => {
                for path in paths {
                    out.insert(match resolved_path(path, directory) {
                        Some(path) => path,
                        None => format!("UNRESOLVED:{path:?}"),
                    });
                }
            }
            I::Copy { from, to } => {
                for p in [from, to] {
                    out.insert(match resolved_path(p, directory) {
                        Some(path) => path,
                        None => format!("UNRESOLVED:{p:?}"),
                    });
                }
            }
            I::Branch { yes, no, .. } => {
                collect_program_paths(yes, directory, out);
                collect_program_paths(no, directory, out);
            }
            _ => {}
        }
    }
}

/// `${{ ... }}` の中身を分類する．既存の動的 selector は `Dynamic` にして従来経路へ戻す．
fn classify(expr: &str) -> Piece {
    let expr = expr.trim();
    if expr.eq_ignore_ascii_case("runner.os") {
        return Piece::RunnerOs;
    }
    if let Some(patterns) = hash_files_args(expr) {
        return Piece::HashFiles(Call { patterns });
    }
    if expr.to_ascii_lowercase().starts_with("hashfiles") {
        // 引数に式・関数・オプション物件を含む hashFiles は，原本で値を固定できない．
        // 他の未対応式とは違い，key 解決側の未決定として理由を残す（レビュー HK-1）．
        return Piece::HashFilesInvalid;
    }
    if crate::expression::step_output_template(&format!("${{{{{expr}}}}}")).is_some() {
        return Piece::Dynamic;
    }
    Piece::Unsupported
}

/// `hashFiles('a', 'b')` の引数literal列を，書いた順に取り出す．引数は単一引用符で完全に
/// 囲まれた literal だけを受け取る（レビュー HK-1: `env.LOCK` のような式を file 名だと推測して
/// 一致0件を derived にしない）．引用符の直後に語の文字が来る形（`'a'b'`）は GitHub の式では
/// literal 連結になるが，本節の原本で意味を固定できないので unknown に落とす．
fn hash_files_args(expr: &str) -> Option<Vec<String>> {
    let text = expr.trim();
    let rest = text
        .strip_prefix("hashFiles")
        .or_else(|| text.strip_prefix("hashfiles"))?
        .trim();
    let mut chars = rest.chars().peekable();
    if chars.next()? != '(' {
        return None;
    }
    let mut patterns = Vec::new();
    loop {
        while matches!(chars.peek(), Some(' ') | Some('\t')) {
            chars.next();
        }
        // 引用符で始まらない token（`env.LOCK` などの context 参照・関数・演算子）は拒否．
        if chars.next()? != '\'' {
            return None;
        }
        let mut value = String::new();
        loop {
            let c = chars.next()?;
            if c == '\'' {
                // 引用符の直後が空白・`,`・`)` のときだけ終端として受け，他は推測しない．
                match chars.peek() {
                    Some(' ') | Some('\t') | Some(',') | Some(')') => break,
                    Some(_) | None => return None,
                }
            }
            value.push(c);
        }
        // 0长度 literal（`''`）は runner 側の扱いを固定できていないので未決定へ．
        if value.is_empty() {
            return None;
        }
        patterns.push(value);
        while matches!(chars.peek(), Some(' ') | Some('\t')) {
            chars.next();
        }
        //`,` のほか，区切りなしで並んだ2つの引用符（`'a' 'b'`）も解釈を推測しない．
        match chars.next()? {
            ',' => continue,
            ')' => break,
            _ => return None,
        }
    }
    while matches!(chars.peek(), Some(' ') | Some('\t')) {
        chars.next();
    }
    if chars.next().is_some() {
        return None;
    }
    Some(patterns)
}

/// key テンプレートを構成要素へ分解する．`${{ }}` 外の文字列は静的部分として保つ．
fn pieces(text: &str) -> Vec<Piece> {
    let mut out = Vec::new();
    let mut rest = text;
    while let Some(start) = rest.find("${{") {
        if start > 0 {
            out.push(Piece::Literal(rest[..start].to_owned()));
        }
        let Some(end) = expansion::expression_end(rest, start + 3) else {
            out.push(Piece::Literal(rest[start..].to_owned()));
            return out;
        };
        out.push(classify(&rest[start + 3..end]));
        rest = &rest[end + 2..];
    }
    if !rest.is_empty() {
        out.push(Piece::Literal(rest.to_owned()));
    }
    out
}

/// 呼び1つ分の一致集合を模型から集める．Err は入力矛盾，Unproven は未決定理由．
enum Gap {
    /// 供給内容と模型内容が食い違う等，黙って進められない入力矛盾．
    Mismatch(String),
    /// 整合を確認できない．unknown として残す．
    Unproven(&'static str),
}

/// pattern に一致し得る workspace path を，検索 root 順に集める．
fn call_patterns(call: &Call) -> Result<Vec<Pattern>, Gap> {
    let mut patterns = Vec::new();
    for raw in &call.patterns {
        patterns.push(Pattern::parse(raw).ok_or(Gap::Unproven("pattern-unsupported"))?);
    }
    Ok(patterns)
}

/// 供給した一致 file 一覧を模型の値と突き合わせる．供給単独を正解値にはしない（IMP-1）．
fn check_declared(
    site: &str,
    patterns: &[Pattern],
    ws: &Workspace,
    declared: &[crate::ir::CacheKeyFile],
) -> Result<(), Gap> {
    if declared.is_empty() {
        return Ok(());
    }
    for file in declared {
        let path = match workspace_path(&file.path) {
            Some(path) => path,
            None => {
                return Err(Gap::Mismatch(format!(
                    "{site}: 供給pathを模型のworkspace pathへ変換できません: {}",
                    file.path
                )));
            }
        };
        if !selects_file(patterns, &path)? {
            return Err(Gap::Mismatch(format!(
                "{site}: 供給fileがpatternに一致しません: {}",
                file.path
            )));
        }
        let content = match ws.files.get(&path) {
            Some(FileState::Known(content)) => content,
            Some(FileState::Open) => return Err(Gap::Unproven("supplied-content-unconfirmed")),
            Some(FileState::Absent) => {
                return Err(Gap::Mismatch(format!(
                    "{site}: 供給fileが評価点で存在しません: {}",
                    file.path
                )));
            }
            None => {
                return Err(Gap::Mismatch(format!(
                    "{site}: 模型が追跡していないfileを供給しました: {}",
                    file.path
                )));
            }
        };
        let digest = format!("{:x}", Sha256::digest(content.as_bytes()));
        if let Some(supplied) = file.content.as_deref()
            && supplied != content
        {
            return Err(Gap::Mismatch(format!(
                "{site}: 供給contentが模型の内容と不一致です: {}",
                file.path
            )));
        }
        if let Some(supplied) = file.digest.as_deref()
            && supplied != digest
        {
            return Err(Gap::Mismatch(format!(
                "{site}: 供給digestが模型の内容から計算した値と不一致です: {}",
                file.path
            )));
        }
    }
    Ok(())
}

/// 模型が数え上げた一致集合と，宣言した一覧が完全に一致するかを両方向で確かめる．
fn check_complete(
    site: &str,
    declared: &[crate::ir::CacheKeyFile],
    matched: &[String],
) -> Result<(), Gap> {
    if declared.is_empty() {
        return Ok(());
    }
    let same = declared.len() == matched.len()
        && matched.iter().all(|path| {
            declared
                .iter()
                .any(|d| workspace_path(&d.path).as_deref() == Some(path.as_str()))
        });
    if !same {
        return Err(Gap::Mismatch(format!(
            "{site}: 供給した一致file一覧が模型の一致集合と食い違います（模型側 {matched:?}）"
        )));
    }
    Ok(())
}

fn relative_segments(path: &str) -> Vec<String> {
    path.trim_start_matches("/workspace/")
        .split('/')
        .filter(|p| !p.is_empty())
        .map(str::to_owned)
        .collect()
}

/// restore 操作が初期在庫 1 件を選び得るか（レビュー HK-2）．ここでは key をまだ解決していないので，
/// `${{ }}` を含む key は選別できず，どの在庫が復元されるか決めない（全件を候補に置く）．
/// 実行内保存（`SaveSource`）にも同じ判定を使う．保存側 key が未解決なら照合不能なので，
/// 不一致にはせず「取得元になり得る」として開いた側に残す（レビュー HK-2R-KEY）．
fn could_restore(key: &str, restore_keys: &[String], saved: &str) -> bool {
    if key.contains("${{")
        || saved.contains("${{")
        || restore_keys.iter().any(|prefix| prefix.contains("${{"))
    {
        return true;
    }
    crate::cache::key_rank(saved, key, restore_keys).is_some()
}

fn match_call(call: &Call, ws: &Workspace) -> Result<(String, Vec<String>, bool), Gap> {
    if let Some(reason) = ws.taint {
        return Err(Gap::Unproven(reason));
    }
    let patterns = call_patterns(call)?;
    // `internal-pattern-helper.js getSearchPaths` と同じ手順: 既に含めた同一 root を落とし，
    // candidate（後続 pattern の root を含む全 root）に祖先があればその root は検索しない．
    // 子孫側を残すと同じ file を2回 hash するので，祖先優先を候補集合に対して行う．
    let candidates: Vec<String> = patterns.iter().map(Pattern::search_root).collect();
    let mut roots: Vec<String> = Vec::new();
    for root in &candidates {
        if roots.contains(root) {
            continue;
        }
        let mut current = root.as_str();
        let mut ancestor = false;
        while let Some((head, _)) = current.rsplit_once('/') {
            if head.is_empty() || candidates.iter().any(|other| other == head) {
                ancestor = !head.is_empty();
                break;
            }
            current = head;
        }
        if ancestor {
            continue;
        }
        roots.push(root.clone());
    }
    let mut digests = Vec::new();
    let mut matched: Vec<String> = Vec::new();
    for root in roots {
        let mut present: Vec<(String, String)> = Vec::new();
        let mut open = false;
        for (path, state) in &ws.files {
            if path != &root && !path.starts_with(&format!("{root}/")) {
                continue;
            }
            if !selects_file(&patterns, path)? {
                continue;
            }
            match state {
                FileState::Absent => {}
                FileState::Known(text) => present.push((path.clone(), text.clone())),
                FileState::Open => open = true,
            }
        }
        if open {
            return Err(Gap::Unproven("match-set-open"));
        }
        // restore で評価点より後に現れ得る file を「無い」と数えない（レビュー HK-2）。
        // pattern と交差するときだけ未決定へ落とし、交差しない領域の解決は閉じたまま保つ。
        for (path, content) in &ws.possible {
            if path != &root && !path.starts_with(&format!("{root}/")) {
                continue;
            }
            if !selects_file(&patterns, path)? {
                continue;
            }
            if let Some(FileState::Known(have)) = ws.files.get(path) {
                if content.as_ref().is_some_and(|text| text == have) {
                    continue; // 同じ内容で既に追跡済みの path
                }
            }
            return Err(Gap::Unproven("restore-open-member"));
        }
        for region in &ws.regions {
            for pattern in &patterns {
                let search = pattern.search_root();
                if region == &search
                    || region.starts_with(&format!("{search}/"))
                    || search.starts_with(&format!("{region}/"))
                {
                    return Err(Gap::Unproven("restore-open-region"));
                }
            }
        }
        // 1つの path は検索1回で1度だけ yield される（internal-globber.js の file 節は
        // patternHelper.match の bitmask を1回判定するだけ）．複数の pattern に同時に合う
        // file を2回 hash しないよう，ここで重ねて出た分を落とす．
        present.dedup_by(|a, b| a.0 == b.0);
        // 同じ検索 root 内の兄弟順は `fs.promises.readdir` 順に依存し，固定原本に根拠がない．
        if present.len() > 1 {
            return Err(Gap::Unproven("order-unverified"));
        }
        for (path, text) in present {
            let digest = Sha256::digest(text.as_bytes());
            digests.push(digest.to_vec());
            matched.push(path);
        }
    }
    if digests.is_empty() {
        // 一致0件の runner 側戻り値は空文字（`hasMatch` が立たない経路）．
        return Ok((String::new(), matched, true));
    }
    let mut hasher = Sha256::new();
    for digest in digests {
        hasher.update(digest);
    }
    Ok((format!("{:x}", hasher.finalize()), matched, false))
}

/// 評価点1つ分の解決．入力矛盾は Err，根拠不足は Unresolved で未決定を残す．
fn resolve_site(
    job: &crate::ir::Job,
    template: &str,
    ws: &Workspace,
    assumption: Option<&CacheKeyAssumption>,
    per_call: &[Vec<crate::ir::CacheKeyFile>],
) -> Result<KeyState, String> {
    let parts = pieces(template);
    if !parts.iter().any(|p| {
        matches!(
            p,
            Piece::HashFiles(_) | Piece::HashFilesInvalid | Piece::RunnerOs
        )
    }) {
        // hashFiles を含まない指定には触れない．既存の静的照合と動的 selector の意味を保つ（IMP-5）．
        return Ok(KeyState::Untouched);
    }
    if parts.iter().any(|p| matches!(p, Piece::Dynamic)) {
        // 他の動的式を1つでも含む key は解決しない．既存の候補列挙と診断に任せる（IMP-3）．
        return Ok(KeyState::Unresolved {
            template: template.into(),
            reason: "dynamic-selector",
        });
    }
    let calls: Vec<&Call> = parts
        .iter()
        .filter_map(|p| match p {
            Piece::HashFiles(call) => Some(call),
            _ => None,
        })
        .collect();
    let hash_files = assumption.map(|a| a.hash_files.as_slice()).unwrap_or(&[]);
    let site = assumption
        .map(|a| format!("cache_keys: {}", site_of(a)))
        .unwrap_or_else(|| "cache_keys:".to_owned());
    if !hash_files.is_empty() && hash_files.len() != calls.len() {
        return Err(format!(
            "{site}: hash_filesの件数がhashFiles呼びの件数と合いません（key側の呼び数 {}）",
            calls.len()
        ));
    }
    // 宣言した pattern 列は，key に書いた hashFiles の引数と値・順で一致しなければならない（E7）．
    for (index, call) in calls.iter().enumerate() {
        let Some(declared) = hash_files.get(index) else {
            continue;
        };
        let declared: Vec<String> = declared
            .patterns
            .iter()
            .map(|pattern| pattern.trim().to_owned())
            .collect();
        if declared != call.patterns {
            return Err(format!(
                "{site}: hash_files[{index}].patterns が key に書いた hashFiles の引数と一致しません（key側 {:#?}）",
                call.patterns
            ));
        }
    }
    // 一致集合の規則自体が platform しだいで決まる（`internal-pattern.js` は `nocase: IS_WINDOWS`
    // と root regexp の `'i'` を Windows でだけ有効にする）．Windows runnerでは大文字小文字の差で
    // 一致集合が変わるので解決しない．OSが導けない runner も同じ理由で未決定に残す．
    if !calls.is_empty() {
        if job.runner_os.is_empty() || job.runner_os == "Unknown" {
            return Ok(KeyState::Unresolved {
                template: template.into(),
                reason: "runner-os-unknown",
            });
        }
        if job.runner_os.eq_ignore_ascii_case("Windows") {
            return Ok(KeyState::Unresolved {
                template: template.into(),
                reason: "case-insensitive-fs",
            });
        }
    }
    let mut out = String::new();
    let mut level = Level::Derived;
    let mut notes = Vec::new();
    let mut call_index = 0usize;
    let mut empty_match = false;
    for part in &parts {
        match part {
            Piece::Literal(text) => out.push_str(text),
            Piece::RunnerOs => {
                if job.runner_os.is_empty() || job.runner_os == "Unknown" {
                    return Ok(KeyState::Unresolved {
                        template: template.into(),
                        reason: "runner-os-unknown",
                    });
                }
                out.push_str(&job.runner_os);
                notes.push(format!("runner.os={}", job.runner_os));
            }
            Piece::HashFiles(call) => {
                let declared = per_call
                    .get(call_index)
                    .map(|v| v.as_slice())
                    .unwrap_or(&[]);
                let patterns = match call_patterns(call) {
                    Ok(patterns) => patterns,
                    // pattern の形が確認できないときは未決定に残す．モデル生成そのものを止めない
                    // （改修前は未解決 selector として模型を作っていたので，意味を変えない＝IMP-5）．
                    Err(Gap::Mismatch(message)) => return Err(message),
                    Err(Gap::Unproven(reason)) => {
                        return Ok(KeyState::Unresolved {
                            template: template.into(),
                            reason,
                        });
                    }
                };
                // 供給一覧は模型の既知内容と突き合わせにだけ使う．食い違いは入力矛盾，
                // 模型側が未確定のときは未決定へ落とす（供給だけで derived にはしない）．
                if let Err(gap) = check_declared(&site, &patterns, ws, declared) {
                    match gap {
                        Gap::Mismatch(message) => return Err(message),
                        Gap::Unproven(reason) => {
                            return Ok(KeyState::Unresolved {
                                template: template.into(),
                                reason,
                            });
                        }
                    }
                }
                match match_call(call, ws) {
                    Ok((aggregate, paths, empty)) => {
                        // `files: []` は「この呼びの全一致一覧が空」という明示の宣言．模型側で一致が
                        // 決まるなら供給入力の矛盾なので reject する（レビュー HK-5: 空の一覧で既存の
                        // 一致を隠さない）．模型側が未決定のときは上の match_call で未決定へ落ちる．
                        if !hash_files.is_empty() && declared.is_empty() && !paths.is_empty() {
                            return Err(format!(
                                "{site}: hash_files[{call_index}].files が空（全一致一覧が空）なのに，模型では {} が一致します",
                                paths.join(", ")
                            ));
                        }
                        if let Err(gap) = check_complete(&site, declared, &paths) {
                            match gap {
                                Gap::Mismatch(message) => return Err(message),
                                Gap::Unproven(reason) => {
                                    return Ok(KeyState::Unresolved {
                                        template: template.into(),
                                        reason,
                                    });
                                }
                            }
                        }
                        out.push_str(&aggregate);
                        empty_match |= empty;
                        if empty {
                            notes.push("一致file 0件で集約値は空文字".into());
                        } else {
                            notes.push(format!("一致file {}", paths.join(",")));
                        }
                    }
                    // 根拠不足は未決定へ落とし，供給だけで derived にはしない．
                    Err(Gap::Mismatch(message)) => return Err(message),
                    Err(Gap::Unproven(reason)) => {
                        return Ok(KeyState::Unresolved {
                            template: template.into(),
                            reason,
                        });
                    }
                }
                if assumption.is_some_and(|a| a.match_set == "premise") {
                    level = Level::Conditional;
                }
                call_index += 1;
            }
            Piece::Dynamic => unreachable!("dynamic は先行検査で戻る"),
            // 引数を解读できない hashFiles は，推測で file 名や空一致に確定せず未決定に残す
            // （レビュー HK-1）．他の未対応式と同じ理由語で診断へ残す．
            Piece::HashFilesInvalid | Piece::Unsupported => {
                return Ok(KeyState::Unresolved {
                    template: template.into(),
                    reason: "expression-unsupported",
                });
            }
        }
    }
    if let Some(value) = assumption.and_then(|a| a.value.as_deref()) {
        if value != out {
            return Err(format!(
                "{site}: 供給valueがテンプレート全体を再構築した値と不一致です（再構築値 {out}）"
            ));
        }
    }
    Ok(KeyState::Resolved {
        template: template.into(),
        text: out,
        level,
        note: notes.join(" / "),
        empty: empty_match,
    })
}

/// 評価点のキーを `run`・展開後 job ID・step・input で特定し，入力の使い残しを残さない．
/// 宣言が指す評価点．どの検査でも同じ接頭辞を診断文へ付けて，場所を特定できるようにする．
fn site_of(entry: &CacheKeyAssumption) -> String {
    format!(
        "{} の run{} job{} step{} {}",
        entry.id, entry.run, entry.job, entry.step, entry.input
    )
}

fn assumption_site(
    c: &Compiler,
    entry: &CacheKeyAssumption,
) -> Result<(usize, usize, usize), String> {
    // どの検査でも，宣言が指そうとした評価点（run・job・step・input）を必ず診断文へ残す．
    let site = format!("cache_keys: {}", site_of(entry));
    if !(entry.input == "key" || entry.input.starts_with("restore-keys[")) {
        return Err(format!(
            "{site}: inputが不正です（key または restore-keys[<n>]）"
        ));
    }
    let slot = match entry.input.as_str() {
        "key" => 0usize,
        other => {
            other
                .trim_start_matches("restore-keys[")
                .trim_end_matches(']')
                .parse::<usize>()
                .map_err(|_| format!("{site}: restore-keys の index が不正です"))?
                + 1
        }
    };
    let run = entry.run;
    if run >= c.input.workflows.len() {
        return Err(format!("{site}: runがありません（workflows配列の添字）"));
    }
    if let Some(workflow) = entry.workflow.as_deref() {
        let w = &c.input.workflows[run];
        if w.id != workflow && w.name != workflow {
            return Err(format!(
                "{site}: run {run} のworkflowが一致しません: {workflow}"
            ));
        }
    }
    // 展開後job名が複数に該当する場合は、評価点を1点に絞れないので入力矛盾として止める
    // （2 workflow を同じ job 名で渡したときに先頭を黙って選ばない）。
    let candidates: Vec<usize> = c
        .input
        .jobs
        .iter()
        .enumerate()
        .filter(|(_, job)| job.run == run && job.id == entry.job)
        .map(|(index, _)| index)
        .collect();
    let j = match candidates.as_slice() {
        [] => {
            return Err(format!(
                "{site}: 展開後jobがありません（matrix展開後は展開後IDを指定）"
            ));
        }
        [one] => *one,
        many => {
            return Err(format!(
                "{site}: 展開後job名が {} 件に該当します（run {run} の job {} を一意に指定してください）",
                many.len(),
                entry.job
            ));
        }
    };
    let step = c
        .input
        .jobs
        .get(j)
        .and_then(|job| job.steps.get(entry.step))
        .ok_or_else(|| format!("{site}: stepがありません"))?;
    let cache = step.operations.iter().find_map(|op| match op {
        Operation::Cache {
            key, restore_keys, ..
        } => Some((key, restore_keys)),
        _ => None,
    });
    let Some((key, restore_keys)) = cache else {
        return Err(format!("{site}: cache操作がないstepです"));
    };
    let template = if slot == 0 {
        key
    } else {
        restore_keys
            .get(slot - 1)
            .ok_or_else(|| format!("{site}: restore-keys列にこのindexがありません"))?
    };
    if !template.contains("hashFiles") && !template.contains("runner.os") {
        return Err(format!("{site}: 解決対象の式がありません（{template}）"));
    }
    if entry.match_set != "model" && entry.match_set != "premise" {
        return Err(format!(
            "{site}: match_setはmodel/premiseを指定してください"
        ));
    }
    if (entry.match_set == "premise" || entry.value.is_some()) && entry.hash_files.is_empty() {
        return Err(format!(
            "{site}: match_set=premise または value の供給には hash_files が必須です"
        ));
    }
    Ok((j, entry.step, slot))
}

impl Compiler {
    /// key と restore-keys を評価点ごとに解決し，診断へ derived/conditional/unknown を残す．
    pub(crate) fn resolve_cache_keys(&mut self) -> Result<(), String> {
        let mut sites: BTreeMap<(usize, usize, usize), usize> = BTreeMap::new();
        for (index, entry) in self.restrictions.cache_keys.iter().enumerate() {
            let site = assumption_site(self, entry)?;
            if sites.insert(site, index).is_some() {
                return Err(format!(
                    "cache_keys: {} の指定が別の宣言と重複しています（1評価点1宣言）",
                    site_of(entry)
                ));
            }
        }
        // 供給 file 宣言の形（E6・E7）を，モデルを作る前に評価点つきで検査する．
        for entry in self.restrictions.cache_keys.iter() {
            let site = format!("cache_keys: {}", site_of(entry));
            if entry.id.trim().is_empty() {
                return Err(format!("{site}: id が空です"));
            }
            for call in entry.hash_files.iter() {
                if call.patterns.is_empty() {
                    return Err(format!("{site}: hash_files.patterns が空です"));
                }
                for file in call.files.iter() {
                    match (file.content.as_deref(), file.digest.as_deref()) {
                        (Some(_), Some(_)) => {
                            return Err(format!(
                                "{site}: {} は content と digest の同時指定です（排他指定）",
                                file.path
                            ));
                        }
                        (None, None) => {
                            return Err(format!(
                                "{site}: {} は content か digest のいずれかを指定してください",
                                file.path
                            ));
                        }
                        (None, Some(digest)) => {
                            if digest.len() != 64
                                || !digest
                                    .chars()
                                    .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
                            {
                                return Err(format!(
                                    "{site}: {} の digest は64桁の小文字hexとしてください",
                                    file.path
                                ));
                            }
                        }
                        (Some(content), None) => {
                            if content.is_empty() {
                                return Err(format!(
                                    "{site}: {} の content が空です（空内容を表す指定には空ではない指定が必要です）",
                                    file.path
                                ));
                            }
                        }
                    }
                }
            }
        }
        // restore の取得元になり得る宣言保存を先に集める（レビュー HK-2R）。job 間順は needs
        // 依存まで解像しないので、別jobの保存は位置に関係なく取得元として数える（保守側）。
        let mut saves: Vec<SaveSource> = Vec::new();
        for (job_index, job) in self.input.jobs.iter().enumerate() {
            for (step_index, step) in job.steps.iter().enumerate() {
                for op in &step.operations {
                    if let Operation::Cache {
                        key, save: true, ..
                    } = op
                    {
                        saves.push(SaveSource {
                            job: job_index,
                            step: step_index,
                            key: key.clone(),
                        });
                    }
                }
            }
        }
        let mut used: BTreeSet<usize> = BTreeSet::new();
        for j in 0..self.input.jobs.len() {
            let universe = job_universe(&self.input.jobs[j]);
            let mut ws = Workspace {
                files: universe
                    .iter()
                    .map(|p| (p.clone(), FileState::Absent))
                    .collect(),
                possible: BTreeMap::new(),
                regions: BTreeSet::new(),
                taint: None,
            };
            let steps = self.input.jobs[j].steps.len();
            for s in 0..steps {
                let mut states: Vec<((usize, usize, usize), KeyState)> = Vec::new();
                {
                    let job = &self.input.jobs[j];
                    for (slot, template) in cache_templates(job, s) {
                        let assumption = sites
                            .get(&(j, s, slot))
                            .map(|index| &self.restrictions.cache_keys[*index]);
                        if assumption.is_some() {
                            used.insert(sites[&(j, s, slot)]);
                        }
                        let per_call: Vec<Vec<crate::ir::CacheKeyFile>> = assumption
                            .map(|a| a.hash_files.iter().map(|c| c.files.clone()).collect())
                            .unwrap_or_default();
                        let state = resolve_site(job, &template, &ws, assumption, &per_call)?;
                        if !matches!(state, KeyState::Untouched) {
                            states.push(((j, s, slot), state));
                        }
                    }
                }
                for ((j, s, slot), state) in states {
                    self.report_key(j, s, slot, &state);
                    self.key_states.insert((j, s, slot), state);
                }
                // この step の効果を，後続評価点向けの workspace 状態へ重ねる．
                let step = &self.input.jobs[j].steps[s];
                apply_step(
                    step,
                    &self.restrictions.cache_inventory,
                    &saves,
                    (j, s),
                    &mut ws,
                );
            }
        }
        for (index, entry) in self.restrictions.cache_keys.iter().enumerate() {
            if !used.contains(&index) {
                return Err(format!(
                    "cache_keys: {} の宣言が使われませんでした（key解決に使えない指定です）",
                    site_of(entry)
                ));
            }
        }
        Ok(())
    }

    /// `--saturation` の保存签名 SaveSig は、保存 key を評価点で静的に解いた代表 object を
    /// 元に構成している。key が解けない保存操作を含む入力では、その代表 object が未解決の
    /// テンプレート名になり、飽和の正当化（非上書き・非到達）が及ばない範囲へ黙って広がる。
    /// そこでモデルを作る前の明示的な入力エラーとして拒否する（レビュー HK-3）。
    /// 有限 selector 由来の未解決は既存の検査が別理由で拒否し、非空在庫との併用拒否もそのまま保つ。
    pub(crate) fn reject_unresolved_saturation_save_keys(&self) -> Result<(), String> {
        for (j, job) in self.input.jobs.iter().enumerate() {
            for (s, step) in job.steps.iter().enumerate() {
                if !step
                    .operations
                    .iter()
                    .any(|op| matches!(op, Operation::Cache { save: true, .. }))
                {
                    continue;
                }
                if let Some(KeyState::Unresolved { template, reason }) =
                    self.key_states.get(&(j, s, 0))
                {
                    return Err(format!(
                        "--saturation: run{} job{} step{} の cache 保存 key が未解決（{reason}）です。SaveSig は key を評価点で静的に解いた代表 object から作るため、解けない保存 key を含む入力では飽和モデルの前提を示せません（元テンプレート {template}）。key を静的に解ける形にするか、飽和を無効化してください",
                        job.run, job.id, s
                    ));
                }
            }
        }
        Ok(())
    }

    /// key の `hashFiles` が引用符付き literal で名指しする file path（job添字と `/workspace` 配下）．
    /// 内容追跡を同じ file identity へ結ぶために使い，glob・`?` を含む pattern は含めない
    /// （一致集合は解決側の専用の追跡で決める）（レビュー HK-4）．
    pub(crate) fn key_hashed_files(&self) -> BTreeSet<(usize, String)> {
        let mut out = BTreeSet::new();
        for (j, job) in self.input.jobs.iter().enumerate() {
            for step in &job.steps {
                for op in &step.operations {
                    let Operation::Cache { key, .. } = op else {
                        continue;
                    };
                    for piece in pieces(key) {
                        let Piece::HashFiles(call) = piece else {
                            continue;
                        };
                        for raw in &call.patterns {
                            if let Some(path) =
                                Pattern::parse(raw).and_then(|pattern| pattern.literal)
                            {
                                out.insert((j, path));
                            }
                        }
                    }
                }
            }
        }
        out
    }

    /// 照合側は解決後文字列を使い，未決定のときは元テンプレートをそのまま返す．
    pub(crate) fn cache_key_text(&self, j: usize, s: usize, slot: usize, template: &str) -> String {
        match self.key_states.get(&(j, s, slot)) {
            Some(KeyState::Resolved {
                template: owner,
                text,
                ..
            }) if owner == template => text.clone(),
            _ => template.to_owned(),
        }
    }

    fn report_key(&mut self, j: usize, s: usize, slot: usize, state: &KeyState) {
        let (job_id, run, source) = {
            let job = &self.input.jobs[j];
            (job.id.clone(), job.run, job.steps[s].source.clone())
        };
        let ep = format!(
            "run{} job{} step{} {}",
            run,
            job_id,
            s,
            if slot == 0 {
                "key".to_owned()
            } else {
                format!("restore-keys[{}]", slot - 1)
            }
        );
        match state {
            KeyState::Untouched => {}
            KeyState::Resolved {
                text,
                level,
                note,
                empty,
                ..
            } => {
                let (code, label) = match level {
                    Level::Derived => ("hashfiles-key-derived", "derived"),
                    Level::Conditional => ("hashfiles-key-conditional", "conditional"),
                };
                self.input.diagnostic(
                    code,
                    &source,
                    &format!("{ep}: {label} key={text}（{note}）．模型内の一致集合だけで閉じた範囲であり，実環境のworkspaceの網羅性は主張しない"),
                );
                if *empty {
                    self.input.diagnostic(
                        "hashfiles-empty-match",
                        &source,
                        &format!("{ep}: 一致file 0件で集約値は空文字．keyがprefixだけになり既存Cacheへ前方一致し得る"),
                    );
                }
            }
            KeyState::Unresolved { reason, template } => {
                self.input.diagnostic(
                    "hashfiles-key-unknown",
                    &source,
                    &format!(
                        "{ep}: keyを1値に解決できない（{reason}）．元テンプレート {template} をそのまま使い，候補は0のままにし，不一致とは区別して未決定を残す"
                    ),
                );
            }
        }
    }
}

/// step の key と restore-keys のテンプレートを，slot 番号付きで順に返す．
fn cache_templates(job: &crate::ir::Job, s: usize) -> Vec<(usize, String)> {
    let mut out = Vec::new();
    for op in &job.steps[s].operations {
        if let Operation::Cache {
            key, restore_keys, ..
        } = op
        {
            out.push((0usize, key.clone()));
            for (index, prefix) in restore_keys.iter().enumerate() {
                out.push((index + 1, prefix.clone()));
            }
        }
    }
    out
}

/// step が workspace へ及ぼす効果を重ねる．評価点より後の変更は，その時点の値を返さない．
/// モデル内に宣言された cache 保存操作のうち、他の restore の取得元になり得るもの（レビュー HK-2R）。
/// member 列（保存時点で archive に入っていた file 一式）は追跡していないため、key が合い得る
/// 保存が1つでもあるなら、その restore 先は閉じた集合にできない。
#[derive(Debug, Clone)]
struct SaveSource {
    job: usize,
    step: usize,
    key: String,
}

fn apply_step(
    step: &crate::ir::Step,
    inventory: &[crate::ir::CacheInventoryEntry],
    saves: &[SaveSource],
    at: (usize, usize),
    ws: &mut Workspace,
) {
    // `if` 付きと continue-on-error 付きは，効果が届く経路と届かない経路を分ける．
    let condition = step.condition.trim();
    let conditional = (!condition.is_empty() && condition != "TRUE") || step.continue_on_error;
    let directory = step.working_directory.as_deref();
    for op in &step.operations {
        match op {
            Operation::Program { program } => {
                apply_program(&program.instructions, conditional, directory, ws);
            }
            // IRレベルの Write・Copy は内容を持たないので，存在だけDeterministicに反映する．
            Operation::Write { path } => {
                ws.set(path, FileState::Open);
            }
            Operation::Copy { to, .. } => {
                ws.set(to, FileState::Open);
            }
            Operation::Remove { path } => {
                ws.set(
                    path,
                    if conditional {
                        FileState::Open
                    } else {
                        FileState::Absent
                    },
                );
            }
            Operation::Read { .. } | Operation::Upload { .. } | Operation::NoEffect => {}
            // merge サブAction は一時 dir で合成し workspace の file を変えない（merge-artifacts.ts L21・L89-95）。合成物が
            // 配下を開くのは、それを download したときの Download 側である。
            Operation::MergeArtifacts { .. } => {}
            Operation::Download { path, .. } => {
                // 取得内容は保存元しだいで既知でなく，配下の file 列も列挙できない（レビュー HK-2）．
                // 単一 path を Open にするだけでは配下を閉じた集合にならないので，領域として開く．
                ws.open_region(path);
            }
            // restore は宣言された member 以外も領域へ作り得るため，領域配下だけを閉じない．
            // 領域の外へ書込みはしないので，領域外の一致集合まで未決定にしない．
            Operation::Cache {
                path,
                restore,
                key,
                restore_keys,
                ..
            } if *restore => {
                ws.restore_region(path, key, restore_keys, inventory, saves, at);
            }
            Operation::Cache { .. } => {}
            Operation::Checkout => ws.open_all("checkout"),
            Operation::Opaque { .. } => ws.open_all("opaque-processing"),
            Operation::FileCandidate { .. } => {} // 観測のみ．更新は同じstepのOpaqueが担う．
            Operation::Unsupported { .. } => ws.open_all("unsupported-action"),
            Operation::SetupCache { .. } => ws.open_all("setup-cache"),
        }
    }
}
