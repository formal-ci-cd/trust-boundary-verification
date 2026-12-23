"""Keep per-goal measurements but count variable suffixes separately."""

import json
import sys
from pathlib import Path

P = Path(__file__).resolve().parent
sys.path.insert(0, str(P.parent / "v210"))
from validate import expected, negatives, read, require, summarize, verify


def compact(data):
    targets = expected()
    require(data.keys() == targets.keys(), "coverage")
    lines = {}
    for k, r in data.items():
        verify(k, r, targets[k])
        for goal, p in r["paths"].items():
            lines[k, goal] = (
                r["probe"],
                p["checkpoint"],
                p["prefix"],
                p["width"],
                p["states"],
                p["steps"],
            )
    return lines


def structured(d):
    rows = read((d / "traces/evidence.json").read_bytes())
    summary = json.loads(json.dumps(summarize(rows)))
    summary["rejected"] = negatives(d / "terminal", d / "traces", rows)
    prior = read((P.parent / "v210/results.json").read_bytes())
    for rep in [summary, prior]:
        for item in rep["examples"].values():
            for path in item["paths"].values():
                del path["steps"]
    require(summary == prior, "all but individual post-checkpoint steps")
    return compact(rows)


def align(first, other):
    require(first.keys() == other.keys(), "destinations")
    differing = set()
    n = 0
    orders = 0
    for key, fields in first.items():
        require(fields[:5] == other[key][:5], "model, prefix or length")
        if fields[5] != other[key][5]:
            n += 1
            differing.add(key[0])
            orders += [x[0] for x in fields[5]] != [x[0] for x in other[key][5]]
    return {
        "conditions": len({k for k, _ in first}),
        "paths": len(first),
        "different_records": n,
        "different_orders": orders,
        "other_outcome_same_order": n - orders,
        "affected_conditions": len(differing),
    }


def freeze(first, second, path):
    align(first, second)
    with path.open("x") as out:
        for k, t in sorted(first):
            a, b = first[k, t], second[k, t]
            out.write(json.dumps([k, t, *a, b[-1]], separators=(",", ":")) + "\n")


def load(path):
    data = {}
    for line in path.read_text().splitlines():
        k, g, probe, t, prefix, width, states, a, b = json.loads(line)
        require((k, g) not in data and len(probe) == len(prefix) == 64, "row")
        data[k, g] = (probe, t, prefix, width, states, a, b)
    a = {k: v[:6] for k, v in data.items()}
    b = {k: (*v[:5], v[6]) for k, v in data.items()}
    require(
        data.keys() == {(k, g) for k, v in expected().items() for g in v}, "population"
    )
    return a, b


def final_suffix(prior):
    last = prior.copy()
    changed = set()
    for line in (P / "final-suffix.jsonl").read_text().splitlines():
        k, g, steps = json.loads(line)
        key = k, g
        require(
            key in prior and key not in changed and steps != prior[key][5], "suffix"
        )
        last[key] = (*prior[key][:5], steps)
        changed.add(key)
    return last


if __name__ == "__main__":
    archive = P / "paths.jsonl"
    if "--record" in sys.argv:
        freeze(
            compact(read((Path(sys.argv[2]) / "evidence.json").read_bytes())),
            structured(Path(sys.argv[1])),
            archive,
        )
    left, right = load(archive)
    saved = read((P / "results.json").read_bytes())
    for label, data in [("first", right), ("final", final_suffix(right))]:
        require(align(left, data) == saved[label], "record and order counts")
        print(label, align(left, data))
    if len(sys.argv) > 1:
        third = structured(Path(sys.argv[1]))
        print("this replay", align(left, third))
