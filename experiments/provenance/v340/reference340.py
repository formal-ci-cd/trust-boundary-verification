"""Finite product of order choices for two collisions separated by a publication."""

import json
from collections import defaultdict, deque
from hashlib import sha256
from itertools import product

LABELS = ("preA", "preB", "publish", "postA", "postB")
MASKS = (0, 0, 3, 4, 4)
KEYS = (
    "",
    "_yes",
    "_no",
    "_branch",
    "_stuck",
    "_only_yes",
    "_only_no",
    "_entry_only_yes",
    "_entry_only_no",
    "_entry_branch",
    "_entry_stuck",
    "_may_block",
    "_may_diverge",
)


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(blob):
    return sha256(blob).hexdigest()


def inputs(bits):
    level = ("read", "write")
    src = "name: Notes\non: pull_request\npermissions: {contents: read}\njobs:\n"
    for i, j in enumerate(LABELS):
        deps = [v for pos, v in enumerate(LABELS) if MASKS[i] & (1 << pos)]
        needs = ("    needs: [" + ", ".join(deps) + "]\n") if deps else ""
        title = ("before", "before", "report", "after", "after")[i]
        soft = "true" if i != 2 and bits[(0, 1, 0, 2, 3)[i]] else "false"
        src += f"""  {j}:
{needs}    if: always()
    runs-on: ubuntu-latest
    steps:
      - run: echo {j} > note.txt
      - uses: actions/upload-artifact@v4
        continue-on-error: {soft}
        with:
          name: {title}
          path: note.txt
"""
    dst = "name: Read\non:\n  workflow_run:\n    workflows: [Notes]\n    types: [completed]\njobs:\n"
    for i, condition in enumerate(("success", "failure")):
        dst += f"""  on{condition}:
    runs-on: ubuntu-latest
    if: github.event.workflow_run.conclusion == '{condition}'
    permissions: {{actions: read, contents: {level[bits[4 + i]]}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: report
          path: inbox
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
    shared = {
        "base_branch": "main",
        "default_branch": "main",
        "head_branch": "feature",
        "runner_os": "Linux",
    }
    cfg = {
        "runs": [
            dict(shared, run="run0", event="pull_request", fork=True),
            dict(shared, run="run1", event="workflow_run", workflow_present=True),
        ],
        "repository_visibility": "private",
        "repository_default_write": False,
        "send_write_tokens": False,
        "disable_cancel_input": True,
        "operation_outcome": True,
        "require_artifact_selection": True,
        "cache_inventory_complete": True,
        "trace_run_pair": [0, 1],
        "trace_pr_placement": "boundary",
        "classify_completions": True,
        "trace_write_scopes": ["contents"],
    }
    return {
        "source.yml": src.encode(),
        "reader.yml": dst.encode(),
        "settings.json": encode(cfg),
    }


def graph(bits):
    # Only store completed uploads and non-tolerated failures. Each edge finishes one job.
    initial = (0, False)
    group = (3, 3, 4, 24, 24)
    tolerate = bits[:2] + (0,) + bits[2:4]
    succ = defaultdict(set)
    seen = {initial}
    todo = deque([initial])
    while todo:
        x = todo.popleft()
        done, failed = x
        for j, needed in enumerate(MASKS):
            if done & (1 << j) or done & needed != needed:
                continue
            collision = bool(group[j] & done)
            nxt = (done | (1 << j), failed or (collision and not tolerate[j]))
            succ[x].add(nxt)
            if nxt not in seen:
                todo.append(nxt)
                seen.add(nxt)
    # The graph is acyclic after dropping idle edges; terminal choices are forced.
    finish = {}
    for x in sorted(seen, reverse=True):
        finish[x] = (
            {int(x[1])} if x[0] == 31 else set().union(*(finish[y] for y in succ[x]))
        )
        if not finish[x]:
            raise ValueError("empty completion")
    return finish


def expected(bits):
    f = graph(bits)
    at_end = f[(0, False)]
    gain = lambda k: bool(bits[4 + k])
    result = {
        "no_pr_artifact_boundary": any(gain(k) for k in at_end),
        "no_pr_object_available": True,
        "no_pr_object_restored": True,
        "to_success": 0 in at_end,
        "to_failure": 1 in at_end,
        "joint": False,
        "terminal_without_receipt": False,
    }
    for label, mask in [("saved", 7), ("sent", 31)]:
        all_sets = [{gain(x) for x in f[t]} for t in f if t[0] & mask == mask]
        entries = [{gain(x) for x in f[t]} for t in f if t[0] == mask]
        flags = [
            True,
            any(True in v for v in all_sets),
            any(False in v for v in all_sets),
            {False, True} in all_sets,
            False,
            {True} in all_sets,
            {False} in all_sets,
            {True} in entries,
            {False} in entries,
            {False, True} in entries,
            False,
            False,
            True,
        ]
        result.update(
            {
                "no_boundary_outcome_" + label + s: b
                for s, b in zip(KEYS, flags, strict=True)
            }
        )
    return result


def registry():
    result = {}
    for bits in product((0, 1), repeat=6):
        row = expected(bits)
        key = "".join(map(str, bits))
        result[key] = {
            "inputs": {n: digest(b) for n, b in inputs(bits).items()},
            "expected": row,
        }
    return result


if __name__ == "__main__":
    r = registry()
    print(digest(encode(r)), len(r))
    for name in r["000000"]["expected"]:
        print(name, sum(v["expected"][name] for v in r.values()))
