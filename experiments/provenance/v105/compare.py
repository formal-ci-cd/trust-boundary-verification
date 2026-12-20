"""Rebuild previous synthetic models. Remove exactly three observation lines in stages mode."""

import argparse, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v91"), str(V / "v92")]
from compat import (
    PINS,
    digest,
    require,
    emit,
    read,
    build,
    generate,
    fixture,
    lengths,
    design,
    render,
    cases,
)
from joint import entries, SYMBOLS


def reduced(s):
    extra = {
        "CTLSPEC NAME no_pr_member_available := AG !pr_member_available;",
        "CTLSPEC NAME no_pr_placement_context := AG !pr_placement_context;",
    }
    lines = s.splitlines(keepends=True)
    removed = [
        l
        for l in lines
        if l.strip() in extra or l.startswith("  pr_member_available := ")
    ]
    require(
        len(removed) == 3
        and len(set(removed)) == 3
        and extra <= {l.strip() for l in removed},
        "observation delta",
    )
    return "".join(l for l in lines if l not in removed)


def main(a):
    b = a.binary.resolve()
    require(
        digest(b) == "22dbb4d2d5f832b81ec4bcd9296950e2b06e18c13a0a8d47903a309022e96962",
        "compiler",
    )
    d = a.root
    if not a.audit:
        d.mkdir()
    tests = {}
    s = a.source
    for i, rows in {
        "79": {k: fixture(r["options"]) for k, r in generate().items()},
        "80": {k: f for k, (x, f) in lengths().items()},
        "81": {k: render(r["options"]) for k, r in design()},
        "87": {k: f for k, f, x in cases()},
    }.items():
        folder, path, n, pin = PINS[i]
        base = s / folder
        records = read(base / path)
        require(
            len(rows) == n
            and records.keys() == rows.keys()
            and digest(base / path) == pin,
            "input",
        )
        for k, f in rows.items():
            tests[i + "/" + k] = (
                f,
                ["--step-limit", "259"] if i in ("80", "87") else [],
                base / k,
                records[k],
                None,
            )
    root = s / "stage92/grid"
    require(
        digest(root / "rows.json") == read(V / "v92/summary.json")["rows"],
        "pr baseline",
    )
    latest = s / "stage101/base"
    require(
        digest(latest / "rows.json") == read(V / "v101/summary.json")["hashes"]["base"],
        "stages",
    )
    old = read(root / "rows.json")
    current = read(latest / "rows.json")
    for k, f, args, _ in entries():
        require(digest(latest / k / "pair.smv") == current[k]["model"], "staged")
        for mode in SYMBOLS:
            tests[mode + "/" + k] = (
                f,
                [*args, "--trace-pr-placement", mode],
                root / k / mode,
                old[k],
                latest / k if mode == "any" else None,
            )

    def check(name):
        files, args, p, record, staged = tests[name]
        out = d / name
        require(all((p / k).read_bytes() == v for k, v in files.items()), "inputs")
        require(digest(p / "pair.smv") == record["model"], "prior model")
        mh = digest(p / "pair.smv.map.json")
        if staged or name.startswith("contents-write/"):
            require(
                read(p / "sat/record.json")["mapping"]
                == read(p / "bdd/record.json")["mapping"]
                == mh,
                "prior map",
            )
        else:
            require(mh == record["mapping"], "map")
        meta = build(b, out, files, a.audit, args)
        require(
            isinstance(meta, dict)
            and read(out / "cmd.json")["args"] == read(p / "cmd.json")["args"],
            "rebuild",
        )
        return dict(
            smv=record["model"] == digest(out / "pair.smv"),
            mapping=mh == digest(out / "pair.smv.map.json"),
            observation=None
            if not staged
            else reduced((staged / "pair.smv").read_text())
            == (out / "pair.smv").read_text(),
        )

    with ThreadPoolExecutor(12) as pool:
        rows = dict(zip(tests, pool.map(check, tests), strict=True))
    emit(d / "rows.json", rows)
    counts = {
        q: Counter(str(r[q]) for r in rows.values())
        for q in ("smv", "mapping", "observation")
    }
    emit(
        d / "summary.json",
        dict(
            rows=digest(d / "rows.json"),
            binary=digest(b),
            counts=counts,
            inputs=Counter(k.split("/")[0] for k in tests),
        ),
    )
    print(counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "source", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
