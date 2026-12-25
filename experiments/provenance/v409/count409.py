"""Descriptive counts on unique raw generated models, keeping the different questions separate."""

import json
import sys
from collections import Counter

from check409 import D, compare, graph_table, membership, need, originals, read


def classify(row):
    def bit(n):
        return row[n] == "1"

    success = bit("to_success")
    fail = bit("to_failure")
    restore = bit("no_pr_object_restored")
    boundary = bit("no_pr_artifact_boundary")
    branch = bit("no_boundary_outcome_saved_entry_branch")
    need(
        restore == (success or fail) and fail == boundary and not bit("joint"),
        "receiver policy",
    )
    need(not branch or (success and fail), "branch implies both")
    if not restore:
        return "no_receipt"
    if not boundary:
        return "read_only"
    if not success:
        return "write_only"
    return "same_entry" if branch else "separate_only"


def tally():
    labels, _, jobs, old = membership("full")
    base = originals()
    group = graph_table(labels)
    raw = {}
    counts = Counter()
    for k, flag, extra in jobs:
        r = base["ancestors" if flag else "direct"][k] if k in old else group[k]
        compare(k, r, raw)
        counts[classify(dict(zip(labels, r[0], strict=True)))] += 1
    models = Counter(
        classify(dict(zip(labels, ans, strict=True))) for ans in raw.values()
    )
    reg = read((D / "registered.json").read_bytes())
    need(
        sum(models.values()) == reg["distinct_models"]
        and sum(counts.values()) == reg["groups"]["full"]["jobs"],
        "counts",
    )
    return {"settings": dict(counts), "models": dict(models)}


if __name__ == "__main__":
    data = tally()
    if "--write" in sys.argv:
        with (D / "counts.json").open("x") as f:
            print(json.dumps(data, sort_keys=True, indent=2), file=f)
    need(read((D / "counts.json").read_bytes()) == data, "table")
    print(data)
