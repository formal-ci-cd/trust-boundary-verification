"""Two parallel children in forced order. Only a test subprocess sees the NuSMV shim."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

PENDING, SUCCESS = ["v" + v.encode().hex() for v in ("pending", "success")]
CHOICE = "parallel_choice_j0_s0"
OUT = ["outcome_j0_s0", "outcome_j0_s1"]
MODEL = f"""MODULE main
IVAR actor : 0..1;
     {CHOICE} : 0..1;
VAR pc_j0 : {{s0, done}};
    {OUT[0]} : {{{PENDING}, {SUCCESS}}};
    {OUT[1]} : {{{PENDING}, {SUCCESS}}};
DEFINE ready := pc_j0 = s0;
       finished := pc_j0 = done;
       take_1 := actor = 1 & {CHOICE} = 1;
       take_0 := actor = 1 & {CHOICE} = 0 & {OUT[1]} = {SUCCESS};
ASSIGN
 init(pc_j0) := s0;
 init({OUT[0]}) := {PENDING};
 init({OUT[1]}) := {PENDING};
 next(pc_j0) := case take_0 : done; TRUE : pc_j0; esac;
 next({OUT[0]}) := case take_0 : {SUCCESS}; TRUE : {OUT[0]}; esac;
 next({OUT[1]}) := case take_1 : {SUCCESS}; TRUE : {OUT[1]}; esac;
