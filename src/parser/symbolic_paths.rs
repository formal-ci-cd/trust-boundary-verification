//! opt-in の感度試験．生成元ごとに一つの非空・単一成分の値を仮定する．
//! 参照元不明のstep，未定義needs，既知のプログラムの出力を自由値で埋めない．
use super::{
    PathModel, RunContract, expansion, expression, operation,
    path_inputs::{Pending, transfer},
    root_pattern,
};
use crate::ir::{ModelInput, Operation, PathInput, PathSource};
use serde_json::Value;
use sha2::{Digest, Sha256};

use std::collections::BTreeSet;

// 記述上の候補を識別する．部分一致やコメント行だけでは書込みと扱わない．
fn mentions_write(script: &str, channel: &str, key: &str) -> bool {
    script
        .lines()
        .filter(|l| !l.trim_start().starts_with('#'))
        .any(|line| {
            let legacy = channel == "GITHUB_OUTPUT"
                && line.contains("set-output")
                && line.contains(&format!("name={key}::"));
            legacy
                || line.contains(channel)
                    && line.match_indices(&format!("{key}=")).any(|(i, _)| {
                        !line[..i].ends_with(|c: char| {
                            c.is_ascii_alphanumeric() || matches!(c, '_' | '-')
                        })
                    })
        })
}

struct Scope<'a> {
    m: &'a ModelInput,
    job: usize,
    at: usize,
    mode: PathModel,
    inputs: Vec<PathInput>,
}

fn slot(owner: usize, step: Option<usize>, origin: &str, key: &str, external: bool) -> PathInput {
    let id = Sha256::digest(format!("{owner}:{step:?}:{origin}:{key}"));
    PathInput {
        source: PathSource::Symbolic {
            owner,
            step,
            origin: origin.into(),
            key: key.into(),
            external,
        },
        value: format!("__tbv_{id:x}__"),
    }
}

fn producer(m: &ModelInput, j: usize, end: usize, id: &str, key: &str) -> Option<PathInput> {
    let mut positions = m.jobs[j].steps[..end]
        .iter()
        .enumerate()
        .filter(|(_, s)| s.explicit_id && s.id.eq_ignore_ascii_case(id));
    let (i, step) = positions.next()?;
    if positions.next().is_some() || !step.matrix_output_rows.is_empty() {
        return None;
    }
    let script = step.operations.iter().find_map(|op| {
        if let Operation::Opaque { script } = op {
            Some(script)
        } else {
            None
        }
    })?;
    // command fileに出力名が明示されていない外部処理は，強い仮定を使う列へ分離．
    let marked = mentions_write(script, "GITHUB_OUTPUT", key);
    Some(slot(j, Some(i), "output", key, !marked))
}

