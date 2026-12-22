"""Compare isolated replay with committed measurements, excluding machine-dependent fields."""

import hashlib
import json
import sys
from pathlib import Path


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(p):
    def unique(items):
        value = dict(items)
        require(len(items) == len(value), p)
        return value

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def clean(data):
    return {k: v for k, v in data.items() if k not in ("binary", "solver")}


def compare(src):
    out = src / "outputs"
    v = src / "experiments/provenance"
    checks = {}
    for name, local, old in [
        ("index", "sample/summary.json", "v163/summary.json"),
        ("panel", "panel/summary.json", "v165/summary.json"),
        ("stages", "panel/stages.json", "v165/stages.json"),
        ("direct", "controls/first/results.json", "v166/initial.json"),
        ("chain", "controls/second/results.json", "v166/ancestors.json"),
        ("generation", "generations/first/results.json", "v169/results.json"),
        ("input", "provenance-v171/results.json", "v171/results.json"),
        ("branch", "provenance-v172/results.json", "v172/results.json"),
        ("history", "combined/results.json", "v173/results.json"),
        ("demo", "demo/evidence.json", "v176/evidence.json"),
    ]:
        data = read(out / local)
        expected = read(v / old)
        if name == "panel":
            data["meta"] = clean(data["meta"])
            expected["meta"] = clean(expected["meta"])
        if name == "demo":
            for r in [data, expected]:
                events = r.pop("events")
                _, obj, save, recv = r.pop("example")
                require(obj == "object_1" and 1 < save < recv, "order")
                # An idle state does not change the meaning of the receipt.
                require(
                    any(
                        e["state"] == save
                        and e["saved"] == "TRUE"
                        and e["prior_empty"] == "TRUE"
                        for e in events
                    ),
                    "save",
                )
                require(
                    any(
                        e["state"] == recv
                        and e["saved"] == "TRUE"
                        and e["restored"] == "TRUE"
                        for e in events
                    ),
                    "receive",
                )
        require(clean(data) == clean(expected), name)
        checks[name] = True
    return {
        "checks": checks,
        "solver": read(out / "panel/meta.json")["solver"],
        "binary": hashlib.sha256(
            (src / "target/release/workflow-smv").read_bytes()
        ).hexdigest(),
        "revision": "eb05971d7151f9f4081a3402755e5e7794b8ab22",
    }


if __name__ == "__main__":
    result = compare(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        with Path(sys.argv[2]).open("x") as stream:
            json.dump(result, stream, sort_keys=True, indent=2)
            stream.write("\n")
    print(result)