CTLSPEC NAME q := AG !finished;
CTLSPEC NAME early := AG !ready;
"""
MAP = {
    "variables": {
        "pc_j0": {"kind": "VAR", "domain": "{s0, done}"},
        **{n: {"kind": "VAR", "domain": f"{{{PENDING}, {SUCCESS}}}"} for n in OUT},
        **{n: {"kind": "IVAR", "domain": "0..1"} for n in ["actor", CHOICE]},
    },
    "ir": {"jobs": [{"steps": [
        {"source": f"child-{i}", "parallel": {"first": 0, "count": 2}}
        for i in range(2)
    ]}]},
    "properties": {"q": "AG !finished", "early": "AG !ready"},
}
TOTAL = "The transition relation is total: No deadlock state exists"
OPTIONS = {"standard": [], "tables": ["--large-bdd-tables"], "ag": ["--ag-only"]}


def save(path, data):
    with path.open("xb") as f:
        f.write(data)


def shim():
    case = os.environ["TEST432"]
    sat = "verify.cmd" in sys.argv
    cmd = [os.environ["REAL432"], *sys.argv[1:]]
    if case == "dcx" and not sat:
        cmd.insert(1, "-dcx")
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = result.stdout
    root = Path(os.environ["RUN432"])
    save(root / ("sat.raw" if sat else "bdd.raw"), log)
    if result.returncode or case == "dcx":
        sys.stdout.buffer.write(log)
        return result.returncode
    text = log.decode()
    before = text
    if not sat:
        if case == "prefix":
            # Preserve the true initial state and every other specification/probe.
            text = re.sub(r"(?ms)(^-- specification AG !finished is false\n.*?^\s*-> State: .*?\n.*?)^\s*-> Input: .*?(?=^-- (?:invariant|specification) |\Z)", r"\1", text)
        elif case == "contradiction":
            text += "\nThe transition relation is not total. A state without\n"
        elif case == "error":
            text += "\nParser error\n"
        elif case == "missing_total":
            text = text.replace(TOTAL, "")
        elif case == "missing_probe":
            text = re.sub(r"(?m)^-- invariant\s+FALSE\s+is false\s*$", "", text)
        elif case == "bad_query":
            text = text.replace("AG !finished is false", "AG !another is false")
        elif case == "no_exit":
            text += "\n"
        elif case == "exit1":
            sys.stdout.write(text)
            return 1
        elif case == "utf8":
            sys.stdout.buffer.write(log + b"\xff")
            return 0
    elif case == "render":
        # Save the original and create a fresh file where the second IVAR update is missing.
        path = Path("verified.txt")
        data = path.read_bytes()
        changed = re.sub(rb"(?m)^[ \t]*parallel_choice_j0_s0 = 0[ \t]*\r?\n", b"", data)
        assert changed != data
        save(root / "verified.raw", data)
        path.rename("verified.original")
        save(path, changed)
        save(root / "verified.changed", changed)
    elif case == "sat_conflict":
        text += "\nTrace execution failed!\n0 steps performed.\n"
    elif case == "sat_hang":
        text += "\n"
    if (sat and case in ("sat_conflict", "sat_hang")) or (
        not sat and case not in ("render", "sat_conflict", "sat_hang")
    ):
        assert before != text, case
    sys.stdout.write(text)
    sys.stdout.flush()
    if (case == "no_exit" and not sat) or (case == "sat_hang" and sat):
        time.sleep(4)
    return 0


def inspect(w):
    states = w["states"]
    positions = [s["source_locations"] for s in states]
    inputs = [[s["inputs"].get(n) for n in ["actor", CHOICE]] for s in states[:-1]]
    actual = [[s["values"].get(n) for n in ["pc_j0", *OUT]] for s in states]
    expected = [["s0", PENDING, PENDING]]
    for actor, choice in inputs:
        pc, first, second = expected[-1]
        if actor == "1" and choice == "1":
            second = SUCCESS
        elif actor == "1" and choice == "0" and second == SUCCESS:
            pc, first = "done", SUCCESS
        expected.append([pc, first, second])
    target = "done" if w["property"] == "AG !finished" else "s0"
    return {
        "states": len(states), "inputs": inputs, "sources": positions,
        "transition_ok": actual == expected and not states[-1]["inputs"]
        and all(v in ("0", "1") for pair in inputs for v in pair),
        "target": bool(states) and actual[-1][0] == target,
    }


def trial(root, binary, solver, mode, case):
    d = root / f"{mode}-{case}"
    d.mkdir()
    model = MODEL + {"empty": "INIT FALSE\n", "deadlock": "TRANS FALSE\n",
                     "syntax": "TRANS )\n"}.get(case, "")
    save(d / "case.smv", model.encode())
    save(d / "case.smv.map.json", json.dumps(MAP).encode())
    env = dict(os.environ, TMPDIR=str(d))
    if case not in ("control", "early", "empty", "deadlock", "syntax"):
        env.update(PATH=str(root) + os.pathsep + env["PATH"], REAL432=str(solver),
                   RUN432=str(d), TEST432=case)
    cmd = [str(binary), "verify", "case.smv", "--log", "check.log",
           "--property", "early" if case == "early" else "q", *OPTIONS[mode],
           "--timeout", "1" if case in ("no_exit", "sat_hang") else "10"]
    p = subprocess.run(cmd, cwd=d, env=env, capture_output=True, timeout=20)
    save(d / "result.json", p.stdout)
    save(d / "stderr", p.stderr)
    r = json.loads(p.stdout) if p.stdout else {}
    return {
        "exit": p.returncode, "status": r.get("status"), "solver_exit": r.get("exit_code"),
        "replayed": r.get("ag_inputs_replayed"), "answers": r.get("properties"),
        "initial": [r.get(n) for n in ("initial_states_nonempty", "ctl_initial_states_nonempty")],
        "paths": [inspect(w) for w in r.get("witnesses", [])],
    }


def run(binary, root):
    solver = Path(shutil.which("NuSMV")).resolve()
    root.mkdir()
    save(root / "NuSMV", b"#!/usr/bin/env python3\n" + Path(__file__).read_bytes())
    (root / "NuSMV").chmod(0o700)
    cases = {
        "standard": "control dcx prefix exit1 no_exit contradiction error missing_total missing_probe bad_query utf8",
        "tables": "control dcx exit1",
        "ag": "control early empty deadlock syntax dcx prefix exit1 render sat_conflict sat_hang",
    }
    rows = {}
    for mode, names in cases.items():
        for case in names.split():
            name = f"{mode}-{case}"
            rows[name] = trial(root, binary, solver, mode, case)
            print(name, rows[name], flush=True)
    out = {"tools": [hashlib.sha256(p.read_bytes()).hexdigest() for p in (binary, solver)],
           "rows": rows}
    save(root / "results.json", (json.dumps(out, indent=2) + "\n").encode())
    for mode in OPTIONS:
        r = rows[f"{mode}-control"]
        assert r["exit"] == 0 and r["initial"] == [True, True], r
        [w] = r["paths"]
        assert w["target"] and w["transition_ok"], w
        assert w["sources"] == [["child-1"], ["child-0"], []], w
    [w] = rows["ag-early"]["paths"]
    assert w["states"] == 1 and w["transition_ok"] and w["target"], w


if __name__ == "__main__":
    if Path(__file__).name == "NuSMV":
        sys.exit(shim())
    run(*[Path(v).resolve() for v in sys.argv[1:]])
