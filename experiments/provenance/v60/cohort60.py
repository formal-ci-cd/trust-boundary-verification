"""Pin the models and historic selection, even for a different set of timings."""

from pathlib import Path
import hashlib
import json


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_source(a):
    fixed = Path(__file__).resolve().parent / "xeon-first.json"
    fresh = a.first / "summary.json"
    if sha256(fixed) == sha256(fresh):
        return True
    if not a.new_timings:
        return False
    expected = json.loads(fixed.read_bytes())
    actual = json.loads(fresh.read_bytes())
    for name in ("solver", "step_limit", "limit", "memory"):
        if expected[name] != actual[name]:
            return False
    if expected["records"].keys() != actual["records"].keys():
        return False
    for k, r in expected["records"].items():
        row = actual["records"][k]
        for key in (
            "n",
            "cache",
            "replace",
            "expected",
            "input",
            "model",
            "mapping",
            "size",
        ):
            if r[key] != row[key]:
                return False
        for field, path in [
            ("input", "input.yml"),
            ("model", "model.smv"),
            ("mapping", "model.smv.map.json"),
        ]:
            if sha256(a.first / k / path) != r[field]:
                return False
        probe = (a.first / k / "control/q.smv").read_text()
        body = (a.first / k / "model.smv").read_text().split("\nCTLSPEC ")[0]
        term = f"(member_receipt_0_untrusted & pc_j0 = done & outcome_j0_s{r['n'] + 2} = v73756363657373)"
        if (
            probe
            != body + "\nDEFINE\n  v16_initial := TRUE;\n  v16_joint := " + term + ";\n"
        ):
            return False
    return True
