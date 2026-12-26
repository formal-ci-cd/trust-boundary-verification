"""Count logical states rather than DD nodes or binary encodings."""

import gzip
import json
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / n) for n in ("v357", "v360", "v477", "v408")]
import audit360
import run357
import run477
from decision357 import measure
from primary408 import dump, prepare, read, require, selected, sha

TOOLS = run477.full.PINS


def plan(g):
    old = {k: y for k, _, y, _ in selected() if k == "10-wide-K-write"}
    allcases = {**old, **run477.keys("pilot"), **run477.keys("rest")}
    first = set(old) | {"56-chain-K-write"}
    require(len(allcases) == 13 and g in ("pilot", "rest"), "scope")
    return {k: y for k, y in allcases.items() if (k in first) == (g == "pilot")}


def estimate(k):
    n, mode, kind, _ = k.split("-")
    h = int(n) - 1
    return [
        180,
        3240 * (1 + 3 * h if mode == "chain" else 4**h)
        + (1440 if kind == "K" else 1620),
        12 + 3 * h,
    ]


def case(d, k, y, b, audit):
    if not audit:
        d.mkdir()
    source = prepare(d / "base", b, y, k, audit)
    q = d / "diagram"
    row = run357.trial(
        q,
        d / "base",
        {**source, "mapping": source["map"], "pool": "large"},
        audit,
        enlarged=True,
    )
    raw = (q / "encoded.json").read_bytes()
    independent = audit360.recount(read(raw))
    require(
        all(row[f] == independent[f] for f in row.keys() & independent.keys()),
        (k, "counts"),
    )
    obs = read((q / "call.json").read_bytes())
    return {
        **row,
        "source": source,
        "independent": independent,
        "elapsed_ms": obs["elapsed_ms"],
        "rss_bytes": obs["rss_bytes"],
    }


def check(g, doc, graphs):
    require(
        doc["tools"] == TOOLS and plan(g).keys() == doc["rows"].keys() == graphs.keys(),
        "cohort",
    )
    diff = {}
    for k, r in doc["rows"].items():
        raw = graphs[k].encode()
        graph = read(raw)
        require(
            sha(raw) == r["projection"]
            and r["source"]["order"] == r["order"]
            and r["source"]["probe"] != r["model"],
            "graph",
        )
        by_block = measure(graph)
        by_var = audit360.recount(graph)
        require(
            by_var == r["independent"]
            and all(r[n] == v for n, v in by_block.items())
            and all(r[n] == by_var[n] for n in by_block.keys() & by_var.keys()),
            "count",
        )
        actual = [int(r[n]) for n in ("initial", "reachable", "diameter")]
        if actual != estimate(k):
            diff[k] = [estimate(k), actual]
    print(g, len(graphs), "different", diff, flush=True)


def run(work, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))

    def tools():
        return [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "tools")
    d = work / g
    if g == "rest":
        check(
            "pilot",
            read((work / "pilot/report.json").read_bytes()),
            read(gzip.decompress((work / "pilot/graphs.json.gz").read_bytes())),
        )
    if not audit:
        d.mkdir()
    rows = {}
    graphs = {}
    with ThreadPoolExecutor(6) as pool:
        jobs = {
            pool.submit(case, d / k, k, y, b, audit): k
            for k, y in sorted(
                plan(g).items(),
                key=lambda kv: ("wide" not in kv[0], kv[0]),
                reverse=False,
            )
        }
        for task in as_completed(jobs):
            k = jobs[task]
            r = rows[k] = task.result()
            graphs[k] = (d / k / "diagram/encoded.json").read_text()
            print(
                k, r["display"], r["reachable"], r["nodes"], r["elapsed_ms"], flush=True
            )
    result = {"tools": tools(), "rows": rows}
    if not audit:
        dump(d / "report.json", result)
        with (d / "graphs.json.gz").open("xb") as out:
            out.write(
                gzip.compress(json.dumps(graphs, sort_keys=True).encode(), mtime=0)
            )
    require(
        read((d / "report.json").read_bytes()) == result
        and read(gzip.decompress((d / "graphs.json.gz").read_bytes())) == graphs,
        "audit",
    )
    check(g, result, graphs)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(
                g,
                read((D / f"{g}.json").read_bytes()),
                read(gzip.decompress((D / f"{g}.json.gz").read_bytes())),
            )
    else:
        root, b, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        run(Path(root), Path(b).resolve(), g, bool(flags))
