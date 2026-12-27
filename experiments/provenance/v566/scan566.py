"""One database per pair, four disjoint batches, local inert fixtures only."""

import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v539"), str(V / "v533")]
from design539 import cases, ensure, inputs, key, sha, validate
from offline533 import evidence, materialize, run, save


def cohort():
    reg = validate()
    y = {}
    for spec in cases():
        if not spec[-1]:
            continue
        data = inputs(*spec)
        data.pop("settings.json")
        label = key(*spec)
        for n, b in data.items():
            ensure(sha(b) == reg[label]["sha"][n], "input")
        y[label] = data
    ensure(len(y) == len({tuple(p.values()) for p in y.values()}) == 192, "pairs")
    return y


def prepare(d, create=False, *, batch):
    y = cohort()
    part = sorted(y)[batch::4]
    rows = {
        k: {
            "hashes": {n: sha(b) for n, b in y[k].items()},
            "scanner": sha(b"".join(y[k].values()))[:16],
        }
        for k in part
    }
    ensure(len({v["scanner"] for v in rows.values()}) == 48, "partition")
    return materialize(d, rows, lambda k, n: y[k][n], create)


def analyze(batch, root, action):
    folder = root / f"part{batch}"
    gen = partial(prepare, batch=batch)
    if action == "run":
        run(folder, gen)
    return evidence(folder, gen)


if __name__ == "__main__":
    action, out = sys.argv[1:]
    ensure(action in ("run", "audit"), "op")
    root = Path(out).resolve()
    if action == "run":
        root.mkdir()
    with ThreadPoolExecutor(4) as pool:
        docs = list(pool.map(partial(analyze, root=root, action=action), range(4)))
    result = {}
    for k in docs[0]:
        if k in ("inputs", "records"):
            merged = {name: row for doc in docs for name, row in doc[k].items()}
            ensure(len(merged) == 192, "cohort")
            result[k] = merged
        else:
            ensure(all(doc[k] == docs[0][k] for doc in docs), "versions")
            result[k] = docs[0][k]
    if action == "run":
        save(root / "results.json", result)
    import json

    ensure(json.loads((root / "results.json").read_bytes()) == result, "records")
    print("192 independent databases verified")
