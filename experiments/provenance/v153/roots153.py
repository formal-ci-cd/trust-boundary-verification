"""Offline retranslation of the v71 inputs with the v76 external settings. No queries."""

import argparse
import csv
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v72"))
from audit import group, scores, target
from compare import best
from run import case, check, digest, read, scan, write


def main(a):
    a.binary = a.binary.resolve()
    a.dest = a.dest.resolve()
    low, _high = resource.getrlimit(resource.RLIMIT_STACK)
    if low != resource.RLIM_INFINITY and low < 48 * 1024**2:
        raise ValueError("use ulimit -s 49152 before starting Python")
    for p, h in read(V / "v71/lock.json")["entries"].items():
        check(digest(a.store / p) == h, p)
    check(
        digest(a.store / "workflows.json")
        == "70003d413c4e1218f3673584e83ccf17760d203f79f55edb680efc1b68d34608",
        "graph",
    )
    check(digest(a.prior) == read(V / "v76/oss.json")["inputs"], "prior")
    with a.prior.open() as f:
        old = {r["key"]: r["external"] for r in csv.DictReader(f)}
    a.graph = read(a.store / "resolved.json")
    a.workflows = read(a.store / "workflows.json")
    a.conditions = {}
    check(
        a.graph.keys() == a.workflows.keys() == old.keys() and len(old) == 1000, "keys"
    )
    scan.FLAGS = [*scan.FLAGS, "--abstract-cache-dirs", "--path-model", "external"]
    if not a.audit:
        a.dest.mkdir()
    keys = sorted(old)
    with ThreadPoolExecutor(3) as pool:
        rows = dict(zip(keys, pool.map(lambda k: case(a, k), keys), strict=True))
    counts, changed, sites, failures, by_group = [Counter() for _ in range(5)]
    for k, arms in rows.items():
        r = arms[best(arms)]
        counts[r["status"]] += 1
        if "composite" in arms:
            counts["composite_" + arms["composite"]["status"]] += 1
        ok = r["status"] == "flat"
        if not ok:
            failures[r.get("error", r["status"])] += 1
        graph = a.graph[k]
        ops = [e for e in graph["edges"] if target(e)]
        grades = scores(graph, ops, a.dest / k / best(arms), ok)
        label = group(grades)
        sites.update(grades)
        by_group[label] += 1
        if label != old[k]:
            changed[old[k] + "->" + label] += 1
        if ok:
            for name in ["objects", "media", "named"]:
                counts[name] += int(bool(r[name]))
    summary = {
        "binary": digest(a.binary),
        "solver": digest(Path(shutil.which("NuSMV"))),
        "counts": counts,
        "changed": changed,
        "definitions": sites,
        "errors": failures,
        "sample": by_group,
        "n": len(rows),
    }
    for name, data in [("results", rows), ("summary", summary)]:
        p = a.dest / (name + ".json")
        if not a.audit:
            write(p, data)
        check(read(p) == data, name)
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for arg in ["binary", "store", "prior", "dest"]:
        parser.add_argument(arg, type=Path)
    parser.add_argument("--audit", action="store_true")
    main(parser.parse_args())
