"""Check both exploratory structural arms and optionally compare the final executable's local replays."""

import sys
from pathlib import Path

from assumed549 import D, V, check, pairs


def audit():
    doc = pairs.read(D / "sensitivity.json")
    a = pairs.read(V / "v541/results.json")
    b = pairs.read(V / "v548/results.json")
    check(
        doc["compiler"] == b["compiler"]
        and doc["inputs"] == pairs.read(V / "v541/lock.json")["ordered_digest"],
        "identity",
    )
    for name, previous, den, expected in [
        ("development", a["supplemented"], 100, 80),
        ("evaluation", b["support_effect"], 302, 213),
    ]:
        r = doc[name]
        check(
            r["before"] == previous["after"]
            and sum(r["matrix"].values()) == r["count"] == den,
            "denominator",
        )
        for i, version in enumerate(["before", "after"]):
            groups = {}
            for move, n in r["matrix"].items():
                key = move.split("/")[i]
                groups[key] = groups.get(key, 0) + n
            check(
                groups == r[version]["groups"]
                and r[version]["both"] == groups["both"]
                and r[version]["flat"]
                == sum(
                    groups.get(k, 0) for k in ("both", "save", "receive", "neither")
                ),
                "arm",
            )
        check(
            r["after"]["both"] == expected
            and r["matrix"]["both/both"] == expected - 1
            and r["both_gain"] == 1
            and r["both_loss"] == 0,
            "change",
        )
    print("Supplemented profiles with additional assumptions: 80/100, 213/302.")


def replay(w, compiler=None):
    if compiler is None:
        compiler = pairs.read(D / "sensitivity.json")["compiler"]

    def same(actual, expected, field="compiler"):
        a = pairs.read(w / actual)
        b = pairs.read(V / expected)
        check(a.pop(field) == compiler, "compiler")
        b.pop(field)
        check(a == b, expected)

    for n in (531, 535, 537):
        same(f"finalPaired/{n}/records.json", f"v{n}/records.json")
    check(
        (w / "finalPaired/alternatives/results.json").read_bytes()
        == (V / "v531/alternatives.json").read_bytes(),
        "alternatives",
    )
    for k in ("normal", "measured"):
        same(f"finalGrid/{k}/measure.json", "v539/measure.json")
    check(
        pairs.read(w / "finalGrid/witness/summary.json")
        == pairs.read(V / "v539/paths.json"),
        "witness",
    )
    same("final543/summary.json", "v543/summary.json", "after")
    same("final547/result.json", "v547/shared.json")
    actual = pairs.read(w / "final534/measured.json")
    first = pairs.read(V / "v534/release.json")
    check(
        actual["binary"] == compiler
        and first["solver"] == actual["solver"]
        and first["cases"].keys() == actual["cases"].keys(),
        "controls",
    )
    for name, record in actual["cases"].items():
        check(
            record == {**first["cases"][name], "solver": record["solver"]},
            "control record",
        )
    old, new = (
        pairs.read(V / "v540/scale.json"),
        pairs.read(w / "finalScale/scale.json"),
    )
    check(
        old["solver"] == new["solver"]
        and new["compiler"] == compiler
        and old["rows"].keys() == new["rows"].keys(),
        "scale",
    )
    for key, series in new["rows"].items():
        for r, s in zip(series, old["rows"][key], strict=True):
            check(
                {k: v for k, v in r.items() if k not in ("compile_ms", "ms", "solver")}
                == {
                    k: v
                    for k, v in s.items()
                    if k not in ("compile_ms", "ms", "solver")
                },
                "scale verdict",
            )
            check(all(type(x) is bool for x in r["reach"].values()), "boolean answers")
    print(
        "Final release: observed controls, generation contrasts, reference cases, synthetic grid, witnesses and scale answers agree."
    )


if __name__ == "__main__":
    audit()
    if len(sys.argv) > 1:
        replay(Path(sys.argv[1]))
