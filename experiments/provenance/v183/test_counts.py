"""Check that artificial damage to an in-memory copy never appears as agreement."""

import sys
from copy import deepcopy
from pathlib import Path

from collect import compare, read, require


def main(d):
    a = read(d / "mac.json")
    b = read(d / "linux.json")
    expected = compare(a, b)
    for change in (
        "omit",
        "omit hash",
        "omit a query",
        "model",
        "answer",
        "unknown",
        "state",
    ):
        x = deepcopy(b)
        group = x["groups"]["165"]
        key = next(iter(group))
        row = group[key]
        if change == "omit":
            del group[key]
        if change == "omit hash":
            del row["pair.smv"]
        if change == "omit a query":
            del row["answers"][next(iter(row["answers"]))]
        if change == "model":
            row["query.smv"] = "changed"
        if change == "answer":
            name = next(iter(row["answers"]))
            row["answers"][name] = not row["answers"][name]
        if change == "unknown":
            group[key] = {"unknown": "test"}
        if change == "state":
            x["branches"][next(iter(x["branches"]))]["hash"] = "different"
        try:
            actual = compare(a, x)
        except ValueError:
            continue
        require(actual != expected, change)
    print("7 count checks passed")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
