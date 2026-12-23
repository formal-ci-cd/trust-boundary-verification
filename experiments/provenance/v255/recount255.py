"""Keep the blocked and permitted origins distinct in the size measurements."""

import sys
from pathlib import Path

from check255 import PIN, PROPS, encode, require, sha, table
from recount250 import read, summarize

P = Path(__file__).parent


def recount(p):
    ref = table()
    require(
        sha(encode(ref)) == PIN == read((p / "meta.json").read_bytes())["design"],
        "design",
    )
    rows = read((p / "results.json").read_bytes())
    for k, r in rows.items():
        b, c = [r["models"][s] for s in ["b", "c"]]
        require(
            b["model"] != c["model"]
            and b["core"] == c["core"]
            and b["variables"] == c["variables"],
            k,
        )
    summarize(rows, ref, PROPS, 4350)
    for flag in (True, False):
        times = [
            c["elapsed_ms"] / 1000
            for k, r in rows.items()
            if (c := r["checks"]["b_report"])["answer"] is flag
        ]
        print("B", flag, "n", len(times), "max", max(times, default=None))


if __name__ == "__main__":
    recount(Path(sys.argv[1]) if len(sys.argv) > 1 else P)
