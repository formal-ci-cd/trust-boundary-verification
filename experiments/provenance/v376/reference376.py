"""Reachability predictions for the five-job conditional upload controls."""

import re
from functools import lru_cache

_P = 4
_JOBS = range(5)


@lru_cache(maxsize=4231)
def _dependencies(c):
    if c >= 1 << 25:
        raise ValueError("relation outside the five jobs")
    ancestors = tuple(
        frozenset(i for i in _JOBS if c & (1 << (5 * i + j))) for j in _JOBS
    )
    direct = []
    for j, prior in enumerate(ancestors):
        indirect = {i for k in prior for i in ancestors[k]}
        if j in prior or not indirect <= prior:
            raise ValueError("expected an irreflexive transitive relation")
        direct.append(prior - indirect)
    return direct, ancestors


def _observe(label, occupied, entries):
    # Both checkpoints require a saved report. No-receipt terminals are separate.
    prefix = "no_boundary_outcome_" + label
    answers = {
        prefix: bool(occupied),
        prefix + "_yes": any("failure" in s for s in occupied),
        prefix + "_no": any("success" in s for s in occupied),
        prefix + "_may_block": False,
        prefix + "_may_diverge": bool(occupied),
    }
    for suffix, states in [("", occupied), ("_entry", entries)]:
        for kind, outcomes in [
            ("_only_yes", {"failure"}),
            ("_only_no", {"success"}),
            ("_branch", {"success", "failure"}),
            ("_stuck", set()),
        ]:
            answers[prefix + suffix + kind] = outcomes in states
    return answers


def expected(key):
    """Return 48 booleans. True means the queried event or state is reachable."""
    if not isinstance(key, str) or not re.fullmatch(
        r"[0-9a-f]{7}-[0-9a-f]-[ADF]{5}", key
    ):
        raise ValueError(
            "expected seven hex digits, one tolerance digit, and five A/D/F conditions"
        )
    raw, t, conditions = key.split("-")
    direct, ancestors = _dependencies(int(raw, 16))
    tolerate = int(t, 16)
    initial = ("pending",) * 5
    layer = {initial}
    edges = {}
    entries = set()
    for _ in _JOBS:
        following = set()
        for state in layer:
            targets = []
            for j, mode in enumerate(conditions):
                if state[j] != "pending" or any(
                    state[i] == "pending" for i in direct[j]
                ):
                    continue
                runs = (
                    mode == "A"
                    or (mode == "D" and all(state[i] == "done" for i in direct[j]))
                    or (mode == "F" and any(state[i] == "failed" for i in ancestors[j]))
                )
                # For j < 4 the sole rival is j XOR 1. Skips never claim a name.
                if not runs:
                    outcome = "skipped"
                elif j != _P and state[j ^ 1] == "done" and not tolerate & (1 << j):
                    outcome = "failed"
                else:
                    outcome = "done"
                nxt = state[:j] + (outcome,) + state[j + 1 :]
                targets.append(nxt)
                if j == _P and runs:
                    entries.add(nxt)
            if not targets:
                raise ValueError("blocked sender")
            following.update(targets)
            edges[state] = targets
        layer = following

    # Reverse the layers. A failure produces a write-side receipt only if P ran.
    tails = {}
    for state in layer:
        receiver = "failure" if "failed" in state else "success"
        tails[state] = frozenset({receiver if state[_P] == "done" else "missing"})
    sent = {tails[state] for state in layer if state[_P] == "done"}
    for state in reversed(edges):
        tails[state] = frozenset().union(*(tails[t] for t in edges[state]))
    ends = tails[initial]
    saved = {out for state, out in tails.items() if state[_P] == "done"}
    answers = {
        "no_pr_object_available": bool(saved),
        "no_pr_object_restored": bool(sent),
        "no_pr_artifact_boundary": "failure" in ends,
        "to_success": "success" in ends,
        "to_failure": "failure" in ends,
        "joint": False,
        "terminal_without_receipt": "missing" in ends,
    }
    answers.update(_observe("saved", saved, {tails[s] for s in entries}))
    answers.update(_observe("sent", sent, sent))
    for j in _JOBS:
        for result in ("skipped", "failed", "done"):
            answers[f"j{j}_{result}"] = any(s[j] == result for s in layer)
    return answers
