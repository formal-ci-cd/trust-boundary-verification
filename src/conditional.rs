//! Boolean外部条件をtrue/falseへ制限し，同じSMVを両側で再検査する．
//! 反例中の値と必要条件を混同せず，非空・完了・coverageを確認した場合だけ必要性を述べる．
use crate::verification::{self, CheckResult, Scratch};
use serde::Serialize;
use serde_json::Value;
use std::{
    fs::{self, OpenOptions},
    io::Write,
    path::{Path, PathBuf},
};

#[derive(Debug, Serialize)]
pub struct RestrictedCheck {
    pub value: bool,
    pub result: CheckResult,
}
#[derive(Debug, Serialize)]
pub struct ConditionConclusion {
    pub property: String,
    pub interpretation: String,
    pub necessary_value: Option<bool>,
}
#[derive(Debug, Serialize)]
pub struct ConditionReport {
    pub condition: String,
    pub checks: Vec<RestrictedCheck>,
    pub conclusions: Vec<ConditionConclusion>,
}

/// ユーザーの元モデルは編集せず，制限したモデルと個別logは一時directoryに置く．
pub fn verify_condition(
    model: &Path,
    log: &Path,
    timeout: u64,
    name: &str,
) -> Result<ConditionReport, String> {
    let original = fs::read_to_string(model).map_err(|e| e.to_string())?;
    let map = fs::read_to_string(format!("{}.map.json", model.display()))
        .map_err(|e| format!("条件照合にはmanifestが必要です: {e}"))?;
    let manifest: Value = serde_json::from_str(&map).map_err(|e| e.to_string())?;
    crate::route_binding::check(&original, Some(&manifest))?;
    let conditions = manifest["external_conditions"]
        .as_array()
        .ok_or("external_conditionsがありません")?;
    // 完全名で選ぶため，同名のfork条件を持つ複数runを取り違えない．
    let condition = conditions
        .iter()
        .find(|c| {
            format!(
                "{}.{}",
                c["owner"].as_str().unwrap_or(""),
                c["name"].as_str().unwrap_or("")
            ) == name
        })
        .ok_or(format!("外部条件が見つかりません: {name}"))?;
    let symbol = condition["symbol"]
        .as_str()
        .ok_or("条件のSMV記号がありません")?;
    if manifest["variables"][symbol]["domain"] != "boolean" {
        return Err("反対値の再検査はBoolean条件に対応しています".into());
    }
    let mut merged = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(log)
        .map_err(|e| e.to_string())?;
    let scratch = Scratch::new()?;
    let mut checks = Vec::new();
    for value in [true, false] {
        // 既存のINITとANDで制限するため，明示済みの条件を上書きしない．
        let file = scratch.path.join(format!("{value}.smv"));
        let text = format!(
            "{original}\nINIT {symbol} = {}\n",
            if value { "TRUE" } else { "FALSE" }
        );
        let bound = crate::route_binding::conditioned(&text, &manifest, &map)?;
        fs::write(&file, text).map_err(|e| e.to_string())?;
        fs::write(PathBuf::from(format!("{}.map.json", file.display())), bound)
            .map_err(|e| e.to_string())?;
        let variant_log = scratch.path.join(format!("{value}.log"));
        let result = verification::verify(&file, &variant_log, timeout)?;
        // ユーザーへ残すlogは1つにまとめ，どちらの制限条件の出力かを先に明示する．
        writeln!(
            merged,
            "=== condition: {name} = {value} ===\n{}",
            fs::read_to_string(&variant_log).map_err(|e| e.to_string())?
        )
        .map_err(|e| e.to_string())?;
        checks.push(RestrictedCheck { value, result });
    }
    let true_check = &checks[0].result;
    let false_check = &checks[1].result;
    let complete = checks.iter().all(|c| {
        c.result.initial_states_nonempty == Some(true)
            && c.result.status == "completed-within-finite-model"
    });
    let mut conclusions = Vec::new();
    if let Some(properties) = manifest["properties"].as_object() {
        for (property, formula) in properties {
            let formula = formula.as_str().unwrap_or("");
            let yes = true_check
                .properties
                .iter()
                .find(|p| p.expression == formula)
                .map(|p| !p.value);
            let no = false_check
                .properties
                .iter()
                .find(|p| p.expression == formula)
                .map(|p| !p.value);
            // 片方が空・timeout・unknownなら，true/falseだけを見て必要条件とは言わない．
            let (interpretation, necessary_value) = if !complete {
                ("not-established: empty/incomplete/unknown side", None)
            } else {
                match (yes, no) {
                    (Some(true), Some(false)) => {
                        ("true is necessary within the finite model", Some(true))
                    }
                    (Some(false), Some(true)) => {
                        ("false is necessary within the finite model", Some(false))
                    }
                    (Some(true), Some(true)) => {
                        ("reachable on both sides; neither value is necessary", None)
                    }
                    (Some(false), Some(false)) => {
                        ("unreachable on both sides within the finite model", None)
                    }
                    _ => ("not-established: missing property result", None),
                }
            };
            conclusions.push(ConditionConclusion {
                property: property.clone(),
                interpretation: interpretation.into(),
                necessary_value,
            });
        }
    }
    let report = ConditionReport {
        condition: name.into(),
        checks,
        conclusions,
    };
    writeln!(
        merged,
        "\n--- condition comparison ---\n{}",
        serde_json::to_string_pretty(&report).map_err(|e| e.to_string())?
    )
    .map_err(|e| e.to_string())?;
    Ok(report)
}
