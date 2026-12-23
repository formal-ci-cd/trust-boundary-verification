"""Keep the receiver's final status in the second continuation of each CTL test."""

from collections import Counter
from pathlib import Path

from reasons245 import MODES, PIN, V, design, encode, predictions, read, require, sha

P = Path(__file__).parent


def recount(current=None):
    table = design()
    require(sha(encode(table)) == PIN, "inputs")
    strict = read((V / "v234/results.json").read_bytes())["rows"]
    if current is None:
        current = read((P / "results.json").read_bytes())
    meta = read((V / "v237/meta.json").read_bytes())
    require(current["tools"] == {t: meta[t] for t in ("binary", "solver")}, "tools")
    rows = current["rows"]
    require(table.keys() == rows.keys() == strict.keys(), "inventory")
    summary = {mode: Counter() for mode in MODES}
    diff = {mode: [] for mode in MODES}
    for k, modes in rows.items():
        require(modes.keys() == MODES.keys(), k)
        require(
            modes["strict"]["model"] == modes["cancel"]["model"]
            and modes["both"]["model"] == modes["optional"]["model"],
            "constrain inputs only",
        )
        for name, r in modes.items():
            require("unknown" not in r and "answers" in r, "ambiguous")
            a = r["answers"]
            require(all(type(x) is bool for x in a.values()), "truth values")
            require(a == predictions(table[k], *MODES[name]) and len(a) == 19, k)
            for at in ["saved", "sent"]:
                require(
                    a[at + "_branch"]
                    == any(a[at + "_" + s] for s in ["cancelled", "failed", "skipped"]),
                    "partition",
                )
            require(a["saved_skipped"] == strict[k]["observed"]["branch"], "identity")
            summary[name].update(a)
            if k.endswith("-early"):
                other = rows[k.removesuffix("-early") + "-late"][name]["answers"]
                if a["saved_skipped"] != other["saved_skipped"]:
                    diff[name].append(k)
    require(all(group == diff["strict"] for group in diff.values()), "same treatments")
    return summary, diff["strict"]


if __name__ == "__main__":
    summary, flips = recount()
    for name, c in summary.items():
        print(
            name,
            {
                t: c[t]
                for t in (
                    "p",
                    "saved_branch",
                    "saved_skipped",
                    "saved_cancelled",
                    "saved_failed",
                    "sent_branch",
                    "sent_skipped",
                )
            },
        )
    print("changes", len(flips))
