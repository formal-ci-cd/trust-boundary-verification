"""Inject one bad field into ephemeral copies of the logs, never the evidence."""

import copy
import sys
import zipfile
from pathlib import Path

from panel import load_index, need, query, read
from score import answer_logs
from trace165 import witness


def test(src, d):
    idx = load_index(src)
    candidates = [k for k in idx if idx[k]["family"] == "three_writers"]
    for k in sorted(candidates):
        with zipfile.ZipFile(d / (k + ".zip")) as z:
            m = read(z.read("pair.smv.map.json"))
            ctl = z.read("ctl.log").decode()
            bdd = z.read("bdd.log").decode()
        spec = query(m, idx[k])
        ans, blocks = answer_logs(ctl, bdd, spec)
        if ans["write"]:
            break
    else:
        raise ValueError("no witness")
    block = blocks["write"]
    [(label, obj, _, _)] = witness(block, m, "write")
    witness(block, m, label)
    passed = []

    def reject(tag, f, *args):
        try:
            f(*args)
        except (KeyError, ValueError):
            passed.append(tag)
        else:
            raise ValueError("invalid case accepted: " + tag)

    def change(x, old, new):
        need(old in x, old)
        return x.replace(old, new, 1)

    for tag, old, new in [
        ("fork", "fork_r0 = TRUE", "fork_r0 = FALSE"),
        ("actor", "actor = 5", "actor = 1"),
        ("untrusted", obj + "_untrusted = TRUE", obj + "_untrusted = FALSE"),
        ("save", obj + " = TRUE", obj + " = FALSE"),
        ("order", "-> State: ", "-> State: 9"),
        (
            "success",
            "outcome_j4_s0 = v73756363657373",
            "outcome_j4_s0 = v6661696c757265",
        ),
        ("pc", "pc_j4 = s0", "pc_j4 = waiting"),
    ]:
        reject(tag, witness, change(block, old, new), m, "write")
    reject("wrong site", witness, block, m, label.replace("review", "report"))
    for tag in ["permission", "object", "receiver"]:
        u = copy.deepcopy(m)
        if tag == "permission":
            u["ir"]["jobs"][4]["permissions"]["contents"] = "read"
        for r in u["object_receipts"]:
            if tag == "object":
                r["object"] = "object_0" if obj != "object_0" else "object_1"
            if tag == "receiver":
                r["job"] = 3
        reject(tag, witness, block, u, "write")
    for tag, old, new in [
        ("bdd identity", "!req165_p2", "!req165_wrong"),
        ("bdd order", "START_write", "START_p2"),
        ("bdd polarity", "!req165_p2  is false", "!req165_p2  is true"),
        ("bdd end", "DONE165", ""),
    ]:
        reject(tag, answer_logs, ctl, change(bdd, old, new), spec)
    reject(
        "totality", answer_logs, change(ctl, "No deadlock state exists", ""), bdd, spec
    )
    reject("type diagnostic", answer_logs, ctl + "\nTYPE ERROR\n", bdd, spec)
    reject(
        "duplicate",
        answer_logs,
        ctl + "\n-- specification AG !req165_start is false\n",
        bdd,
        spec,
    )
    reject("duplicate index", read, b'{"e":true,"e":false}')
    print(k, len(passed), passed)


if __name__ == "__main__":
    test(*map(Path, sys.argv[1:]))
