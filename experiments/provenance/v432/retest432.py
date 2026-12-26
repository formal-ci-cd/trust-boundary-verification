"""Repeat v432 after fixing the response edits. Keep the original script and trial output."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import audit432 as old


def edit(case, text):
    match, = re.finditer(r"(?m)^-- specification +AG !finished +is false *$", text)
    if case == "bad_query":
        return text[:match.start()] + match[0].replace("!finished", "!another") + text[match.end():]
    body = text[match.end():]
    end = re.search(r"(?m)^-- (?:invariant|specification) ", body)
    trace = body[:end.start()] if end else body
    first = re.search(r"(?m)^[ \t]*-> Input:", trace)
    assert first and trace.count("-> State:") == 3
    return text[:match.end()] + trace[:first.start()] + body[len(trace):]


def shim():
    case = os.environ["TEST432"]
    if "verify.cmd" in sys.argv or case not in ("prefix", "bad_query"):
        return old.shim()
    p = subprocess.run([os.environ["REAL432"], *sys.argv[1:]],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True)
    d = Path(os.environ["RUN432"])
    old.save(d / "bdd.raw", p.stdout)
    changed = edit(case, p.stdout.decode()).encode()
    old.save(d / "bdd.changed", changed)
    sys.stdout.buffer.write(changed)
    return 0


def run(binary, root):
    solver = Path(shutil.which("NuSMV")).resolve()
    root.mkdir()
    old.save(root / "audit432.py", Path(old.__file__).read_bytes())
    old.save(root / "NuSMV", b"#!/usr/bin/env python3\n" + Path(__file__).read_bytes())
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
            d = root / name
            r = rows[name] = old.trial(root, binary, solver, mode, case)
            print(name, r, flush=True)
            assert b"Traceback (most recent call last)" not in (d / "check.log").read_bytes(), name
            if case in ("prefix", "bad_query"):
                assert (d / "bdd.changed").is_file() and r["solver_exit"] == 0, name
            elif case == "render":
                assert (d / "verified.changed").is_file(), name
            elif case in ("control", "early"):
                assert r["exit"] == 0 and r["initial"] == [True, True], r
                w, = r["paths"]
                assert w["target"] and w["transition_ok"], w
                assert w["sources"] == ([[]] if case == "early" else [["child-1"], ["child-0"], []]), w
    out = {"tools": [hashlib.sha256(p.read_bytes()).hexdigest() for p in (binary, solver)],
           "rows": rows}
    old.save(root / "results.json", (json.dumps(out, indent=2) + "\n").encode())


if __name__ == "__main__":
    if Path(__file__).name == "NuSMV":
        sys.exit(shim())
    run(*[Path(v).resolve() for v in sys.argv[1:]])
