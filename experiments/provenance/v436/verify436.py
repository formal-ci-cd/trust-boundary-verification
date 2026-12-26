"""Compare the unchanged solver, pre-fix CLI and post-fix CLI on the same local models."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

CORE = """MODULE main
VAR x : boolean;
FROZENVAR enabled : boolean;
IVAR tick : boolean;
DEFINE
  at_start := !x;
  alias_x := x;
  constant_true := TRUE;
  constant_false := FALSE;
  tautology := x | !x;
  error := x & enabled;
INIT enabled
ASSIGN
  init(x) := FALSE;
  next(x) := case tick : !x; TRUE : x; esac;
"""
VARS = {n: {"kind": kind, "domain": "boolean"}
        for n, kind in zip(("x", "enabled", "tick"), ("VAR", "FROZENVAR", "IVAR"))}
MODES = {
    "plain": [], "dynamic": ["--dynamic-reordering"],
    "tables": ["--large-bdd-tables", "--no-forward"], "ag": ["--ag-only"],
    "ag_dynamic": ["--ag-only", "--dynamic-reordering"],
}
STAGES = ["no_pr_placement_context", "no_pr_object_restored", "no_pr_artifact_boundary"]
TOTAL = "The transition relation is total: No deadlock state exists"
DEAD = "The transition relation is not total. A state without"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    with path.open("xb") as f:
        f.write(data)


def execute(d, name, cmd):
    log = d / name
    with log.open("xb") as out:
        p = subprocess.run(cmd, cwd=d, stdout=out, stderr=subprocess.STDOUT, timeout=65)
    return p.returncode, log.read_text()


def models(d, compiler, examples):
    for role in ("read", "write"):
        folder = d / role
        folder.mkdir()
        for file in (f"sender-{role}.yml", "reader.yml", "settings.json"):
            save(folder / file, (examples / file).read_bytes())
        status, text = execute(folder, "compile.log", [
            compiler, "compile", f"sender-{role}.yml", "reader.yml", "--scenario", "settings.json",
            "--classify-completions", "--classify-receipts", "--compare-initial-outcomes",
            "--output", "case.smv"])
        assert status == 0, text[-500:]
        props = json.loads((folder / "case.smv.map.json").read_bytes())["properties"]
        assert all(name in props for name in STAGES)
        assert all(any(mark in f for f in props.values()) for mark in (" EX ", " EF ", " EG ", "!(EF "))
        yield folder, props, list(MODES)
    for target in ("x", "enabled", "at_start", "alias_x", "constant_true",
                   "constant_false", "tautology", "error", "nested", "empty", "dead", "late_dead"):
        expr = "AG !x" if target in ("empty", "dead", "late_dead") else f"AG !{target}"
        extra = {"empty": "INIT FALSE", "dead": "TRANS FALSE", "late_dead": "TRANS !x"}.get(target, "")
        if target == "nested":
            expr = "AG !(x & EF !x)"
        folder = d / target
        folder.mkdir()
        props = {"q": expr}
        save(folder / "case.smv", (CORE + f"{extra}\nCTLSPEC NAME q := {expr};\n").encode())
        save(folder / "case.smv.map.json", json.dumps({"variables": VARS, "properties": props}).encode())
        modes = ["plain", "tables"] if target == "nested" else ["plain", "ag"]
        if target in ("constant_true", "late_dead", "empty"):
            modes += ["dynamic", "tables", "ag_dynamic"]
        yield folder, props, modes


def answers(text):
    return sorted((m[1], m[2] == "true") for m in re.finditer(
        r"(?m)^-- specification +(.+?) +is (true|false) *$", text) if m[1] != "FALSE")


def trace_stats(text):
    paths = []
    for part in re.split(r"(?m)^-- (?:specification|invariant) +", text)[1:]:
        line = part.partition("\n")[0].strip()
        if not line.endswith(" is false") or line.startswith("FALSE "):
            continue
        expr = line.removesuffix(" is false").strip()
        name = re.fullmatch(r"AG !(\w+)", expr)
        values = re.findall(rf"(?m)^\s*{name[1]} = (\S+)", part) if name else []
        paths.append([expr, part.count("-> State:"), values[-1] if values else None])
    return sorted(paths)


def fsm(text):
    return [line.strip() == TOTAL for line in text.splitlines() if line.strip() in (TOTAL, DEAD)]


def cli(folder, binary, label, mode, expected, names):
    stem = f"{mode}-{label}"
    log = folder / f"{stem}.log"
    code, _ = execute(folder, stem + ".out", [
        binary, "verify", "case.smv", "--log", log.name, "--timeout", "55",
        *MODES[mode], *[word for name in names for word in ("--property", name)]])
    if not log.exists() or "--- verification summary ---\n" not in (text := log.read_text()):
        return {"exit": code, "status": "no-summary"}
    raw, summary = text.split("--- verification summary ---\n")
    raw = raw.split("--- SAT AG replay")[0]
    r = json.loads(summary)
    seen = sorted((p["expression"], p["value"]) for p in r["properties"])
    paths = r["witnesses"]
    return {"exit": code, "status": r["status"], "n": len(seen),
            "same": seen == expected == answers(raw),
            "fsm": fsm(raw), "initial": [r["initial_states_nonempty"], r["ctl_initial_states_nonempty"]],
            "raw_witnesses": trace_stats(raw),
            "published": sorted([w["property"], len(w["states"])] for w in paths),
            "ag_replayed": r.get("ag_inputs_replayed"), "log": digest(log)}


def run(old, new, root, samples):
    root.mkdir()
    solver = Path(shutil.which("NuSMV")).resolve()
    rows = {}
    for folder, props, modes in models(root, old, samples):
        code, raw = execute(folder, "direct.log", [solver, "-ctt", "case.smv"])
        found = answers(raw)
        assert code == 0 and sorted(props.values()) == [q for q, _ in found], (folder, raw[-500:])
        assert len(set(props.values())) == len(props)
        result = rows[folder.name] = {
            "model": digest(folder / "case.smv"), "map": digest(folder / "case.smv.map.json"),
            "direct": digest(folder / "direct.log"), "fsm": fsm(raw), "answers": found,
            "witnesses": trace_stats(raw), "comparisons": {}}
        for mode in modes:
            names = (STAGES if len(props) > 1 else ["q"]) if mode.startswith("ag") else []
            expected = [p for p in found if not names or p[0] in {props[n] for n in names}]
            pair = result["comparisons"][mode] = {
                label: cli(folder, binary, label, mode, expected, names)
                for label, binary in [("old", old), ("new", new)]}
            print(folder.name, mode, [(r["status"], r.get("same")) for r in pair.values()], flush=True)
    data = {"tools": [digest(p) for p in (old, new, solver)], "rows": rows}
    save(root / "results.json", (json.dumps(data, separators=(",", ":")) + "\n").encode())


if __name__ == "__main__":
    run(*[Path(v).resolve() for v in sys.argv[1:]])
