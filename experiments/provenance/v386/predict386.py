"""Predict from posets and tolerance masks. Never read observations or expected tables."""

import json
import sys
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v377"))
from conditional377 import (
    RULES,
    P,
    V,
    answers,
    as_edges,
    bits,
    closure,
    need,
    record,
    representatives,
)

JOB_LABELS = {f"j{i}_{s}" for i in V for s in ("done", "failed", "skipped")}
SCOPES = ("direct", "ancestors")


def checkpoint(mask, absent):
    """A stored publication persists. At sender completion the outcome is fixed."""
    saved = bool(mask)
    good = bool(mask & 5)
    bad = bool(mask & 6)
    q = {
        "no_pr_object_available": saved,
        "no_pr_object_restored": saved,
        "no_pr_artifact_boundary": bad,
        "terminal_without_receipt": bool(absent),
        "to_success": good,
        "to_failure": bad,
        "joint": False,
    }
    for phase in ("saved", "sent"):
        start = phase == "saved"
        split = start and bool(mask & 4)
        q.update(
            {
                "no_boundary_outcome_" + phase + k: v
                for k, v in {
                    "": saved,
                    "_yes": bad,
                    "_no": good,
                    "_only_yes": bad,
                    "_only_no": good,
                    "_branch": split,
                    "_entry_branch": split,
                    "_entry_only_yes": bool(mask & 2) if start else bad,
                    "_entry_only_no": bool(mask & 1) if start else good,
                    "_entry_stuck": False,
                    "_stuck": False,
                    "_may_block": False,
                    "_may_diverge": saved,
                }.items()
            }
        )
    need(len(q) == 33, "question count")
    return q


def parents(g):
    anc = tuple(frozenset(i for i in V if (i, j) in g) for j in V)
    direct = tuple(a - set().union(*(anc[i] for i in a)) for a in anc)
    return direct, anc


def closure_predictions(g, t, anc):
    direct = answers(g, t)
    transitive = direct.copy()
    # Only D at P behind helpers with always() changes the aggregate.
    e = {(u, u ^ 1) for u in range(P) if not (t >> u) & 1}
    protected = {edge for edge in e if edge[0] in anc[P]}
    mask = bits(closure(V, g | protected), closure(V, g | e), e)
    transitive["AAAAD"] = (
        mask,
        int(bool(e - g)),
        int(bool(protected - g)),
        int(bool(mask & 5)),
        int(bool(mask & 6)),
    )
    return direct, transitive


def failed_sets(t):
    options = [
        [None] + [j for j in pair if not (t >> j) & 1] for pair in ((0, 1), (2, 3))
    ]
    return [
        frozenset(x for x in chosen if x is not None) for chosen in product(*options)
    ]


def cyclic(g):
    return any(i == j for i, j in closure(V, g))


def terminals(g, t, rule, order, requirements, anc, candidates):
    """Test feasible unhandled failure sets. Do not list schedules or prefixes."""
    endpoints = set()
    reachable = set()
    for fail in candidates:
        started = set()
        for j in order:
            op = rule[j]
            if (
                op == "A"
                or (op == "D" and requirements[j] <= started - fail)
                or (op == "F" and bool(anc[j] & fail))
            ):
                started.add(j)
        if not fail <= started or any((j ^ 1) not in started for j in fail):
            continue
        forced = set()
        for j in started - {P}:
            peer = j ^ 1
            if (t >> j) & 1 or peer not in started:
                continue
            forced.add((peer, j) if j in fail else (j, peer))
        if cyclic(g | forced):
            continue
        endpoints.add((P in started, bool(fail)))
        for j in V:
            status = "failed" if j in fail else "done" if j in started else "skipped"
            reachable.add(f"j{j}_{status}")
    need(bool(endpoints), "no feasible assignment")
    return {s: s in reachable for s in JOB_LABELS}, endpoints


def predictions():
    for c, t in representatives():
        g = as_edges(c)
        direct, anc = parents(g)
        # A single evaluation order respecting dependencies suffices for guards.
        order = sorted(V, key=lambda j: len(anc[j]))
        candidates = failed_sets(t)
        both = closure_predictions(g, t, anc)
        for rule in RULES:
            k = f"{c:07x}-{t:x}-{rule}"
            pair = {}
            for scope, truth, requirements in zip(
                SCOPES, both, (direct, anc), strict=True
            ):
                values = truth[rule]
                mask, failed, absent, good, bad = values
                jobs, outcomes = terminals(
                    g, t, rule, order, requirements, anc, candidates
                )
                # Check that the two calculations agree on *joint* endpoints.
                need(
                    bool(failed) == any(f for _, f in outcomes)
                    and bool(absent) == any(not saved for saved, _ in outcomes)
                    and bool(good) == ((True, False) in outcomes)
                    and bool(bad) == ((True, True) in outcomes),
                    (k, scope, outcomes, values),
                )
                pair[scope] = (values, checkpoint(mask, absent) | jobs)
            yield k, pair


def stamp_key(key, q):
    return f"{key} {''.join(str(int(q[n])) for n in sorted(q))}\n".encode("ascii")


def summary():
    aggregates = {s: sha256() for s in SCOPES}
    complete = {s: sha256() for s in SCOPES}
    counts = Counter()
    trials = 0
    for key, pair in predictions():
        trials += 1
        for scope, (v, q) in pair.items():
            need(len(q) == 48 and all(type(x) is bool for x in q.values()), key)
            aggregates[scope].update(record(key, v))
            complete[scope].update(stamp_key(key, q))
        direct, ancestor = (pair[s][1] for s in SCOPES)
        changes = {n for n in direct if direct[n] != ancestor[n]}
        if changes - JOB_LABELS:
            counts["aggregate_" + key[-5:]] += 1
        if changes & JOB_LABELS:
            counts["job_" + key[-5:]] += 1
    need(trials == 53760, "panel")
    return {
        "rows_per_scope": trials,
        "five": {s: h.hexdigest() for s, h in aggregates.items()},
        "all48": {s: h.hexdigest() for s, h in complete.items()},
        "predicted_differences": dict(counts),
    }


if __name__ == "__main__":
    print(json.dumps(summary(), sort_keys=True, indent=2))
