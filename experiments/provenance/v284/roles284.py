"""Offline position coverage, stratified by medium, with ambiguous key sensitivity."""

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v270"), str(V / "v72")]
from audit import keys
from strata import (
    best,
    calculate,
    check,
    digest,
    group,
    layer,
    read,
    scores,
    target,
    write,
)


def count(store, base, before):
    baseline = read(V / "v275/strata.json")
    current = calculate(store, base)
    check(current["binary"] != baseline["binary"], "same version")
    check({**current, "binary": baseline["binary"]} == baseline, "baseline")
    check(read(before / "summary.json")["binary"] == baseline["binary"], "before")
    runs, old = (read(d / "results.json") for d in (base, before))
    with (store / "index.csv").open() as f:
        index = {x["key"]: x for x in csv.DictReader(f)}
    strata = defaultdict(Counter)
    positions = defaultdict(Counter)
    ambiguity = Counter()
    z = Counter()
    unions = defaultdict(set)
    changed = Counter()
    for k, g in read(store / "resolved.json").items():
        ops = [e for e in g["edges"] if target(e)]

        def measured(run, folder, case=k, graph=g, sites=ops):
            arm = best(run)
            d = folder.resolve() / case / arm
            ok = run[arm]["status"] == "flat"
            if ok and sites:
                check(
                    digest(d / "model.smv.map.json") == run[arm]["mapping"], "mapping"
                )
            return ok, scores(graph, sites, d, ok)

        ok, grades = measured(runs[k], base)
        was, prior = measured(old[k], before)
        changed["flat"] += ok != was
        changed["arm"] += best(runs[k]) != best(old[k])
        changed["positions"] += sum(x != y for x, y in zip(grades, prior, strict=True))
        identifiers = defaultdict(set)
        for i, e in enumerate(ops):
            for key in keys(g, e):
                if key is not None:
                    identifiers[key].add(i)
        collisions = set().union(*(s for s in identifiers.values() if len(s) > 1))
        ambiguity["inputs"] += bool(collisions)
        ambiguity["positions"] += len(collisions)
        gap = any(int(index[k][s]) for s in ("workflow_gaps", "action_gaps"))
        for family in ["artifact", "cache"]:
            sites = [
                (i, e)
                for i, e in enumerate(ops)
                if e["ref"].lower().startswith("actions/cache") == (family == "cache")
            ]
            if not sites:
                continue
            role = set()
            place = set()
            for i, e in sites:
                what = e["ref"].lower().split("@")[0][8:]
                r = "download" if what == "download-artifact" else "save"
                role.add(r)
                layer_id = layer(g, e)
                place.add("root" if layer_id == "root" else "reference")
                positions[what][grades[i]] += 1
                positions[family + "/" + layer_id][grades[i]] += 1
                node = g["nodes"][e["src"]]
                address = (
                    node["repo"],
                    node["commit"],
                    node["path"],
                    e["site"],
                    e["ref"],
                )
                unions[family].add(address)
            mark = group([grades[i] for i, _ in sites])
            labels = [family, family + "/" + "+".join(sorted(place))]
            if family == "artifact":
                labels.append("roles/" + "+".join(sorted(role)))
                labels.append(
                    "usage/" + ("mixed" if len(sites) < len(ops) else "artifact_only")
                )
                if mark == "complete" and group(grades) != "complete":
                    z["complete_artifact_incomplete_cache"] += 1
            for label in labels:
                c = strata[label]
                c["n"] += 1
                c["flat"] += ok
                c[mark] += 1
                c["gaps"] += gap
                if mark == "complete":
                    c["complete_with_gaps"] += gap
                    c["complete_with_collisions"] += any(
                        i in collisions for i, _ in sites
                    )
    check(strata["artifact"]["n"] == 272 and strata["cache"]["n"] == 214, "media")
    check(
        sum(len(v) for v in unions.values()) == current["distinct_positions"], "address"
    )
    return {
        "versions": [baseline["binary"], current["binary"]],
        "differences": changed,
        "ambiguous": ambiguity,
        "strata": dict(strata),
        "positions": dict(positions),
        "distinct": {k: len(v) for k, v in unions.items()},
        "mixed": z,
    }


if __name__ == "__main__":
    out = count(*[Path(p).resolve() for p in sys.argv[1:4]])
    p = Path(sys.argv[4])
    if "--audit" not in sys.argv:
        write(p, out)
    check(read(p) == out, "summary")
    print(out["differences"], out["ambiguous"], out["strata"]["artifact"])
