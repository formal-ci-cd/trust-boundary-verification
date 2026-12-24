"""Join the three actual NuSMV answer vectors, counting settings separately from pairs."""

import gzip
import json
from collections import Counter

from contrast368 import HERE, TOOLS, mixed, read, require, scenarios


def load(p):
    data = read(gzip.decompress(p.read_bytes()))
    require(data["tools"] == TOOLS, "same build")
    return data


def vector(row, labels):
    answers = row[0]
    require(len(answers) == len(labels) and set(answers) <= {"0", "1"}, "bits")
    return dict(zip(sorted(labels), (v == "1" for v in answers), strict=True))


def summarize():
    base = load(HERE.parent / "v366/results.json.gz")["rows"]
    other = load(HERE / "results.json.gz")
    controls = other["controls"]
    config = scenarios()
    _, reg = mixed.panel()
    require(base.keys() == reg.keys() and controls.keys() == config.keys(), "complete")
    for k, r in other["traces"].items():
        require(r[:2] == base[k][1:3], "model and map")
    contrasts = {}
    result = {}
    fields = mixed.LABELS + (
        "to_success",
        "to_failure",
        "no_boundary_outcome_saved_entry_only_yes",
        "no_boundary_outcome_saved_entry_only_no",
    )
    for name, ch in [("sequential", "F"), ("parallel", "B")]:
        changes = Counter()
        metrics = {k: Counter() for k in fields}
        sample = Counter()
        for key, r in base.items():
            part, kind = key.rsplit("-", 1)
            dest = part + "-" + ch * len(kind)
            a = vector(controls[dest], config[dest][1]["expected"])
            b = vector(r, reg[key]["expected"])
            require(a.keys() == b.keys(), "labels")
            sample[dest] += 1
            for n in a:
                if a[n] != b[n]:
                    changes[("mixed_only:" if b[n] else "control_only:") + n] += 1
                if n in fields:
                    metrics[n][str(int(a[n])) + str(int(b[n]))] += 1
            changes["pairs_with_any_change"] += a != b
        contrasts[name] = {
            "unique": len(sample),
            "pairs": sum(sample.values()),
            "changes": dict(changes),
            "cells": metrics,
        }
    result["comparisons"] = contrasts
    examples = {}
    for k in mixed.PROBES:
        pre, shape = k.rsplit("-", 1)
        v = vector(base[k], reg[k]["expected"])
        answers = {
            mode: vector(controls[q], config[q][1]["expected"])
            for mode, q in [
                ("serial", pre + "-" + "F" * len(shape)),
                ("parallel", pre + "-" + "B" * len(shape)),
            ]
        }
        answers["mixed"] = v
        examples[k] = {
            which: {n: r[n] for n in r if n in fields or n.startswith("child")}
            for which, r in answers.items()
        }
    result["examples"] = examples
    return result


if __name__ == "__main__":
    print(json.dumps(summarize(), ensure_ascii=False, sort_keys=True, indent=2))
