"""Reconcile the measured yes/no table and previous structurally fixed cohorts."""

from guards393 import D, check, need, read, signature


def load(p, n):
    return read((p / (n + ".json")).read_bytes())


def verify(old, dest, token):
    before = load(old, "after")
    after = load(dest, "after")
    need(
        signature()
        == "a9f7a380f86f426e6d3a461c68047581c0ed1f219a5656374ef62f59cdd68a97",
        "controls",
    )
    need(after["bin"] == token, "build")
    check(after, True)
    if dest == D:
        first = load(dest, "before")
        need(first["bin"] == before["bin"], "before")
        check(first, False)
        need(
            sum(v == after["rows"][k] for k, v in first["rows"].items()) == 60,
            "retained",
        )
    else:
        need(before["rows"] == after["rows"], "retained controls")
    need(len({v["model"] for v in after["rows"].values()}) == 3, "distinct models")
    need(
        load(dest, "totals")
        == {**load(old, "totals"), "current": token, "previous": before["bin"]},
        "fixed corpus",
    )
    need(
        load(dest, "coverage") == {**load(old, "coverage"), "compiler": token}
        and load(dest, "isolate") == load(old, "isolate"),
        "additional definitions",
    )
    print("3 distinct models, stable structural cohorts")


if __name__ == "__main__":
    verify(
        D.parent / "v392",
        D,
        "db65f48570358d31e2e209482f261efaae134e77d5f31c85c1729964f00b0b7e",
    )
