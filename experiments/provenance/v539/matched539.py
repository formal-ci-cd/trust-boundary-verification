"""Post hoc matched contrasts from the registered factorial controls, no new cases."""

import sys
from collections import Counter

from design539 import TABLE, D, cases, ensure, key, validate
from score539 import load, store


def contrasts():
    reg = validate()
    rows = load(D / "measure.json")["rows"]
    lines = [
        "positive\tcontrast\tpaired_input\tpaired_restore\tpaired_external\tpaired_boundary"
    ]
    contrasts = Counter()
    for spec in cases():
        k = key(*spec)
        if not reg[k]["expected"]["boundary"]:
            continue
        ensure(rows[k]["reach"]["boundary"], k)
        mode = spec[0]
        opposite = "failure" if TABLE[mode][0] == "success" else "success"
        for axis, field in enumerate(("gate", "skip", "deny", "read", "origin")):
            other = list(spec)
            other[axis + 1] = False if axis else opposite
            k2 = key(*other)
            alt = rows[k2]["reach"]
            changed = {
                name for name, x in reg[k]["sha"].items() if x != reg[k2]["sha"][name]
            }
            ensure(
                changed == ({"settings.json"} if field == "origin" else {"reader.yml"}),
                field,
            )
            outcome = tuple(alt[n] for n in ("restored", "external", "boundary"))
            ensure(
                outcome == (field in ("origin", "read"), field == "read", False), field
            )
            lines.append("\t".join([k, field, k2, *(str(int(x)) for x in outcome)]))
            contrasts[field] += 1
    ensure(
        len(contrasts) == 5 and set(contrasts.values()) == {12}, "paired denominators"
    )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    store(D / "matched.tsv", contrasts().encode(), sys.argv[1:] == ["--record"])
