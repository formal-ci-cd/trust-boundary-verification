"""Depth-one specialization of the Rust emitter's grammar. Never for safety queries."""

import hashlib
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

PC = re.compile(r"^  (pc_j\d+) : \{([^}]+)\};$", re.M)
STATE = re.compile(r"^  init\((pc_j\d+)\) := (\w+);$", re.M)
PREFIX = re.compile(r"^(\(+)(actor = \d+ & (pc_j\d+) = (?:s|post)\d+)\)")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DEF = re.compile(r"^  (\w+) := (.+);$")
OPS = re.compile(r"[()|&?:;]|->|<->|\b(?:xor|xnor|case|esac|mod|in|union)\b|[=<>+*/%-]")


def false_guard(text, waiting):
    """Recognise a leftmost false factor under positive conjunctions only."""
    found = PREFIX.match(text)
    if not found or found[3] not in waiting:
        return False
    ancestors = len(found[1]) - 1
    pos = found.end()
    # At each level require the whole left operand, '&', then one operand.
    # Nested parentheses may contain arbitrary expressions. Reject ambiguous syntax.
    for _ in range(ancestors):
        if not text.startswith(" & ", pos):
            return False
        pos += 3
        depth = 0
        for op in OPS.finditer(text, pos):
            if op[0] == "(":
                depth += 1
            elif op[0] == ")":
                if not depth:
                    pos = op.end()
                    break
                depth -= 1
            elif depth == 0 and op[0] not in ("&", "="):
                return False
        else:
            return False
    return pos == len(text)


def first_edge(model):
    pcs = PC.findall(model)
    init = STATE.findall(model)
    waiting = {k for k, v in init if v == "waiting"}
    if (
        not pcs
        or len(pcs) != len(init)
        or len(init) != len(waiting)
        or waiting != {k for k, _ in pcs}
    ):
        raise ValueError("unexpected initial positions")
    start = [k + " = s0" for k, v in pcs if "s0" in v.split(", ")]
    if not start:
        raise ValueError("no step to observe")
    counters = Counter()
    definitions = {}
    initial = []
    prefix, body = model.split("\nASSIGN\n")
    if "\nDEFINE\n" in prefix:
        prefix, raw = prefix.split("\nDEFINE\n")
        for line in raw.splitlines():
            if line.startswith("INIT "):
                initial.append(line)
                continue
            m = DEF.fullmatch(line)
            if not m or m[1] in definitions:
                raise ValueError("unsupported DEFINE")
            definitions[m[1]] = m[2]
    kept = []
    for line in body.splitlines():
        if line.startswith("CTLSPEC "):
            continue
        if line.startswith("    ") and " : " in line:
            guard = line[4:].split(" : ", 1)[0]
            if false_guard(guard, waiting):
                counters["arms"] += 1
                continue
        if line.startswith("TRANS ") and " -> " in line:
            guard = line[6:].split(" -> ", 1)[0]
            if false_guard(guard, waiting):
                counters["implications"] += 1
                continue
        kept.append(line)
    body = "\n".join(kept)
    needed = set()
    pending = [prefix, body, *initial]
    while pending:
        for m in NAME.finditer(pending.pop()):
            if m[0] in definitions and m[0] not in needed:
                needed.add(m[0])
                pending.append(definitions[m[0]])
    counters["definitions"] = len(definitions) - len(needed)
    defs = "".join(f"  {name} := {rhs};\n" for name, rhs in definitions.items() if name in needed)
    probe = "  v3_entered := (" + " | ".join(start) + ");\n"
    if "v3_entered" in model:
        raise ValueError("name collision")
    return (
        prefix
        + "\nDEFINE\n"
        + defs
        + probe
        + "".join(x + "\n" for x in initial)
        + "ASSIGN\n"
        + body
        + "\n",
        dict(counters),
        probe,
    )


COMMAND = b"""read_model -i model.smv
go_bmc
echo EDGE
check_ltlspec_bmc_onepb -p "FALSE" -k 1 -l X
echo ENTER
check_ltlspec_bmc_onepb -p "X !v3_entered" -k 1 -l X
echo END
quit
"""


def original(src, probe):
    return src + "\nDEFINE\n" + probe


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(text, limit=90):
    raw = text.encode()
    result = dict(sha=sha(raw), size=len(raw))
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "model.smv").write_bytes(raw)
        try:
            p = subprocess.run(
                [shutil.which("NuSMV"), "-int"],
                input=COMMAND,
                cwd=td,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=limit,
            )
        except subprocess.TimeoutExpired:
            return dict(result, status="timeout"), b""
    result.update(exit=p.returncode, log=sha(p.stdout))
    result["status"] = "process-error" if p.returncode else parse(p.stdout.decode(errors="replace"))
    return result, p.stdout


def parse(text):
    text = text.replace("NuSMV > ", "")
    if re.search(r"error|\bundefined\b|aborting|not well typed|cannot assign", text, re.I):
        return "diagnostic"
    if re.findall(r"^(EDGE|ENTER|END) *$", text, re.M) != ["EDGE", "ENTER", "END"]:
        return "incomplete"
    first = text.split("\nEDGE", 1)[-1].split("\nENTER", 1)[0]
    second = text.split("\nENTER", 1)[-1].split("\nEND", 1)[0]
    for num, chunk, formula in [(1, first, "FALSE"), (2, second, "X !v3_entered")]:
        props = re.findall(r"^-- specification (.*?) +is false *$", chunk, re.M)
        if [s.strip() for s in props] != [formula]:
            if chunk == second and not props and "-- no counterexample found with bound 1" in chunk:
                return "edge-only"
            return "incomplete"
        if re.findall(r"-> State: (\d+\.\d+) <-", chunk) != [f"{num}.1", f"{num}.2"]:
            return "invalid-trace"
    last = second.split("-> State: 2.2 <-")[1]
    if not re.search(r"^\s*pc_j\d+ = s0\s*$", last, re.M):
        return "invalid-trace"
    return "entered"
