"""Recreate transitions and all queries with a separate binary; do not require another long BDD run."""

import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

from scale import PIN, digest, grid, prepare, read, require


def main(binary, out):
    a = SimpleNamespace(binary=binary, out=out, audit=False)
    out.mkdir()
    grid.design(out / "source")
    require(digest(out / "source/plan.json") == PIN, "plan")
    plan = read(out / "source/plan.json")
    rows = read(Path(__file__).with_name("ml.json"))["rows"]
    total = 0
    for n in (1, 2, 4, 8, 16, 32):
        for group in (False, True):
            k = ("group" if group else "original") + f"-{n}"
            d = out / k
            terms, info = prepare(a, d, n, group, plan)
            require(
                all(info[x] == rows[k][x] for x in ("bytes", "sha", "dependencies")),
                "transition",
            )
            raw = (
                (d / "model.smv").read_text()
                + "\nDEFINE\n"
                + "".join(f"  v16_{k} := {v};\n" for k, v in terms.items())
            )
            query = hashlib.sha256(raw.encode()).hexdigest()
            require(
                query == rows[k]["sat"]["model"] == rows[k]["backward"]["model"],
                "query",
            )
            total += 1
    print(digest(binary), total, "query models identical")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
