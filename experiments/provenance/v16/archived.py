"""Check a previously executed trace against the new guards, without solving again."""

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from paired import get
from scan import digest, require, write

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v14"))
from replay_audit import confirm, data, files, xml_read


def audit(root):
    # This path is already known. Run v14's transcript and XML checks again.
    d = Path("outputs/provenance-v9/original/dev")
    i = 102
    record = get(d / "verified.json")[i]
    require(
        str(record["id"]) == "238" and record["kind"] == "object", "different sample"
    )
    original = d / f"{i}.smv"
    proof = d / f"{i}.xml"
    require(digest(original) == record["model"], "model identity")
    depth = xml_read(proof, "object")
    require(depth == record["depth"], "depth")
    ids = files(d)
    [(_, log, meta)] = [r for r in data(d, ids) if r[0] == i]
    require(meta["raw"] == record["raw"], "archive changed")
    confirm(log, meta["exit"], depth)

    # The archive has passive v3 monitors. No original variable or guard may be replaced.
    full = original.read_text()
    base = (root / "orig/dev-238/model.smv").read_text()
    require(full.startswith(base), "base model changed")
    tail = full[len(base) :]
    for line in tail.splitlines():
        if line and not line.startswith(" "):
            require(line in {"DEFINE", "VAR", "ASSIGN"}, "non-monitor section")
        if line.startswith("  ") and not line.startswith("    "):
            require(re.match(r"  (?:(?:init|next)\()?v3_", line), "modified base")
    model = (root / "strict/dev-238/model.smv").read_text()
    observations = get(root / "strict/dev-238/model.smv.map.json")["upload_presence"]
    active = {(r["job"], r["step"]): r for r in observations if r["assumed"]}
    # Pairing verifies that the new TRANS clauses only block the selected
    # actor at the exact source PC, with the step enabled and the set empty.
    defs = dict(re.findall(r"^  (upload_\w+) := (.*);$", model, re.MULTILINE))
    for (j, s), r in active.items():
        require(f"TRANS actor = {j + 1} -> !{r['empty']}\n" in model, "guard")
        require(defs[r["empty"]].startswith(f"((pc_j{j} = s{s} & "), "PC guard")
    crossed = []
    for n, node in enumerate(ET.parse(proof).findall("./node")[:-1]):
        j = int(node.find('./input/value[@variable="actor"]').text) - 1
        state = {x.attrib["variable"]: x.text for x in node.findall("./state/value")}
        if j < 0 or not re.fullmatch(r"s\d+", state[f"pc_j{j}"]):
            continue
        s = int(state[f"pc_j{j}"][1:])
        if (j, s) not in active:
            continue
        require(
            defs[active[j, s]["empty"]].startswith(
                f"((pc_j{j} = s{s} & (had_failure_j{j} & TRUE)) & "
            ),
            "condition changed",
        )
        require(state[f"had_failure_j{j}"] == "FALSE", "guard not discharged")
        crossed.append([n, j, s])
    require(crossed == [[16, 25, 15]], "trace drift")
    return {
        "depth": depth,
        "old_smv": digest(original),
        "xml": digest(proof),
        "old_log": digest_bytes(log),
        "old_replayed": True,
        "case": "dev-238",
        "skipped": crossed,
        "new_guard_check": "prefix admissible",
        "new_solve": False,
    }


def digest_bytes(data):
    import hashlib

    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    result = audit(Path(sys.argv[1]))
    print(result)
    write(Path(sys.argv[2]), result)
