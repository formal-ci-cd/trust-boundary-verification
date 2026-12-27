"""Recount the paired control evidence and check finite equivalence criteria."""

import sys
from itertools import combinations, product
from pathlib import Path

from counter570 import (
    CASES,
    CHOICES,
    GATES,
    D,
    V,
    digest,
    encode,
    fixture,
    need,
    read_file,
    run,
    specs,
)


def empirical():
    observations = read_file(V / "v561/observed.json")
    predictions = read_file(V / "v561/predict.json")["forecast"]
    need([r["choice"] for r in observations] == list(range(8)), "distinct choices")
    original = [str(int(r["receipt"])) + str(int(r["read"])) for r in observations]
    need(set(original) == set(predictions["any"]) == {"00", "10", "11"}, "aggregate")
    # Swap every pair differing in the A bit. This intentionally invalid
    # assignment preserves the histogram of all output labels.
    swapped = [original[n ^ 1] for n in range(8)]
    need(
        sorted(swapped) == sorted(original)
        and all(x != y for x, y in zip(original, swapped, strict=True)),
        "mutation",
    )
    for item, y in zip(observations, original, strict=True):
        names = item["inventory"]
        key = f"a{int('a.txt' in names)}z{int('z.txt' in names)}"
        need(predictions[key] == [y], "conditional projection")
    obs = read_file(V / "v556/observed.json")
    old = read_file(V / "v556/results.json")
    need(
        obs["yaml"] == old["yaml"] == digest((V / "v556/generation.yml").read_bytes()),
        "source",
    )
    need(
        {tuple(r["zip"]) for r in obs["rows"]} == {("a.txt",), ("b.txt",)}
        and all(r["before"] == r["zip"] for r in obs["rows"]),
        "two singleton observations",
    )
    p = old["rows"]["pushed"]["positive"]
    need(
        all(p["reads_" + s] is True for s in ["zero", "a", "b", "both"])
        and p["no_object"] is True,
        "additional results",
    )
    print(
        "v561: aggregate labels unchanged with 8/8 labels swapped. v556: two singleton observations; both also possible in the model."
    )


def subsets(seq):
    return [frozenset(x) for i in range(len(seq) + 1) for x in combinations(seq, i)]


def closure(n, measured=None):
    names = "abc"[:n]
    gates = subsets(names)
    families = subsets(gates[1:])[1:]
    profiles = {}
    for d in families:
        answers = []
        for g in gates:
            expected = {g <= s for s in d}
            if measured is not None:
                # Compute all answers from the singleton tests. Each covers a
                # nonempty mask at the generator boundary, without any B assumption.
                gate = "".join(sorted(g)) or "none"
                for flag in (0, 1):
                    results = [
                        measured["".join(sorted(s)) + "-" + gate + "-" + str(flag)][
                            "reach"
                        ]
                        for s in d
                    ]
                    need(
                        (
                            any(x["ready_B"] for x in results),
                            any(x["ready_no"] for x in results),
                        )
                        == (True in expected, False in expected),
                        "derived predicate",
                    )
            answers.append((True in expected, False in expected))
        profiles[d] = (tuple(y for y, _ in answers), tuple(no for _, no in answers))
    # Check equivalence by cofinality, independently from enumerating every gate.
    for d, e in product(families, repeat=2):
        cofinal = all(any(s <= t for t in e) for s in d) and all(
            any(t <= s for s in d) for t in e
        )
        same_core = frozenset.intersection(*d) == frozenset.intersection(*e)
        need((profiles[d][0] == profiles[e][0]) == cofinal, "possible positives")
        need((profiles[d][1] == profiles[e][1]) == same_core, "possible negatives")
    print(
        n,
        "files:",
        len(families),
        "families,",
        len(families) ** 2,
        "ordered pairs,",
        len({p for p, _ in profiles.values()}),
        "positive profiles,",
        len(set(profiles.values())),
        "joint profiles",
    )


def check(data):
    q, extra = specs()
    rows = data["rows"]
    need(
        digest(extra) == data["ctl"]
        and len(q) == len(set(q.values())) == 33
        and len(rows) == 40,
        "exact roster",
    )
    for case, gate, flag in product(CASES, GATES, (0, 1)):
        key = f"{case}-{gate or 'none'}-{flag}"
        row = rows[key]
        need(
            row["inputs"]
            == {n: digest(x) for n, x in fixture(case, gate, bool(flag)).items()},
            "fixture",
        )
        opaque = case in ("xor", "all")
        need(("shell-contract" in row["diagnostics"]) == opaque, key)
        if case == "xor":
            twin = rows[key.replace("xor-", "all-")]
            need(
                row["inputs"]["source.yml"] != twin["inputs"]["source.yml"]
                and all(
                    row[field] == twin[field] for field in ("model", "probe", "reach")
                ),
                key,
            )
        masks = CHOICES if opaque else (case,)
        outcomes = {s: set(gate) <= set(s) for s in masks}
        expected = {"init": True, "B": any(outcomes.values()), "cause": False}
        for kind, allowed in [
            ("ready", CHOICES),
            ("nonempty", CHOICES),
            ("single", ("a", "b")),
            *[("src_" + s, (s,)) for s in CHOICES],
        ]:
            possible = {y for s, y in outcomes.items() if s in allowed}
            # Outside the nonempty-name projection the opaque step may make no selection.
            if kind == "ready" and opaque:
                possible.add(False)
            values = {
                "exists": bool(possible),
                "blocked": kind == "ready" and opaque and bool(flag),
                "B": True in possible,
                "yes": True in possible,
                "no": False in possible,
            }
            expected.update({kind + "_" + k: v for k, v in values.items()})
        need(set(q) == set(expected) and encode(row["reach"]) == encode(expected), key)
    print(
        "40 cases x 33 CTL answers; 8 pairs of distinct opaque generator definitions have identical SMV."
    )
    closure(2, rows)
    closure(3)


if __name__ == "__main__":
    saved = read_file(D / "result.json")
    empirical()
    check(saved)
    if len(sys.argv) > 1:
        new = run(*(Path(v).resolve() for v in sys.argv[1:]))
        check(new)
        need(encode(new["rows"]) == encode(saved["rows"]), "replay")
        print("Identical rows. Same binaries:", new == saved)