impl Scope<'_> {
    fn bind(&mut self, arg: PathInput) -> Option<String> {
        if matches!(arg.source, PathSource::Symbolic { external: true, .. })
            && self.mode != PathModel::External
        {
            return None;
        }
        let value = arg.value.clone();
        if !self.inputs.contains(&arg) {
            self.inputs.push(arg)
        }
        Some(value)
    }
    fn reference(&self, expr: &str) -> Option<PathInput> {
        let expr = expr
            .strip_prefix('(')
            .and_then(|s| s.strip_suffix(')'))
            .map(str::trim)
            .unwrap_or(expr);
        let job = &self.m.jobs[self.job];
        // 外部仮定ではイベントで選ばれるSHA文字列の式全体を一つの成分として扱う．
        // 個々のSHAとの一致やイベントごとの値域は仮定しない．
        if expr.contains("github.event_name") && sha_selector(expr) {
            return Some(slot(self.job, None, "event-selector", expr, true));
        }
        let legal = expression::is_legal_keyword;
        let parts: Vec<_> = expr.split('.').collect();
        if !parts.iter().all(|v| legal(v)) {
            return None;
        }
        match parts.as_slice() {
            ["steps", id, "outputs", key] => producer(self.m, self.job, self.at, id, key),
            ["needs", id, "outputs", key] => {
                if !job.needs.iter().any(|n| n == id) {
                    return None;
                }
                let (owner, src) = self
                    .m
                    .jobs
                    .iter()
                    .enumerate()
                    .find(|(_, t)| t.run == job.run && t.id == *id && t.matrix.is_empty())?;
                let raw = src.outputs.get(*key)?;
                if let Some((id, key)) = expression::step_output_template(raw) {
                    producer(self.m, owner, src.steps.len(), id, key)
                } else if src.id.ends_with("__enter")
                    && raw.contains("${{")
                    && !raw.contains("secrets.")
                {
                    // 再利用Workflowの呼出し点．入力そのものの実値は不明．
                    Some(slot(owner, None, "call-input", key, true))
                } else {
                    None
                }
            }
            ["env", key] => {
                let key = *key;
                if key.to_ascii_uppercase().starts_with("GITHUB_")
                    || key.to_ascii_uppercase().starts_with("RUNNER_")
                    || matches!(key, "CI" | "NODE_OPTIONS")
                {
                    return None;
                }
                if let Some(raw) = job.steps[self.at].env_overrides.get(key) {
                    if raw.contains("${{") && !raw.contains("secrets.") {
                        return Some(slot(
                            self.job,
                            None,
                            "step-env",
                            &format!("{}:{key}", self.at),
                            true,
                        ));
                    }
                    return None;
                }
                for (i, s) in job.steps[..self.at].iter().enumerate().rev() {
                    for op in &s.operations {
                        match op {
                            Operation::Program { program }
                                if program
                                    .slots()
                                    .1
                                    .iter()
                                    .any(|name| name.eq_ignore_ascii_case(key)) =>
                            {
                                if home_write(&program.instructions, key) {
                                    return Some(slot(
                                        self.job,
                                        Some(i),
                                        "runner-home-env",
                                        key,
                                        true,
                                    ));
                                }
                                return None;
                            }
                            Operation::Opaque { script }
                                if mentions_write(script, "GITHUB_ENV", key) =>
                            {
                                return Some(slot(self.job, Some(i), "env", key, false));
                            }
                            _ => {}
                        }
                    }
                }
                // 宣言済みの式は未解決のまま保持し，定数を未知値で置換しない．
                if job
                    .env
                    .get(key)
                    .is_some_and(|v| !v.contains("${{") || v.contains("secrets."))
                {
                    return None;
                }
                Some(slot(self.job, None, "env-input", key, true))
            }
            ["github", "event_path"] => Some(slot(self.job, None, "runner", "event_path", true)),
            _ => None,
        }
    }
    fn render(&mut self, raw: &str, is_name: bool) -> Option<String> {
        if raw.contains("__tbv_") {
            return None;
        }
        let mut out = String::new();
        let mut rest = raw;
        while let Some(start) = rest.find("${{") {
            let end = expansion::expression_end(rest, start + 3)?;
            let span = &rest[start..end + 2];
            let expr = rest[start + 3..end].trim();
            out.push_str(&rest[..start]);
            if !is_name
                && root_pattern()
                    .find(span)
                    .is_some_and(|m| m.as_str() == span)
            {
                out.push_str(span)
            } else if !is_name && span == raw.trim() && expr.starts_with("join(") {
                // 1要素だけを含むJSON配列という追加仮定．全要素の列挙ではない．
                let (refname, separator) = expr.strip_prefix("join(fromJSON(")?.split_once("),")?;
                if separator.trim() != "'\n')" {
                    return None;
                }
                let arg = self.reference(refname.trim())?;
                let PathSource::Symbolic {
                    owner,
                    step: Some(at),
                    origin,
                    key,
                    ..
                } = arg.source
                else {
                    return None;
                };
                if origin != "output" {
                    return None;
                }
                out.push_str(&self.bind(slot(owner, Some(at), "singleton-list", &key, true))?);
            } else {
                let arg = self.reference(expr)?;
                out.push_str(&self.bind(arg)?);
            }
            rest = &rest[end + 2..];
        }
        out.push_str(rest);
        Some(out)
    }
}

// 既存の列挙規則が解決した位置には適用しない．診断の履歴と元の参照位置を残す．
pub(super) fn apply(
    site: Pending,
    m: &mut ModelInput,
    mode: PathModel,
    used: Option<&BTreeSet<String>>,
) {
    let Some((ops, inputs, notes)) = attempt(&site, m, mode, used) else {
        if used.is_none()
            && !m.jobs[site.job].steps[site.step]
                .operations
                .iter()
                .any(transfer)
            && let Some((code, reason)) = unresolved(&site)
        {
            let source = m.jobs[site.job].steps[site.step].source.clone();
            m.diagnostic(code, &source, reason);
        }
        return;
    };
    let step = &mut m.jobs[site.job].steps[site.step];
    let source = step.source.clone();
    let external = notes.iter().any(|d| {
        matches!(
            d.code.as_str(),
            "isolated-action-root" | "post-env-assumption"
        )
    }) || inputs
        .iter()
        .any(|a| matches!(a.source, PathSource::Symbolic { external: true, .. }));
    step.operations = ops;
    step.path_inputs = inputs;
    m.diagnostics.extend(notes);
    let code = if external {
        "external-path-assumption"
    } else {
        "producer-path-assumption"
    };
    let message = if !m.jobs[site.job].steps[site.step].path_inputs.is_empty() {
        "仮定付き．同じ参照元の値を同じ非空の相対成分で表す．生成stepのある参照は成功と値の使用可否を照合．実名，別名，衝突・欠損時の実挙動は未確認"
    } else {
        "仮定付き．入力外の領域の同一性は未確定"
    };
    m.diagnostic(code, &source, message);
}

