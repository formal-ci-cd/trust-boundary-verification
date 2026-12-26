"""Fixed response controls for the CLI. The checker child cannot fall through to a real NuSMV."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ONLY = "--answers-only"
TABLES = "--large-bdd-tables"
PROPS = {"q": "AG !x", "branch": "AG !(x & EF !x)", "safe": "AG !never"}
SMV = """MODULE main
VAR x : boolean;
FROZENVAR fork : boolean;
DEFINE never := FALSE;
ASSIGN init(x) := FALSE; next(x) := !x;
""" + "".join(f"CTLSPEC NAME {n} := {q};\n" for n, q in PROPS.items()) + "TRANS TRUE\n"
TOTAL = "The transition relation is total: No deadlock state exists"
DEAD = "The transition relation is not total. A state without"
CTL = "-- specification FALSE  is false"
FINITE = "-- invariant FALSE is false"
HEADER = "-- as demonstrated by the following execution sequence"
STATE = "  -> State: 2.1 <-\n    x = FALSE\n    fork = TRUE"
TRACE = f"""{HEADER}
Trace Description: CTL Counterexample
Trace Type: Counterexample
{STATE}
  -> State: 2.2 <-
    x = TRUE"""
SET = "Hard limit for cache size: 4194304\nLimit for fast unique table growth: 4194304"
FINISH = "TBV_BDD_CHECKS_FINISHED"
MOCK = """
import json, os, sys, time
from pathlib import Path
d = Path(os.environ["CONTROL446"])
args = sys.argv[1:]
data = {"flags": args[:-1], "model": Path(args[-1]).read_text()}
if "-source" in args:
    data["script"] = Path(args[args.index("-source") + 1]).read_text()
with (d / "called.json").open("x") as f:
    json.dump(data, f)
sys.stdout.buffer.write((d / "response.txt").read_bytes())
sys.stdout.flush()
if os.environ["CASE446"] == "timeout":
    time.sleep(4)
