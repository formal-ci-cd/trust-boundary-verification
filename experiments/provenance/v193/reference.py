"""Exhaust the finite single-slot store. No workflow is executed."""

import json
import sys
from collections import Counter, deque
from hashlib import sha256
from itertools import product
from pathlib import Path


def require(value, key):
    if not value:
        raise ValueError(key)


def encode(v):
    return (json.dumps(v, sort_keys=True, indent=2) + "\n").encode()


def sha(b):
    return sha256(b).hexdigest()


def save(p, v):
    with p.open("xb") as f:
        f.write(encode(v))


def states(ops, split, fixed):
    # phase 0: still needs deletion, 1: may create, 2: done.
    initial = (tuple(0 if split and k in "RK" else 1 for k in ops), None, False)
    q = deque([(initial, [])])
    seen = {initial}
    terminal = {}
    while q:
        (pc, stored, failed), path = q.popleft()
        if all(x == 2 for x in pc):
            require(stored is not None, "empty at end")
            terminal.setdefault((failed, stored), path)
            continue
        for i, phase in enumerate(pc):
            if phase == 2:
                continue
            delete = ops[i] in "RK" and (not split or phase == 0)
            options = [True, False] if delete and not fixed else [delete]
            for success in options:
                value = None if success else stored
                failure = failed
                outcome = "delete" if success else "retain"
                if phase == 1:
                    if value is None:
                        value = i
                        outcome = "stored"
                    else:
                        failure |= ops[i] in "NR"
                        outcome = "collision"
                next_state = (pc[:i] + (phase + 1,) + pc[i + 1 :], value, failure)
                if next_state not in seen:
                    seen.add(next_state)
                    q.append((next_state, path + [(i, outcome)]))
    return terminal, len(seen)


def delivered(final, gate):
    return sorted(
        {i for failed, i in final if gate == "all" or (gate == "failure") == failed}
    )


def files(ops, gate):
    src = "name: Models\non: pull_request\npermissions: {contents: read}\njobs:\n"
    for i, kind in enumerate(ops):
        src += f"""  author{i}:
    runs-on: ubuntu-latest
    steps:
      - run: echo row{i} > note.txt
      - uses: actions/upload-artifact@v4
        continue-on-error: {str(kind in "CK").lower()}
        with:
          name: bundle
          path: note.txt
          overwrite: {str(kind in "RK").lower()}
"""
    test = (
        "true" if gate == "all" else f"github.event.workflow_run.conclusion == '{gate}'"
    )
    dst = f"""name: Reader
on:
  workflow_run:
    workflows: [Models]
    types: [completed]
jobs:
  receive:
    runs-on: ubuntu-latest
    permissions: {{actions: read, contents: read}}
    if: {test}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: bundle
          path: inbox
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ github.token }}}}
"""
    cfg = {
        "runs": [
            {"run": "run0", "event": "pull_request", "fork": True},
            {"run": "run1", "event": "workflow_run", "workflow_present": True},
        ],
        "operation_outcome": True,
        "require_artifact_selection": True,
        "cache_inventory_complete": True,
        "send_write_tokens": False,
        "repository_visibility": "public",
        "trace_write_scopes": ["contents"],
    }
    for r in cfg["runs"]:
        r.update(runner_os="Linux", base_branch="main", default_branch="main")
    return {
        "source.yml": src.encode(),
        "reader.yml": dst.encode(),
        "settings.json": encode(cfg),
    }


def registry():
    out = {}
    for n in (1, 2, 3, 4):
        for v in product("NCRK", repeat=n):
            ops = "".join(v)
            data = {
                mode + str(int(fixed)): states(ops, split, fixed)[0]
                for mode, split in [("one", False), ("two", True)]
                for fixed in [False, True]
            }
            for gate in ["all", "success", "failure"]:
                expected = {k: delivered(f, gate) for k, f in data.items()}
                out[ops + "-" + gate] = {
                    "inputs": {k: sha(v) for k, v in files(ops, gate).items()},
                    "expected": expected,
                }
    require(len(out) == 1020, "registry")
    return out


def report(rows):
    summary = {}
    for n in [1, 2, 3, 4]:
        for condition in ["0", "1"]:
            c = Counter()
            for key, r in rows.items():
                ops, gate = key.split("-")
                if len(ops) != n:
                    continue
                a, b = (
                    set(r["expected"][model + condition]) for model in ["one", "two"]
                )
                require(a <= b and (set(ops) & set("RK") or a == b), key)
                c["n"] += 1
                c["more"] += a != b
                c["p2"] += bool(b) and not a
                c[gate] += bool(b) and not a
            if condition == "0" and n <= 2:
                require(not c["more"], "old")
            summary[f"{n}_{condition}"] = c
    k = rows["NKN-success"]["expected"]
    require(k["one0"] == [] and k["two0"] == [0, 2], "predicted contrast")
    return summary


if __name__ == "__main__":
    data = registry()
    print(sha(encode(data)))
    print(report(data))
    if len(sys.argv) == 2:
        save(Path(sys.argv[1]), data)
