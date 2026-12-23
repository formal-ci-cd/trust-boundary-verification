"""Attribute coverage to the selected translation arm, not to solver results."""

import sys
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v72"))
from audit import check, digest, layer, read, scores, target, write
from compare import best


def calculate(store, base):
    base = base.resolve()
    check(
        digest(store / "resolved.json")
        == read(V / "v71/lock.json")["entries"]["resolved.json"],
        "graph",
    )
    graph = read(store / "resolved.json")
    prior = read(base / "results.json")
    check(len(prior) == 1000 and graph.keys() == prior.keys(), "registry")
    counts = Counter()
    outcomes = defaultdict(Counter)
    kinds = defaultdict(Counter)
    operations = defaultdict(Counter)
    distinct = defaultdict(set)
    bundle = Counter()
    grouped = defaultdict(set)
    for k, r in prior.items():
        g = graph[k]
        nodes = g["nodes"]
        sites = [e for e in g["edges"] if target(e) and layer(g, e) == "action"]
        if not sites:
            continue
        chosen = best(r)
        option = r.get("composite")
        reason = (
            "not-supplied" if option is None else option.get("error", option["status"])
        )
        counts[reason] += 1
        outcomes[reason][r["plain"]["status"]] += 1
        extra = read(base / k / "composite/extra.json") if option is not None else {}
        bundle[str(len(extra))] += 1
        result = r[chosen]
        if result["status"] == "flat":
            check(
                result["mapping"] == digest(base / k / chosen / "model.smv.map.json"),
                "mapping",
            )
        labels = scores(g, sites, base / k / chosen, result["status"] == "flat")
        for e, label in zip(sites, labels, strict=True):
            node = nodes[e["src"]]
            calls = [v for v in g["edges"] if v.get("dst") == e["src"]]
            supplied = any(
                c["ref"] in extra and extra[c["ref"]]["sha256"] == node["sha"]
                for c in calls
            )
            status = reason if supplied else "not-supplied"
            medium = (
                "cache" if e["ref"].lower().startswith("actions/cache") else "artifact"
            )
            by = medium + "/" + status
            operations[by][label] += 1
            distinct[by].add((node["sha"], e["site"], e["ref"]))
            grouped[by].add(k)
            for call in calls:
                kinds[by][layer(g, call) + "/" + call.get("mode", "unknown")] += 1
    return {
        "source": digest(base / "results.json"),
        "inputs": counts,
        "plain": outcomes,
        "bundle": bundle,
        "positions": operations,
        "call_layers": kinds,
        "unique_contents": {k: len(v) for k, v in distinct.items()},
        "distinct_roots": {k: len(v) for k, v in grouped.items()},
    }


def report(v):
    print("inputs", sum(v["inputs"].values()), dict(v["inputs"]))
    for k in sorted(v["positions"]):
        print(
            k,
            dict(v["positions"][k]),
            "roots",
            v["distinct_roots"][k],
            "unique definitions by content and site",
            v["unique_contents"][k],
        )


if __name__ == "__main__":
    if len(sys.argv) == 1:
        report(read(Path(__file__).with_name("summary.json")))
    else:
        out = calculate(Path(sys.argv[1]), Path(sys.argv[2]))
        p = Path(sys.argv[3])
        if not p.exists():
            write(p, out)
        check(read(p) == out, "audit")
        report(out)
