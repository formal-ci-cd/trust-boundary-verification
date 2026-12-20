"""Regenerate only enumerated inert tests, comparing bytes to the existing archives."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import sys, argparse

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / f"v{i}") for i in [79, 80, 81, 87]]
from experiment import (
    build,
    read,
    require,
    emit,
    digest,
    generate,
    fixture,
    sha,
    canonical,
)
from scale import design as lengths
from cases81 import design, render
from study87 import cases

PINS = {
    "79": (
        "stage79/base",
        "results.json",
        1536,
        "a6faae684ff0f823206b1b97fe4daa5c447738c32447f4d5c26e83f16eef8c9c",
    ),
    "80": (
        "stage80/final/models",
        "../models.json",
        174,
        "adfd3b785cbb7456549c12174fbc59d41053f403386140ae9cd94404cf80be3d",
    ),
    "81": (
        "stage81/grid",
        "records.json",
        6144,
        "0ff7b77e125517ab3c6f05b4198590a6303516c2b78d275944e7e0a7a5ebb7e4",
    ),
    "87": (
        "stage87/models",
        "rows.json",
        144,
        "016fecaf4ecd74c7376beb3eca99f0a92647d72f0b5de7c3459b4a78dc94db52",
    ),
}


def main(a):
    b = a.binary.resolve()
    require(digest(b) == read(V / "v85/summary.json")["binary"], "compiler")
    inputs = {
        "79": {k: fixture(r["options"]) for k, r in generate().items()},
        "80": {k: f for k, (x, f) in lengths().items()},
        "81": {k: render(r["options"]) for k, r in design()},
        "87": {k: f for k, f, x in cases()},
    }
    d = a.root
    if not a.audit:
        d.mkdir()
    summary = {}
    all_inputs = set()
    for i, (folder, table, count, pin) in PINS.items():
        src = a.source / folder
        records = read(src / table)
        require(
            digest(src / table) == pin
            and len(records) == count
            and inputs[i].keys() == records.keys(),
            "frozen",
        )

        def one(k):
            f = inputs[i][k]
            old = src / k
            out = d / i / k
            require(all((old / n).read_bytes() == v for n, v in f.items()), "source")
            r = records[k]
            require(
                digest(old / "pair.smv") == r["model"]
                and digest(old / "pair.smv.map.json") == r["mapping"],
                "prior",
            )
            m = build(
                b, out, f, a.audit, ["--step-limit", "259"] if i in ("80", "87") else []
            )
            require(
                read(old / "cmd.json")["args"] == read(out / "cmd.json")["args"],
                "invocation",
            )
            require(isinstance(m, dict), "compile")
            return dict(
                input=sha(canonical({n: sha(v) for n, v in f.items()})),
                model=digest(out / "pair.smv") == r["model"],
                mapping=digest(out / "pair.smv.map.json") == r["mapping"],
                property=m["primary_property"],
            )

        with ThreadPoolExecutor(10) as pool:
            rows = dict(zip(records, pool.map(one, records), strict=True))
        emit(d / i / "rows.json", rows)
        all_inputs.update(x["input"] for x in rows.values())
        summary[i] = dict(
            original=pin,
            recheck=digest(d / i / "rows.json"),
            cases=len(rows),
            smv=sum(x["model"] for x in rows.values()),
            mapping=sum(x["mapping"] for x in rows.values()),
            primary=Counter(x["property"] for x in rows.values()),
        )
        print(i, summary[i], flush=True)
    emit(
        d / "summary.json",
        dict(binary=digest(b), series=summary, unique_inputs=len(all_inputs)),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "source", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
