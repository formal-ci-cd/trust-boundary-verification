"""Check individual reachability and compare sets of observed completion words."""

from collections import Counter
from pathlib import Path

from projection import PIN, V, design, encode, files, interpretation, read, require, sha

P = Path(__file__).parent


def recount():
    d = design()
    records = read((P / "results.json").read_bytes())["rows"]
    require(d.keys() == records.keys() and sha(encode(d)) == PIN, "design")
    groups = Counter()
    for k, r in records.items():
        case = d[k]
        require("unconfirmed" not in r and len(r["values"]) == 28, "probe set")
        a = interpretation(r["values"])
        require(a == case["predicted"] == r["observed"], k)
        if k.startswith("NC-1-success-1-"):
            folder = V.parents[1] / "examples/receipt-timing"
            for name, blob in files(case["args"], case["late"]).items():
                if name == "source.yml":
                    name = "after.yml" if case["late"] else "parallel.yml"
                require((folder / name).read_bytes() == blob, "demo identity")
        if case["late"]:
            continue
        b = records[k.removesuffix("early") + "late"]["observed"]
        require(
            all(a[t] == b[t] for t in ("yes", "no", "write", "later")),
            "terminal comparison",
        )
        groups["pairs"] += 1
        groups["both_words"] += a["yes"] and a["no"]
        groups["only_restore"] += not a["no"]
        groups["only_skip"] += not a["yes"]
        groups["fork_lost"] += a["branch"] and not b["branch"]
        groups["fork_gained"] += b["branch"] and not a["branch"]
    return dict(groups)


if __name__ == "__main__":
    print(recount())
