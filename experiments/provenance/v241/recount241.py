"""Check the same model digests, count predictions, order flags and incomplete attempts."""

from collections import Counter
from pathlib import Path

from again241 import LIMIT, V, compare, read, require


def recount():
    data = read(Path(__file__).with_name("results.json").read_bytes())
    prev = read((V / "v238/results.json").read_bytes())
    earlier = read((V / "v236/results.json").read_bytes())
    require(data["solver"] == prev["tools"]["solver"], "solver")
    rows = data["rows"]
    require(
        rows.keys()
        == {
            f"14-{kind}-{t}"
            for kind in ["wide", "chain", "pairs"]
            for t in ["early", "late"]
        },
        "inventory",
    )
    counts = Counter()
    for k, r in rows.items():
        _, kind, t = k.split("-")
        expected = (45900 if t == "early" else 13500) * {
            "wide": 4**11,
            "pairs": 7**5 * 4,
            "chain": 34,
        }[kind] + 1620
        require(
            r["expect"] == expected
            and r["model"]
            == (
                prev["rows"][k]["probe"]
                if kind == "pairs"
                else earlier[k + "-count"]["model"]
            ),
            "model",
        )
        require(
            r["results"].keys()
            == (
                {"grouped", "dynamic", "default"}
                if kind == "pairs"
                else {"grouped", "dynamic"}
            ),
            "modes",
        )
        for tag, v in r["results"].items():
            require(
                ("-i" in v["command"]) == (tag != "default")
                and ("-dynamic" in v["command"]) == (tag != "grouped")
                and v["limit"] == LIMIT,
                "switches",
            )
            if v["display"] is None:
                require(
                    v["timeout"] and v["exit"] != 0 and "matched" not in v, "unknown"
                )
                counts[tag + "_timeout"] += 1
            else:
                require(
                    not v["timeout"]
                    and v["exit"] == 0
                    and compare(v["display"], expected)
                    and v["matched"]
                    and v["diameter"] == 46,
                    k,
                )
                counts[tag + "_matched"] += 1
    return dict(counts)


if __name__ == "__main__":
    print(recount())
