"""One process per input/treatment. Hold every non-parameter command byte fixed."""

import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v420"))
from tuning420 import (
    BASE,
    CONF,
    SIZES,
    dump,
    one,
    panel,
    read,
    require,
    script,
    sha,
    source,
    validate,
)


def control():
    bodies = {script(tag)[1].split(b"\n", 2)[2] for tag in CONF}
    require(len(bodies) == 1, "commands")
    return sha(bodies.pop())


def check(doc):
    require(doc["common"] == control() and 0 <= doc["span_ms"] < 30000, "control")
    validate(doc, "large", CONF)
    for k, r in doc["rows"].items():
        require(r["cmd"] == ["NuSMV", "-dcx", "-mono", "-i", "byjob.ord", "-int"], k)
        if "answers" in r:
            require(
                len(r["answers"]) == 29 and r["stats"]["Number of cache look-ups"] > 0,
                k,
            )


def main(root, refs, models, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    solver = sha(Path(shutil.which("NuSMV")).read_bytes())
    require(solver == source()["tools"][1], "solver")
    if not audit:
        root.mkdir()
    config = control()
    cases = panel("large", CONF)
    limit = SIZES["large"][1]

    def work(name):
        t = time.monotonic()
        return t, one(root / name, refs, models, *cases[name], limit, audit)

    starts = []
    rows = {}
    with ThreadPoolExecutor(16) as pool:
        tasks = {pool.submit(work, k): k for k in cases}
        for task in as_completed(tasks):
            name = tasks[task]
            started, record = task.result()
            starts.append(started)
            rows[name] = record
            print(name, record.get("unknown", "ok"), record["elapsed_ms"], flush=True)
    doc = {
        "source": BASE,
        "solver": solver,
        "limit": limit,
        "rows": rows,
        "common": config,
    }
    p = root / "results.json"
    if not audit:
        dump(p, {**doc, "span_ms": round((max(starts) - min(starts)) * 1000, 3)})
    saved = read(p.read_bytes())
    require({k: saved[k] for k in doc} == doc, "replay")
    check(saved)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(*map(Path, sys.argv[1:4]), "--audit" in sys.argv)
    else:
        check(read((D / "results.json").read_bytes()))
