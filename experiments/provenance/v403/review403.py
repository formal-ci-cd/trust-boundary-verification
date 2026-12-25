"""Compare Artifact positions, root coverage and the separate supplemental cohort."""

from call403 import D, check, need, read, signature


def load(p, n):
    return read((p / (n + ".json")).read_bytes())


def structure(d, prev, sha):
    old, new = load(prev, "totals"), load(d, "totals")
    x, y = old["details"], new["details"]
    need(
        new["previous"] == old["current"]
        and new["current"] == sha
        and new["solver"] == old["solver"],
        "builds",
    )
    need(
        new["total"]["translation"]
        == old["total"]["translation"]
        == {"flat": 971, "rejected": 29},
        "total",
    )
    need(
        y["before-artifact"] == x["after-artifact"]
        and y["before-roles"] == x["after-roles"],
        "previous",
    )
    need(y["sites-cache"] == x["sites-cache"], "cache")
    need(
        y["after-artifact"]["total"] == 272
        and sum(y["sites-artifact"].values()) == 825,
        "cohort",
    )
    need(
        load(d, "coverage") == {**load(prev, "coverage"), "compiler": sha}
        and load(d, "isolate") == load(prev, "isolate"),
        "additional definitions",
    )
    return new


def main():
    a, b = load(D, "before"), load(D, "after")
    need(
        a["bin"] == "9ced2f7a1c6b86d36dfdf226d0d4c7184208c287797d3787fdfffeeefcfbcc5f"
        and b["bin"]
        == "9f2d7a7b3347b917967fa0778cd6afac346671f38f781c1c5a8580c4c443df14",
        "compiler",
    )
    need(
        signature()
        == "16df52c7a2f6b96f6c8a3ff378dfbea121531f4756efcd66299688a23bc9d70f",
        "identity",
    )
    check(a, False)
    check(b, True)
    need(
        all(b["rows"][k] == r for k, r in a["rows"].items() if "model" in r),
        "retained controls",
    )
    r = structure(D, D.parent / "v395", b["bin"])
    t = r["details"]
    need(
        r["delta"] == {"changed_arm": 1}
        and t["arm-composite"]
        == {"flat-flat": 18, "rejected-flat": 1, "rejected-rejected": 61},
        "composites",
    )
    need(
        t["change"]
        == {
            "complete-complete": 219,
            "missing-complete": 1,
            "missing-missing": 29,
            "partial-partial": 6,
            "rejected-rejected": 17,
        },
        "roots",
    )
    need(
        t["sites-artifact"]
        == {
            "all-all": 673,
            "missing-all": 1,
            "missing-missing": 68,
            "rejected-rejected": 83,
        },
        "positions",
    )
    need(
        t["after-roles"]["save/complete"] == 137
        and t["after-artifact"]["complete"] == 220,
        "new",
    )
    print("1 additional complete root, 1 additional covered site")


if __name__ == "__main__":
    main()
