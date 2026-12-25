"""Retention of the previously checked guard table and structural cohorts."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v393"))
from guards393 import check as guards
from numbers395 import D, check, need, read, signature


def load(p, n):
    return read((p / (n + ".json")).read_bytes())


def main():
    old = D.parent / "v393"
    a, b = load(D, "before"), load(D, "after")
    need(
        signature()
        == "6580eeffc80fe6ae5d01df1ade365605cf62b7df3d739085e3def28ccaeeb32d",
        "cases",
    )
    need(
        a["bin"] == load(old, "after")["bin"]
        and b["bin"]
        == "9371903528f826e1c6716c0232293517b436dad229d25ebe4e0a2c07d8ef3048",
        "binary",
    )
    check(a, False)
    check(b, True)
    need(
        all(a["rows"][k] == v for k, v in b["rows"].items() if "receipt" in v),
        "changed common case",
    )
    replay = load(D, "regression")
    guards(replay, True)
    need(replay == {**load(old, "after"), "bin": b["bin"]}, "guard difference")
    need(
        load(D, "totals")
        == {**load(old, "totals"), "current": b["bin"], "previous": a["bin"]},
        "fixed corpus",
    )
    need(
        load(D, "coverage") == {**load(old, "coverage"), "compiler": b["bin"]}
        and load(D, "isolate") == load(old, "isolate"),
        "supplementary",
    )
    print("Common rows, 240 previous controls and both structural cohorts unchanged.")


if __name__ == "__main__":
    main()
