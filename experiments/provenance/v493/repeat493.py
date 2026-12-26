"""Counterbalanced pairs of state-fixed replays. Compare completed attempts only."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

D = Path(__file__).resolve().parent
base = D.parent / "v492"
sys.path.insert(0, str(base))
from pin492 import (
    KEY,
    SOURCES,
    TOOLS,
    annotate,
    encode,
    initial,
    measure,
    read,
    require,
    sha,
)


def sequence(i):
    return ("all", "free") if (i + i // 4) % 2 == 0 else ("free", "all")


def normalize(r, k, seed, actors):
    require(
        r["xml"] == sha(annotate(seed, actors, k))
        and r["forced"] == (0 if k == "free" else 200),
        k,
    )
    require(r["elapsed_ms"] > 0 and r["cpu_ms"] > 0 and r["rss_bytes"] > 0, k)
    if r["status"] == "unknown":
        require(r["timeout"] and "inputs" not in r, k)
        return
    require(
        r["status"] == "complete"
        and not r["timeout"]
        and r["exit"] == 0
        and [x["actor"] for x in r["inputs"]] == actors,
        k,
    )


def check(doc):
    seed = gzip.decompress((base / "fixed.xml.gz").read_bytes())
    _, actors = initial(seed)
    require(
        doc["sources"] == SOURCES
        and doc["solver"] == TOOLS[1]
        and len(doc["rows"]) == 24,
        "identity",
    )
    ratios = []
    counts = Counter()
    for i, row in enumerate(doc["rows"]):
        require(
            tuple(row["order"]) == sequence(i)
            and row["index"] == i
            and row["values"].keys() == {"all", "free"},
            i,
        )
        for k, r in row["values"].items():
            normalize(r, k, seed, actors)
            counts[k + "_" + r["status"]] += 1
        a, f = (row["values"][k] for k in ("all", "free"))
        if a["status"] == f["status"] == "complete":
            ratios.append((sequence(i)[0], a["elapsed_ms"] / f["elapsed_ms"]))
    print(counts)
    for k in ("all", "free"):
        ok = [
            t["values"][k]
            for t in doc["rows"]
            if t["values"][k]["status"] == "complete"
        ]
        if ok:
            times = [r["elapsed_ms"] / 1000 for r in ok]
            print(
                k,
                min(times),
                median(times),
                max(times),
                len({sha(encode(r["inputs"])) for r in ok}),
            )
    for first in ("all", "free", None):
        rv = [v for k, v in ratios if first is None or k == first]
        if rv:
            print("first", first, len(rv), median(rv), sum(r < 1 for r in rv))


def run(work, source):
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))

    def solver():
        return sha(Path(shutil.which("NuSMV")).read_bytes())

    require(solver() == TOOLS[1], "tool")
    cap = source / "captured" / KEY
    data = {k: (cap / k).read_bytes() for k in SOURCES}
    require({k: sha(v) for k, v in data.items()} == SOURCES, "sources")
    data["map"] = read((source / "trial/rest" / KEY / "pair.smv.map.json").read_bytes())
    seed = data["fixed.xml"]
    xs, actors = initial(seed)

    def pair(i):
        root = work / str(i)
        root.mkdir()
        (root / "model.smv").write_bytes(data["model.smv"])
        results = {}
        for k in sequence(i):
            r = results[k] = measure(root, data, seed, xs, actors, k)
            normalize(r, k, seed, actors)
            (root / k / "row.json").write_bytes(encode(r))
        print(
            i,
            [(k, v["status"], v["elapsed_ms"]) for k, v in results.items()],
            flush=True,
        )
        return {"index": i, "order": sequence(i), "values": results}

    rows = []
    with ThreadPoolExecutor(4) as pool:
        for start in range(0, 24, 4):
            rows.extend(pool.map(pair, range(start, start + 4)))
    doc = {"sources": SOURCES, "solver": solver(), "rows": rows}
    check(doc)
    with (work / "results.json.gz").open("xb") as out:
        out.write(gzip.compress(encode(doc), mtime=0))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(gzip.decompress((D / "results.json.gz").read_bytes())))
    else:
        run(*map(Path, sys.argv[1:]))
