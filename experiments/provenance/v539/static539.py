"""Compare the same 16 inert YAML pairs in all three offline scanner profiles."""

import sys

from design539 import VARIANTS, D, V, ensure, inputs, key, sha, validate

sys.path.insert(0, str(V / "v533"))
from offline533 import OUT, evidence, materialize, run, save


def subset():
    reg = validate()
    pairs = {}
    for mode in ("once", "warn", "conflict", "post"):
        for bits in VARIANTS.values():
            spec = (mode, "either", *bits, True)
            k = key(*spec)
            raw = inputs(*spec)
            raw.pop("settings.json")
            ensure(all(reg[k]["sha"][n] == sha(b) for n, b in raw.items()), k)
            pairs[k] = raw
    return pairs


def index(y):
    rows = {
        k: {
            "hashes": {n: sha(b) for n, b in p.items()},
            "scanner": sha(b"".join(p.values()))[:16],
        }
        for k, p in y.items()
    }
    ensure(len({v["scanner"] for v in rows.values()}) == 16, "unique")
    return rows


def prepare(d, create=False):
    y = subset()
    return materialize(d, index(y), lambda k, n: y[k][n], create)


if __name__ == "__main__":
    op, label = sys.argv[1:]
    ensure(label.isalnum(), "label")
    folder = OUT / ("v539-static-" + label)
    if op == "run":
        run(folder, prepare)
    doc = evidence(folder, prepare)
    if op == "record":
        ensure(not (D / "static.json").exists(), "existing")
        save(D / "static.json", doc)
    print(len(doc["records"]))