sys.exit(int(os.environ["CASE446"] == "exit1"))
"""


def matrix():
    # Each positive control has exactly one expected boolean multiset, independent of output order.
    for mode in ("plain", "tables"):
        for kind in ("mixed", "select_false", "select_true", "ordinary", "bare_atom", "bare_nested",
                     "full_trace", "probe_trace", "invar_trace", "state_after_true", "input_only",
                     "header_only", "missing_ctl", "missing_finite", "missing_total", "extra_total",
                     "wrong_answer", "repeat_answer", "missing_answer", "parser_error", "exit1"):
            yield mode, kind, []
    for kind in ("empty", "empty_ctl", "deadlock", "duplicate_ctl", "duplicate_finite", "bad_answer",
                 "extra_invariant", "trace_type", "trace_description", "timeout"):
        yield "plain", kind, []
    for kind in ("no_finish", "wrong_size"):
        yield "tables", kind, []
    for kind, flags in {
        "no_map": [], "bad_map": [], "hidden_mismatch": ["--property", "q"],
        "extra_spec": [], "duplicate": [ONLY], "ag": ["--ag-only", "--property", "q"],
        "decision": ["--ctl-decision", "q"], "safety": ["--safety-only", "bdd"],
        "condition": ["--condition", "run0.fork"], "absent": ["--property", "absent"],
        "repeat": ["--property", "q", "--property", "q"],
    }.items():
        yield "preflight", kind, flags


def setup(mode, kind, extra):
    selected = {"select_false": "branch", "select_true": "safe", "ordinary": "q",
                "bare_atom": "q", "bare_nested": "branch"}.get(kind)
    ordinary = kind in ("ordinary", "bare_atom", "bare_nested")
    flags = ([] if ordinary else [ONLY]) + ([TABLES] if mode == "tables" else []) + extra
    if selected:
        flags.extend(["--property", selected])
    if kind == "mixed":
        flags.extend(["--dynamic-reordering", "--no-forward", "--monolithic"])
    props = {selected: PROPS[selected]} if selected else PROPS
    answers = [f'-- specification {q}  is {"true" if n == "safe" else "false"}'
               for n, q in reversed(props.items())]
    domain = [TOTAL, CTL]
    if kind in ("ordinary", "full_trace"):
        answers.append(TRACE)
    elif kind == "probe_trace":
        domain.append(TRACE)
    elif kind == "invar_trace":
        pass  # Added after the finite initial-domain result below.
    elif kind == "state_after_true":
        answers.insert(1, STATE)
    elif kind == "missing_answer":
        answers.pop()
    elif kind == "repeat_answer":
        answers[-1] = answers[0]
    elif kind == "wrong_answer":
        answers[-1] = answers[-1].replace("!x", "!other")
    elif kind == "missing_ctl":
        domain.remove(CTL)
    elif kind == "missing_total":
        domain.remove(TOTAL)
    elif kind == "deadlock":
        domain[0] = DEAD
    elif kind == "empty_ctl":
        domain[1] = CTL.replace("is false", "is true")
    elif kind == "empty":
        answers = [s.replace("is false", "is true") for s in answers]
        domain[1] = CTL.replace("is false", "is true")
    lines = domain + answers
    if kind != "missing_finite":
        lines.append(FINITE.replace("is false", "is true") if kind == "empty" else FINITE)
    additions = {
        "input_only": "  -> Input: 2.2 <-\n    actor = 1", "header_only": HEADER,
        "extra_total": DEAD, "parser_error": "Parser error", "invar_trace": TRACE,
        "duplicate_ctl": CTL, "duplicate_finite": FINITE, "bad_answer": "-- specification AG !x is unknown",
        "extra_invariant": "-- invariant x is true", "trace_type": "Trace Type: Counterexample",
        "trace_description": "Trace Description: CTL Counterexample",
    }
    if kind in additions:
        lines.append(additions[kind])
    if mode == "tables":
        lines = [SET, *lines, SET.replace("4194304", "524288") if kind == "wrong_size" else SET]
        if kind != "no_finish":
            lines.append(FINISH)
    return flags, props, "\n".join(lines) + "\n"


def trial(binary, root, mode, kind, flags):
    d = root / f"{mode}-{kind}"
    d.mkdir()
    options, props, body = setup(mode, kind, flags)
    model = SMV + ("LTLSPEC G !x;\n" if kind == "extra_spec" else "")
    (d / "case.smv").write_text(model)
    mapping = {"properties": dict(PROPS), "primary_property": "q", "ir": {"diagnostics": []},
               "external_conditions": [{"owner": "run0", "name": "fork", "symbol": "fork"}],
               "variables": {"fork": {"kind": "FROZENVAR", "domain": "boolean"},
                             "x": {"kind": "VAR", "domain": "boolean"}}}
    if kind in ("bad_map", "hidden_mismatch"):
        mapping["properties"]["safe"] = "AG !other"
    if kind != "no_map":
        (d / "case.smv.map.json").write_text(json.dumps(mapping))
    (d / "response.txt").write_text(body)
    p = subprocess.run([binary, "verify", "case.smv", "--log", "verify.log",
                        "--timeout", "1" if kind == "timeout" else "8", *options],
                       cwd=d, capture_output=True, timeout=12,
                       env={"PATH": str(root), "TMPDIR": str(d), "CONTROL446": str(d), "CASE446": kind})
    (d / "stdout").write_bytes(p.stdout)
    (d / "stderr").write_bytes(p.stderr)
    called = d / "called.json"
    record = json.loads(called.read_bytes()) if called.exists() else {}
    result = json.loads(p.stdout) if p.stdout else {}
    status = result.get("status")
    checks = {}
    if mode == "preflight":
        checks["rejected_before_solver"] = p.returncode != 0 and not record and not result
    else:
        only = ONLY in options
        positive = kind in ("mixed", "select_false", "select_true", "ordinary")
        observed = record.get("flags", [])
        text = record.get("model", "")
        receipt = (d / "verify.log").read_text() if (d / "verify.log").exists() else ""
        checks["log"] = bool(result) and "--- verification summary ---\n" in receipt and (
            json.loads(receipt.split("--- verification summary ---\n")[1]) == result)
        checks["invocation"] = bool(record) and observed.count("-dcx") == int(only) and "-AG" not in observed
        checks["model"] = all(text.count(line) == 1 for line in [
            "CTLSPEC NAME compiler_initial_state_probe := FALSE;",
            "INVARSPEC NAME compiler_finite_initial_probe := FALSE;", "TRANS TRUE",
            *[f"CTLSPEC NAME {n} := {q};" for n, q in props.items()]]) and text.count("CTLSPEC NAME ") == len(props) + 1
        checks["fsm"] = "-ctt" in observed if mode == "plain" else (
            "-source" in observed and all(cmd in record["script"].splitlines()
                                          for cmd in ("check_fsm", "check_ctlspec", "check_invar")))
        if kind == "mixed":
            checks["options"] = all(f in observed for f in ("-dynamic", "-df", "-mono"))
        checks["result_mode"] = result.get("answers_only", False) is only and "ag_inputs_replayed" not in result
        checks["status"] = ((p.returncode == 0 and status == "completed-within-finite-model") if positive else
                            (p.returncode != 0 and status == {"empty": "empty-initial-domain",
                             "empty_ctl": "empty-ctl-initial-domain", "deadlock": "non-total-model",
                             "timeout": "timeout"}.get(kind, "verification-failed")))
        checks["witnesses"] = (result.get("witnesses") == [] if kind != "ordinary" else
                               [len(w["states"]) for w in result.get("witnesses", [])] == [2])
        if positive:
            checks["probes"] = all(result.get(k) is True for k in
                                   ("initial_states_nonempty", "ctl_initial_states_nonempty"))
            checks["answers"] = sorted((r["expression"], r["value"]) for r in result.get("properties", [])) == sorted(
                (q, n == "safe") for n, q in props.items())
            checks["subset"] = result.get("selected_properties") == (None if props == PROPS else props)
    return {"exit": p.returncode, "status": status, "called": bool(record),
            "mismatch": [name for name, passed in checks.items() if not passed]}


def run(binary, root):
    root.mkdir()
    stub = root / "NuSMV"
    stub.write_text(f"#!{sys.executable} -B\n" + MOCK)
    stub.chmod(0o700)
    rows = {f"{m}-{k}": trial(binary, root, m, k, flags) for m, k, flags in matrix()}
    bad = {k: v for k, v in rows.items() if v["mismatch"]}
    doc = {"cli": hashlib.sha256(binary.read_bytes()).hexdigest(),
           "script": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "rows": rows}
    with (root / "results.json").open("x") as out:
        json.dump(doc, out, indent=2)
    print(len(rows), "cases", len(bad), "mismatches", bad, flush=True)
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    run(*[Path(p).resolve() for p in sys.argv[1:]])
