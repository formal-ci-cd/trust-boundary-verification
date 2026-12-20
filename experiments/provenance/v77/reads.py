"""Neutral shared-file observation under the per-output abstraction, never a claim of L2."""

import sys
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from receipt77 import read, require, digest, check_solver, solve, emit
from supplement import paths


def terms(m):
    out = {
        "initial": "TRUE",
        "choice": "received_opaque_shared_read",
        "decline": "received_opaque_shared_not_read",
    }
    if m["received_reads"]["explicit"]:
        out["explicit"] = "received_explicit_shared_read"
    return out


def main(d, mode, audit):
    check_solver()
    site = read(d / "sites.json")
    require(
        len(site) == 114 and all(r["status"] == "ok" for r in site.values()), "expanded"
    )
    prior = read(d / "read-sat.json") if mode != "sat" else {}

    def run(k):
        r = site[k]
        model = d / "sites" / k / "out.smv"
        mapping = model.with_name("out.smv.map.json")
        require(
            digest(model) == r["model"] and digest(mapping) == r["mapping"], "expanded"
        )
        q = terms(read(mapping))
        dest = d / ("read-" + mode) / k
        if mode == "short":
            missing = {
                t: v
                for t, v in q.items()
                if t != "initial" and prior[k]["answer"][t] == "unknown"
            }
            return paths(model, dest, missing, "short", audit)
        return solve(dest, model, q, mode, 40, audit)

    keys = sorted(
        (k for k in site if not prior or "unknown" in prior[k]["answer"].values()),
        key=lambda k: -(d / "sites" / k / "out.smv").stat().st_size,
    )
    print(mode, len(keys), flush=True)
    with ThreadPoolExecutor(16) as pool:
        rows = dict(zip(keys, pool.map(run, keys), strict=True))
    emit(d / ("read-" + mode + ".json"), rows)
    if mode != "short":
        print(
            Counter(
                (r["answer"]["choice"], r["answer"]["decline"]) for r in rows.values()
            )
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], sys.argv[3:] == ["--audit"])
