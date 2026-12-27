//! 閉じたShell契約を順序付きのguardへ下げる．Shellプロセスは起動しない．
//! 同じstep内の更新は局所frameに重ね，最後に1つのnext式へまとめる．
use super::{Compiler, ContentUse, MemberSnapshot};
use crate::{
    artifact_path,
    ir::Operation,
    shell::{Instruction as I, Program, Value},
    smv::{and, atom, not, or},
};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;
fn valid_repository_name(repo: &str) -> bool {
    repo.len() <= 256
        && repo.split_once('/').is_some_and(|(owner, name)| {
            !owner.is_empty()
                && !matches!(name, "" | "." | "..")
                && owner
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-')
                && name
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        })
}

static SHELL_VARIABLE: LazyLock<regex::Regex> =
    LazyLock::new(|| regex::Regex::new(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?").unwrap());
pub(super) const OTHER: &str = "__unrepresented_content__";
#[derive(Clone)]
struct Frame {
    // キーはShell変数名，値はその変数を表すSMV式である．
    locals: BTreeMap<String, String>,
    // 同じ変数の内容が未信頼入力に依存する条件を，値とは別に保存する．
    origins: BTreeMap<String, String>,
    // 未信頼であることと，Artifact/Cacheを経由したことを混同しない．
    shared: BTreeMap<String, String>,
    // 現在のbranchへ進む判断に影響したデータの由来を保持する．
    control: String,
    shared_control: String,
    // 命令を処理するたびに更新し，後続命令が更新後の値を読めるようにする．
    state: BTreeMap<String, String>,
    // この命令まで失敗・exitせずに進める経路だけをtrueにする．
    alive: String,
    // exit 0の経路はaliveをfalseにしても成功として残す．
    completed: String,
}

#[derive(Default)]
struct ContentChecks {
    // 同一の内容式を同じ方法で読んだ場合は，別のShell変数でも同じ値になる．
    reads: BTreeMap<(String, bool), String>,
    outcomes: BTreeMap<String, BTreeMap<usize, String>>,
    characters: BTreeMap<String, BTreeMap<String, String>>,
}

pub(super) struct FileLengthCheck {
    step: usize,
    length: usize,
    choice: String,
}
// Literalはそのままの文字列，Templateは後で変数を解決する文字列として扱う．
fn raw(v: &Value) -> &str {
    match v {
        Value::Literal(s) | Value::Template(s) => s,
    }
}
fn path(raw: &str) -> String {
    crate::parser::workspace_path(raw).unwrap_or_else(|| format!("INVALID:{raw}"))
}

// runの相対pathだけを作業directoryへ結び付け，Actionのpathや絶対pathには適用しない．
fn run_path(raw: &str, directory: Option<&str>) -> String {
    let raw = raw.trim();
    match directory {
        Some(directory) if !raw.is_empty() && !raw.starts_with('/') => {
            path(&format!("{directory}/{raw}"))
        }
        _ => path(raw),
    }
}

// server_url は同じサーバー内で不変．式で直接比較するURLを，
// step出力と同じ有限値域に入れる．その他はOTHERに残す．
fn server_literals(expr: &crate::expression::Expr, domain: &mut BTreeSet<String>) {
    use crate::expression::Expr;
    match expr {
        Expr::Text(value) if value.starts_with("https://") || value.starts_with("http://") => {
            domain.insert(value.clone());
        }
        Expr::Equal(x, y, _) | Expr::Or(x, y) | Expr::And(x, y) => {
            server_literals(x, domain);
            server_literals(y, domain);
        }
        Expr::Not(inner) => server_literals(inner, domain),
        _ => {}
    }
}

// Shellで比較される分岐名も区別しておく．条件を評価するのは既存のSMV式．
pub(super) fn branch_literals(step: &crate::ir::Step, names: &mut BTreeSet<String>) {
    fn context(v: &Value, step: &crate::ir::Step) -> Option<String> {
        let text = raw(v);
        if let Some(rest) = text.strip_prefix('$')
            && !rest.starts_with("{{")
            && matches!(v, Value::Template(_))
        {
            let var = rest
                .strip_prefix('{')
                .and_then(|v| v.strip_suffix('}'))
                .unwrap_or(rest);
            if !crate::expression::is_legal_keyword(var) {
                return None;
            }
            if let Some(setting) = step.env.get(var) {
                return context(&Value::Literal(setting.clone()), step);
            }
            return match var {
                "GITHUB_HEAD_REF" => Some("github.head_ref".into()),
                "GITHUB_BASE_REF" => Some("github.base_ref".into()),
                _ => None,
            };
        }
        let inner = text.trim().strip_prefix("${{")?.strip_suffix("}}")?.trim();
        Some(inner.to_owned())
    }
    fn walk(step: &crate::ir::Step, items: &[I], names: &mut BTreeSet<String>) {
        for op in items {
            if let I::Branch {
                left,
                right,
                yes,
                no,
                ..
            } = op
            {
                for (a, b) in [(left, right), (right, left)] {
                    if let Some(key) = context(a, step)
                        && !raw(b).contains('$')
                        && !raw(b).is_empty()
                    {
                        use crate::expression::Expr;
                        names.extend(crate::expression::branch_literals(&Expr::Equal(
                            Box::new(Expr::Reference(key)),
                            Box::new(Expr::Text(raw(b).into())),
                            true,
                        )));
                    }
                }
                walk(step, yes, names);
                walk(step, no, names);
            }
        }
    }
    for op in &step.operations {
        if let Operation::Program { program } = op {
            walk(step, &program.instructions, names);
        }
    }
}

fn shell_bindings(step: &crate::ir::Step) -> BTreeMap<String, String> {
    let mut env = step.shell_roots.clone();
    env.extend(step.env.clone());
    env
}
// 宣言時点で確定するenvだけをpathへ埋め込み，未定義変数を空文字へ置換しない．
fn expand_static(v: &Value, env: &BTreeMap<String, String>) -> Option<String> {
    if let Value::Literal(s) = v {
        return Some(s.clone());
    }
    let mut out = String::new();
    let s = raw(v);
    let mut chars = s.chars().peekable();
    while let Some(c) = chars.next() {
        if c != '$' {
            out.push(c);
            continue;
        }
        let braces = chars.peek() == Some(&'{');
        if braces {
            chars.next();
        }
        let mut key = String::new();
        while chars
            .peek()
            .is_some_and(|c| c.is_ascii_alphanumeric() || *c == '_')
        {
            key.push(chars.next().unwrap());
        }
        if key.is_empty() || (braces && chars.next() != Some('}')) {
            return None;
        }
        out.push_str(env.get(&key)?);
    }
    Some(out)
}
// 分岐の両側で使うpathを先に集め，同じfileを1つの状態変数へ対応付ける．
fn visit_paths(
    items: &[I],
    env: &mut BTreeMap<String, String>,
    directory: Option<&str>,
    out: &mut BTreeSet<String>,
) -> Result<(), String> {
    for item in items {
        match item {
            I::Assign { variable, value } => {
                if let Some(v) = expand_static(value, env) {
                    env.insert(variable.clone(), v);
                } else {
                    env.remove(variable);
                }
            }
            I::Write { path: p, .. }
            | I::WriteIfAbsent { path: p, .. }
            | I::Read { path: p, .. }
            | I::Digest { path: p, .. }
            | I::Observe { path: p }
            | I::Remove { path: p, .. }
            | I::AssertFile { path: p }
            | I::AssertRegex { path: p, .. } => {
                let expanded = expand_static(p, env)
                    .ok_or_else(|| format!("Shellのpathを有限候補へ解決できません: {}", raw(p)))?;
                out.insert(run_path(&expanded, directory));
            }
            // `cat <path>… 2>/dev/null || true` の引数も読むfileとして宣言する（設計 R1b）。
            // `MakeDir` の directory は regular file でないので宣言しない。`test -f <dir>` のような
            // 条件に変わることも無い（レビュー R1-IMP-4）。
            I::ObserveExisting { paths } => {
                for p in paths {
                    let expanded = expand_static(p, env).ok_or_else(|| {
                        format!("Shellのpathを有限候補へ解決できません: {}", raw(p))
                    })?;
                    out.insert(run_path(&expanded, directory));
                }
            }
            I::Copy { from, to } => {
                for p in [from, to] {
                    let expanded = expand_static(p, env).ok_or("動的copy pathは契約外です")?;
                    out.insert(run_path(&expanded, directory));
                }
            }
            I::Branch { yes, no, .. } => {
                let mut a = env.clone();
                let mut b = env.clone();
                visit_paths(yes, &mut a, directory, out)?;
                visit_paths(no, &mut b, directory, out)?;
                env.retain(|k, v| a.get(k) == Some(v) && b.get(k) == Some(v));
            }
            _ => {}
        }
    }
    Ok(())
}
impl Compiler {
    /// YAML内のliteralと明示内容から有限な値集合を作り，上限超過を入力エラーにする．
    pub(super) fn prepare_scalars(&mut self) -> Result<(), String> {
        self.track_digests = self
            .input
            .jobs
            .iter()
            .flat_map(|j| &j.steps)
            .flat_map(|s| &s.operations)
            .any(|op| matches!(op,Operation::Program{program} if program.requires_digest()));
        // 内容を追跡する入力をここで決める（prepare_contents は宣言だけ行う）。
        // `hashFiles` を含む Cache key も file の内容を消費するので、Program が内容を読まない
        // 入力でも内容状態を宣言する（レビュー HK-4：算出した key と file 内容の関係を模型状態として
        // 観測できるようにする）。key 解決そのものは専用の workspace 追跡で別に決める。
        // `--trace-uses` を渡した入力は読取り site の内容観測が `{path}_content` を参照するので、
        // `cat` だけの入力もここに含まれる（レビュー RC-2：静的 key + `cat` で内容追跡が始まらない）。
        let trace_uses = self.restrictions.trace_uses;
        self.track_contents = self
            .input
            .jobs
            .iter()
            .flat_map(|j| &j.steps)
            .flat_map(|s| &s.operations)
            .any(|op| match op {
                Operation::Program { program } => {
                    program.requires_content() || (trace_uses && program.reads_content_for_uses())
                }
                Operation::Cache {
                    key, restore_keys, ..
                } => std::iter::once(key.as_str())
                    .chain(restore_keys.iter().map(String::as_str))
                    .any(|text| text.to_ascii_lowercase().contains("hashfiles")),
                _ => false,
            });
        self.scalars.insert("a".repeat(40));
        self.scalars.extend(
            [
                "",
                "true",
                "false",
                OTHER,
                "publish=true\n",
                "publish=false\n",
                "untrusted\n",
                "main\n",
            ]
            .into_iter()
            .map(str::to_string),
        );
        for job in &self.input.jobs {
            for guard in
                std::iter::once(&job.condition).chain(job.steps.iter().map(|step| &step.condition))
            {
                if guard.contains("http") {
                    server_literals(&crate::expression::parse(guard), &mut self.scalars);
                }
            }
            // needs経由の定数も後続のfileやoutputへ格納できるよう，先に有限domainへ加える．
            self.scalars.extend(
                job.outputs
                    .values()
                    .filter_map(|raw| crate::expression::literal_template(raw)),
            );
            self.scalars
                .extend(job.env.values().filter(|v| !v.contains("${{")).cloned());
            for step in &job.steps {
                self.scalars.extend(
                    step.matrix_output_rows
                        .iter()
                        .flat_map(|row| row.values().cloned()),
                );
                self.scalars.extend(step.shell_roots.values().cloned());
                // 先行stepでの文字列連結がotherに潰れないよう，照合する絶対パスも保持する．
                self.scalars.extend(
                    step.path_inputs
                        .iter()
                        .filter(|arg| arg.value.starts_with('/'))
                        .map(|arg| arg.value.clone()),
                );
                self.scalars
                    .extend(step.env.values().filter(|v| !v.contains("${{")).cloned());
                for op in &step.operations {
                    if let Operation::Program { program } = op {
                        self.scalars.extend(program.literals());
                        if self.track_contents {
                            // 内容を追跡する入力は、file への書込み値が content domain の必要値。
                            self.scalars.extend(program.write_payloads());
                        }
                    }
                }
            }
        }
        // 明示内容の候補を黙って切らず，空集合・不明run・同じpathの重複を入力エラーにする．
        let mut seen = BTreeSet::new();
        for f in &self.restrictions.files {
            if f.contents.is_empty() {
                return Err("file内容候補は1件以上必要です".into());
            }
            let owners: Vec<_> = self
                .input
                .workflows
                .iter()
                .enumerate()
                .filter(|(_, w)| w.id == f.run || w.name == f.run)
                .map(|(i, _)| i)
                .collect();
            if owners.len() != 1 {
                return Err(format!("file条件のrunがありません: {}", f.run));
            }
            if path(&f.path).starts_with("INVALID:") {
                return Err("file条件のpathが研究範囲外です".into());
            }
            if f.contents.iter().any(|s| s.len() > 65536 || s == OTHER) {
                return Err("file内容は65536 byte以下とし，内部のother記号は使用できません".into());
            }
            if !seen.insert((owners[0], path(&f.path))) {
                return Err("file条件のpathが重複しています".into());
            }
            self.scalars.extend(f.contents.clone());
        }
        // 初期 remote Cache 在庫の内容候補も同じ有限 domain で扱う。trim・digest の像を閉じる前に
        // 加えないと、復元 file 側が在庫の値を参照できない。
        self.prepare_inventory_scalars()?;
        // 実行記録で得られた値だけを有限値域へ追加する．run名を実際の番号に代用しない．
        if let Some(repo) = &self.restrictions.github_repository {
            if !valid_repository_name(repo) {
                return Err("github_repository は owner/repository 形式で指定してください".into());
            }
            self.scalars.insert(repo.clone());
        }
        let mut ids = BTreeSet::new();
        for run in &self.restrictions.runs {
            if run
                .github_head_repository
                .as_deref()
                .is_some_and(|name| !valid_repository_name(name))
            {
                return Err(
                    "github_head_repository は owner/repository 形式で指定してください".into(),
                );
            }
            if run
                .github_head_sha
                .as_ref()
                .is_some_and(|sha| sha.len() != 40 || !sha.bytes().all(|c| c.is_ascii_hexdigit()))
            {
                return Err("github_head_sha は40桁の16進文字列で指定してください".into());
            }
            if let Some(id) = &run.github_run_id {
                if id.starts_with('0')
                    || !id.bytes().all(|b| b.is_ascii_digit())
                    || id.parse::<u64>().is_err()
                    || !ids.insert(id)
                {
                    return Err(
                        "github_run_id は異なる実行ごとに一意な正の十進文字列が必要です".into(),
                    );
                }
                self.scalars.insert(id.clone());
            }
        }
        // trimとdigestの像を先に宣言し，後で生成するcaseの列挙値を閉じる．
        let originals = self.scalars.clone();
        for s in &originals {
            if s != OTHER {
                self.scalars.insert(s.replace(['\r', '\n'], ""));
                self.scalars.insert(s.trim_end_matches('\n').into());
                if self.track_digests {
                    self.scalars
                        .insert(format!("{:x}", Sha256::digest(s.as_bytes())));
                }
            }
        }
        if self.scalars.len() > 256 {
            return Err("内容・outputの有限domain上限256を超えました".into());
        }
        self.ts
            .constants
            .extend(self.scalars.iter().map(|s| atom(s)));
        Ok(())
    }
    pub(super) fn scalar_domain(&self) -> String {
        format!(
            "{{{}}}",
            self.scalars
                .iter()
                .map(|s| atom(s))
                .collect::<Vec<_>>()
                .join(", ")
        )
    }
    pub(super) fn declare_output_slot(&mut self, j: usize, s: usize, key: String, source: &str) {
        let symbol = format!("output_j{j}_s{s}_{}", atom(&key));
        self.ts.declare(
            &symbol,
            "VAR",
            &self.scalar_domain(),
            Some(&atom("")),
            source,
        );
        for suffix in ["_untrusted", "_shared"] {
            self.ts.boolean(&format!("{symbol}{suffix}"), false, source);
        }
        self.slots.insert((j, s, key), symbol);
    }
    /// file，step output，job内envの保存先を先に宣言する．ここでは操作を実行しない．
    pub(super) fn prepare_program(
        &mut self,
        j: usize,
        s: usize,
        program: &Program,
    ) -> Result<(), String> {
        let mut files = BTreeSet::new();
        let mut static_env = shell_bindings(&self.input.jobs[j].steps[s]);
        static_env.retain(|key, _| {
            !self.dynamic_env.contains_key(&(j, key.clone()))
                || self.input.jobs[j].steps[s].env_overrides.contains_key(key)
        });
        visit_paths(
            &program.instructions,
            &mut static_env,
            self.input.jobs[j].steps[s].working_directory.as_deref(),
            &mut files,
        )?;
        for p in files {
            if p.starts_with("INVALID:") {
                return Err(format!("Shell pathが研究範囲外です: {p}"));
            }
            self.file(j, &p);
        }
        let (outputs, env) = program.slots();
        let source = self.input.jobs[j].steps[s].source.clone();
        for key in outputs {
            self.declare_output_slot(j, s, key, &source);
        }
        for key in env {
            let symbol = format!("env_j{j}_{}", atom(&key));
            let initial = self.input.jobs[j]
                .env
                .get(&key)
                .cloned()
                .unwrap_or_default();
            self.ts.declare(
                &symbol,
                "VAR",
                &self.scalar_domain(),
                Some(&atom(&initial)),
                &source,
            );
            for suffix in ["_untrusted", "_shared"] {
                self.ts
                    .boolean(&format!("{symbol}{suffix}"), false, &source);
            }
            self.dynamic_env.insert((j, key), symbol);
        }
        Ok(())
    }
    pub(super) fn selected_directories<'a>(
        &'a self,
        job: usize,
        obj: &'a super::SharedObject,
    ) -> impl Iterator<Item = &'a String> {
        self.cache_directories
            .iter()
            .filter_map(move |((owner, p), flag)| {
                (*owner == job && artifact_path::cache_directory(&obj.patterns, p) == Some(true))
                    .then_some(flag)
            })
    }

    /// ディレクトリをファイルに変換しない．宣言時は観測対象の選定だけを行い，
    /// 実際の存在は mkdir の実行位置で記録する（後の exit 1 でも残る）．
    pub(super) fn prepare_cache_directories(&mut self) {
        fn collect(items: &[I], dir: Option<&str>, paths: &mut BTreeSet<String>) {
            for item in items {
                match item {
                    I::MakeDir {
                        path: Value::Literal(p),
                    } if !p.contains(['*', '?', '[', '{', '}', ';', '#']) => {
                        let name = run_path(p, dir);
                        if !name.starts_with("INVALID:") {
                            paths.insert(name);
                        }
                    }
                    I::Branch { yes, no, .. } => {
                        collect(yes, dir, paths);
                        collect(no, dir, paths);
                    }
                    _ => {}
                }
            }
        }
        for (j, job) in self.input.jobs.iter().enumerate() {
            let caches: Vec<_> = self
                .objects
                .iter()
                .filter(|o| o.job == Some(j) && o.cache)
                .collect();
            if caches.is_empty() {
                continue;
            }
            for (s, step) in job.steps.iter().enumerate() {
                let mut paths = BTreeSet::new();
                for op in &step.operations {
                    if let Operation::Program { program } = op {
                        collect(
                            &program.instructions,
                            step.working_directory.as_deref(),
                            &mut paths,
                        );
                    }
                }
                for p in paths {
                    if caches.iter().any(|obj| {
                        (obj.post || obj.step.is_some_and(|at| s < at))
                            && artifact_path::cache_directory(&obj.patterns, &p) == Some(true)
                    }) {
                        let name = format!("cache_dir_j{j}_{}", atom(&p));
                        if self
                            .cache_directories
                            .insert((j, p.clone()), name.clone())
                            .is_none()
                        {
                            self.ts.boolean(&name, false, &p);
                        }
                    }
                }
            }
        }
    }

    /// 空相対名を「このファイル自身」と呼べる保存元だけを選ぶ．read, rm, 未知処理，
    /// 保存後の書込みは根拠にしない．観測器の作成条件であり，実際の存在判定には使わない．
    pub(super) fn explicit_cache_file(&self, job: usize, obj: &super::SharedObject) -> bool {
        if !obj.cache
            // 絶対名に対する順序付きの選択結果を見る。別の除外指定が
            // 末尾 / であっても，選ばれた通常ファイルの型は変わらない。
            || artifact_path::cache_selects(&obj.patterns, &obj.path) != Some(true)
            || self.files.keys().any(|(j, path)| {
                *j == job && path != &obj.path && artifact_path::is_within(path, &obj.path)
            })
        {
            return false;
        }
        self.closed_writer_before(job, obj, &obj.path)
    }

    /// 検索開始点の親が通常ファイルになる候補を診断する。実行条件や
    /// 後続の削除で存在が変わり得るので Action の失敗自体は強制しない。
    pub(super) fn diagnose_search_parents(&mut self, job: usize, obj: &super::SharedObject) {
        let Some(step) = obj.step else { return };
        let roots: BTreeSet<_> = obj
            .patterns
            .iter()
            .filter(|p| !artifact_path::is_excluded(p))
            .filter_map(|p| artifact_path::search_path(p))
            .collect();
        let mut warned = BTreeSet::new();
        let mut blockers = Vec::new();
        for path in &roots {
            // 親が検索起点なら，子はそこから列挙される。個別の stat は行わない。
            if roots
                .iter()
                .any(|p| p != path && artifact_path::is_within(path, p))
            {
                continue;
            }
            let mut current = path.as_str();
            while let Some((parent, _)) = current.rsplit_once('/') {
                if parent.is_empty() {
                    break;
                }
                if self.files.contains_key(&(job, parent.to_owned()))
                    && self.closed_writer_before(job, obj, parent)
                    && warned.insert(parent)
                {
                    blockers.push(self.files[&(job, parent.to_owned())].clone());
                    let source = self.input.jobs[job].steps[step].source.clone();
                    self.input.diagnostic(
                        "selector-parent-file",
                        &source,
                        &format!("検索起点 {path} の親 {parent} に通常ファイルの書込みがある．ENOTDIR の可能性があり，選択結果を空集合と断定できない"),
                    );
                }
                current = parent;
            }
        }
        if !blockers.is_empty() {
            self.selector_errors.insert(obj.id.clone(), or(blockers));
        }
    }

    fn closed_writer_before(&self, job: usize, obj: &super::SharedObject, target: &str) -> bool {
        let Some(at) = obj.step else { return false };
        let mut writer = false;
        let end = if obj.post { usize::MAX } else { at };
        for (s, step) in self.input.jobs[job].steps.iter().enumerate().take(end) {
            for op in &step.operations {
                match op {
                    Operation::Opaque { .. }
                    | Operation::Unsupported { .. }
                    | Operation::Checkout
                    | Operation::Download { .. } => return false,
                    Operation::Cache {
                        restore: true,
                        lookup: false,
                        ..
                    } if s != at || self.objects.iter().any(|o| o.cache && o.id != obj.id) => {
                        return false;
                    }
                    Operation::Write { path } | Operation::Copy { to: path, .. } => {
                        writer |= path == target
                    }
                    Operation::Program { program } => {
                        // 代入の順序，分岐に依存しない最上位の固定pathのみ採用．
                        for x in &program.instructions {
                            if let I::Write {
                                path: Value::Literal(p),
                                ..
                            }
                            | I::Copy {
                                to: Value::Literal(p),
                                ..
                            } = x
                            {
                                writer |= run_path(p, step.working_directory.as_deref()) == target;
                            }
                        }
                    }
                    _ => {}
                }
            }
        }
        writer
    }
    /// 単一fileとして使うpathを抽出し，Artifactのbasenameとdirectory memberを区別する．
    pub(super) fn program_regular_files(&self) -> BTreeSet<(usize, String)> {
        let mut all = BTreeSet::new();
        for (j, job) in self.input.jobs.iter().enumerate() {
            for step in &job.steps {
                for op in &step.operations {
                    if let Operation::Program { program } = op {
                        let mut paths = BTreeSet::new();
                        let _ = visit_paths(
                            &program.instructions,
                            &mut shell_bindings(step),
                            step.working_directory.as_deref(),
                            &mut paths,
                        );
                        all.extend(paths.into_iter().map(|p| (j, p)));
                    }
                }
            }
        }
        all
    }
    /// 内容を参照する入力にだけ内容状態を追加し，digestを使わない入力にはdigest状態を増やさない．
    /// 内容を追跡するかどうかの判定は `prepare_scalars`（domain を決める場所）で行う．
    pub(super) fn prepare_contents(&mut self) {
        if !self.track_contents {
            return;
        }
        // 在庫・由来と同じfile identityへ内容を結び，同じ読取りの値を再抽選しない．
        for n in self.files.values() {
            for suffix in ["content", "digest"] {
                if suffix == "digest" && !self.track_digests {
                    continue;
                }
                self.ts.declare(
                    &format!("{n}_{suffix}"),
                    "VAR",
                    &self.scalar_domain(),
                    Some(&atom("")),
                    n,
                );
            }
        }
        for m in &self.members {
            for suffix in ["content", "digest"] {
                if suffix == "digest" && !self.track_digests {
                    continue;
                }
                // 宣言 object の保存 snapshot は空文字から始め、保存時に source file 側へ写す。
                // 初期 remote Cache 在庫は初期状態から入力候補のいずれかを取るので、空文字へ
                // 固定しない（候補は prepare_initial_member_states の INIT 制約で絞る）。
                let initial = if m.initial { None } else { Some(atom("")) };
                self.ts.declare(
                    &format!("{}_{suffix}", m.presence),
                    "VAR",
                    &self.scalar_domain(),
                    initial.as_deref(),
                    &m.object,
                );
            }
        }
        self.prepare_initial_member_states();
    }
    // IVARは遷移ごとの候補であり，選んだ値をfile VARへ保存してから繰り返し参照する．
    fn choice(&mut self, prefix: &str, values: &BTreeSet<String>) -> String {
        let name = format!("{prefix}_{}", self.serial);
        self.serial += 1;
        self.ts.input(
            &name,
            &format!(
                "{{{}}}",
                values
                    .iter()
                    .map(|v| atom(v))
                    .collect::<Vec<_>>()
                    .join(", ")
            ),
        );
        name
    }
    // 既知byte列はSHA256を計算し，otherのdigestだけを明示された未知候補へ残す．
    // 初期 remote Cache 在庫の member も、初期状態で選んだ内容と対応する digest を結ぶために使う。
    pub(super) fn digest_expr(&self, value: &str, unknown: &str) -> String {
        let mut s = String::from("case ");
        for text in &self.scalars {
            if text != OTHER {
                let hash = format!("{:x}", Sha256::digest(text.as_bytes()));
                if self.scalars.contains(&hash) {
                    s.push_str(&format!("{value} = {} : {}; ", atom(text), atom(&hash)));
                }
            }
        }
        s.push_str(&format!("TRUE : {unknown}; esac"));
        s
    }
    /// 同じrun/pathの明示候補があればそれを使い，なければ不完全な有限抽象化として診断する．
    pub(super) fn unknown_contents(&mut self, j: usize, n: &str, guard: &str) {
        if !self.track_contents {
            return;
        }
        let r = self.input.jobs[j].run;
        let w = &self.input.workflows[r];
        let p = self
            .files
            .iter()
            .find(|(_, v)| *v == n)
            .unwrap()
            .0
            .1
            .clone();
        let explicit = self
            .restrictions
            .files
            .iter()
            .find(|f| (f.run == w.id || f.run == w.name) && path(&f.path) == p);
        let values = explicit
            .map(|f| f.contents.iter().cloned().collect())
            .unwrap_or_else(|| self.scalars.clone());
        if explicit.is_none() {
            self.input.diagnostic("content-abstraction",&p,"未知内容は有限の観測候補とotherで表す．otherの検査結果を含む反例は可能性であり，具体的な攻撃入力を保証しない");
        }
        let content = self.choice("content_choice", &values);
        let symbol = format!("{n}_content");
        self.content_changed(&symbol, guard);
        self.ts.update(&symbol, guard.into(), content.clone());
        if !self.track_digests {
            return;
        }
        let hashes = self
            .scalars
            .iter()
            .filter(|s| s.len() == 64 && s.bytes().all(|c| c.is_ascii_hexdigit()))
            .cloned()
            .chain(std::iter::once(OTHER.into()))
            .collect();
        let hash = self.choice("digest_choice", &hashes);
        let digest = self.digest_expr(&content, &hash);

        self.ts.update(&format!("{n}_digest"), guard.into(), digest);
    }
    /// 保存時の内容をobject側へコピーし，その後のworkspace変更から独立させる．
    pub(super) fn snapshot_contents(&mut self, m: &MemberSnapshot, guard: &str) {
        if !self.track_contents {
            return;
        }
        // 具体名を持つ未知の子も同じ workspace から複写する．
        if let Some(n) = m.source_file.as_ref().or(m.ws_file.as_ref()) {
            for suffix in ["content", "digest"] {
                if suffix == "digest" && !self.track_digests {
                    continue;
                }
                self.ts.update(
                    &format!("{}_{suffix}", m.presence),
                    guard.into(),
                    format!("{n}_{suffix}"),
                );
            }
        } else {
            // Cache 初期在庫・飽和代表など ws file を持たない member: 従来どおり候補から選ぶ
            // （初期在庫 member は prepare_initial_member_states の INIT 制約で結ばれる）。
            let values = self.scalars.clone();
            let content = self.choice("unknown_member", &values);
            let digest = if self.track_digests {
                let hash = self.choice("unknown_member_digest", &values);
                Some(self.digest_expr(&content, &hash))
            } else {
                None
            };
            self.ts
                .update(&format!("{}_content", m.presence), guard.into(), content);
            if let Some(digest) = digest {
                self.ts
                    .update(&format!("{}_digest", m.presence), guard.into(), digest);
            }
        }
    }
    /// 取得先の相対pathと一致するmemberだけを復元し，取得のたびに内容を抽選し直さない．
    pub(super) fn restore_contents(
        &mut self,
        object: &str,
        destination: &str,
        p: &str,
        n: &str,
        guard: &str,
    ) {
        if !self.track_contents {
            return;
        }
        let relative = artifact_path::relative_to(p, destination);
        if let Some(m) = self
            .members
            .iter()
            .find(|m| m.object == object && m.relative_path == relative)
        {
            let presence = m.presence.clone();
            self.content_changed(&format!("{n}_content"), guard);
            for suffix in ["content", "digest"] {
                if suffix == "digest" && !self.track_digests {
                    continue;
                }
                self.ts.update(
                    &format!("{n}_{suffix}"),
                    guard.into(),
                    format!("{presence}_{suffix}"),
                );
            }
        }
    }
    // DEFINEで各中間式へ名前を付け，分岐や上書きの式が指数的に複製されることを避ける．
    fn define(&mut self, expr: String) -> String {
        let n = format!("shell_expr_{}", self.serial);
        self.serial += 1;
        self.ts.defines.insert(n.clone(), expr);
        n
    }
    // 同じstep内で更新済みなら局所frameの新しい値を返し，未更新なら遷移前のVARを参照する．
    fn state(frame: &Frame, n: &str) -> String {
        frame.state.get(n).cloned().unwrap_or(n.into())
    }
    // aliveがtrueの経路だけへ代入し，後の代入が前の代入を上書きする順序を保つ．
    fn put(&mut self, frame: &mut Frame, n: &str, value: String) {
        // 分岐の選択，先行する失敗と exit は alive に反映済み．同じファイルへ
        // 複数回書く場合は，いずれか一つでも実行されれば直接の復元元を失う．
        // step の最後に frame.state から各ファイルにつき一つだけ更新を発行する．
        if self.restrictions.trace_artifact_origins
            && n.starts_with("file_")
            && self.files.values().any(|name| name == n)
        {
            let index = self.ts.updates.get(n).map_or(0, Vec::len);
            self.shell_writes
                .entry(n.into())
                .or_default()
                .entry(index)
                .or_default()
                .push(frame.alive.clone());
        }
        // step自体ではなく，実際に書込み命令まで到達した経路でだけ長さの状態を更新する．
        if n.starts_with("file_") && n.ends_with("_content") {
            self.content_changed(n, &frame.alive);
        }
        let old = Self::state(frame, n);
        let expr = format!("case {} : {value}; TRUE : {old}; esac", frame.alive);
        let alias = self.define(expr);
        frame.state.insert(n.into(), alias);
    }
    // Shell変数は局所代入，step env，動的job env，静的envの順で解決する．
    fn shell_value(
        &mut self,
        j: usize,
        s: usize,
        v: &Value,
        frame: &Frame,
    ) -> Result<String, String> {
        // Actions式はShellの引用符の内側でも，Shellへ渡される前に評価される．
        if let Value::Literal(v) = v
            && !v.contains("${{")
        {
            return Ok(self.literal(v));
        }
        let text = raw(v);
        // Shellの引用がliteralでもActions式は展開する．式内部の変数名を
        // 二重にShell変数へ展開せず，echoが加える末尾改行を保持する．
        if matches!(v, Value::Literal(_)) {
            return self.env_value(j, text);
        }
        let mut rest = text;
        let mut parts = Vec::new();
        loop {
            let github = rest.find("${{");
            let var = SHELL_VARIABLE.captures(rest);
            if let Some(start) = github
                && var
                    .as_ref()
                    .is_none_or(|c| c.get(0).unwrap().start() > start)
            {
                let end = crate::expansion::expression_end(rest, start + 3)
                    .ok_or("閉じていないShell内のActions式です")?;
                parts.push((rest[..start].to_owned(), false));
                parts.push(self.expression_piece(j, &rest[start + 3..end]));
                rest = &rest[end + 2..];
                continue;
            }
            let Some(capture) = var else { break };
            let matched = capture.get(0).unwrap();
            parts.push((rest[..matched.start()].to_owned(), false));
            let key = &capture[1];
            let value = if let Some(value) = frame.locals.get(key) {
                value.clone()
            } else if key == "GITHUB_REPOSITORY"
                && let Some(repo) = &self.restrictions.github_repository
            {
                atom(repo)
            } else if key == "GITHUB_RUN_ID"
                && let Some(id) = self.restrict(self.input.jobs[j].run).github_run_id
            {
                atom(&id)
            } else if let Some(value) = self.input.jobs[j].steps[s].env_overrides.get(key).cloned()
            {
                self.env_value(j, &value)?
            } else if let Some(value) = self.dynamic_env.get(&(j, key.into())) {
                value.clone()
            } else if let Some(value) = self.input.jobs[j].steps[s].env.get(key).cloned() {
                self.env_value(j, &value)?
            } else if let Some(root) = self.input.jobs[j].steps[s].shell_roots.get(key) {
                atom(root)
            } else if matches!(key, "ImageVersion" | "ImageOS" | "HOME" | "USERPROFILE") {
                // 実際のrunner imageはYAMLで確定しない．同じjobでの再読取りは
                // 同一の値を用い，宣言済みのenv・局所変数を優先する．
                // HOME/USERPROFILEの文字列はマシン依存．OSの判定で選ばれない分岐にも
                // 式があるため，両変数が同じ値であるとも，空文字であるとも固定しない．
                let home = matches!(key, "HOME" | "USERPROFILE");
                let symbol = if home {
                    format!("runner_home_j{j}_{key}")
                } else {
                    format!("runner_image_j{j}_{key}")
                };
                if !self.ts.variables.contains_key(&symbol) {
                    let source = self.input.jobs[j].steps[s].source.clone();
                    self.condition(
                        key,
                        symbol.clone(),
                        self.scalars.iter().cloned().collect(),
                        source.clone(),
                        false,
                    );
                    self.input.diagnostic(
                        if home {
                            "runner-home-value"
                        } else {
                            "runner-image-value"
                        },
                        &source,
                        &format!("{key}はjobごとに固定した外部値．未設定と有限集合外の値を含む"),
                    );
                }
                symbol
            } else {
                let reference = match key {
                    "GITHUB_SERVER_URL" => "github.server_url",
                    "GITHUB_REF" => "github.ref",
                    "GITHUB_HEAD_REF" => "github.head_ref",
                    "GITHUB_BASE_REF" => "github.base_ref",
                    "GITHUB_EVENT_NAME" => "github.event_name",
                    _ => return Err(format!("Shell変数の値が未定義です: {key}")),
                };
                self.reference(j, reference)
                    .ok_or(format!("未対応context: {reference}"))?
            };
            parts.push((value, true));
            rest = &rest[matched.end()..];
        }
        if parts.is_empty() {
            return Ok(self.literal(text));
        }
        parts.push((rest.to_owned(), false));
        if parts.len() == 3 && parts[0].0.is_empty() && parts[2].0.is_empty() {
            return Ok(if parts[1].1 {
                parts[1].0.clone()
            } else {
                self.literal(&parts[1].0)
            });
        }
        self.concatenate_value(j, s, &parts)
    }

    // 引用された式の定数はそのまま照合する．部分文字列が変数の
    // 有限値域に単独で現れなくても，連結後の値なら追跡できる．
    fn expression_piece(&mut self, j: usize, raw: &str) -> (String, bool) {
        let expr = crate::expression::parse(raw);
        if let crate::expression::Expr::Text(text) = expr {
            (text, false)
        } else {
            (self.string_expr(j, &expr), true)
        }
    }

    fn concatenate_value(
        &mut self,
        j: usize,
        s: usize,
        parts: &[(String, bool)],
    ) -> Result<String, String> {
        // 連結結果が既知候補と等しくなる全分割を調べ，隣接変数や同じ変数の再利用も相関を保つ．
        fn matches(
            compiler: &mut Compiler,
            parts: &[(String, bool)],
            target: &str,
            scalars: &BTreeSet<String>,
            memo: &mut BTreeMap<(usize, String), String>,
        ) -> String {
            let key = (parts.len(), target.to_string());
            if let Some(value) = memo.get(&key) {
                return value.clone();
            }
            let value = match parts.split_first() {
                None => if target.is_empty() { "TRUE" } else { "FALSE" }.into(),
                Some(((part, false), tail)) => target
                    .strip_prefix(part)
                    .map(|rest| matches(compiler, tail, rest, scalars, memo))
                    .unwrap_or("FALSE".into()),
                Some(((part, true), tail)) => {
                    let mut alternatives = Vec::new();
                    for value in scalars.iter().filter(|value| value.as_str() != OTHER) {
                        if let Some(rest) = target.strip_prefix(value) {
                            let suffix = matches(compiler, tail, rest, scalars, memo);
                            if suffix != "FALSE" {
                                alternatives
                                    .push(and([format!("({part}) = {}", atom(value)), suffix]));
                            }
                        }
                    }
                    let expr = or(alternatives);
                    if expr == "FALSE" {
                        expr
                    } else {
                        compiler.define(expr)
                    }
                }
            };
            memo.insert(key, value.clone());
            value
        }
        // 同じ接尾辞の照合を共有し，変数を多数連結しても同じ部分式を増殖させない．
        let targets = self.scalars.clone();
        let mut scalars = targets.clone();
        scalars.extend(self.conditions.iter().flat_map(|c| c.domain.clone()));
        let mut memo = BTreeMap::new();
        let branches: Vec<_> = targets
            .iter()
            .filter(|value| value.as_str() != OTHER)
            .map(|value| {
                let guard = matches(self, parts, value, &scalars, &mut memo);
                format!("{guard} : {};", atom(value))
            })
            .collect();
        self.input.diagnostic(
            "scalar-concatenation",
            &self.input.jobs[j].steps[s].source.clone(),
            "有限集合外の文字列連結はotherとなる",
        );
        Ok(self.define(format!(
            "case {} TRUE : {}; esac",
            branches.join(" "),
            atom(OTHER)
        )))
    }

    fn env_value(&mut self, j: usize, value: &str) -> Result<String, String> {
        if !value.contains("${{") {
            return Ok(self.literal(value));
        }
        let mut parts = Vec::new();
        let mut rest = value;
        while let Some(start) = rest.find("${{") {
            parts.push((rest[..start].to_string(), false));
            let end =
                crate::expansion::expression_end(rest, start + 3).ok_or("閉じていないenv式です")?;
            parts.push(self.expression_piece(j, &rest[start + 3..end]));
            rest = &rest[end + 2..];
        }
        parts.push((rest.to_string(), false));
        if parts.len() == 3 && parts[0].0.is_empty() && parts[2].0.is_empty() {
            return Ok(if parts[1].1 {
                parts[1].0.clone()
            } else {
                self.literal(&parts[1].0)
            });
        }
        self.concatenate_value(j, self.evaluating_step.unwrap_or(0), &parts)
    }
    // 実hostのfilesystemは参照せず，宣言済みのモデル内pathだけを操作する．
    fn shell_path(
        &self,
        j: usize,
        s: usize,
        v: &Value,
        static_env: &BTreeMap<String, String>,
    ) -> Result<String, String> {
        let expanded = expand_static(v, static_env).ok_or("動的Shell pathは契約外です")?;
        let directory = self.input.jobs[j].steps[s].working_directory.as_deref();
        let p = run_path(&expanded, directory);
        self.files
            .get(&(j, p.clone()))
            .cloned()
            .ok_or_else(|| format!("宣言済みでないfile: {p} (step {s})"))
    }
    // 条件がfalseになった経路は以後の命令を止めるが，それまでのstate更新は取り消さない．
    fn require(&mut self, frame: &mut Frame, guard: String) {
        frame.alive = self.define(and([frame.alive.clone(), guard]));
    }
    /// file存在・共有物経由・未信頼な由来を同時に要求し，単なるローカルPR file読取りと区別する．
    /// 停止型ioの `cat`（`Instruction::Observe`）は frame.alive をそのまま guard に使う（意味を変えない）．
    fn observe(&mut self, j: usize, frame: &Frame, n: &str) {
        let alive = frame.alive.clone();
        self.observe_at(j, frame, n, &alive);
    }
    /// 読取りguardの「ここまで到達」条件を呼び出し側から受け取る版．`cat … 2>/dev/null || true` の
    /// 引数ごとの観測は，失敗しても親frameのaliveを落とさない局所条件を渡す（レビュー R1-IMP-1）．
    fn observe_at(&mut self, j: usize, frame: &Frame, n: &str, alive: &str) {
        let read = and([
            alive.into(),
            Self::state(frame, n),
            Self::state(frame, &format!("{n}_shared")),
            Self::state(frame, &format!("{n}_untrusted")),
        ]);
        let path = self
            .files
            .iter()
            .find(|(_, symbol)| symbol.as_str() == n)
            .map(|((_, path), _)| path.clone());
        // 内容観測は危険利用のguardと別立てにする．alive（＝この命令までのio成功）とfile存在だけ
        // を要求するので，trustedな復元物を読んだ場合も site 単位で残る（レビュー RC-2・RC2-C）．
        // 値は必ず frame 側の式を読む：同じ step 内の fallback 書込み直後でも、step前の VAR を参照すると
        // 書込み前の内容（初期の未知choice）を「読んだ値」として記録してしまう。
        let content = self.track_contents.then(|| ContentUse {
            guard: and([alive.into(), Self::state(frame, n)]),
            content: Self::state(frame, &format!("{n}_content")),
        });
        let site = self.observe_use_site(j, "file-read", path, read.clone(), content);
        if self.restrictions.trace_lineage.is_some() || self.restrictions.trace_received_reads {
            self.lineage_read(
                site,
                and([
                    alive.into(),
                    Self::state(frame, n),
                    Self::state(frame, &format!("{n}_shared")),
                ]),
                &read,
            );
        }
        self.ts.latch("untrusted_use", read.clone());
        let p = and([read, self.privilege(j, "any-write")]);
        self.ts.latch("privileged_untrusted_use", p.clone());
        self.ts.latch("possible_privileged_untrusted_use", p);
    }
    // 値の由来と，その値が共有物を経由したかを別々に伝える．literalで無条件に上書きした場合は古い由来を消せる．
    fn value_origin(&mut self, j: usize, s: usize, v: &Value, f: &Frame, shared: bool) -> String {
        if matches!(v, Value::Literal(text) if !text.contains("${{")) {
            return "FALSE".into();
        }
        let mut sources = Vec::new();
        let shell_text = if matches!(v, Value::Literal(_)) {
            String::new()
        } else {
            crate::expansion::rewrite_expressions(raw(v), |_| String::new())
        };
        for c in SHELL_VARIABLE.captures_iter(&shell_text) {
            let key = &c[1];
            let local = if shared { &f.shared } else { &f.origins };
            if let Some(v) = local.get(key) {
                sources.push(v.clone());
                continue;
            }
            if !self.input.jobs[j].steps[s].env_overrides.contains_key(key) {
                if let Some(n) = self.dynamic_env.get(&(j, key.into())) {
                    sources.push(format!(
                        "{n}_{}",
                        if shared { "shared" } else { "untrusted" }
                    ));
                    continue;
                }
            }
            if let Some(v) = self.input.jobs[j].steps[s].env.get(key).cloned() {
                sources.push(self.context_origin(j, &v, shared));
            }
        }
        sources.push(self.context_origin(j, raw(v), shared));
        or(sources)
    }
    fn context_origin(&mut self, j: usize, raw: &str, shared: bool) -> String {
        static CONTEXT: LazyLock<regex::Regex> = LazyLock::new(|| {
            regex::Regex::new(r"(?:steps|needs)\.[A-Za-z_][A-Za-z0-9_-]*\.outputs\.[A-Za-z_][A-Za-z0-9_-]*|env\.[A-Za-z_][A-Za-z0-9_]*").unwrap()
        });
        let mut result = Vec::new();
        for c in CONTEXT.find_iter(raw) {
            // job outputが式で計算されても，値の式とは別に元stepの由来を再帰的にたどる．
            if let Some(rest) = c.as_str().strip_prefix("needs.") {
                if let Some((id, key)) = rest.split_once(".outputs.") {
                    let owner = self.input.jobs.iter().position(|job| {
                        job.run == self.input.jobs[j].run
                            && job.id == id
                            && self.input.jobs[j].needs.contains(&job.id)
                    });
                    if let Some(owner) = owner {
                        if let Some(expr) = self.input.jobs[owner].outputs.get(key).cloned() {
                            // literal内にsteps等の文字列があっても，その出力の由来を受け継がない．
                            if crate::expression::literal_template(&expr).is_some() {
                                continue;
                            }
                            // ここから先は完了した依存先のjob出力を参照する．利用側の
                            // step番号やCompositeの内部束縛を生成側の参照に適用しない．
                            let caller = self.evaluating_step.take();
                            result.push(self.context_origin(owner, &expr, shared));
                            self.evaluating_step = caller;
                            continue;
                        }
                    }
                }
            }
            if let Some(n) = self.reference(j, c.as_str()) {
                let candidate = format!("{n}_{}", if shared { "shared" } else { "untrusted" });
                if self.ts.variables.contains_key(&candidate) {
                    result.push(candidate);
                }
            }
        }
        or(result)
    }
    // 他jobから受けた値や実行条件の利用も，同じ共有物由来の利用履歴へ接続する．
    fn derived_use(&mut self, j: usize, guard: &str, origin: String, shared: String) {
        let use_ = and([guard.into(), origin, shared]);
        self.observe_use_site(j, "value-or-control-use", None, use_.clone(), None);
        self.ts.latch("untrusted_use", use_.clone());
        let p = and([use_, self.privilege(j, "any-write")]);
        self.ts.latch("privileged_untrusted_use", p.clone());
        self.ts.latch("possible_privileged_untrusted_use", p);
    }
    /// 分岐後の2つのframeを条件式で1つへ戻す。`cond` が成立する側は `yes`、それ以外は `no` の値を使い，
    /// 非実行側の代入が混ざらないことを条件付き代入で保証する。`if` と `||` fallback で同じ規則を使う。
    /// 各片側は frame と静的 Shell 変数を組で受け取る（合流後も対応を混ぜない）。
    fn join_branch(
        &mut self,
        frame: &mut Frame,
        yes: (Frame, BTreeMap<String, String>),
        no: (Frame, BTreeMap<String, String>),
        cond: &str,
        static_env: &mut BTreeMap<String, String>,
    ) {
        let (a, ea) = yes;
        let (b, eb) = no;
        for k in a
            .state
            .keys()
            .chain(b.state.keys())
            .cloned()
            .collect::<BTreeSet<_>>()
        {
            let v = self.define(format!(
                "case {cond} : {}; TRUE : {}; esac",
                Self::state(&a, &k),
                Self::state(&b, &k)
            ));
            frame.state.insert(k, v);
        }
        for k in a
            .locals
            .keys()
            .chain(b.locals.keys())
            .cloned()
            .collect::<BTreeSet<_>>()
        {
            let v = self.define(format!(
                "case {cond} : {}; TRUE : {}; esac",
                a.locals.get(&k).cloned().unwrap_or(atom("")),
                b.locals.get(&k).cloned().unwrap_or(atom(""))
            ));
            frame.locals.insert(k, v);
        }
        for shared in [false, true] {
            let ma = if shared { &a.shared } else { &a.origins };
            let mb = if shared { &b.shared } else { &b.origins };
            for k in ma.keys().chain(mb.keys()).cloned().collect::<BTreeSet<_>>() {
                let v = self.define(format!(
                    "case {cond} : {}; TRUE : {}; esac",
                    ma.get(&k).cloned().unwrap_or("FALSE".into()),
                    mb.get(&k).cloned().unwrap_or("FALSE".into())
                ));
                if shared {
                    frame.shared.insert(k, v);
                } else {
                    frame.origins.insert(k, v);
                }
            }
        }
        frame.alive = self.define(or([a.alive, b.alive]));
        frame.completed = self.define(or([a.completed, b.completed]));
        static_env.retain(|k, v| ea.get(k) == Some(v) && eb.get(k) == Some(v));
    }
    /// 命令を順番にSMV式へ変換する．分岐はframeを複製し，条件で合流するため片側の値を混ぜない．
    fn instructions(
        &mut self,
        j: usize,
        s: usize,
        items: &[I],
        frame: &mut Frame,
        static_env: &mut BTreeMap<String, String>,
        checks: &mut ContentChecks,
    ) -> Result<(), String> {
        for item in items {
            // file操作ごとの失敗でそこで停止できるようにし，後続失敗時も成功済みprefixの効果を残す．
            // `cat … 2>/dev/null || true`（`ObserveExisting`）はここでは alive を落とさない．読取り失敗を
            // 表す入力は引数ごとの観測guardにだけ使い，後続の引数と後続行の実行条件へ伝えない
            // （レビュー R1-IMP-1）．
            if self.restrictions.operation_outcome != Some(true)
                && matches!(
                    item,
                    I::Write { .. }
                        | I::Read { .. }
                        | I::Digest { .. }
                        | I::Copy { .. }
                        | I::Remove { .. }
                        | I::Observe { .. }
                        | I::MakeDir { .. }
                        | I::AssertFile { .. }
                        | I::AssertRegex { .. }
                        | I::Output { .. }
                        | I::Environment { .. }
                )
            {
                let io = format!("shell_io_success_j{j}_s{s}_{}", self.serial);
                self.serial += 1;
                self.ts.input(&io, "boolean");
                self.require(frame, io);
            }
            match item {
                // 右辺を現在のframeで評価し，後の命令が同じ局所値を参照するように保存する．
                I::Assign { variable, value } => {
                    let origin = self.value_origin(j, s, value, frame, false);
                    let shared = self.value_origin(j, s, value, frame, true);
                    self.derived_use(j, &frame.alive, origin, shared);
                    let v = self.shell_value(j, s, value, frame)?;
                    let origin = self.value_origin(j, s, value, frame, false);
                    let shared = self.value_origin(j, s, value, frame, true);
                    frame.origins.insert(variable.clone(), origin);
                    frame.shared.insert(variable.clone(), shared);
                    frame.locals.insert(variable.clone(), v);
                    if let Some(v) = expand_static(value, static_env) {
                        static_env.insert(variable.clone(), v);
                    } else {
                        static_env.remove(variable);
                    }
                }
                // file不存在なら継続条件をfalseにし，存在すれば保存済み内容と由来を読む．
                I::Read {
                    variable,
                    path,
                    trim,
                } => {
                    let n = self.shell_path(j, s, path, static_env)?;
                    self.require(frame, Self::state(frame, &n));
                    self.observe(j, frame, &n);
                    let content = Self::state(frame, &format!("{n}_content"));
                    let v = checks
                        .reads
                        .entry((content.clone(), *trim))
                        .or_insert_with(|| {
                            let mut cases = Vec::new();
                            for v in &self.scalars {
                                let out = if *trim {
                                    v.replace(['\r', '\n'], "")
                                } else {
                                    v.trim_end_matches('\n').into()
                                };
                                if self.scalars.contains(&out) {
                                    cases.push(format!(
                                        "{content} = {} : {};",
                                        atom(v),
                                        atom(&out)
                                    ));
                                }
                            }
                            self.define(format!(
                                "case {} TRUE : {}; esac",
                                cases.join(" "),
                                atom(OTHER)
                            ))
                        });
                    frame.locals.insert(variable.clone(), v.clone());
                    frame.origins.insert(
                        variable.clone(),
                        Self::state(frame, &format!("{n}_untrusted")),
                    );
                    frame
                        .shared
                        .insert(variable.clone(), Self::state(frame, &format!("{n}_shared")));
                    static_env.remove(variable);
                }
                // digestの読取りは検査操作であり，内容の利用履歴とは区別する．
                // digest計算そのものは検査用読取りなので，内容利用のlatchには加えない．
                I::Digest { variable, path } => {
                    let n = self.shell_path(j, s, path, static_env)?;
                    self.require(frame, Self::state(frame, &n));
                    self.observe_use_site(
                        j,
                        "integrity-check",
                        Some(raw(path).into()),
                        frame.alive.clone(),
                        None,
                    );
                    frame
                        .locals
                        .insert(variable.clone(), Self::state(frame, &format!("{n}_digest")));
                    frame.origins.insert(
                        variable.clone(),
                        Self::state(frame, &format!("{n}_untrusted")),
                    );
                    frame.shared.insert(variable.clone(), "FALSE".into());
                    static_env.remove(variable);
                }
                I::Observe { path } => {
                    let n = self.shell_path(j, s, path, static_env)?;
                    self.require(frame, Self::state(frame, &n));
                    self.observe(j, frame, &n);
                }
                // `mkdir -p <dir>` の directory は regular file ではないので file 状態を作らない。
                // 直前に per-op の io 成功入力があるので、失敗時はそこで alive が落ち、连锁の後半は
                // 走らない（レビュー R1-IMP-4）。成功時は Cache 用のディレクトリだけを記録する。
                I::MakeDir { path } => {
                    let dir = self.input.jobs[j].steps[s].working_directory.as_deref();
                    if let Value::Literal(p) = path
                        && let Some(flag) = self.cache_directories.get(&(j, run_path(p, dir)))
                    {
                        self.ts.latch(flag, frame.alive.clone());
                    }
                }
                // `cat <path>… 2>/dev/null || true`。引数ごとに読み、欠損・読取り失敗はその引数の観測
                // だけを不達にする。frame.alive を落とさないので後続の引数も後続行も実行され、step の
                // exit status は `|| true` で成功のまま（レビュー R1-IMP-1）。
                I::ObserveExisting { paths } => {
                    for path in paths {
                        let n = self.shell_path(j, s, path, static_env)?;
                        let alive = if self.restrictions.operation_outcome == Some(true) {
                            // step 成否を固定する入力では per-op 入力を作らない（既存の扱いに合わせる）。
                            frame.alive.clone()
                        } else {
                            let io = format!("shell_io_success_j{j}_s{s}_{}", self.serial);
                            self.serial += 1;
                            self.ts.input(&io, "boolean");
                            self.define(and([frame.alive.clone(), io]))
                        };
                        self.observe_at(j, frame, &n, &alive);
                    }
                }
                I::AssertFile { path } => {
                    let n = self.shell_path(j, s, path, static_env)?;
                    self.require(frame, Self::state(frame, &n));
                }
                // 新しいbyte列で上書きし，古いfileの由来は値・制御への依存がある場合だけ引き継ぐ．
                I::Write { path, value } => {
                    let n = self.shell_path(j, s, path, static_env)?;
                    let v = self.shell_value(j, s, value, frame)?;
                    let hash = self.digest_expr(&v, &atom(OTHER));
                    self.put(frame, &n, "TRUE".into());
                    let origin = or([
                        self.influence(j),
                        frame.control.clone(),
                        self.value_origin(j, s, value, frame, false),
                    ]);
                    let shared = or([
                        frame.shared_control.clone(),
                        self.value_origin(j, s, value, frame, true),
                    ]);
                    self.put(frame, &format!("{n}_untrusted"), origin);
                    self.put(frame, &format!("{n}_shared"), shared);
                    if self.track_contents {
                        self.put(frame, &format!("{n}_content"), v);
                        if self.track_digests {
                            self.put(frame, &format!("{n}_digest"), hash);
                        }
                    }
                }
                // `test -f P || echo LIT > P`（同じpathの閉じた fallback）．P が存在する branch は
                // frame を変えず，存在しない branch だけ `Write` を下げるので，per-op の io 成功入力も
                // 書込み側に付く（失敗時は alive が落ち，後続の読取りは到達しない＝`set -e` の終了と同じ向き）．
                // 受理は fail-fast を確定できた本文に限られる（受理条件は `src/shell.rs`）．
                I::WriteIfAbsent { path, value } => {
                    let n = self.shell_path(j, s, path, static_env)?;
                    let cond = self.define(Self::state(frame, &n));
                    let mut a = frame.clone();
                    let mut b = frame.clone();
                    a.alive = self.define(and([frame.alive.clone(), cond.clone()]));
                    b.alive = self.define(and([frame.alive.clone(), not(&cond)]));
                    // 存在 branch は命令を実行しないので static_env は複製したままになる。
                    let ea = static_env.clone();
                    let mut eb = static_env.clone();
                    let fallback = [I::Write {
                        path: path.clone(),
                        value: value.clone(),
                    }];
                    self.instructions(j, s, &fallback, &mut b, &mut eb, checks)?;
                    self.join_branch(frame, (a, ea), (b, eb), &cond, static_env);
                }
                // 存在・内容・共有物経由・由来を同じ時点のコピー元からまとめて引き継ぐ．
                I::Copy { from, to } => {
                    let n = self.shell_path(j, s, from, static_env)?;
                    let t = self.shell_path(j, s, to, static_env)?;
                    self.require(frame, Self::state(frame, &n));
                    for suffix in ["", "_shared", "_untrusted", "_content", "_digest"] {
                        if suffix == "_digest" && !self.track_digests {
                            continue;
                        }
                        if !self.track_contents && ["_content", "_digest"].contains(&suffix) {
                            continue;
                        }
                        let v = Self::state(frame, &format!("{n}{suffix}"));
                        let v = if suffix == "_untrusted" {
                            or([v, self.influence(j)])
                        } else {
                            v
                        };
                        self.put(frame, &format!("{t}{suffix}"), v);
                    }
                }
                // 現在のfile状態を消すが，以前の利用を記録したlatchは消さない．
                I::Remove { path, force } => {
                    let n = self.shell_path(j, s, path, static_env)?;
                    // 単一ファイルの rm（-f なし）は欠落時に失敗する．同じ step 内の先行書込みも見る．
                    if !force {
                        self.require(frame, Self::state(frame, &n));
                    }
                    for suffix in ["", "_shared", "_untrusted"] {
                        self.put(frame, &format!("{n}{suffix}"), "FALSE".into());
                    }
                }
                // command fileの同じキーへ再度書いた場合は最後の値を残し，次stepから参照させる．
                I::Output { key, value } | I::Environment { key, value } => {
                    let n = if matches!(item, I::Output { .. }) {
                        self.slots[&(j, s, key.clone())].clone()
                    } else {
                        self.dynamic_env[&(j, key.clone())].clone()
                    };
                    let v = self.shell_value(j, s, value, frame)?;
                    let origin = or([
                        frame.control.clone(),
                        self.value_origin(j, s, value, frame, false),
                    ]);
                    let shared = or([
                        frame.shared_control.clone(),
                        self.value_origin(j, s, value, frame, true),
                    ]);
                    self.put(frame, &format!("{n}_untrusted"), origin);
                    self.put(frame, &format!("{n}_shared"), shared);
                    self.put(frame, &n, v);
                }
                // 両branchのframeを独立に作り，非実行側の代入が混ざらないようにする．
                I::Branch {
                    left,
                    right,
                    equal,
                    yes,
                    no,
                } => {
                    let branch_origin = or([
                        frame.control.clone(),
                        self.value_origin(j, s, left, frame, false),
                        self.value_origin(j, s, right, frame, false),
                    ]);
                    let branch_shared = or([
                        frame.shared_control.clone(),
                        self.value_origin(j, s, left, frame, true),
                        self.value_origin(j, s, right, frame, true),
                    ]);
                    let left = self.shell_value(j, s, left, frame)?;
                    let right = self.shell_value(j, s, right, frame)?;
                    let cond = self.define(format!(
                        "({left}) {} ({right})",
                        if *equal { "=" } else { "!=" }
                    ));
                    let mut a = frame.clone();
                    let mut b = frame.clone();
                    a.control = branch_origin.clone();
                    b.control = branch_origin;
                    a.shared_control = branch_shared.clone();
                    b.shared_control = branch_shared;
                    a.alive = self.define(and([frame.alive.clone(), cond.clone()]));
                    b.alive = self.define(and([frame.alive.clone(), not(&cond)]));
                    let mut ea = static_env.clone();
                    let mut eb = static_env.clone();
                    self.instructions(j, s, yes, &mut a, &mut ea, checks)?;
                    self.instructions(j, s, no, &mut b, &mut eb, checks)?;
                    self.join_branch(frame, (a, ea), (b, eb), &cond, static_env);
                }
                I::AssertLength { variable, length } => {
                    let v = frame
                        .locals
                        .get(variable)
                        .ok_or("length対象が未定義です")?
                        .clone();
                    let g = or(self
                        .scalars
                        .iter()
                        .filter(|s| s.as_str() != OTHER && s.len() == *length)
                        .map(|s| format!("{v} = {}", atom(s))));
                    let choices = checks.outcomes.entry(v.clone()).or_default();
                    let unknown = if let Some(choice) = choices.get(length) {
                        choice.clone()
                    } else {
                        let choice = self.unknown_content_match();
                        if !choices.is_empty() {
                            // 同じ値は相異なる長さを同時に満たせない．全て不一致の候補も残す．
                            let previous = or(choices.values().cloned());
                            self.ts
                                .constraints
                                .push(format!("{choice} -> !({previous})"));
                        }
                        if *length == 0
                            && let Some(nonempty) = checks.characters.get(&v)
                        {
                            self.ts
                                .constraints
                                .push(format!("{choice} -> !({})", or(nonempty.values().cloned())));
                        }
                        choices.insert(*length, choice.clone());
                        if let Some((source, _)) =
                            checks.reads.iter().find(|((content, _), read)| {
                                *read == &v && self.ts.variables.contains_key(content)
                            })
                        {
                            self.file_length_checks
                                .entry(source.clone())
                                .or_default()
                                .push(FileLengthCheck {
                                    step: s,
                                    length: *length,
                                    choice: choice.clone(),
                                });
                        }
                        choice
                    };
                    self.require_content_match(frame, &v, g, unknown);
                }
                I::AssertCharacters { variable, allowed } => {
                    let v = frame
                        .locals
                        .get(variable)
                        .ok_or("文字種検査対象が未定義です")?
                        .clone();
                    let g = or(self
                        .scalars
                        .iter()
                        .filter(|s| {
                            s.as_str() != OTHER
                                && !s.is_empty()
                                && s.bytes().all(|c| {
                                    if allowed == "sha" {
                                        c.is_ascii_digit() || (b'a'..=b'f').contains(&c)
                                    } else {
                                        c.is_ascii_alphanumeric() || b"._/-".contains(&c)
                                    }
                                })
                        })
                        .map(|s| format!("{v} = {}", atom(s))));
                    let choices = checks.characters.entry(v.clone()).or_default();
                    let unknown = if let Some(choice) = choices.get(allowed) {
                        choice.clone()
                    } else {
                        let choice = self.unknown_content_match();
                        // 文字種の契約は空文字を拒否するので，同じ値で長さ0の成功とは両立しない．
                        if let Some(empty) =
                            checks.outcomes.get(&v).and_then(|lengths| lengths.get(&0))
                        {
                            self.ts.constraints.push(format!("{choice} -> !({empty})"));
                        }
                        choices.insert(allowed.clone(), choice.clone());
                        choice
                    };
                    self.require_content_match(frame, &v, g, unknown);
                }
                // 具体的な候補は照合し，otherの一致可否は未知のままSMVへ残す．
                I::AssertRegex { path, pattern } => {
                    let n = self.shell_path(j, s, path, static_env)?;
                    self.require(frame, Self::state(frame, &n));
                    let v = Self::state(frame, &format!("{n}_content"));
                    let re = regex::Regex::new(pattern).map_err(|e| e.to_string())?;
                    let known = or(self
                        .scalars
                        .iter()
                        .filter(|s| s.as_str() != OTHER && s.lines().any(|l| re.is_match(l)))
                        .map(|s| format!("{v} = {}", atom(s))));
                    let unknown = format!("regex_other_j{j}_s{s}_{}", self.serial);
                    self.serial += 1;
                    self.ts.input(&unknown, "boolean");
                    self.require(
                        frame,
                        or([known, and([format!("{v} = {}", atom(OTHER)), unknown])]),
                    );
                }
                // exitで後続命令を止めても，既に成功した書込みやoutputは保持する．
                I::Display {
                    variables,
                    contexts,
                } => {
                    for key in variables {
                        let v = Value::Template(format!("${key}"));
                        let origin = self.value_origin(j, s, &v, frame, false);
                        let shared = self.value_origin(j, s, &v, frame, true);
                        self.derived_use(j, &frame.alive, origin, shared);
                    }
                    for raw in contexts {
                        let origin = self.context_origin(j, raw, false);
                        let shared = self.context_origin(j, raw, true);
                        self.derived_use(j, &frame.alive, origin, shared);
                    }
                }
                I::Exit { success } => {
                    if *success {
                        frame.completed =
                            self.define(or([frame.completed.clone(), frame.alive.clone()]));
                    }
                    frame.alive = "FALSE".into();
                }
            }
        }
        Ok(())
    }

    fn unknown_content_match(&mut self) -> String {
        let unknown = format!("content_match_{}", self.serial);
        self.serial += 1;
        self.ts.input(&unknown, "boolean");
        unknown
    }
    fn require_content_match(
        &mut self,
        frame: &mut Frame,
        value: &str,
        known: String,
        unknown: String,
    ) {
        // otherの記号自体の長さや文字種は，実際の内容を表さない．
        self.require(
            frame,
            or([known, and([format!("{value} = {}", atom(OTHER)), unknown])]),
        );
    }
    pub(super) fn content_changed(&mut self, content: &str, guard: &str) {
        if self.track_contents {
            self.content_changes
                .entry(content.into())
                .or_default()
                .push(guard.into());
        }
    }

    pub(super) fn correlate_file_lengths(&mut self) {
        for ((content, trim), checks) in &self.file_length_checks {
            if checks.iter().all(|check| check.step == checks[0].step) {
                continue;
            }
            // 未列挙内容の長さを，検査で使う長さと「どれにも一致しない」0に分ける．
            let lengths: BTreeSet<_> = checks.iter().map(|check| check.length).collect();
            let categories: BTreeMap<_, _> = lengths.into_iter().zip(1..).collect();
            let domain = format!("0..{}", categories.len());
            let state = format!(
                "unknown_length_{content}_{}",
                if *trim { "trim" } else { "cat" }
            );
            let source = self.ts.variables[content].source.clone();
            self.ts.declare(&state, "VAR", &domain, None, &source);
            if let Some(guards) = self.content_changes.get(content) {
                let replacement = format!("new_{state}");
                self.ts.input(&replacement, &domain);
                self.ts
                    .update(&state, or(guards.iter().cloned()), replacement);
            }
            for check in checks {
                let category = categories[&check.length];
                self.ts
                    .constraints
                    .push(format!("({} <-> {state} = {category})", check.choice));
            }
        }
    }

    /// step全体の最終値を1つのnext更新へまとめ，途中失敗時も成功済みprefixの効果を残す．
    pub(super) fn lower_program(
        &mut self,
        j: usize,
        s: usize,
        program: &Program,
        execute: &str,
    ) -> Result<String, String> {
        let mut f = Frame {
            locals: BTreeMap::new(),
            origins: BTreeMap::new(),
            shared: BTreeMap::new(),
            control: or([
                self.context_origin(j, &self.input.jobs[j].condition.clone(), false),
                self.context_origin(j, &self.input.jobs[j].steps[s].condition.clone(), false),
            ]),
            shared_control: or([
                self.context_origin(j, &self.input.jobs[j].condition.clone(), true),
                self.context_origin(j, &self.input.jobs[j].steps[s].condition.clone(), true),
            ]),
            state: BTreeMap::new(),
            alive: execute.into(),
            completed: "FALSE".into(),
        };
        self.derived_use(j, execute, f.control.clone(), f.shared_control.clone());
        self.instructions(
            j,
            s,
            &program.instructions,
            &mut f,
            &mut shell_bindings(&self.input.jobs[j].steps[s]),
            &mut ContentChecks::default(),
        )?;
        // prefixの出力は後のexit 1でも残る．最終成功guardだけで全効果を消さない．
        for (n, v) in f.state {
            self.ts.update(&n, execute.into(), v);
        }
        Ok(or([f.alive, f.completed]))
    }
}
