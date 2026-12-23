"""Do not turn an absent state count or an expired check into an unreachable answer."""

from collections import Counter
from pathlib import Path

from variants import FLAGS, LIMIT, design, read, require


def recount():
    records = read(Path(__file__).with_name("results.json").read_bytes())
    keys = {k for k in design() if k.startswith("14-")}
    require(records.keys() == {k + "-" + m for k in keys for m in FLAGS}, "keys")
    total = Counter()
    for k in keys:
        seen = set()
        for mode, flags in FLAGS.items():
            r = records[k + "-" + mode]
            require(
                set(r["command"])
                == {"NuSMV", "-dynamic", "-dcx", "decision.smv", *flags}
                and r["limit"] == LIMIT,
                "flags",
            )
            if mode != "count":
                seen.add(r["model"])
            total[r["status"]] += 1
            if r["status"] == "ok":
                require(
                    mode != "count"
                    and r["exit"] == 0
                    and not r["timeout"]
                    and r["answer"]
                    == r["expected"]
                    == design()[k]["expected"]["branch"],
                    "decision",
                )
            elif r["status"] == "reported":
                require(
                    mode == "count" and r["answer"] is None and len(r["summary"]) == 2,
                    "count",
                )
            else:
                require(r["timeout"] and r["answer"] is None, "timeout")
        require(len(seen) == 1, "model")
    return dict(total)


if __name__ == "__main__":
    print(recount())
