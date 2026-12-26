"""Indexable inert four-producer fixtures. Enumerating the DAGs needs no workflow generation."""

import hashlib
import json
from itertools import permutations, product
from pathlib import Path

D = Path(__file__).resolve().parent
JOBS = "abcd"
EDGES = tuple(permutations(JOBS, 2))
MODES = tuple(map("".join, product("NR", repeat=4)))
READERS = ("SFrw", "AFrw")
FACTORS = tuple(product(MODES, "01", "01", "01", READERS))
OFFSETS = {row: n for n, row in enumerate(FACTORS)}


def graph_mask(edges):
    return sum(1 << EDGES.index(e) for e in set(edges))


def dag_masks():
    # Every DAG has a topological order; the six forward arcs are optional.
    for order in permutations(JOBS):
        forward = [1 << j for j, (x, y) in enumerate(EDGES)
                   if order.index(x) < order.index(y)]
        for subset in product("01", repeat=6):
            yield sum(edge for edge, take in zip(forward, subset, strict=True) if take == "1")


DAGS = tuple(sorted(set(dag_masks())))
BASE = {mask: i * len(FACTORS) for i, mask in enumerate(DAGS)}
TOTAL = len(DAGS) * len(FACTORS)
PARENTS = {
    mask: tuple(tuple(JOBS.index(x) for j, (x, y) in enumerate(EDGES)
                      if y == job and mask & (1 << j)) for job in JOBS)
    for mask in DAGS
}


def at(i):
    if not 0 <= i < TOTAL:
        raise IndexError(i)
    pos, offset = divmod(i, len(FACTORS))
    return (DAGS[pos], *FACTORS[offset])


def settings(start=0, stop=TOTAL):
    if not 0 <= start <= stop <= TOTAL:
        raise ValueError((start, stop))
    return (at(i) for i in range(start, stop))


def index(dag, modes, split, fixed, allow, reader):
    return BASE[dag] + OFFSETS[modes, split, fixed, allow, reader]


def key(dag, modes, split, fixed, allow, reader):
    return f"{dag:03x}-{modes}-{split}{fixed}{allow}-{reader}"


def orbits():
    remaining = set(DAGS)
    while remaining:
        mask = min(remaining)
        edges = [(x, y) for j, (x, y) in enumerate(EDGES) if mask & (1 << j)]
        orbit = set()
        for p in permutations(JOBS):
            rename = dict(zip(JOBS, p, strict=True))
            orbit.add(graph_mask((rename[x], rename[y]) for x, y in edges))
        remaining.difference_update(orbit)
        yield orbit


def pilot_ids():
    graphs = sorted({m for group in orbits() for m in (min(group), max(group))})
    for i, mask in enumerate(graphs):
        block, within = divmod(i, 16)
        for split in "01":
            yield index(mask, MODES[15 - within], split, str((i // 2 + block) % 2),
                        str((i // 4 + block // 2) % 2), READERS[(i + block) % 2])


PILOT_IDS = tuple(pilot_ids())
PILOT = frozenset(key(*at(i)) for i in PILOT_IDS)


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def inputs(dag, modes, split, fixed, allow, reader):
    index(dag, modes, split, fixed, allow, reader)
    source = "name: Notes\non: pull_request\njobs:\n"
    for i, job in enumerate(JOBS):
        source += f"  {job}:\n"
        if PARENTS[dag][i]:
            needs = ", ".join(JOBS[j] for j in PARENTS[dag][i])
            source += f"    needs: [{needs}]\n"
        source += f"""    runs-on: ubuntu-latest
    permissions: {{contents: {"write" if job in "bd" else "read"}}}
    steps:
      - run: echo sample{job} > {job}.txt
      - uses: actions/upload-artifact@v4
        continue-on-error: {str(allow == "1" and job in "bd").lower()}
        with:
          name: report
          path: {job}.txt
          overwrite: {str(modes[i] == "R").lower()}
"""
    dest = """name: Read
on:
  workflow_run:
    workflows: [Notes]
    types: [completed]
jobs:
"""
    for i, condition in enumerate(reader[:2]):
        guard = {"S": "github.event.workflow_run.conclusion == 'success'",
                 "A": "always()", "F": "github.event.workflow_run.conclusion == 'failure'"}[condition]
        dest += f"""  receive{i}:
    runs-on: ubuntu-latest
    if: {guard}
    permissions: {{actions: read, contents: {"read" if i == 0 else "write"}}}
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
        "assume_overwrite_delete": False, "split_artifact_overwrite": split == "1",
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
    return {"source.yml": source.encode(), "reader.yml": dest.encode(),
            "settings.json": encode(cfg)}
