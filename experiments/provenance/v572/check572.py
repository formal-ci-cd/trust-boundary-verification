"""Verify source hashes offline, or typecheck the proofs from source with --lean."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

D = Path(__file__).resolve().parent
STANDARD = {"Classical.choice", "propext", "Quot.sound"}
THEOREMS = {
    "Transfer": {
        "preserve",
        "valid_iff",
        "safety_of_cover",
        "from_positions",
        "position_valid",
    },
    "Contract": {"both_iff", "difference", "collision", "no_exact"},
}


def need(value):
    if not value:
        raise ValueError("proof audit failed")


def audit(name, source, lines):
    need(source.startswith("import Std\n") and source.count("import ") == 1)
    need(
        not re.search(
            r"\b(sorry|admit|unsafe|axiom|native_decide|implemented_by|extern)\b",
            source,
        )
    )
    names = set()
    for line in lines:
        m = re.fullmatch(
            r"'([A-Za-z_]+)\.([A-Za-z_]+)' (?:does not depend on any axioms|depends on axioms: \[(.+)\])",
            line,
        )
        need(m and m[1] == name and m[2] not in names)
        if m[3]:
            need(set(m[3].split(", ")) <= STANDARD)
        names.add(m[2])
    need(names == THEOREMS[name])


def run(lean):
    if lean:
        version = subprocess.check_output([lean, "--version"], text=True).strip()
        need(version.startswith("Lean (version 4.22.0,"))
        result = {"version": version, "files": {}}
    else:
        result = json.loads((D / "certificate.json").read_text())
        need(
            result["version"].startswith("Lean (version 4.22.0,")
            and set(result["files"]) == set(THEOREMS)
        )
    for name in THEOREMS:
        path = D / (name + ".lean")
        source = path.read_bytes()
        sha = hashlib.sha256(source).hexdigest()
        if lean:
            p = subprocess.run(
                [lean, "-DwarningAsError=true", path],
                check=True,
                capture_output=True,
                text=True,
                timeout=90,
            )
            need(not p.stderr)
            result["files"][name] = {"sha256": sha, "report": p.stdout.splitlines()}
        record = result["files"][name]
        need(record["sha256"] == sha)
        audit(name, source.decode(), record["report"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lean", type=Path)
    args = parser.parse_args()
    if args.lean:
        report = run(args.lean)
        if (D / "certificate.json").exists():
            need(report["files"] == run(None)["files"])
        print(json.dumps(report, sort_keys=True, indent=2))
    else:
        run(None)
        print(
            "v572: source and recorded dependencies checked offline; --lean PATH rechecks proofs"
        )
