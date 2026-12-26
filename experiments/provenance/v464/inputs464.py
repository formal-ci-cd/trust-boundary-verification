"""Inert three-sender fixtures. No dependency on the prediction or verification code."""

import hashlib
import json
from itertools import permutations, product
from pathlib import Path

D = Path(__file__).resolve().parent
JOBS = "abc"
MODES = tuple(map("".join, product("NR", repeat=3)))
READERS = ("SFrw", "SAwr", "AFrw", "AAwr")
TOKENS = "01u"
GUARDS = {
    "S": "github.event.workflow_run.conclusion == 'success'",
    "F": "github.event.workflow_run.conclusion == 'failure'",
    "A": "always()",
}
RIGHTS = {"r": "read", "w": "write"}


def topologies():
    """shape -> (immediate prerequisites by job ID, always job or None, ancestor mode)."""
    yield "free", ({}, None, False)
    for x, y, z in permutations(JOBS):
        seq = x + y + z
        yield "edge" + x + y, ({y: x}, None, False)
        if y < z:
            yield "fork" + seq, ({y: x, z: x}, None, False)
        if x < y:
            yield "join" + seq, ({z: x + y}, None, False)
        chain = {y: x, z: y}
        closure = {y: x, z: "".join(sorted(x + y))}
        yield "chain" + seq, (chain, None, False)
        yield "full" + seq, (closure, None, False)
        yield "middle" + seq, (chain, y, False)
        yield "ancestor" + seq, (chain, y, True)
        yield "wired" + seq, (closure, y, False)


TOPOLOGY = dict(topologies())


def settings():
    for shape, modes in product(TOPOLOGY, MODES):
        choices = ("00",) if modes == "NNN" else ("00", "01", "10", "11")
        for pair, fixed, reader, token in product(choices, "01", READERS, TOKENS):
            yield shape, modes, pair[0], pair[1], fixed, reader, token


def key(shape, modes, split, delete, fixed, reader, token):
    return f"{shape}-{modes}-{split}{delete}{fixed}-{reader}-{token}"


PILOT = {key(shape, "RRR", "1", "1", "0", "SFrw", "u") for shape in TOPOLOGY} | {
    key(shape, MODES[i % 8], "0", "0", "1", READERS[(i % 3) + 1], "01"[i % 2])
    for i, shape in enumerate(TOPOLOGY)
}


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def inputs(shape, modes, split, delete, fixed, reader, token):
    parents, always, ancestors = TOPOLOGY[shape]
    source = "name: Notes\non: pull_request\njobs:\n"
    for job, mode in zip(JOBS, modes, strict=True):
        source += f"  {job}:\n"
        if job in parents:
            source += f"    needs: [{', '.join(parents[job])}]\n"
        if job == always:
            source += "    if: always()\n"
        source += f"""    runs-on: ubuntu-latest
    permissions: {{contents: {"write" if job == "b" else "read"}}}
    steps:
      - run: echo sample{job} > {job}.txt
      - uses: actions/upload-artifact@v4
        with:
          name: report
          path: {job}.txt
          overwrite: {str(mode == "R").lower()}
"""
    dest = """name: Read
on:
  workflow_run:
    workflows: [Notes]
    types: [completed]
jobs:
"""
    for i, (guard, right) in enumerate(zip(reader[:2], reader[2:], strict=True)):
        dest += f"""  receive{i}:
    runs-on: ubuntu-latest
    if: {GUARDS[guard]}
    permissions: {{actions: read, contents: {RIGHTS[right]}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: report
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
        "assume_overwrite_delete": delete == "1",
        "split_artifact_overwrite": split == "1",
        "require_successful_ancestors": ancestors,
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
    if token != "u":
        cfg["send_write_tokens"] = token == "1"
    return {"source.yml": source.encode(), "reader.yml": dest.encode(), "settings.json": encode(cfg)}
