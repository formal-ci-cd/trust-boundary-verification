"""Freeze the set of already started solvers; run only the rest in fresh directories."""

import gzip
import resource
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from remaining527 import (
    D,
    check,
    data,
    encode,
    load,
    measure,
    panel,
    read,
    require,
    sha,
    tools,
)


def groups():
    ordered = data()[-1]
    started = read((D / "started.json").read_bytes())
    require(
        len(set(started)) == len(started) == 38 and set(started) <= set(ordered),
        "prior",
    )
    pending = [n for n in ordered if n not in started]
    return {"started": started, "early": pending[:48], "late": pending[48:]}


def run(d, b, g, audit):
    require(
        [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))] == tools(),
        "pins",
    )
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    threading.stack_size(4 << 20)
    names = groups()[g]
    require(g != "started" or audit, "existing records are read only")
    rows = {}
    with ThreadPoolExecutor({"started": 5, "early": 12, "late": 36}[g]) as pool:
        jobs = {
            pool.submit(measure, d, b, n, panel()[n][:2], audit, limit=2040): n
            for n in names
        }
        for f in as_completed(jobs):
            n = jobs[f]
            r = rows[n] = f.result()
            if g != "started":
                rec = d / n / "row.json"
                if not audit:
                    with rec.open("xb") as out:
                        out.write(encode(r))
                require(read(rec.read_bytes()) == r, n)
            if len(rows) % 12 == 0 or "unknown" in r:
                print(g, len(rows), r.get("unknown", "ok"), flush=True)
    target = Path(g + ".json.gz")
    if not audit or g == "started":
        with target.open("xb") as out:
            out.write(gzip.compress(encode(rows), mtime=0))
    require(load(target) == rows, "readback")


def join():
    rows = {}
    for g, names in groups().items():
        values = load(Path(g + ".json.gz"))
        require(
            values.keys() == set(names) and rows.keys().isdisjoint(values.keys()), g
        )
        rows.update(values)
    doc = {"plan": sha((D / "plan.md").read_bytes()), "tools": tools(), "rows": rows}
    check(doc)
    with Path("results.json.gz").open("xb") as f:
        f.write(gzip.compress(encode(doc), mtime=0))


if __name__ == "__main__":
    if sys.argv[1:] == ["--join"]:
        join()
    else:
        d, b, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "args")
        run(Path(d), Path(b).resolve(), g, bool(flags))
