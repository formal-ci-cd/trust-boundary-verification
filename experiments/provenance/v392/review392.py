"""Reconcile row-sensitive synthetic controls with the previous structural aggregates."""

from matrix392 import D, check, need, read, signature


def load(d, n):
    return read((d / (n + ".json")).read_bytes())


def review():
    old = D.parent / "v389"
    a, b = load(D, "before"), load(D, "after")
    need(
        a["bin"] == load(old, "after")["bin"]
        and b["bin"]
        == "d231ee40716e7f2810d18d7ca67b8584f41e47d6d9396ea73b546a7307b82c15",
        "compiler",
    )
    need(
        signature()
        == "13f3cc1d87469733435cc7b59bc89603d7312c0558ec8f31d3b9e4746b00a7be",
        "fixtures",
    )
    check(a, False)
    check(b, True)
    good = {k: r for k, r in a["rows"].items() if "model" in r}
    need(
        len(good) == 12 and all(b["rows"][k] == r for k, r in good.items()),
        "direct controls",
    )
    need(
        len({r["model"] for r in b["rows"].values() if "model" in r}) == 4,
        "model groups",
    )
    need(
        load(D, "totals")
        == {**load(old, "totals"), "current": b["bin"], "previous": a["bin"]},
        "totals",
    )

    def revise(x):
        if isinstance(x, dict):
            return {
                k.replace("caller restriction", "matrix").replace(
                    "input value", "unresolved input or step"
                ): revise(v)
                for k, v in x.items()
            }
        return x

    need(
        load(D, "coverage") == {**revise(load(old, "coverage")), "compiler": b["bin"]},
        "coverage",
    )
    need(load(D, "isolate") == revise(load(old, "isolate")), "isolation")
    print(
        "12 direct records kept; four distinct models; unchanged 1,000 and reclassified 7"
    )


if __name__ == "__main__":
    review()
