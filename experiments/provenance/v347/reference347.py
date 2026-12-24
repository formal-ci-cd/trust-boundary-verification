"""Independent order graph for a single group of benign, fixed-name uploads."""

import json
from collections import Counter
from functools import cache
from hashlib import sha256
from itertools import product

LAYOUTS = (
    "RR",
    "RH",
    "RRR",
    "RRH",
    "RHH",
    "HRH",
    "RRRR",
    "RRRH",
    "RRHH",
    "RHHH",
    "HRHR",
)
READERS = ("success", "failure")


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(blob):
    return sha256(blob).hexdigest()


def need(ok, where):
    if not ok:
        raise ValueError(where)


def parse(key):
    layout, soft, write = key.split("-")
    need(
        layout in LAYOUTS
        and len(soft) == len(layout)
        and len(write) == 2
        and set(soft + write) <= {"0", "1"},
        key,
    )
    return layout, tuple(c == "1" for c in soft), tuple(c == "1" for c in write)


def inputs(key):
    layout, soft, write = parse(key)
    source = """name: Notes
on: pull_request
permissions: {contents: read}
jobs:
  publish:
    runs-on: ubuntu-latest
    steps:
      - run: |
"""
    for i in range(len(layout)):
        source += f"          echo note{i} > note{i}.txt\n"
    source += "      - parallel:\n"
    for i, kind in enumerate(layout):
        name = "report" if kind == "R" else "helper"
        source += f"""          - uses: actions/upload-artifact@v4
            continue-on-error: {str(soft[i]).lower()}
            with:
              name: {name}
              path: note{i}.txt
"""
    reader = """name: Read
on:
  workflow_run:
    workflows: [Notes]
    types: [completed]
jobs:
"""
    for conclusion, w in zip(READERS, write, strict=True):
        level = "write" if w else "read"
        reader += f"""  on{conclusion}:
    runs-on: ubuntu-latest
    if: github.event.workflow_run.conclusion == '{conclusion}'
    permissions: {{actions: read, contents: {level}}}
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
        "source.yml": source.encode(),
        "reader.yml": reader.encode(),
        "settings.json": encode(cfg),
    }


def graph(layout, soft):
    """Leave idle edges implicit. Terminals are (report owner, sender failed)."""
    children = frozenset(range(len(layout)))
    saved = set()
    entries = set()

    @cache
    def visit(done, report, helper):
        if done == children:
            lost = done - {report, helper}
            return frozenset({(report, any(not soft[i] for i in lost))})
        outcomes = set()
        for i in children - done:
            first = layout[i] == "R" and report is None
            tail = visit(
                done | {i},
                i if first else report,
                i if layout[i] == "H" and helper is None else helper,
            )
            if first:
                entries.add(tail)
            outcomes.update(tail)
        if report is not None:
            saved.add(frozenset(outcomes))
        return frozenset(outcomes)

    ends = visit(frozenset(), None, None)
    sent = {frozenset({e}) for e in ends}
    return ends, saved | sent, entries, sent


def formulas(stage, all_states, entries, write):
    def possibilities(states):
        return {frozenset(write[fail] for _, fail in futures) for futures in states}

    paths = possibilities(all_states)
    at_entry = possibilities(entries)
    yes, no, both = frozenset({True}), frozenset({False}), frozenset({True, False})
    values = {
        "": bool(paths),
        "_yes": bool(paths & {yes, both}),
        "_no": bool(paths & {no, both}),
        "_branch": both in paths,
        "_stuck": frozenset() in paths,
        "_only_yes": yes in paths,
        "_only_no": no in paths,
        "_entry_only_yes": yes in at_entry,
        "_entry_only_no": no in at_entry,
        "_entry_branch": both in at_entry,
        "_entry_stuck": frozenset() in at_entry,
        "_may_block": False,
        "_may_diverge": bool(paths),
    }
    return {
        "no_boundary_outcome_" + stage + suffix: answer
        for suffix, answer in values.items()
    }


def expected(key):
    layout, soft, write = parse(key)
    ends, saved, entries, sent = graph(layout, soft)
    reports = [i for i, s in enumerate(layout) if s == "R"]
    helpers = [i for i, s in enumerate(layout) if s == "H"]
    # A direct count of possible winners independently checks the order graph.
    required = {i for i, tolerate in enumerate(soft) if not tolerate}
    analytic = {(r, not required <= {r, h}) for r in reports for h in helpers or [None]}
    need(analytic == ends and entries and sent and entries <= saved, key)
    ends_by_reader = {s: {r for r, f in ends if f == i} for i, s in enumerate(READERS)}
    result = {
        "no_pr_object_available": True,
        "no_pr_object_restored": True,
        "no_pr_artifact_boundary": any(write[f] for r, f in ends),
        "sender_failed": any(f for r, f in ends),
        "to_success": bool(ends_by_reader["success"]),
        "to_failure": bool(ends_by_reader["failure"]),
        "joint": False,
        "terminal_without_receipt": False,
    }
    result.update(formulas("saved", saved, entries, write))
    result.update(formulas("sent", sent, sent, write))
    for i, s in enumerate(layout):
        if s == "R":
            for reader in READERS:
                result[f"child{i}_{reader}"] = i in ends_by_reader[reader]
    # Any report may be saved before all helpers, and no later action can replace it.
    split = any(len({write[f] for i, f in analytic if i == r}) == 2 for r in reports)
    need(
        split == result["no_boundary_outcome_saved_entry_branch"]
        and not result["no_boundary_outcome_sent_entry_branch"],
        key,
    )
    return result


def registry():
    rows = {}
    for layout in LAYOUTS:
        for soft in product("01", repeat=len(layout)):
            for ws, wf in product("01", repeat=2):
                key = f"{layout}-{''.join(soft)}-{ws}{wf}"
                rows[key] = {
                    "inputs": {
                        name: digest(blob) for name, blob in inputs(key).items()
                    },
                    "expected": expected(key),
                }
    return rows


if __name__ == "__main__":
    r = registry()
    positives = Counter(
        k for row in r.values() for k, b in row["expected"].items() if b
    )
    need(
        len(r) == len({tuple(v["inputs"].values()) for v in r.values()}) == 480,
        "inputs",
    )
    print(digest(encode(r)), len(r), sum(len(row["expected"]) for row in r.values()))
    print(positives)
