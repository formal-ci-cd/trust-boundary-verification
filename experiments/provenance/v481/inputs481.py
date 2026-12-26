"""Two separate artifact names and ordered, independent-manifest receiver fixtures."""

import hashlib
import json
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
FIRST = {
    "S": "github.event.workflow_run.conclusion == 'success'",
    "F": "github.event.workflow_run.conclusion == 'failure'",
    "A": "always()",
}
SECOND = {
    "D": None,
    "A": "always()",
    "F": "failure()",
    "K": "always() && needs.receive0.result == 'skipped'",
    "X": "false",
}
SETTINGS = tuple(product("IAB", "01", ("u", "1"), FIRST, SECOND, ("ab", "ba"), ("rw", "wr"), "01"))
INDICES = {a: i for i, a in enumerate(SETTINGS)}
TOTAL = len(SETTINGS)


def at(i):
    if type(i) is not int or not 0 <= i < TOTAL:
        raise IndexError(i)
    return SETTINGS[i]


def index(*args):
    return INDICES[args]


def key(order, fixed, token, gate, dep, names, rights, allow):
    return f"{order}-{fixed}{token}-{gate}{dep}-{names}-{rights}-{allow}"


PILOT_IDS = tuple(sorted(
    index(order, "01"[j % 2], "u1"[(j // 2) % 2], gate, dep,
          ("ab", "ba")[(j // 4) % 2], ("rw", "wr")[(j // 8) % 2], allow)
    for j, (order, gate, dep) in enumerate(product("IAB", FIRST, SECOND))
    for allow in "01"
))


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def inputs(order, fixed, token, gate, dep, names, rights, allow):
    index(order, fixed, token, gate, dep, names, rights, allow)
    source = "name: Notes\non: pull_request\njobs:\n"
    for job in "ab":
        source += f"  {job}:\n"
        if order != "I" and order.lower() != job:
            source += f"    needs: [{order.lower()}]\n"
        source += f"""    runs-on: ubuntu-latest
    permissions: {{contents: {"read" if job == "a" else "write"}}}
    steps:
      - run: echo sample{job} > {job}.txt
      - uses: actions/upload-artifact@v4
        with:
          name: report-{job}
          path: {job}.txt
          overwrite: false
"""
    reader = """name: Read
on:
  workflow_run:
    workflows: [Notes]
    types: [completed]
jobs:
"""
    for i, condition in enumerate((FIRST[gate], SECOND[dep])):
        reader += f"  receive{i}:\n"
        if i:
            reader += "    needs: [receive0]\n"
        reader += "    runs-on: ubuntu-latest\n"
        if condition is not None:
            reader += f"    if: {condition}\n"
        reader += f"""    permissions: {{actions: read, contents: {"read" if rights[i] == "r" else "write"}}}
    steps:
      - uses: actions/download-artifact@v4
"""
        if i == 0:
            reader += f"        continue-on-error: {str(allow == '1').lower()}\n"
        reader += f"""        with:
          name: report-{names[i]}
          path: inbox
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
    cfg = {
        "cache_inventory_complete": True, "classify_completions": True,
        "classify_receipts": True, "disable_cancel_input": True,
        "repository_default_write": False, "repository_visibility": "private",
        "require_artifact_selection": True, "trace_pr_placement": "boundary",
        "trace_run_pair": [0, 1], "trace_write_scopes": ["contents"],
        "assume_overwrite_delete": False, "split_artifact_overwrite": False,
        "require_successful_ancestors": False,
        "runs": [
            {"base_branch": "main", "default_branch": "main", "event": "pull_request",
             "fork": True, "head_branch": "feature", "run": "run0", "runner_os": "Linux"},
            {"base_branch": "main", "default_branch": "main", "event": "workflow_run",
             "head_branch": "feature", "run": "run1", "runner_os": "Linux",
             "workflow_present": True},
        ],
    }
    if fixed == "1":
        cfg["operation_outcome"] = True
    if token == "1":
        cfg["send_write_tokens"] = True
    return {"source.yml": source.encode(), "reader.yml": reader.encode(), "settings.json": encode(cfg)}
