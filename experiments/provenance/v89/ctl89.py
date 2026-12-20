"""Check both principal symbols in the original full model without COI."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import sys, argparse
from sibling import V, design, require, read, emit, digest, check_solver

sys.path.insert(0, str(V / "v85"))
from single85 import ask


def main(a):
    b = a.binary.resolve()
    d = a.root
    check_solver()
    require(digest(b) == read(V / "v85/summary.json")["binary"], "binary")
    rows = read(d / "grid/rows.json")
    summary = read(d / "summary.json")
    items = dict(design())
    require(
        digest(d / "grid/rows.json") == summary["table"]
        and items.keys() == rows.keys(),
        "archive",
    )
    output = d / "full"
    if not a.audit:
        output.mkdir()

    def check(k):
        m = d / "grid" / k / "pair.smv"
        j = m.with_suffix(".smv.map.json")
        r = rows[k]
        require(digest(m) == r["model"] and digest(j) == r["mapping"], "identity")
        t = read(j)["run_pair"]["selected"]
        ans = ask(b, m, output / k, "ctl", t, a.audit)
        require(
            ans["target"] == r["answers"]["target"]
            and ans["aggregate"] == r["answers"]["sibling"],
            "agreement",
        )
        return ans

    with ThreadPoolExecutor(10) as pool:
        got = dict(zip(rows, pool.map(check, rows), strict=True))
    emit(output / "rows.json", got)
    counts = Counter(v["target"] + "/" + v["aggregate"] for v in got.values())
    emit(
        d / "extra.json",
        dict(
            binary=digest(b),
            archive=summary["table"],
            rows=digest(output / "rows.json"),
            target_aggregate=counts,
        ),
    )
    print(counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
