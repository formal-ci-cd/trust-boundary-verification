"""Validate one inert literal pair and explain the first reachable B in the reference graph."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from checker577 import check, interpreters, need


def witness(graph):
    # Use a shortest path for teaching. NuSMV checks all successors, including idle.
    queue = [0]
    paths = {0: [0]}
    for i in queue:
        if graph["boundary"][i]:
            return paths[i]
        for j in graph["edges"][i]:
            if j not in paths:
                queue.append(j)
                paths[j] = [*paths[i], j]
    return None


def explain(cases):
    for k, (_, _, g) in enumerate(cases):
        path = witness(g)
        if not path:
            continue
        trace = []
        for i in path:
            core, log = g["states"][i]
            pcs = [
                f"s{len(j['outcomes'])}"
                if j["phase"] in ("running", "creating")
                else j["phase"]
                for j in core["jobs"]
            ]
            trace.append(
                {
                    "state": i,
                    "pc": pcs,
                    "files": [list(dict(j["files"])) for j in core["jobs"]],
                    "live": [obj["site"] for obj in core["live"]],
                    "receipts": log,
                    "B": g["boundary"][i],
                }
            )
        return {"component": k, "path": trace}
    return None


def validate(lean, binary, pair, out):
    out.mkdir()
    files = {
        n: (pair / n).read_bytes()
        for n in ("source.yml", "reader.yml", "settings.json")
    }
    target = out / "case"
    with interpreters(lean, out) as interp:
        row = check(binary, target, files, interp)
    if row["different"]:
        return {"status": "mismatch", "check": row, "B": None}
    need(
        set(row["diagnostics"])
        <= {
            "job-key",
            "cache-inventory-closed",
            "artifact-read-permission",
            "expression",
        },
        "uncovered diagnostics",
    )
    path = explain(json.loads((target / "ref.json").read_bytes()))
    need(row["B"] is (path is not None), "witness")
    return {
        "status": "validated-fragment",
        "check": row,
        "B": row["B"],
        "reference_witness": path,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("lean", "binary", "pair", "out"):
        p.add_argument(arg, type=lambda x: Path(x).resolve())
    a = p.parse_args()
    try:
        need(shutil.which("NuSMV"), "NuSMV missing")
        result = validate(a.lean, a.binary, a.pair, a.out)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as e:
        result = {"status": "unverified", "B": None, "reason": str(e)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(
        {"validated-fragment": 0, "mismatch": 1, "unverified": 2}[result["status"]]
    )
