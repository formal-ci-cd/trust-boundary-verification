"""Check the older successful save independently of this round's expensive SAT search."""

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from paired import get
from scan import digest, require, write

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v14"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from cohorts import objects
from replay_audit import confirm, data, files, xml_read


def inspect(root):
    d = Path("outputs/provenance-v9/original/dev")
    record = get(d / "verified.json")[0]
    require(str(record["id"]) == "238" and record["kind"] == "save", "source")
    require(digest(d / "0.smv") == record["model"], "old model")
    [(_, log, meta)] = [r for r in data(d, files(d)) if r[0] == 0]
    require(meta["raw"] == record["raw"], "replay record")
    count = xml_read(d / "0.xml", "save")
    require(count == record["depth"] == 10, "frame count")
    confirm(log, meta["exit"], count)
    src = (root / "orig/dev-238/model.smv").read_text()
    base = objects.project(src)
    prior = (d / "0.smv").read_text()
    require(prior.startswith(base) and "object_receipt_" not in base, "same dynamics")
    require(
        [s for s in prior[len(base) :].splitlines() if s and not s.startswith(" ")]
        == ["DEFINE", "DEFINE"],
        "not passive",
    )
    # Removing passive latches from the newer model must leave total updates for the old states.
    flags = set(re.findall(r"^  (object_receipt_\w+) : boolean;", src, re.MULTILINE))
    updates = re.findall(
        r"^  next\((object_receipt_\w+)\) := case\n((?:    [^\n]*\n)+)  esac;",
        src,
        re.MULTILINE,
    )
    require(
        flags
        and len(flags) == len(updates)
        and {
            k
            for k, body in updates
            if body.endswith(f"    TRUE : {k};\n") and "next(" not in body
        }
        == flags,
        "latch updates",
    )
    initials = set(
        re.findall(r"^  init\((object_receipt_\w+)\) := FALSE;", src, re.MULTILINE)
    )
    require(flags == initials, "latch initial states")
    strict = (root / "strict/dev-238/model.smv").read_text()
    m = get(root / "strict/dev-238/model.smv.map.json")
    active = [r for r in m["upload_presence"] if r["job"] == 9 and r["assumed"]]
    require(
        [(r["step"], r["objects"]) for r in active] == [(8, ["object_2"])],
        "unseen step",
    )
    clauses = [
        s for s in strict.splitlines() if s.startswith("TRANS actor = 10 -> !upload_")
    ]
    require(clauses == ["TRANS actor = 10 -> !upload_j9_s8_empty"], "one extra guard")
    for line in [
        "upload_j9_s8_empty := ((pc_j9 = s8 & (had_failure_j9 & TRUE)) & upload_j9_s8_resolved & !(upload_j9_s8_available));",
        "upload_j9_s8_available := ((pc_j9 = s8 & (had_failure_j9 & TRUE)) & ((TRUE & (artifact_other_j9_2))));",
        "upload_j9_s8_resolved := (TRUE);",
    ]:
        require("\n  " + line + "\n" in strict, "guard formula")
    covered = []
    for n, node in enumerate(ET.parse(d / "0.xml").findall("node")):
        state = {v.attrib["variable"]: v.text for v in node.findall("state/value")}
        if n < count:
            require(
                node.find('./input/value[@variable="actor"]').text == "10",
                "different actor",
            )
            if state["pc_j9"] == "s8":
                require(
                    state["had_failure_j9"] == state["artifact_other_j9_2"] == "TRUE",
                    "not available",
                )
                covered.append(n)
        else:
            require(
                state["object_2"] == "TRUE"
                and state["outcome_j9_s8"] == "v73756363657373",
                "save",
            )
    require(covered == [9], "position")
    return {
        "case": "dev-238",
        "steps": count,
        "source": "object_2",
        "old_smv": record["model"],
        "xml": digest(d / "0.xml"),
        "log": record["raw"],
        "old_replayed": True,
        "survives_additional_guard": True,
        "fresh_solver_run": False,
        "passive_flags": len(flags),
    }


if __name__ == "__main__":
    report = inspect(Path(sys.argv[1]))
    print(report)
    write(Path(sys.argv[2]), report)
