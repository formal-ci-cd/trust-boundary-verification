"""Complete the second row of the v276 factorial, leaving both old runs untouched."""

import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v276"))
from run276 import PIN, design, dump, frozen, prepare, read, require, sha, solve

CAP = 21600


def main(d, b, end, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    panel = design()
    require(sha(frozen(panel)) == PIN, "registry")
    if pilot:
        panel = {k: r for k, r in panel.items() if r["args"][0] <= 4}

    def stamp():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    meta = stamp()
    if not audit:
        d.mkdir()
    rows = {}

    def call(k, mode, flags, props):
        r = solve(
            d / k,
            mode,
            ["-df", *flags],
            props,
            min(end, int(time.time()) + CAP + 60),
            audit,
        )
        require(0 <= r["limit"] <= CAP, (k, mode))
        return r

    todo = {}
    for k, r in sorted(panel.items(), reverse=True):
        info, props, flags = prepare(d / k, b, r, audit)
        rows[k] = info
        todo[(k, "dynamic")] = (["-dynamic"], props)
        todo[(k, "grouped")] = (flags, props)
    with ThreadPoolExecutor(24) as pool:
        futures = {pool.submit(call, k, m, *v): (k, m) for (k, m), v in todo.items()}
        for job in as_completed(futures):
            k, m = futures[job]
            r = rows[k][m] = job.result()
            if not audit:
                print(k, m, r.get("unknown", "ok"), r.get("elapsed_ms"), flush=True)
    require(meta == stamp(), "tools")
    out = {"meta": meta, "pin": PIN, "rows": rows}
    path = d / "results.json"
    if not audit:
        dump(path, out)
    require(read(path.read_bytes()) == out, "results")
    unknown = [(k, m) for k, m in todo if "unknown" in rows[k][m]]
    changed = [
        (k, m)
        for k, m in todo
        if (k, m) not in unknown and rows[k][m]["answers"] != panel[k]["expected"]
    ]
    print(len(todo), "unknown", unknown, "different", changed, flush=True)
    if pilot:
        require(not changed and not unknown, "pilot")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
