"""Replay unmodified generated models with default order and witnesses, including all other properties."""

import shutil
import subprocess
import sys
from pathlib import Path

from design539 import D, encode, ensure, sha, validate
from log539 import log_values
from score539 import load

Q = {"external": "AG !pr_object_restored", "boundary": "AG !pr_artifact_boundary"}


def trace(w, expected):
    slot = int(expected["restored1"])
    obj = f"object_{slot}"
    hit = f"object_receipt_{slot}"
    prev = {}
    steps = []
    for row in w["states"]:
        state = {**prev, **row["changes"]}
        ensure(state["fork_r0"] == "TRUE", "origin")
        values = [
            state["pc_j0"],
            state["pc_j1"],
            state[obj],
            state[obj + "_untrusted"],
            state[hit],
            state[hit + "_pr_restored"],
        ]
        steps.append(values)
        prev = state
    check(steps, expected)
    return steps


def check(steps, expected):
    ensure(steps[0][2:] == ["FALSE"] * 4 and steps[-1][4:] == ["TRUE"] * 2, "endpoints")
    n = next(i for i, s in enumerate(steps) if s[4] == "TRUE")
    ensure(
        n > 0
        and steps[n - 1][2:] == ["TRUE", "TRUE", "FALSE", "FALSE"]
        and steps[n - 1][1] == "s0",
        "precedence",
    )
    ensure(
        steps[n - 1][0] == ("failed" if expected["sender_failed"] else "done"),
        "sender conclusion",
    )


def record(b, models, out):
    out.mkdir()
    base = load(models / "measure.json")
    ensure(
        base["registration"] == sha((D / "frozen.json").read_bytes()), "registration"
    )
    ensure(
        sha(b.read_bytes()) == base["compiler"]
        and sha(Path(shutil.which("NuSMV")).read_bytes()) == base["solver"],
        "executable",
    )
    result = {}
    for k, p in validate().items():
        work = out / k
        work.mkdir()
        source = models / k / "pair.smv"
        ensure(sha(source.read_bytes()) == base["rows"][k]["smv"], k)
        for n in ("pair.smv", "pair.smv.map.json"):
            shutil.copyfile(models / k / n, work / n)
        with (work / "response.json").open("xb") as stream:
            rc = subprocess.run(
                [b, "verify", "pair.smv", "--log", "solver.log", "--timeout", "60"],
                cwd=work,
                stdout=stream,
                check=False,
            ).returncode
        ensure(rc == 0, k)
        doc = load(work / "response.json")
        verified = log_values(
            (work / "solver.log").read_text(), (work / "response.json").read_text()
        )
        ensure(
            doc["initial_states_nonempty"] is doc["ctl_initial_states_nonempty"] is True
            and doc["status"] == base["rows"][k]["status"]
            and "No deadlock state exists" in (work / "solver.log").read_text(),
            k,
        )
        answers = {s["expression"]: s["value"] for s in doc["properties"]}
        ensure(
            answers == verified
            and len(answers) == len(doc["properties"])
            and all(type(v) is bool for v in answers.values()),
            k,
        )
        reach = {n: not answers[prop] for n, prop in Q.items()}
        paths = {}
        for n, prop in Q.items():
            hits = [x for x in doc["witnesses"] if x["property"] == prop]
            ensure(len(hits) == int(reach[n]), k)
            if hits:
                paths[n] = trace(hits[0], p["expected"])
        result[k] = {"reach": reach, "paths": paths}
    with (out / "summary.json").open("xb") as f:
        f.write(encode(result))
    return result


def audit(result):
    fixed = load(D / "measure.json")["rows"]
    reg = validate()
    ensure(reg.keys() == result.keys(), "cohort")
    count = 0
    for k, r in result.items():
        ensure(r["reach"] == {n: fixed[k]["reach"][n] for n in Q}, "direct vs probe")
        ensure(set(r["paths"]) == {n for n in Q if reg[k]["expected"][n]}, k)
        for steps in r["paths"].values():
            check(steps, reg[k]["expected"])
            count += 1
    ensure(count == 36, "path count")
    print("384 originals / 768 paired verdicts / 36 projected witnesses")


if __name__ == "__main__":
    audit(
        record(*(Path(p).resolve() for p in sys.argv[1:]))
        if len(sys.argv) > 1
        else load(D / "paths.json")
    )
