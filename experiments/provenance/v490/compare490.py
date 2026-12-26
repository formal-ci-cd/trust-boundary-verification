"""Compare only the shared property family, on byte-identical complete models and maps."""

import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v489"))
from lift489 import NAMES, TOOLS, check, read, require


def compare(n):
    refs = {}
    for g in ("pilot", "rest"):
        doc = read((V / "v489" / f"{g}.json").read_bytes())
        check(g, doc)
        for k, r in doc["full"].items():
            refs[k] = (r, doc["compact"][r["tag"]])
    totals = Counter()
    observed = set()
    for g in ("pilot", "middle", "large") if n == 459 else ("pilot", "rest"):
        full = read((V / f"v{n}" / f"{g}.json").read_bytes())
        require(full["tools"] == TOOLS, g)
        for k, r in full["rows"].items():
            big, small = refs[k]
            require(
                k not in observed
                and r["model"] == big["model"]
                and r["mapping"] == big["mapping"],
                k,
            )
            observed.add(k)
            totals["models"] += 1
            if "unknown" in r:
                require("answers" not in r, k)
                totals["unknown"] += 1
                continue
            compare = {
                name: answer
                for name, answer in r["answers"].items()
                if name in NAMES or name.startswith("no_delivery_")
            }
            require(len(compare) == 131 and compare == small["answers"], k)
            require(
                compare[NAMES[0]]
                and compare[NAMES[1]] == compare[NAMES[2]] == k.endswith("-write"),
                k,
            )
            totals.update(completed=1, compared=len(compare), crossed=compare[NAMES[2]])
    require(
        observed == {k for k in refs if (int(k.split("-")[0]) <= 48) == (n == 459)}, n
    )
    print(n, dict(totals))
    return totals


if __name__ == "__main__":
    compare(459)
    if sys.argv[1:] == ["--larger"]:
        compare(477)
