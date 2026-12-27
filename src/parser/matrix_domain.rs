//! 不透明な生成stepの出力を外から与えた場合の条件付き実験．1行は同時に出る値の組．
use crate::ir::{ModelInput, Operation};
use serde::Deserialize;
use serde_json::Value;
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::Path,
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Domain {
    input_index: Option<usize>,
    workflow_sha256: String,
    job: String,
    step: String,
    rows: Vec<BTreeMap<String, String>>,
    #[serde(skip)]
    used: BTreeSet<String>,
}

impl Domain {
    pub(super) fn load(path: &Path, files: usize) -> Result<(usize, Self), String> {
        let meta = fs::metadata(path).map_err(|e| e.to_string())?;
        if !meta.is_file() || meta.len() > 1024 * 1024 {
            return Err("matrix候補は1MiB以下の通常ファイルに限定".into());
        }
        let data = fs::read(path).map_err(|e| e.to_string())?;
        let d: Self = serde_json::from_slice(&data).map_err(|e| e.to_string())?;
        let index = match d.input_index {
            None if files == 1 => 0,
            Some(i) if i < files => i,
            _ => {
                return Err(
                    "複数入力のmatrix候補には対象のinput_index（0始まり）が必要です".into(),
                );
            }
        };
        Ok((index, d))
    }

    pub(super) fn bind(self, sha: &str, raw: &Value) -> Result<Self, String> {
        let d = self;
        let id = regex::Regex::new(r"^[a-zA-Z_][a-zA-Z0-9_-]*$").unwrap();
        if d.workflow_sha256 != sha || !id.is_match(&d.job) || !id.is_match(&d.step) {
            return Err("matrix候補のworkflow SHA-256またはIDが不正です".into());
        }
        let owner = &raw["jobs"][&d.job];
        if owner.get("strategy").is_some()
            || owner["steps"]
                .as_array()
                .is_none_or(|steps| steps.iter().filter(|s| s["id"] == d.step).count() != 1)
        {
            return Err("matrixの生成元は主workflowの単一job・明示stepのみ対応".into());
        }
        if !(1..=32).contains(&d.rows.len()) || !(1..=16).contains(&d.rows[0].len()) {
            return Err("matrix候補は1〜32行，1〜16列".into());
        }
        let mut seen = BTreeSet::new();
        for row in &d.rows {
            if row.keys().ne(d.rows[0].keys()) || !seen.insert(row) {
                return Err("matrix候補の列の不一致または行の重複".into());
            }
            for (k, v) in row {
                if !id.is_match(k)
                    || v.len() > 65536
                    || v.contains("${{")
                    || v.contains(['\n', '\r'])
                    || !matches!(
                        serde_json::from_str::<Value>(v),
                        Ok(Value::Object(_) | Value::Array(_))
                    )
                {
                    return Err("matrix候補には出力名と1行のJSON配列またはobjectが必要です".into());
                }
            }
        }
        Ok(d)
    }
    pub(super) fn values(
        &mut self,
        job: &str,
        step: &str,
        key: &str,
        needs: &Value,
    ) -> Result<Option<BTreeSet<String>>, String> {
        if job != self.job || step != self.step || !self.rows[0].contains_key(key) {
            return Ok(None);
        }
        if needs != job && !needs.as_array().is_some_and(|a| a.iter().any(|v| v == job)) {
            return Err("matrix候補に直接のneedsが必要です".into());
        }
        self.used.insert(key.into());
        Ok(Some(self.rows.iter().map(|r| r[key].clone()).collect()))
    }
    pub(super) fn attach(self, input: &mut ModelInput, run: usize) -> Result<(), String> {
        if self.used.len() != self.rows[0].len() {
            return Err("matrix候補に未使用の列があります".into());
        }
        let mut jobs = input
            .jobs
            .iter_mut()
            .filter(|j| j.run == run && j.id == self.job);
        let job = jobs.next().ok_or("matrix生成jobがありません")?;
        if jobs.next().is_some() {
            return Err("matrix生成jobが一意ではありません".into());
        }
        let mut steps = job.steps.iter_mut().filter(|s| s.id == self.step);
        let step = steps.next().ok_or("matrix生成stepがありません")?;
        if steps.next().is_some()
            || !step.explicit_id
            || !matches!(
                step.operations.as_slice(),
                [Operation::Opaque { .. }]
                    | [Operation::Unsupported { .. }, Operation::Opaque { .. }]
            )
        {
            return Err("matrix候補は一意な不透明stepだけに指定できます".into());
        }
        let source = step.source.clone();
        step.matrix_output_rows = self.rows;
        input.diagnostic("matrix-output-assumption",&source,"指定した候補から成功時に1行だけ出力する仮定．列間の相関を保持する．値の網羅性・生成条件・失敗前の出力・出力自体の由来は未検証");
        Ok(())
    }
}
