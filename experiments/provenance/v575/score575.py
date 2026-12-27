"""Score an anonymous 3 x 3 cross-tabulation. No input projects or workflow execution."""

import json
import sys
from fractions import Fraction
from pathlib import Path

AXIS = ("yes", "no", "unknown")
POLICY = "B-fork-same-generation-contents-write-delta"
TASKS = ("execution", "existence")


def need(ok):
    if not ok:
        raise ValueError("invalid table or incompatible evaluation unit")


def ratio(n, d):
    return str(Fraction(n, d)) if d else None


def bounds(hits, misses, open_hits, open_misses):
    # Range of (hits+x)/(hits+misses+x+y) over integer x and y.
    # Include the possibility of an undefined denominator separately.
    lower = ratio(hits, hits + misses + open_misses)
    upper = ratio(hits + open_hits, hits + misses + open_hits)
    return {
        "lower": lower or upper,
        "upper": upper or lower,
        "zero_possible": hits + misses == 0,
    }


def score(data):
    need(type(data) is dict and data.keys() == {"policy", "task", "n", "table"})
    need(data["policy"] == POLICY and data["task"] in TASKS)
    rows = data["table"]
    need(type(rows) is dict and set(rows) == set(AXIS))
    for row in rows.values():
        need(
            type(row) is dict
            and set(row) == set(AXIS)
            and all(type(i) is int and i >= 0 for i in row.values())
        )
    n = data["n"]
    need(type(n) is int and n > 0 and sum(sum(r.values()) for r in rows.values()) == n)
    # Rows are predictions. Columns are independent labels.
    (tp, fp, u), (fn, tn, v), (a, b, w) = ([rows[i][j] for j in AXIS] for i in AXIS)
    both = tp + fp + fn + tn
    predicted = both + u + v
    labeled = both + a + b
    # For precision, the denominator includes u even if the u labels are unknown.
    return {
        "task": data["task"],
        "policy": POLICY,
        "n": n,
        "predicted": predicted,
        "labeled": labeled,
        "paired": both,
        "paired_only": {
            "tp": tp,
            "fp": fp,
            "tn": tn,
            "fn": fn,
            "precision": ratio(tp, tp + fp),
            "recall": ratio(tp, tp + fn),
            "accuracy": ratio(tp + tn, both),
        },
        "bounds_if_labels_completed": {
            "precision": {
                "lower": ratio(tp, tp + fp + u),
                "upper": ratio(tp + u, tp + fp + u),
                "zero_possible": not (tp + fp + u),
            },
            "recall_decided": bounds(tp, fn, u, v),
            "yield_all_positives": bounds(tp, fn + a, u, v + w),
            "accuracy_decided": {
                "lower": ratio(tp + tn, predicted),
                "upper": ratio(tp + tn + u + v, predicted),
                "zero_possible": not predicted,
            },
        },
    }


def unique(pairs):
    result = dict(pairs)
    need(len(pairs) == len(result))
    return result


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("score575.py TABLE.json")
    table = json.loads(Path(sys.argv[1]).read_bytes(), object_pairs_hook=unique)
    print(json.dumps(score(table), sort_keys=True, indent=2))
