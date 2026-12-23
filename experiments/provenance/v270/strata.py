"""Recount only translation structure. No raw repository identities in the aggregate."""

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v72"))
from audit import check, digest, group, layer, read, scores, target, write
from compare import best


def bucket():
    return {
        "translation": Counter(),
        "mapping": Counter(),
        "positions": Counter(),
        "references": Counter(),
        "media": Counter(),
    }


def calculate(store, base):
    base = base.resolve()
    for name, want in read(V / "v71/lock.json")["entries"].items():
        check(digest(store / name) == want, name)
    sample = read(store / "resolved.json")
    with (store / "index.csv").open() as f:
        rows = list(csv.DictReader(f))
    meta = read(base / "summary.json")
    runs = read(base / "results.json")
    check(
        len(rows) == len(sample) == 1000
        and {r["key"] for r in rows} == runs.keys() == sample.keys(),
        "inventory",
    )
    layers = defaultdict(bucket)
    detailed = defaultdict(bucket)
    projects = defaultdict(set)
    contents = defaultdict(set)
    sites = defaultdict(set)
    origins = defaultdict(set)
    sources = Counter()
    failures = Counter()
    by_type = defaultdict(Counter)
    flags = defaultdict(Counter)
    ids = set()
    for r in rows:
        key = r["key"]
        graph = sample[key]
        nodes = graph["nodes"]
        root = nodes[0]
        check(
            (root["repo"], root["commit"], root["path"], root["sha"])
            == (r["repository"], r["commit"], r["workflow"], r["sha256"]),
            "identity",
        )
        ids.add((root["repo"], root["commit"], root["path"]))
        ops = [e for e in graph["edges"] if target(e)]
        labels = {layer(graph, e) for e in ops}
        bits = "".join(str(int(t in labels)) for t in ["root", "workflow", "action"])
        check(bits == r["direct"] + r["via_workflow"] + r["via_composite"], "layers")
        tag = (
            "absent"
            if not labels
            else "root"
            if labels == {"root"}
            else "both"
            if "root" in labels
            else "support"
        )
        arm = best(runs[key])
        run = runs[key][arm]
        place = base / key / arm
        ok = run["status"] == "flat"
        if ok:
            check(digest(place / "model.smv.map.json") == run["mapping"], "map")
        else:
            failures[run.get("error", run["status"])] += 1
        grades = scores(graph, ops, place, ok)
        mark = group(grades)
        gaps = [p for p in ("workflow_gaps", "action_gaps") if int(r[p]) > 0]
        families = {
            "cache" if e["ref"].lower().startswith("actions/cache") else "artifact"
            for e in ops
        }
        for row in [layers["total"], layers[tag], detailed[bits]]:
            row["translation"][run["status"]] += 1
            row["mapping"][mark] += 1
            row["positions"].update(grades)
            row["references"].update(gaps)
            row["references"]["any_gap"] += bool(gaps)
            row["media"]["+".join(sorted(families)) or "none"] += 1
        for t in ("total", tag):
            projects[t].add(root["repo"])
            contents[t].add(root["sha"])
        for e, g in zip(ops, grades, strict=True):
            src = nodes[e["src"]]
            address = (src["repo"], src["commit"], src["path"], e["site"], e["ref"])
            sites[address].add(g)
            origins[address].add(key)
            cat = layer(graph, e)
            by_type[cat][g] += 1
            typ = e["ref"].split("@")[0].lower()
            flags[cat + "/" + typ][g] += 1
            sources[cat] += 1
    for t in layers:
        layers[t]["repositories"] = len(projects[t])
        layers[t]["distinct_root_hashes"] = len(contents[t])
    check(len(ids) == 1000, "unique inputs")
    check(
        layers["total"]["mapping"] == meta["sample"]
        and layers["total"]["positions"] == meta["definitions"]
        and failures == meta["errors"],
        "summary",
    )
    kinds = Counter("+".join(sorted(x)) for x in sites.values())
    return {
        "binary": meta["binary"],
        "solver": meta["solver"],
        "root_identities": len(ids),
        "strata": layers,
        "bits": detailed,
        "by_origin": by_type,
        "by_action": flags,
        "occurrences": sum(sources.values()),
        "distinct_positions": len(sites),
        "positions_seen_from_multiple_roots": sum(len(v) > 1 for v in origins.values()),
        "grade_sets": kinds,
        "errors": failures,
        "changes": meta["changed"],
    }


if __name__ == "__main__":
    if len(sys.argv) == 1:
        out = read(Path(__file__).with_name("summary.json"))
    else:
        out = calculate(Path(sys.argv[1]), Path(sys.argv[2]))
        path = Path(sys.argv[3])
        if not path.exists():
            write(path, out)
        check(out == read(path), "aggregate")
    for label, r in out["strata"].items():
        print(
            label,
            r["mapping"],
            r["references"],
            r["repositories"],
            r["distinct_root_hashes"],
        )
    print(out["by_origin"], out["grade_sets"])
