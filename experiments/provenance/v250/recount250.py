"""Account for both completed and censored single-property measurements."""

import sys
from pathlib import Path
from statistics import median

from scale import PIN, PROPS, build, design, encode, read, require, sha

P = Path(__file__).parent


def summarize(rows, ref, questions, cap):
    require(ref.keys() == rows.keys(), "registry")
    for k, r in rows.items():
        require(r["checks"].keys() == questions.keys(), k)
        for t, c in r["checks"].items():
            require(
                0 < c["limit"] <= cap and c["elapsed_ms"] >= 0 and c["rss_bytes"] > 0,
                (k, t),
            )
            if c["answer"] is None:
                require(
                    c["status"]
                    in ("timeout", "outer-timeout", "unknown", "verification-failed")
                    or c["exit"] != 0,
                    (k, t),
                )
            else:
                require(
                    c["answer"] is ref[k]["expected"][t]
                    and c["status"] == "completed-with-unknown-coverage"
                    and c["exit"] == 0
                    and not c["timeout"],
                    (k, t),
                )
                require(c["elapsed_ms"] + 2 >= 1000 * (c["query"] + c["domain"]), k)
    for t in questions:
        q = [r["checks"][t] for r in rows.values()]
        completed = [c for c in q if c["answer"] is not None]
        times = [c["elapsed_ms"] / 1000 for c in completed]
        print(
            t,
            "yes",
            sum(c["answer"] for c in completed),
            "no",
            len(completed) - sum(c["answer"] for c in completed),
            "unknown",
            len(q) - len(completed),
            "median_s",
            round(median(times), 2) if times else None,
            "max_s",
            max(times, default=None),
            "max_rss_mib",
            round(max(c["rss_bytes"] for c in q) / 2**20, 2),
        )
    for k, r in rows.items():
        if k.startswith("30-"):
            print(
                k,
                {
                    n: round(v["elapsed_ms"] / 1000, 2)
                    if v["answer"] is not None
                    else None
                    for n, v in r["checks"].items()
                },
            )


def rebuild(original, output, b):
    old = read((original / "results.json").read_bytes())
    require(old == read((P / "results.json").read_bytes()), "old")
    output.mkdir()
    for k, r in design().items():
        base, _ = build(output / k, b.resolve(), r, False)
        require(
            base["model"] == old[k]["model"]
            and base["variables"] == old[k]["variables"],
            k,
        )
        prev = (original / k / "pair.smv.map.json").read_bytes()
        require(sha(prev) == old[k]["map"], k)
        new = read((output / k / "pair.smv.map.json").read_bytes())
        require(len(new.pop("denied_route_binding")) == 64 and new == read(prev), k)
    print(sha(b.read_bytes()), len(old), "models identical, binding field only")


if __name__ == "__main__":
    ref = design()
    require(
        PIN == sha(encode(ref)) == read((P / "meta.json").read_bytes())["design"],
        "design",
    )
    summarize(read((P / "results.json").read_bytes()), ref, PROPS, 5700)
    if len(sys.argv) > 1:
        rebuild(*map(Path, sys.argv[1:]))
