"""A separate observational control, never replace the primary trial."""

import sys
from pathlib import Path
from design import sha, store
from check import PIN, require, read


def freeze(src, d):
    require(sha(src / "plan.json") == PIN, "original")
    d.mkdir()
    rows = {}
    for key, r in read(src / "plan.json").items():
        if r["family"] != "full" or not r["spec"]["indirect"]:
            continue
        f = src / (key + ".yml")
        require(sha(f) == r["sha"], "source")
        path = "store/" + r["x"] if r["spec"]["cache"] else "result"
        t = d / f.name
        with t.open("xb") as out:
            out.write(
                f.read_bytes()
                + f"      - run: cat {path}/item.txt\n        if: false\n".encode()
            )
        rows[key] = dict(r, sha=sha(t))
    store(d / "plan.json", rows)
    print(len(rows), sha(d / "plan.json"))


if __name__ == "__main__":
    freeze(Path(sys.argv[1]), Path(sys.argv[2]))
