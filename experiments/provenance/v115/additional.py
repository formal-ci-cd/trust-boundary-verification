"""Separate follow-up. Never count the four in-process timeouts as completed."""

from long115 import require, read, emit, digest, check_solver
from longpr import bounded, valid_xml
from receipt77 import solve
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys


def run(d, method, audit):
    check_solver()
    src = d / "grid"
    require(
        digest(src / "rows.json")
        == "7212aacc6a2a0d3f04e8764cb329dca43f0578f07055127a6c301a50521c2012",
        "records",
    )
    rows = read(src / "rows.json")
    keys = [k for k, r in rows.items() if r["status"] == "timeout"]
    require(len(keys) == 4, "inputs")
    out = d / method
    if not audit:
        out.mkdir()

    def work(k):
        m = src / k / "pair.smv"
        j = m.with_suffix(".smv.map.json")
        require(
            digest(m) == rows[k]["model"] and digest(j) == rows[k]["mapping"], "archive"
        )
        if method == "coi":
            q = dict(
                initial="TRUE",
                origin="pr_placement_context",
                saved="pr_member_available",
                placed="pr_placement",
                write="pr_placement_contents_write",
            )
            return solve(out / k, m, q, "backward", 585, audit)
        if not audit:
            (out / k).mkdir()
        doc = read(j)
        r = bounded(m, doc, out / k, audit)
        if r["answer"] == "reach":
            r["pr"] = valid_xml(out / k, doc, "pr_placement")
            r["write"] = valid_xml(out / k, doc, "pr_placement_contents_write")
        return r

    with ThreadPoolExecutor(4) as pool:
        got = dict(zip(keys, pool.map(work, keys), strict=True))
    emit(out / "rows.json", got)
    print([(k, v["answer"], v.get("pr"), v.get("write")) for k, v in got.items()])


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], sys.argv[3:] == ["--audit"])
