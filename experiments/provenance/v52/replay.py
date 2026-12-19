"""Fixed regression only: reuse the old fixtures and query generator without editing either."""

import argparse
import csv
import json
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

STAGE = Path(__file__).resolve().parents[2] / "stage4"
sys.path.insert(0, str(STAGE / "october"))
from current import check, scenarios, sha, FLAGS, read


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def write(p, d):
    with p.open("x") as f:
        json.dump(d, f, indent=2, sort_keys=True)
        f.write("\n")


def truth(x):
    require(x in ("True", "False"), x)
    return x == "True"


def cases(a):
    old = STAGE / "october/tables"
    b = a.source / "fixed"
    for f in ("input-sha256.txt", "results-68.tsv"):
        require(sha(b / f) == read(STAGE / "historical/versions.json")["inputs"][f], f)
    for l in (b / "input-sha256.txt").read_text().splitlines():
        digest, n = l.split(None, 1)
        require(sha(b / n) == digest, n)
    with (old / "matrix.csv").open() as h:
        for r in csv.DictReader(h):
            folder = b / "cases" / r["id"]
            source = [
                folder / p
                for p in (folder / "workflow-order.txt").read_text().splitlines()
            ]
            require(
                len(source) == 2 and all(p.parent == folder for p in source), "pair"
            )
            if r["group"] == "tanstack-cache-control":
                require(int(r["objects"]) == 0, "archive only")
            yield (
                r["id"],
                source,
                read(folder / "old-scenario.json"),
                None,
                r["model"],
                {k: truth(r[k]) for k in FLAGS},
            )
    w = a.source / "old/.github/workflows"
    original = defaultdict(dict)
    models = {}
    with (old / "artifact.csv").open() as h:
        for r in csv.DictReader(h):
            original[r["case"]][r["predicate"]] = truth(r["reachable"])
            models[r["case"]] = r["model"]
    for n in range(1, 6):
        [first] = w.glob(f"artifact-a{5 if n == 5 else 1}-*-producer.yml")
        [second] = w.glob(f"artifact-a{n}-*-consumer.yml")
        for label, sc in scenarios(n):
            key = f"A{n}-{label}"
            yield key, [first, second], sc, n, models[key], original[key]


def evaluate(a, t):
    k, ys, scenario, number, old, flags = t
    d = a.out / k
    if not a.audit:
        r = check(a.out, d, ys, scenario, number)
        write(d / "row.json", r)
    r = read(d / "row.json")
    require(
        r["files"] == {y.name: sha(y) for y in ys}
        and read(d / "scenario.json") == scenario,
        "inputs",
    )
    if r["answers"] is None:
        return {"status": "unknown", "n": len(flags)}
    require(
        r["model"] == sha(d / "model.smv")
        and r["request_sha"] == sha(d / "query.txt")
        and r["log_sha"] == sha(d / "nusmv.log"),
        "record",
    )
    require(r["answers"].keys() == flags.keys(), k)
    if k.isdigit() and int(k) > 58:
        require(r["objects"] == 0, "scope")
    log = (d / "nusmv.log").read_text()
    for q, value in r["answers"].items():
        import re

        [block] = re.findall(rf"LEFT_{q}\s*\n(.*?)RIGHT_{q}\s*\n", log, re.S)
        [v] = re.findall(r"-- specification .+? is (true|false)\s*\n", block)
        require((v == "false") == value, "parse")
    return dict(
        status="complete",
        same=old == r["model"],
        objects=r["objects"],
        n=len(flags),
        delta=sorted(k for k in flags if flags[k] != r["answers"][k]),
    )


def main(a):
    if not a.audit:
        a.out.mkdir()
        shutil.copyfile(a.binary, a.out / "current")
        (a.out / "current").chmod(0o700)
    require(sha(a.binary) == sha(a.out / "current"), "binary")
    work = list(cases(a))
    require(len(work) == 84 and len(set(t[0] for t in work)) == 84, "count")
    with ThreadPoolExecutor(2) as p:
        rows = dict(
            zip(
                (t[0] for t in work), p.map(lambda t: evaluate(a, t), work), strict=True
            )
        )
    groups = {}
    for label, keys in {
        "synthetic": [k for k in rows if k.isdigit() and int(k) <= 58],
        "archived_zero_objects": [k for k in rows if k.isdigit() and int(k) > 58],
        "A1-A5": [k for k in rows if k.startswith("A")],
    }.items():
        entries = [rows[k] for k in keys if rows[k]["status"] == "complete"]
        groups[label] = dict(
            planned=len(keys),
            answered=len(entries),
            same_model=sum(r["same"] for r in entries),
            queries=sum(r["n"] for r in entries),
            changed=sum(len(r["delta"]) for r in entries),
        )
    summary = dict(binary=sha(a.binary), groups=groups, rows=rows)
    if not a.audit:
        write(a.out / "summary.json", summary)
    require(read(a.out / "summary.json") == summary, "audit")
    print(groups)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "source", "out"):
        p.add_argument(k, type=lambda s: Path(s).resolve())
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
