"""Validate the archived synthetic measurement and repeat the independent checks."""

import sys
from pathlib import Path

from control335 import TOOLS, digest, files, read
from finite335 import need, sweep
from witness335 import witnesses

P = Path(__file__).parent


def fixed():
    raw = (P / "controls.json").read_bytes()
    need(
        digest(raw)
        == "0efc60e9da7be21719cf449a26a64a3506b561f2ead1d7b54fc81a62a5a488d6",
        "record",
    )
    record = read(raw)
    rows = record["rows"]
    need(
        record["tools"] == TOOLS
        and set(rows) == {"failure-0", "failure-1", "success-1"},
        "panel",
    )
    for name, row in rows.items():
        gate, flag = name.split("-")
        document = files(gate, flag == "1")
        need(row["exact"] == {k: digest(v) for k, v in document.items()}, name)
        need(row["supplied_config"] == digest(files(gate, True)["settings.json"]), name)
        a, b = (row[k]["bits"] for k in ("full", "reduced"))
        need(
            len(a) == 29
            and set(a) == set(b)
            and all(type(x) is bool for x in [*a.values(), *b.values()]),
            name,
        )
        diff = {k for k in a if a[k] != b[k]}
        need(diff == set(row["changed"]), name)
        need(len(diff) == (8 if flag == "0" else 0) and all(a[k] for k in diff), name)
        key = "no_denied_artifact_restored"
        need(
            a[key] == (gate == "success" or flag == "0")
            and b[key] == (gate == "success"),
            name,
        )
        print(name, "delivery", a[key], b[key], "changed", len(diff))
    if len(sys.argv) > 1:
        need(raw == Path(sys.argv[1]).read_bytes(), "replay")


if __name__ == "__main__":
    fixed()
    measured = {"sweep": sweep(), "counterexamples": witnesses()}
    need(read((P / "finite.json").read_bytes()) == measured, "finite controls")
    print(measured["sweep"]["totals"], sorted(measured["counterexamples"]))
