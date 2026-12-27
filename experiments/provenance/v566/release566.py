"""Bind solver evidence and all final controlled replays to the same executable."""

import gzip
import sys
from pathlib import Path

from compare566 import D, V, encode, ensure, read

sys.path.insert(0, str(V / "v549"))
from check549 import replay


def compare(w):
    binary = read(V / "v565/comparison.json")["fixed"]["after"]["compiler"]
    scale = read(D / "scale.json")
    original = read(V / "v540/scale.json")
    ensure(
        scale["compiler"] == binary and scale["solver"] == original["solver"], "build"
    )
    ensure(
        len(scale["rows"]) == 18 and scale["rows"].keys() == original["rows"].keys(),
        "scaling",
    )
    for k, items in scale["rows"].items():
        ensure(len(items) == 3, k)
        for a, b in zip(items, original["rows"][k], strict=True):

            def stripped(row):
                return {
                    name: v
                    for name, v in row.items()
                    if name not in {"compile_ms", "ms", "solver"}
                }

            ensure(
                encode(stripped(a)) == encode(stripped(b))
                and a["ms"] > 0
                and a["compile_ms"] > 0,
                "scale replay",
            )
        ensure(
            items[2]["solver"]
            and all(t["bytes"] > 0 and t["exit"] == 0 for t in items[2]["solver"]),
            "rss",
        )
    for f in ["metrics.json", "hosted-times.json"]:
        doc = read(D / f)
        ensure(
            doc["compiler"] == binary and doc["solver"] == scale["solver"], "versions"
        )
    print("18 scale settings, 54 trials, metrics bound")
    if w is None:
        return
    replay(w, binary)
    for path, stored in [
        ("new550/results.json", "v550/results.json"),
        ("check554/result.json", "v554/result.json.gz"),
        ("final556/results.json", "v556/results.json"),
        ("final556/before.json", "v556/before.json"),
        ("final557/result.json", "v557/result.json"),
        ("full558/checks.json", "v558/checks.json"),
        ("trial3/model.json", "v559/model.json"),
        ("run561/predict.json", "v561/predict.json"),
        ("run562/controls.json", "v562/controls.json"),
        ("final563/free/probe.json", "v563/free.json"),
        ("final563/required/probe.json", "v563/required.json"),
        ("hosted/records.json", "v564/records.json"),
        ("portable/records.json", "v564/portable.json"),
    ]:
        source = V / stored
        if source.suffix == ".gz":
            import json

            old = json.loads(gzip.decompress(source.read_bytes()))
        else:
            old = read(source)
        ensure(encode(read(w / path)) == encode({**old, "compiler": binary}), path)
    ensure(
        encode(read(w / "prefix562/prefix.json"))
        == encode(read(V / "v562/prefix.json")),
        "sender premise",
    )
    ensure(
        encode(read(w / "finalScale/scale.json")) == encode(scale), "timing identity"
    )
    print("final binary matches all controlled replays")


if __name__ == "__main__":
    compare(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
