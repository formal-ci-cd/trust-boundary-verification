"""Repeat only genuine memory-limited SAT status records, at the same depth and timeout."""

import sys, resource, shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from scale import read, emit, require, digest, verify, V


def run(binary, d, which, audit):
    require(digest(binary) == read(V / "v79/summary.json")["compiler"], "compiler")
    require(
        digest(Path(shutil.which("NuSMV"))) == read(V / "v76/summary.json")["solver"],
        "solver",
    )
    resource.setrlimit(resource.RLIMIT_AS, (20 << 30, 20 << 30))
    dest = d / ("memory-" + which)
    if not audit:
        dest.mkdir()
    keys = []
    for kind in ("artifact", "cache-main"):
        k = f"256-before_{which}-{kind}-1"
        old = d / "longest/deep" / k
        r = read(old / "record.json")
        require(digest(old / "verify.log") == r["check"], "old")
        log = (old / "verify.log").read_text(errors="replace")
        if "Minisat::OutOfMemoryException" in log or "Out of memory allocating" in log:
            keys.append(k)
    emit(dest / "keys.json", keys)

    def check(k):
        old = read(d / "longest/deep" / k / "record.json")
        model = d / "models" / k / "pair.smv"
        require(digest(model) == old["base"], "model")
        row = verify(binary, model, dest / k, "sat", 10800, audit, 272)
        require(read(dest / k / "record.json")["args"] == old["args"], "unchanged")
        require(row["answer"] in ("reach", "unknown"), "mismatch")
        return row

    print(keys, flush=True)
    with ThreadPoolExecutor(2) as pool:
        rows = dict(zip(keys, pool.map(check, keys), strict=True))
    emit(dest / "rows.json", rows)
    print(rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4:] == ["--audit"])
