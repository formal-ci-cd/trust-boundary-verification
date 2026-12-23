"""Verify joint-path controls and every replacement witness index."""

from pathlib import Path

from probe249 import PIN, count, data, encode, read, reference, registry, require, sha

P = Path(__file__).parent


def check(rows):
    ref = reference()
    design = registry()
    _, old = data()
    require(sha(encode(ref)) == PIN and rows.keys() == ref.keys(), "inputs")
    hits = 0
    for k, r in rows.items():
        require(old[k][0] == r["model"] and r["answers"] == ref[k], k)
        require(
            set(r["traces"]) == {str(i) for i, v in enumerate(ref[k]) if v["replaced"]},
            "coverage",
        )
        for i, trace in r["traces"].items():
            idx = int(i)
            rule = design[k]["routes"][idx][0]
            first, c, lost, start, hit, writer, owner = trace
            require(0 < first <= c < lost <= start < hit, "order")
            require(
                rule["from_job"] not in [owner, writer]
                and writer in "abc"
                and owner in "abc",
                "other generation",
            )
            require(
                k[2 + "abc".index(writer)] in "34"
                and (start == lost) == (writer == owner),
                "overwrite",
            )
            hits += 1
    totals = count({k: r["answers"] for k, r in rows.items()})
    require(
        hits == totals["replaced"]
        and totals["different_paths"] + totals["later_replaced"]
        == totals["separate"] - totals["route"],
        "partition",
    )
    return totals


if __name__ == "__main__":
    print(check(read((P / "results.json").read_bytes())))
