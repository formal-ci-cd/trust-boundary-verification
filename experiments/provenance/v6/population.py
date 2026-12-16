"""Report denominators, overlap and between-workflow variation, not accuracy."""

import json
import random
import sys
from collections import Counter
from pathlib import Path

from cohorts import SETS, check, read, score, sha

# isort: split
from cohort import RESTORE, SAVE, lines


def rates(x):
    s, t, n, ratio = map(sum, zip(*x, strict=True))
    check(t and n, "empty sample")
    return s / t, ratio / n


def bootstrap(features):
    rng = random.Random(20261217)
    actual = rates(features)
    draws = [rates(rng.choices(features, k=len(features))) for _ in range(10000)]

    def display(i):
        ordered = sorted(d[i] for d in draws)
        return {
            "estimate": round(actual[i], 6),
            "low": round(ordered[249], 6),
            "high": round(ordered[9749], 6),
        }

    return {"step": display(0), "repo": display(1)}


def tally(rows, actions, field, old):
    features = []
    shapes = Counter()
    counts = Counter()
    new = Counter()
    occurs = Counter()
    covered = Counter()
    for row in rows:
        sites = [x for x in row["scan"]["sites"] if x["action"] in actions]
        total = len(sites)
        all_count = sum(x.get(field) == "all" for x in sites)
        counts.update(s.get(field, "rejected") for s in sites)
        shapes.update(s["shape"] for s in sites)
        covered.update(s["shape"] for s in sites if s.get(field) == "all")
        occurs.update({s["shape"] for s in sites})
        new.update(s["shape"] for s in sites if old is not None and s["shape"] not in old)
        features.append((all_count, total, int(total > 0), all_count / total if total else 0))
    return {
        "n": sum(shapes.values()),
        "shapes": shapes,
        "types": len(shapes),
        "repositories": sum(f[2] for f in features),
        "sites": counts,
        "by_shape": covered,
        "unseen": new,
        "repo_shape_counts": occurs,
        "bootstrap": bootstrap(features),
    }


def analyze(root, dest):
    report = {}
    a, b = [read(Path(i) if k == "dev" else root / i)["sample"] for k, (i, _, _) in SETS.items()]
    for attr in ["rank", "sha256"]:
        check(not ({v[attr] for v in a} & {v[attr] for v in b}), "duplicate samples")
    for tag, meta in zip(["dev", "confirm"], [a, b], strict=True):
        d = root / "bench" / tag
        info = read(d / "inputs.json")
        rows = lines(d / "reports.jsonl")
        check(
            len(rows) == 500
            and sha(d / "reports.jsonl") == info["rows"]
            and info["source"] == SETS[tag][2],
            "manifest",
        )
        check([x["input"] for x in rows] == [x["sha256"] for x in meta], "source order")
        structure = read(d / "summary.json")
        check(all(v == structure[k] for k, v in score(rows, "scan").items()), "totals")
        syntax = read(d / "load/summary.json")
        good = structure["inputs"]["converted"]
        check(sum(syntax["load"].values()) == good, "compiler / verifier")
        g = [x["graph"] for x in rows if x.get("graph", {}).get("entries")]
        r = {
            "inputs": structure["inputs"],
            "rejections": structure["rejected"],
            "alias": structure["aliases"],
            "syntax_errors": structure["parser_failures"],
            "coverage": structure["coverage"],
            "distinct": len({x["input"] for x in rows}),
            "accepted": syntax["load"],
            "state_bits": syntax["state"],
            "categories": structure["graph"],
            "with_receipts": len(g),
            "classified": Counter(k for x in g for k in x["labels"]),
            "multiple_sources": sum(x["multi_source"] for x in g),
            "multiple_targets": sum(x["multi_target"] for x in g),
            "possible_relay": sum(bool(x["relay_candidates"]) for x in g),
            "relay_candidates": Counter(k for x in g for k in x["relay_candidates"]),
        }
        checks = read(d / "load/records.json")
        check(set(checks) == {str(x["id"]) for x in rows if "load" in x["solver"]}, "acceptance")
        attrs = [
            (int(str(n) in checks and checks[str(n)]["load"] == "accepted"), 1, 1, 0)
            for n in range(len(rows))
        ]
        r["acceptance_rate"] = bootstrap(attrs)["step"]
        for op, actions, column in [("save", SAVE, "status"), ("restore", RESTORE, "lookup")]:
            old = None if tag == "dev" else set(report["dev"][op]["shapes"])
            r[op] = tally(rows, actions, column, old)
            check(
                r[op]["sites"] == structure[op]["status"] and r[op]["n"] == structure[op]["total"],
                "step counts",
            )
            print(tag, op, r[op]["types"], r[op]["unseen"], r[op]["bootstrap"])
        report[tag] = r
    dest.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    analyze(*map(Path, sys.argv[1:]))
