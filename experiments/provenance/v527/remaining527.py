"""Extend every still-censored direct row and preserve the first-pass ledger."""

import gzip
import resource
import shutil
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v519"), str(V / "v522")]
import retry522
from recover519 import (
    check_layout,
    encode,
    load,
    measure,
    panel,
    read,
    registered,
    require,
    sha,
    tools,
)


def data():
    full = {}
    short = {}
    for g, a in (("pilot", "ten"), ("rest", "large")):
        full.update(load(V / f"v519/{g}.json.gz")["rows"])
        short.update(load(V / f"v521/{a}.json.gz")["rows"])
    earlier = read((V / "v522/results.json").read_bytes())
    retry522.check(earlier, True)
    retry = earlier["rows"]
    missing = {n for n, row in full.items() if row.get("unknown") == "timeout"}
    pending = missing - retry.keys()
    require(
        full.keys() == short.keys() == panel().keys()
        and len(missing) == 171
        and len(pending) == 167
        and all("positive" in v for v in retry.values()),
        "roster",
    )
    return (
        full,
        short,
        retry,
        sorted(
            pending,
            key=lambda n: (-sum(t["elapsed_ms"] for t in short[n]["stages"]), n),
        ),
    )


def check(doc):
    full, short, retry, pending = data()
    require(
        doc["tools"] == tools()
        and doc["plan"] == sha((D / "plan.md").read_bytes())
        and set(pending) == doc["rows"].keys(),
        "registration",
    )
    counts = Counter()
    for n, original in full.items():
        candidate = [
            x
            for x in [original, retry.get(n), doc["rows"].get(n)]
            if x and (x is not original or "unknown" not in original)
        ]
        require(len(candidate) == 1, n)
        r = candidate[0]
        require(
            all(
                original[t] == r[t] == short[n][t]
                for t in ("raw", "inputs", "model", "mapping")
            )
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0,
            n,
        )
        check_layout(r, "layout")
        if "layout" in r:
            require(
                original["layout"] == r["layout"] == short[n]["stages"][0]["layout"], n
            )
        if "unknown" in r:
            require("positive" not in r and (r["timeout"] or r["exit"]), n)
            counts[r["unknown"]] += 1
            continue
        a = r["positive"]
        require(
            not r["timeout"]
            and not r["exit"]
            and len(a) == 648
            and set(a) <= {"0", "1"},
            n,
        )
        counts.update(
            complete=1,
            answers=len(a),
            positive=a.count("1"),
            different=sum(x != y for x, y in zip(a, short[n]["positive"], strict=True)),
            wrong=int(a != registered()[n][-1]),
            new=int(n in pending),
        )
    print(counts, flush=True)
    require(not counts["different"] and not counts["wrong"], "verdict")
    return counts


def run(root, b, audit):
    require(
        [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))] == tools(),
        "pins",
    )
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    # Keep the worker stacks below the coordinator address-space limit.
    threading.stack_size(4 << 20)
    names = data()[-1]
    rows = {}
    with ThreadPoolExecutor(48) as pool:
        jobs = {
            pool.submit(measure, root, b, n, panel()[n][:2], audit, limit=2040): n
            for n in names
        }
        for f in as_completed(jobs):
            n = jobs[f]
            r = rows[n] = f.result()
            p = root / n / "row.json"
            if not audit:
                with p.open("xb") as out:
                    out.write(encode(r))
            require(read(p.read_bytes()) == r, n)
            if len(rows) % 30 == 0 or "unknown" in r:
                print(len(rows), n, r["elapsed_ms"], r.get("unknown", "ok"), flush=True)
    doc = {"tools": tools(), "plan": sha((D / "plan.md").read_bytes()), "rows": rows}
    p = root / "results.json.gz"
    if not audit:
        with p.open("xb") as out:
            out.write(gzip.compress(encode(doc), mtime=0))
    require(load(p) == doc, "audit")
    check(doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(load(D / "results.json.gz"))
    else:
        work, b, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        run(Path(work), Path(b).resolve(), bool(flags))