type Attempt = (Vec<Operation>, Vec<PathInput>, Vec<crate::ir::Diagnostic>);
fn attempt(
    site: &Pending,
    m: &ModelInput,
    mode: PathModel,
    used: Option<&BTreeSet<String>>,
) -> Option<Attempt> {
    let job = &m.jobs[site.job];
    let step = &job.steps[site.step];
    if used.is_none() && !matches!(step.operations.as_slice(), [Operation::Unsupported { .. }]) {
        return None;
    }
    let mut raw = site.raw.clone();
    let action = raw["uses"].as_str()?.split_once('@')?.0.to_owned();
    if !matches!(
        action.as_str(),
        "actions/upload-artifact"
            | "actions/download-artifact"
            | "actions/cache"
            | "actions/cache/save"
            | "actions/cache/restore"
    ) {
        return None;
    }
    let mut scope = Scope {
        m,
        job: site.job,
        at: site.step,
        mode,
        inputs: vec![],
    };
    let path = raw["with"]["path"].as_str().unwrap_or_default();
    let post_write = action == "actions/cache"
        && path.contains("env.")
        && job.steps[site.step + 1..].iter().any(|s| {
            s.operations.iter().any(|o| match o {
                Operation::Opaque { script } => script.contains("GITHUB_ENV"),
                Operation::Program { program } => !program.slots().1.is_empty(),
                _ => false,
            })
        });
    if post_write {
        if mode != PathModel::External {
            return None;
        }
        for key in expansion::expressions(path)
            .iter()
            .filter_map(|e| e.strip_prefix("env."))
        {
            if job.steps[site.step + 1..]
                .iter()
                .flat_map(|s| &s.operations)
                .any(|o| match o {
                    Operation::Opaque { script } => {
                        script.contains("GITHUB_ENV")
                            && script
                                .to_ascii_lowercase()
                                .contains(&key.to_ascii_lowercase())
                    }
                    Operation::Program { program } => program
                        .slots()
                        .1
                        .iter()
                        .any(|k| k.eq_ignore_ascii_case(key)),
                    _ => false,
                })
            {
                return None;
            }
        }
    }
    let path = scope.render(path, false)?;
    let isolated =
        mode == PathModel::External && path.lines().any(|p| isolated_root(p.trim()).is_some());
    if used.is_none() && scope.inputs.is_empty() && !isolated {
        return None;
    }
    if used.is_none() {
        raw["with"]["path"] = Value::String(path);
    }
    if !action.starts_with("actions/cache")
        && let Some(name) = raw["with"]["name"].as_str()
    {
        let selected = expansion::selector_text(name, &site.selectors, site.matrix.as_ref());
        raw["with"]["name"] = Value::String(scope.render(&selected, true)?);
    }
    if let Some(used) = used {
        // 名前だけに現れる未解決step出力にも，同じ所有者・出力名の記号を使う．
        // 既に正確に解釈できた操作を追加の仮定で置き換えない．
        let name_only = step.operations.iter().all(|o|matches!(o,Operation::Unsupported { .. }))
            && scope.inputs.iter().all(|arg| matches!(&arg.source,PathSource::Symbolic{step:Some(_),origin,..} if origin=="output"));
        if scope.inputs.is_empty()
            || (!name_only && !scope.inputs.iter().all(|arg| used.contains(&arg.value)))
        {
            return None;
        }
    }
    // selectorがstep参照のみで構成される場合は，各出力の発行条件を追加する．
    for key in ["pattern", "key", "restore-keys"] {
        if let Some(value) = raw["with"][key].as_str()
            && value.contains("steps.")
            && expansion::expressions(value)
                .iter()
                .all(|e| e.starts_with("steps."))
        {
            raw["with"][key] = Value::String(scope.render(value, true)?);
        }
    }
    let mut fresh = ModelInput {
        jobs: vec![],
        workflows: vec![],
        diagnostics: vec![],
    };
    let ops = operation(
        &raw,
        "",
        &RunContract {
            directory_resolved: true,
            fail_fast: crate::shell::FailFast::Unknown,
            shell: String::new(),
        },
        &site.selectors,
        site.matrix.as_ref(),
        &step.source,
        &job.steps[..site.step],
        None,
        None,
        None,
        isolated,
        &mut fresh,
    );
    if ops.len() != 1 || !transfer(&ops[0]) {
        return None;
    }
    // 版の入力列も保持する．記号はcompiler側で実行ごとの値として照合する．
    if post_write {
        fresh.diagnostic(
            "post-env-assumption",
            &step.source,
            "仮定付き．後続の別名の環境変数書込みは参照した値を変更しない",
        );
    }
    if isolated {
        fresh.diagnostic("isolated-action-root",&step.source,"仮定付き．workspaceの兄弟またはコンテナの絶対位置を別領域として追跡．実行時の同一性は未確定");
    }
    Some((ops, scope.inputs, fresh.diagnostics))
}

