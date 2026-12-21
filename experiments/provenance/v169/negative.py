"""Fail-closed evidence tests on temporary in-memory copies of the fixed e084 result."""

import sys
from copy import deepcopy
from pathlib import Path

from check169 import answer_logs, bind, check_witness, need, read


def test(d):
    m = read((d / "pair.smv.map.json").read_bytes())
    spec, targets = bind(m)
    ans, blocks = answer_logs(
        (d / "ctl.log").read_text(), (d / "bdd.log").read_text(), spec
    )
    need(ans["old"] and ans["new"] and not ans["both"], "case")
    for role in ["old", "new"]:
        check_witness(blocks[role], m, role, targets)

    def reject(fn, *args):
        try:
            fn(*args)
        except (KeyError, ValueError):
            return
        raise ValueError("tampered case was accepted")

    reject(check_witness, blocks["new"], m, "old", targets)
    reject(check_witness, blocks["old"], m, "new", targets)
    for op in ["step", "alias", "duplicate", "recipient", "swap"]:
        clone = deepcopy(m)
        a, b = clone["object_receipts"]
        mapping = clone["run_pair"]["object_restorations"]
        if op == "step":
            clone["objects"][1]["step"] = 1
        if op == "alias":
            mapping[a["received"]] = mapping[b["received"]]
        if op == "duplicate":
            a["object"] = b["object"]
        if op == "recipient":
            b["step"] = 1
        if op == "swap":
            a["object"], b["object"] = b["object"], a["object"]
            reject(check_witness, blocks["old"], clone, "old", targets)
        else:
            reject(bind, clone)
    print("rejected 7 corruptions")


if __name__ == "__main__":
    test(Path(sys.argv[1]) / "e084")
