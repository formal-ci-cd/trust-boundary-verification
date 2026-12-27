"""Re-check every proof with Lean, or audit the archived hashes only."""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
MODULES = [
    "Transfer",
    "Monitor",
    "Reference",
    "Certificate",
    "Queries",
    "Evidence",
    "Closure",
    "EndToEnd",
    "Graph",
]


def need(ok, why):
    if not ok:
        raise ValueError(why)


def source(name):
    return (D.parent / "v572" if name == "Transfer" else D) / (name + ".lean")


def audit(data):
    need(set(data) == set(MODULES), "proof group")
    count = 0
    for name, entry in data.items():
        raw = source(name).read_bytes()
        need(hashlib.sha256(raw).hexdigest() == entry["sha256"], name)
        need(
            not re.search(
                rb"\b(axiom|admit|sorry|unsafe|extern|implemented_by|native_decide)\b",
                raw,
            ),
            name,
        )
        required = re.findall(rb"^#print axioms (\w+)", raw, re.MULTILINE)
        need(len(required) == len(entry["report"]), name)
        for lemma, line in zip(required, entry["report"], strict=True):
            m = re.fullmatch(
                r"'\w+\.(\w+)' (?:depends on axioms: \[([^]]+)\]|does not depend on any axioms)",
                line,
            )
            need(
                m
                and m[1] == lemma.decode()
                and (
                    not m[2]
                    or set(m[2].split(", "))
                    <= {"propext", "Classical.choice", "Quot.sound"}
                ),
                line,
            )
            count += 1
    need(count == 25, "declarations")


def build_proofs(lean, build):
    build.mkdir()
    env = {**os.environ, "LEAN_PATH": str(build)}
    version = subprocess.check_output([lean, "--version"], text=True)
    need("version 4.22.0," in version, version)
    data = {}
    for name in MODULES:
        f = source(name)
        p = subprocess.run(
            [lean, "-DwarningAsError=true", "-o", build / (name + ".olean"), f.name],
            cwd=f.parent,
            env=env,
            capture_output=True,
            check=False,
            timeout=90,
        )
        need(p.returncode == 0 and not p.stderr, (p.stdout + p.stderr).decode())
        data[name] = {
            "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
            "report": p.stdout.decode().splitlines(),
        }
    audit(data)
    return data


if __name__ == "__main__":
    saved = D / "proofs.json"
    if len(sys.argv) == 1:
        audit(json.loads(saved.read_bytes()))
        print(
            "v576: proof source hashes and 25 dependency reports; pass a Lean 4.22.0 executable to typecheck"
        )
    else:
        need(len(sys.argv) == 2, "argument")
        with TemporaryDirectory() as root:
            current = build_proofs(Path(sys.argv[1]).resolve(), Path(root) / "olean")
            if saved.exists():
                need(json.loads(saved.read_bytes()) == current, "report")
            print(json.dumps(current, indent=2, sort_keys=True))
