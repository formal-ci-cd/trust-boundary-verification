//! 同じstepの同じ出力を指すCache pathを，実パスが未知のまま一つの領域として追う．
//! 実行，既定ディレクトリの推測，異なる問い合わせ間の同一性の推定は行わない．
use super::{closed_step_reference, expression, official_trim};
use crate::ir::{Operation, PathInput, PathSource, Step};
use serde_json::Value;
use std::sync::LazyLock;

pub(super) fn query(raw: &Value, prior: &[Step], job: usize) -> Option<PathInput> {
    let action = raw["uses"].as_str()?.split_once('@')?.0;
    if !matches!(
        action,
        "actions/cache" | "actions/cache/save" | "actions/cache/restore"
    ) {
        return None;
    }
    let path = official_trim(raw["with"]["path"].as_str()?);
    let (index, key, channel) = if let Some((id, key)) = closed_step_reference(path) {
        let mut found = prior
            .iter()
            .enumerate()
            .filter(|(_, step)| step.explicit_id && step.id.eq_ignore_ascii_case(id));
        let (i, _) = found.next()?;
        if found.next().is_some() {
            return None;
        }
        (i, key, "GITHUB_OUTPUT")
    } else {
        let key = path
            .strip_prefix("${{")?
            .strip_suffix("}}")?
            .trim()
            .strip_prefix("env.")?;
        if !expression::is_legal_keyword(key)
            || key.to_ascii_uppercase().starts_with("RUNNER_")
            || key.to_ascii_uppercase().starts_with("GITHUB_")
            || matches!(key.to_ascii_uppercase().as_str(), "CI" | "NODE_OPTIONS")
            || raw["env"].get(key).is_some()
        {
            return None;
        }
        // 環境変数は直前の書込みだけ．間に未知の更新が入る場合は推測しない．
        (prior.len().checked_sub(1)?, key, "GITHUB_ENV")
    };
    let step = &prior[index];
    if step.continue_on_error
        || channel == "GITHUB_ENV"
            && !step.condition.is_empty()
            && !matches!(
                expression::parse(&step.condition),
                expression::Expr::Bool(true)
            )
    {
        return None;
    }
    let [Operation::Opaque { script }] = step.operations.as_slice() else {
        return None;
    };
    // echo の終了コードから問い合わせの成功を推論できないため，SMVに空の選択も残す．
    static WRITE: LazyLock<regex::Regex> = LazyLock::new(|| {
        regex::Regex::new(
        r#"^echo[ \t]+"([a-zA-Z_][a-zA-Z0-9_-]*)=\$\((yarn cache dir|yarn config get cacheFolder|pnpm store path(?: --silent)?|npm config get cache|composer config cache-files-dir)\)"[ \t]*>>[ \t]*(.+)$"#
    ).unwrap()
    });
    let m = WRITE.captures(script.trim_matches([' ', '\t', '\r', '\n']))?;
    let dest = &m[3];
    if &m[1] != key
        || ![format!("${channel}"), format!("${{{channel}}}")]
            .iter()
            .any(|s| dest == s || dest == format!("\"{s}\""))
    {
        return None;
    }
    Some(PathInput {
        source: PathSource::DirectoryQuery {
            step: index,
            key: key.into(),
            channel: channel.into(),
            command: m[2].into(),
        },
        value: format!("/cache-query/j{job}/s{index}"),
    })
}