// HOMEのパスが両枝で同じキーへ書かれる小さな閉じた分岐．
fn home_write(ops: &[crate::shell::Instruction], key: &str) -> bool {
    use crate::shell::{Instruction as I, Value as V};
    fn write(ops: &[I], key: &str) -> bool {
        matches!(ops,[I::Environment{key:k,value:V::Template(t)}] if k==key && ["$HOME/","$USERPROFILE/"].iter().any(|p|t.strip_prefix(p).is_some_and(|tail|tail.split('/').all(|x|!matches!(x,""|"."|"..") && x.bytes().all(|b|b.is_ascii_alphanumeric()||b"._-".contains(&b))))))
    }
    write(ops, key) || matches!(ops,[I::Branch{yes,no,..}] if write(yes,key)&&write(no,key))
}

// 親をたどるのは1階層，直下の固定したディレクトリだけ．hostのpathへは変換しない．
pub(super) fn isolated_root(entry: &str) -> Option<String> {
    let body = crate::artifact_path::body(entry);
    let (base, tail) = if let Some(t) = body.strip_prefix("../") {
        ("/run-sibling", t)
    } else {
        (
            "/container-workspace",
            body.strip_prefix("/github/workspace/")?,
        )
    };
    let first = tail.split('/').next()?;
    if matches!(first, "" | "." | "..")
        || !first
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_-. ".contains(&b))
    {
        return None;
    }
    let rendered = crate::artifact_path::pattern_path(tail)?;
    let suffix = rendered.strip_prefix("/workspace/")?;
    let sign = if crate::artifact_path::is_excluded(entry) {
        "!"
    } else {
        ""
    };
    Some(format!("{sign}{base}/{suffix}"))
}

fn sha_selector(expr: &str) -> bool {
    use expression::Expr::{And, Equal, Or, Reference, Text};
    let Or(pair, b) = expression::parse(expr) else {
        return false;
    };
    let And(condition, a) = *pair else {
        return false;
    };
    let Equal(context, event, _) = *condition else {
        return false;
    };
    matches!(*context,Reference(ref s) if s=="github.event_name")&&matches!(*event,Text(_))
 && [*a,*b].iter().all(|e|matches!(e,Reference(s) if matches!(s.as_str(),"github.sha"|"github.event.pull_request.head.sha")))
}

// 残る不明点を入力側で特定する．シェル展開，引用符の除去や別contextへの読替えは行わない．
fn unresolved(site: &Pending) -> Option<(&'static str, &'static str)> {
    let path = site.raw["with"]["path"].as_str()?;
    if path.lines().any(|line| {
        let t = line.trim();
        t.len() >= 2
            && (t.starts_with('\'') && t.ends_with('\'') || t.starts_with('"') && t.ends_with('"'))
    }) {
        return Some((
            "path-quoted-pattern",
            "YAML読込み後の行にも引用符がある．文字を取り除いた別パスには展開しない",
        ));
    }
    if path
        .lines()
        .any(|line| line.trim().starts_with("$GITHUB_WORKSPACE/"))
    {
        return Some((
            "path-shell-token",
            "Actionの入力にShell変数の表記が残る．github.workspace式への読替えは未実施",
        ));
    }
    let spans = expansion::expressions(path);
    if let Some(matrix) = site.matrix.as_ref()
        && !spans.is_empty()
        && spans.iter().all(|expr| {
            expr.strip_prefix("matrix.")
                .is_some_and(expression::is_legal_keyword)
        })
        && expansion::selector_text(path, &Default::default(), Some(matrix))
            .trim()
            .is_empty()
    {
        return Some((
            "path-matrix-empty",
            "このmatrix候補でpathの各行が空．他の候補の値は補完しない",
        ));
    }
    if ["name", "path"]
        .iter()
        .filter_map(|k| site.raw["with"][*k].as_str())
        .flat_map(expansion::expressions)
        .any(|s| s.to_ascii_uppercase().starts_with("ENV.GITHUB_"))
    {
        return Some((
            "path-reserved-env",
            "env.GITHUB_* の値を別のcontextから推定しない．名前とパスの組は未確定",
        ));
    }
    None
}
