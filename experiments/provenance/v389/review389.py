"""Check the fixed domain, all retained controls, and the anonymous translation deltas."""

from collections import Counter

from inputs389 import D, check, need, read, signature


def load(d, name):
    return read((d / (name + ".json")).read_bytes())


def main():
    prior = D.parent / "v385"
    old, new = load(D, "before"), load(D, "after")
    need(
        signature()
        == "59c1ceb37baba48836618e8263c28afcfbbdc7f0b65f33c161765f7a8837ef3b",
        "fixed cases",
    )
    need(
        old["bin"] == load(prior, "after")["bin"]
        and new["bin"]
        == "a4b6f285900ff81a58e305560a8481eae6e1f71639f539beaa72bcc123e7271c",
        "tools",
    )
    check(old, False)
    check(new, True)
    keep = {k: v for k, v in old["rows"].items() if "receipt" in v}
    need(
        len(keep) == 16 and all(new["rows"][k] == v for k, v in keep.items()),
        "retained evidence",
    )
    need(
        len({r["model"] for r in new["rows"].values() if "receipt" in r}) == 4,
        "distinct",
    )
    need(
        load(D, "totals")
        == {**load(prior, "totals"), "previous": old["bin"], "current": new["bin"]},
        "unchanged root totals",
    )
    a = load(prior, "coverage")
    b = load(D, "coverage")
    a["compiler"] = new["bin"]

    def rename(mapping):
        return {
            k.replace("unresolved input or step", "internal condition"): rename(v)
            if isinstance(v, dict)
            else v
            for k, v in mapping.items()
        }

    need(rename(a) == b, "coverage changes confined to one category")
    x, y = load(prior, "isolate"), load(D, "isolate")
    need(
        x["totals"] == y["totals"]
        and rename(x["first_diagnosis"]) == y["first_diagnosis"],
        "isolation",
    )
    for group in ("arguments", "definitions"):
        merged = {}
        for key, row in x[group].items():
            merged.setdefault(
                key.replace("unresolved input or step", "internal condition"), Counter()
            ).update(row)
        need(merged == y[group], "merge")
    print(
        "16 unchanged observations. Four distinct models. Fixed 1,000 and supplementary 7 checked."
    )


if __name__ == "__main__":
    main()
