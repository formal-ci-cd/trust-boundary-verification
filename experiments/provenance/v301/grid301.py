"""Inert two-writer / two-reader pairs. Derive route sets independently of SMV."""

import hashlib
import json
from collections import Counter
from itertools import product


def encode(x):
    return (json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def expected(modes, order, rights, send):
    # First writer always commits. The last can lose a collision, or replace if enabled.
    cases = set()
    for first in range(2):
        if order != 2 and first != order:
            continue
        last = 1 - first
        cases.add((first, int(not (modes[last] & 1))))
        if modes[last] & 2:
            cases.add((last, 0))
    relation = sorted(cases)
    low = {i for i, _ in cases if not (send and rights[i])}
    high = {j for _, j in cases if rights[2 + j]}
    hit = any(i in low and j in high for i, j in cases)
    return {
        "routes": [[i, j] for i, j in relation],
        "low": bool(low),
        "high": bool(high),
        "gain": hit,
    }


def workflow(modes, order, rights, send):
    src = "name: Produce\non: pull_request\njobs:\n"
    dst = "name: Report\non:\n  workflow_run:\n    workflows: [Produce]\n    types: [completed]\njobs:\n"
    for i, name in enumerate(("a", "b")):
        parent = (
            "    needs: " + ("b" if i == 0 else "a") + "\n" if order == 1 - i else ""
        )
        src += f"""  {name}:
{parent}    runs-on: ubuntu-latest
    permissions: {{contents: {"write" if rights[i] else "read"}}}
    steps:
      - run: echo {name} > report.txt
      - uses: actions/upload-artifact@v4
        continue-on-error: {str(bool(modes[i] & 1)).lower()}
        with:
          name: shared
          path: report.txt
          overwrite: {str(bool(modes[i] & 2)).lower()}
"""
    for j, test in enumerate(("success", "failure")):
        dst += f"""  read{j}:
    runs-on: ubuntu-latest
    if: github.event.workflow_run.conclusion == '{test}'
    permissions: {{actions: read, contents: {"write" if rights[j + 2] else "read"}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: shared
          path: inbox
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ github.token }}}}
"""
    cfg = {
        "repository_visibility": "private",
        "send_write_tokens": send,
        "disable_cancel_input": True,
        "operation_outcome": True,
        "require_artifact_selection": True,
        "cache_inventory_complete": True,
        "trace_run_pair": [0, 1],
        "trace_pr_placement": "boundary",
    }
    base = {
        "base_branch": "main",
        "head_branch": "topic",
        "default_branch": "main",
        "runner_os": "Linux",
    }
    cfg["runs"] = [
        {**base, "run": "run0", "event": "pull_request", "fork": True},
        {**base, "run": "run1", "event": "workflow_run", "workflow_present": True},
    ]
    return {
        "source.yml": src.encode(),
        "reader.yml": dst.encode(),
        "settings.json": encode(cfg),
    }


def cases():
    out = {}
    for m, o, r, t in product(
        product(range(4), repeat=2),
        range(3),
        product((False, True), repeat=4),
        (False, True),
    ):
        key = f"{m[0]}{m[1]}-{o}-" + "".join(str(int(x)) for x in (*r, t))
        files = workflow(m, o, r, t)
        out[key] = {
            "hashes": {k: sha(v) for k, v in files.items()},
            "expected": expected(m, o, r, t),
        }
    return out


if __name__ == "__main__":
    d = cases()
    print(
        len(d),
        sha(encode(d)),
        len({tuple(x["hashes"].values()) for x in d.values()}),
    )
    print(
        Counter(
            (k[-1], v["expected"]["high"], v["expected"]["low"], v["expected"]["gain"])
            for k, v in d.items()
        )
    )
