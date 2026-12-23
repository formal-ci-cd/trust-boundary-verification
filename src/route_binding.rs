//! Catch accidental exchanges between a policy SMV and its adjacent map.
//! A local consistency check, not authentication of either input.
use serde_json::Value;
use sha2::{Digest, Sha256};

const FIELD: &str = "denied_route_binding";
const TARGET: &str = "no_denied_artifact_restored";
const INVALID: &str =
    "denied_artifact_route: SMVと対応表が一致しません．同じシナリオで両方を再生成してください";

pub(crate) fn fingerprint(smv: &str, mut map: Value) -> Result<String, String> {
    map.as_object_mut().ok_or(INVALID)?.remove(FIELD);
    map.sort_all_objects();
    let mut digest = Sha256::new();
    digest.update(b"workflow-smv:denied-route:v1\0");
    digest.update((smv.len() as u64).to_be_bytes());
    digest.update(smv.as_bytes());
    digest.update(serde_json::to_vec(&map).map_err(|e| e.to_string())?);
    Ok(format!("{:x}", digest.finalize()))
}

pub(crate) fn check(smv: &str, map: Option<&Value>) -> Result<(), String> {
    let protected = smv.lines().any(|line| {
        line.trim_start()
            .starts_with("CTLSPEC NAME no_denied_artifact_restored ")
    });
    let declared = map.is_some_and(|m| {
        m.get(FIELD).is_some()
            || m["primary_property"] == TARGET
            || !m["run_pair"]["denied_artifact_route"].is_null()
    });
    if !declared && !protected {
        return Ok(());
    }
    let m = map.ok_or(INVALID)?;
    if !protected
        || m["primary_property"] != TARGET
        || !m["run_pair"]["denied_artifact_route"].is_object()
        || m[FIELD] != fingerprint(smv, m.clone())?
    {
        return Err(INVALID.into());
    }
    Ok(())
}

/// A condition adds exactly one INIT after validating the original pair.
pub(crate) fn conditioned(smv: &str, map: &Value, original: &str) -> Result<String, String> {
    if map.get(FIELD).is_none() {
        return Ok(original.to_owned());
    }
    let mut derived = map.clone();
    derived[FIELD] = Value::String(fingerprint(smv, map.clone())?);
    serde_json::to_string(&derived).map_err(|e| e.to_string())
}
