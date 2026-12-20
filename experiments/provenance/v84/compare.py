"""A/B checks of the single-name resolution policy on old synthetic cases only."""

import sys, argparse, hashlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v81"))
from batch81 import render, design
from experiment import (
    fixture,
    generate,
    read,
    require,
    digest,
    check_solver,
    build,
    solve,
    emit,
)
from cli import verify


def answers(meta, x, series):
    if series == "single":
        pos, j, stored = 0, 1, x["create"] and x["save"]
        [obj] = meta["objects"]
        take = x["receive"]
    else:
        pos, j = 1, 2
        source = int(x["reverse"])
        [obj] = [o for o in meta["objects"] if o["job"] == source]
        take = x["get" + str(source)]
        stored = x["store" + str(source)]
    ok = x["enabled"] and take and stored
    status = f"outcome_j{j}_s{pos}"

    def joined(v):
        return f"({obj['id']} & {status} = v{v.encode().hex()})"

    return dict(
        initial="TRUE",
        place="run_pair_placement",
        available_success=joined("success"),
        available_failure=joined("failure"),
    ), ok


def main(a):
    check_solver()
    d = a.root
    binary = a.binary.resolve()
    require(
        digest(binary)
        == "a658b77c0419c65715224a496897c8d446aaade86cd0c6c809c3d86c49ec95d1",
        "compiler",
    )
    typ = a.series
    if typ == "single":
        source = a.inputs / "stage79/base/results.json"
        require(digest(source) == read(V / "v79/summary.json")["rows"], "singles")
        data = generate()
    else:
        source = a.inputs / "stage81/grid/records.json"
        require(
            digest(source)
            == read(V / "v81/summary.json")["evidence"]["grid/records.json"],
            "doubles",
        )
        data = dict(design())
    previous = read(source)
    require(data.keys() == previous.keys(), "coverage")
    keys = [
        k
        for i, k in enumerate(data)
        if not a.small or i % 256 in (0, 1, 4, 8, 16, 32, 47, 63, 127, 255)
    ]
    dest = d / (typ + ("-small" if a.small else ""))
    if not a.audit:
        dest.mkdir()
    emit(
        dest / "version.json",
        dict(binary=digest(binary), source=digest(source), cases=len(keys)),
    )

    def trial(k):
        row = data[k]
        x = row["options"]
        f = (fixture if typ == "single" else render)(x)
        require(
            {name: hashlib.sha256(blob).hexdigest() for name, blob in f.items()}
            == row["files"],
            "frozen",
        )
        out = dest / k
        left = build(binary, out / "default", f, a.audit)
        right = build(
            binary, out / "required", f, a.audit, ["--require-artifact-selection"]
        )
        require(not isinstance(left, str) and not isinstance(right, str), "compile")
        baseline = out / "default/pair.smv"
        variant = out / "required/pair.smv"
        require(
            digest(baseline) == previous[k]["model"]
            and digest(baseline.with_suffix(".smv.map.json")) == previous[k]["mapping"],
            "default drift",
        )
        require(
            right.pop("require_artifact_selection") is True and right == left,
            "manifest delta",
        )
        if x["medium"] == "cache":
            require(digest(variant) == digest(baseline), "cache changed")
            return dict(type="cache", model=digest(variant))
        q, active = answers(left, x, typ)
        require(digest(variant) != digest(baseline), "missing constraint")
        result = dict(
            type="artifact",
            active=active,
            baseline=digest(baseline),
            variant=digest(variant),
            issues=[],
        )
        for mode, model in [("default", baseline), ("required", variant)]:
            reply = solve(out / ("sat-" + mode), model, q, "sat", 120, a.audit)
            want = {
                "initial": "reach",
                "place": previous[k]["answers"]["place"],
                "available_success": "reach" if active else "unreachable",
                "available_failure": "reach"
                if active and mode == "default"
                else "unreachable",
            }
            result[mode] = reply["answer"]
            for term, value in reply["answer"].items():
                if value != want[term]:
                    result["issues"].append([mode, term, value, want[term]])
        ctl = verify(binary, variant, out / "ctl", "ctl", 120, a.audit)
        result["ctl"] = ctl["answer"]
        if result["ctl"] != previous[k]["answers"]["place"]:
            result["issues"].append(
                ["ctl", "place", result["ctl"], previous[k]["answers"]["place"]]
            )
        return result

    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        for i, (k, r) in enumerate(zip(keys, pool.map(trial, keys), strict=True), 1):
            rows[k] = r
            if i % 128 == 0:
                print(typ, i, flush=True)
    emit(dest / "rows.json", rows)
    print(
        len(rows),
        Counter(r["type"] for r in rows.values()),
        Counter(tuple(e) for r in rows.values() for e in r.get("issues", [])),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for f in ("binary", "inputs", "root"):
        p.add_argument(f, type=Path)
    p.add_argument("series", choices=["single", "double"])
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--small", action="store_true")
    main(p.parse_args())
