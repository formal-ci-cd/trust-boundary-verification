"""Retain positive schedule witnesses for the selected marker only."""

import sys
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from receipt77 import check_solver, require, read, digest, emit
from supplement import paths


def main(d, audit):
    check_solver()
    rows = read(d / "members.json")

    def run(k):
        r = rows[k]
        if r["status"] != "ok":
            return dict(status="rejected")
        folder = d / "members" / k
        model = folder / "out.smv"
        query = read(folder / "sat/row.json")["terms"]
        require(digest(model) == r["model"], "marker")
        need = {
            q: v
            for q, v in query.items()
            if q != "initial" and r["answer"][q] == "unknown"
        }
        info = paths(model, d / "marked" / k, need, "marker", audit) if need else []
        ans = r["answer"].copy()
        for hit in info:
            for q, depth in hit["depths"].items():
                if depth is not None:
                    ans[q] = "reach"
                    ans["initial"] = "reach"
        return dict(status="ok", answer=ans, evidence=info)

    with ThreadPoolExecutor(10) as pool:
        out = dict(zip(rows, pool.map(run, rows), strict=True))
    emit(d / "marked.json", out)
    print(
        Counter(
            tuple(
                v.get("answer", {}).get(q, "rejected")
                for q in ("member", "choice", "decline")
            )
            for v in out.values()
        )
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:] == ["--audit"])
