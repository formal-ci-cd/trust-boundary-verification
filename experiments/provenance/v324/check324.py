"""Inspect complete states, input deltas and evaluated labels, not just digests."""

import json
import sys
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

P = Path(__file__).parent
OBS = (
    "boundary_outcome_saved",
    "boundary_outcome_sent",
    "boundary_outcome_end",
    "boundary_outcome_yes",
    "boundary_outcome_no",
    "pr_object_restored",
    "pr_artifact_boundary",
)
DEL = "artifact_delete_j1_s1"


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def differences(record, kind):
    result = {}
    for t, (x, y) in enumerate(
        zip(record["keep"][kind], record["replace"][kind], strict=True)
    ):
        need(x.keys() == y.keys(), kind)
        changes = {k: [x[k], y[k]] for k in sorted(x) if x[k] != y[k]}
        if changes:
            result[str(t)] = changes
    return result


def check(r):
    result = {k: differences(r, k) for k in ("states", "inputs", "definitions")}
    need(
        result["inputs"] == {"5": {DEL: ["FALSE", "TRUE"]}, "8": {"actor": ["3", "4"]}},
        "varying inputs",
    )
    need(
        {i: len(dd) for i, dd in result["states"].items()}
        == {"6": 9, "7": 10, "8": 11, "9": 28},
        "varying states",
    )
    for success, key in enumerate(("keep", "replace")):
        a = r[key]
        states, inputs, defs = a["states"], a["inputs"], a["definitions"]
        need(len(states) == len(defs) == 10 and len(inputs) == 9, key)
        need(
            [i["actor"] for i in inputs] == list("11122243" + str(3 + success)),
            "scheduled jobs",
        )
        for t, i in enumerate(inputs):
            need(
                i
                == {
                    "actor": i["actor"],
                    "cancel_job": "0",
                    "operation_success": "TRUE",
                    "choice_j2_s0": "1" if t == 8 else "0",
                    "choice_j3_s0": "2" if t == 8 else "0",
                    DEL: str(bool(success and t == 5)).upper(),
                },
                t,
            )
        for t, (s, d) in enumerate(zip(states, defs, strict=True)):
            need(
                len(s) == 92
                and s.keys() == states[0].keys()
                and s["fork_r0"] == "TRUE",
                "full state",
            )
            terminal = t == 9
            boundary = bool(terminal and success)
            labels = (
                3 <= t <= 6,
                t == 6,
                terminal,
                boundary,
                terminal and not success,
                terminal,
                boundary,
            )
            need(
                d == {n: str(v).upper() for n, v in zip(OBS, labels, strict=True)},
                (t, d),
            )
            live = {i for i in (0, 1) if s["object_" + str(i)] == "TRUE"}
            need(live == (set() if t < 3 else {0} if t < 6 else {success}), "owner")
            for i in live:
                need(s[f"object_{i}_untrusted"] == "TRUE", "provenance")
            for i in range(4):
                expect = "TRUE" if t == 9 and i == 3 * success else "FALSE"
                for tail in ("", "_untrusted", "_pr_restored"):
                    need(s[f"object_receipt_{i}{tail}"] == expect, "receipt")
        need(
            states[5]["pc_j1"] == "s1"
            and states[6]["pc_j1"] == ("failed", "done")[success],
            "willow",
        )
        need(
            states[9]["pc_j" + str(2 + success)] == "done"
            and states[9]["pc_j" + str(3 - success)] == "skipped",
            "receiver",
        )
    return result


if __name__ == "__main__":
    raw = (P / "results.json").read_bytes()
    need(
        sha256(raw).hexdigest()
        == "3ce75c627200c5317cfd0fd912472b50e83fa8228f221eca1695d20d28409b80",
        "saved extraction",
    )
    r = json.loads(raw)
    summary = check(r)
    p = P / "difference.json"
    if sys.argv[1:] == ["--publish"]:
        with p.open("x") as f:
            print(json.dumps(summary, indent=2, sort_keys=True), file=f)
    need(json.loads(p.read_bytes()) == summary, "delta")
    for part, t, k in (
        ("states", 3, "pc_j2"),
        ("inputs", 8, "choice_j3_s0"),
        ("definitions", 9, "pr_artifact_boundary"),
    ):
        x = deepcopy(r)
        x["replace"][part][t][k] = "changed"
        try:
            check(x)
        except ValueError:
            continue
        raise ValueError("mutation accepted " + k)
    print(
        "S0..S5 equal, U0..U4 equal; varying inputs",
        summary["inputs"],
        "3 mutations rejected",
    )
