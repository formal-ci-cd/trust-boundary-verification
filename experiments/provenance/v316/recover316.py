"""Start only unlaunched jobs in a separate directory; never replace a running log."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from scale316 import (
    CAP,
    MODES,
    PIN,
    dump,
    frozen,
    prepare,
    read,
    registry,
    require,
    sha,
    solve,
)

# All eleven lacked both the start log and completion record at the cutoff.
EXTRA = {
    ("40-chain-K", "single"),
    ("40-chain-R", "single"),
    ("40-chain-R", "grouped"),
} | {
    ("48-" + shape + "-" + kind, mode)
    for shape in ("chain", "wide")
    for kind in ("K", "R")
    for mode in MODES
}


def main(old, d, b, audit, all_rows):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    reg = registry()
    require(
        sha(frozen(reg)) == PIN
        and len(EXTRA) == 11
        and not (old / "results.json").exists(),
        "registration",
    )

    def stamp():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    tools = stamp()
    require(
        tools
        == [
            "2835fe0fde99ebcdc5dc2914b5829164c12be2fed383c47a1534a2490f8c8279",
            "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
        ],
        "executables",
    )
    missing = {
        (k, m) for k in reg for m in MODES if not (old / k / (m + ".log")).exists()
    }
    require(
        missing == EXTRA
        and all(not (old / k / (m + ".json")).exists() for k, m in EXTRA),
        "changed inventory",
    )
    previous = {k: prepare(old / k, b, r, True) for k, r in reg.items()}
    if not audit:
        d.mkdir()
    more = {k: prepare(d / k, b, reg[k], audit) for k in sorted({k for k, _ in EXTRA})}
    for k, rec in more.items():
        require(
            {**rec, "build_ms": previous[k]["build_ms"]} == previous[k], "changed probe"
        )
    with ThreadPoolExecutor(11) as pool:
        jobs = {
            pool.submit(solve, d / k, more[k], m, b, audit, CAP): (k, m)
            for k, m in sorted(EXTRA)
        }
        for j in as_completed(jobs):
            k, m = jobs[j]
            more[k][m] = j.result()
            print(
                k, m, more[k][m].get("reachable", more[k][m].get("unknown")), flush=True
            )
    require(tools == stamp(), "tool change")
    p = d / "supplement.json"
    if not audit:
        dump(p, more)
    require(read(p.read_bytes()) == more, "supplement")
    if all_rows:
        for k, v in previous.items():
            for m in MODES:
                if (k, m) in EXTRA:
                    v[m] = more[k][m]
                else:
                    v[m] = solve(old / k, v, m, b, True, CAP)
        full = {
            "pin": PIN,
            "tools": tools,
            "rows": previous,
            "cap": CAP,
            "supplement": [list(pair) for pair in sorted(EXTRA)],
        }
        p = d / "combined.json"
        if not p.exists():
            dump(p, full)
        require(read(p.read_bytes()) == full, "combined")
        wrong = [
            (k, m)
            for k, v in previous.items()
            for m in MODES
            if "reachable" in v[m] and v[m]["reachable"] != reg[k]["expected"]
        ]
        require(not wrong, wrong)


if __name__ == "__main__":
    main(
        *(Path(v).resolve() for v in sys.argv[1:4]),
        "--audit" in sys.argv,
        "--combined" in sys.argv,
    )
