//! checkout.ref の構文的な出所と実行条件を分離する．Shellや外部Action本体は実行しない．
use super::Compiler;
use crate::{
    expression,
    ir::Operation,
    parser::workspace_path,
    smv::{and, atom},
};
use regex::Regex;
use serde::Serialize;
use std::{collections::BTreeMap, sync::LazyLock};

#[derive(Serialize)]
pub struct CheckoutInput {
    pub job: usize,
    pub step: usize,
    pub ref_source: &'static str,
    pub succeeded: String,
    pub output_step: Option<usize>,
    pub output_key: Option<String>,
    pub read_site: Option<String>,
    pub joint_candidate: Option<String>,
}

/// 文字列一致は構文上の候補のみ．再代入，同名の重複出力では関連づけない．
fn relation(script: &str, output: &str) -> Option<String> {
    static ROOT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r#"^([A-Za-z_]\w*)="\$\{\{ runner\.temp \}\}/([\w./-]+)"$"#).unwrap()
    });
    static HEAD: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
            r#"^([A-Za-z_]\w*)="\$\(head -n1 "\$(\w+)/([\w./-]+)"(?: \| tr -d '\\r\\n')?\)"$"#,
        )
        .unwrap()
    });
    static OUT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r#"^echo "([A-Za-z_][\w-]*)=\$([A-Za-z_]\w*)" >> "\$GITHUB_OUTPUT"$"#).unwrap()
    });
    static ASSIGN: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"^(?:export\s+|local\s+|readonly\s+)?([a-zA-Z_]\w*)=").unwrap()
    });
    let mut roots = BTreeMap::new();
    let mut values = BTreeMap::new();
    let mut answer = None;
    let prefix = format!("echo \"{output}=");
    for line in script
        .lines()
        .map(str::trim)
        .filter(|s| !s.starts_with('#'))
    {
        if let Some(c) = ASSIGN.captures(line) {
            roots.remove(&c[1]);
            values.remove(&c[1]);
        }
        if let Some(c) = ROOT.captures(line) {
            roots.insert(c[1].to_owned(), c[2].to_owned());
        } else if let Some(c) = HEAD.captures(line)
            && let Some(base) = roots.get(&c[2])
        {
            let path = workspace_path(&format!("/tmp/runner/{base}/{}", &c[3]))?;
            values.insert(c[1].to_owned(), path);
        }
        if line.starts_with(&prefix) && line.contains("GITHUB_OUTPUT") {
            if answer.is_some() {
                return None;
            }
            let c = OUT.captures(line)?;
            answer = Some(values.get(&c[2])?.clone());
        }
    }
    answer
}

impl Compiler {
    pub(super) fn observe_checkout_inputs(&mut self) -> Vec<CheckoutInput> {
        let mut result = Vec::new();
        if !self.restrictions.trace_checkout_inputs {
            return result;
        }
        for (j, job) in self.input.jobs.iter().enumerate() {
            for (s, step) in job.steps.iter().enumerate() {
                let Some(raw) = step.checkout_ref.as_deref() else {
                    continue;
                };
                let success = atom("success");
                let succeeded = format!("checkout_ok_j{j}_s{s}");
                self.ts
                    .defines
                    .insert(succeeded.clone(), format!("outcome_j{j}_s{s} = {success}"));
                self.ts
                    .properties
                    .insert(format!("no_{succeeded}"), format!("AG !{succeeded}"));
                let mut info = CheckoutInput {
                    job: j,
                    step: s,
                    ref_source: "other",
                    succeeded,
                    output_step: None,
                    output_key: None,
                    read_site: None,
                    joint_candidate: None,
                };
                if raw.trim() == "${{ github.event.workflow_run.head_branch }}" {
                    info.ref_source = "workflow_run.head_branch";
                } else if let Some((id, key)) = expression::step_output_template(raw) {
                    info.ref_source = "step-output";
                    info.output_key = Some(key.to_owned());
                    let matched = job.steps[..s]
                        .iter()
                        .enumerate()
                        .filter(|(_, x)| x.explicit_id && x.id == id)
                        .collect::<Vec<_>>();
                    if let [(owner, writer)] = matched.as_slice() {
                        info.output_step = Some(*owner);
                        let path = writer.operations.iter().find_map(|op| match op {
                            Operation::Opaque { script } => relation(script, key),
                            _ => None,
                        });
                        if let Some(path) = path
                            && let Some(site) = self.use_sites.iter().find(|u| {
                                u.job == j
                                    && u.step == *owner
                                    && u.kind == "candidate-metadata-read"
                                    && u.file.as_ref() == Some(&path)
                            })
                            && let Some(direct) = &site.direct_artifact
                        {
                            let observed = format!("checkout_metadata_j{j}_s{s}");
                            self.ts.defines.insert(
                                observed.clone(),
                                and([
                                    info.succeeded.clone(),
                                    format!("outcome_j{j}_s{owner} = {success}"),
                                    direct.privileged_symbol.clone(),
                                ]),
                            );
                            self.ts
                                .properties
                                .insert(format!("no_{observed}"), format!("AG !{observed}"));
                            info.read_site = Some(site.symbol.clone());
                            info.joint_candidate = Some(observed);
                        }
                    }
                }
                result.push(info);
            }
        }
        result
    }
}
