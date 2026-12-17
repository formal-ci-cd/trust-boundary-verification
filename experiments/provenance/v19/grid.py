"""Inert, closed synthetic cases. Read choices and output dependence are separate."""

import argparse
import json
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v16"))
from checker16 import solve
from scan import digest, require, write

MODES = ("legacy", "all", "per-output", "per-edge")


def oracle(mode, untrusted, write_ok, absent, skip, disabled):
    # Enumerate abstract decisions, independent of SMV syntax. Select only the concrete input path.
    seen = set()
    for read, a, b in product((False, True), repeat=3):
        if read and (skip or absent or disabled):
            continue
        if skip:
            continue
        if mode == "legacy":
            derived = (read and untrusted,) * 2
        elif mode == "all":
            derived = (read, read)
        else:
            derived = (read and a, read and b)
        if read:
            seen.add("selected")
            seen.add(
                "both"
                if all(derived)
                else "neither"
                if not any(derived)
                else "first"
                if derived[0]
                else "second"
            )
        if any(derived):
            seen.add("explicit")
            if untrusted and write_ok:
                seen.add("authorized")
    seen.add("initial")
    if not skip:
        seen.add("created")
    return {
        q: "reach" if q in seen else "unreachable"
        for q in (
            "initial",
            "created",
            "selected",
            "both",
            "first",
            "second",
            "neither",
            "explicit",
            "authorized",
            "without_selection",
        )
    }


def design(root):
    root.mkdir()
    cases = {}
    for mode, untrusted, write_ok, absent, skip, disabled in product(
        MODES, *([[False, True]] * 5)
    ):
        key = (
            mode
            + "-"
            + "".join(
                str(int(x)) for x in (untrusted, write_ok, absent, skip, disabled)
            )
        )
        d = root / key
        d.mkdir()
        scenario = {
            "operation_outcome": True,
            "cache_inventory_complete": True,
            "runs": [
                {
                    "run": "run0",
                    "event": "push",
                    "base_branch": "main",
                    "default_branch": "main",
                }
            ],
            "cache_inventory": [
                {
                    "id": "example",
                    "created_order": 1,
                    "scope": {"branch": "main"},
                    "key": "k",
                    "path": "/workspace/store",
                    "untrusted": untrusted,
                    "version": "v1",
                    "members": [
                        {"relative_path": "item.txt", "contents": ["example\n"]}
                    ],
                }
            ],
            "track_received_paths": True,
            "per_path_opaque_reads": True,
            "no_opaque_reads": disabled,
            "trace_lineage": "object_0:item.txt",
        }
        yaml = (
            """on: push
permissions:
  contents: """
            + ("write" if write_ok else "read")
            + """
jobs:
  process:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {path: store, key: k, version: v1}
"""
            + ("        if: false\n" if absent else "")
            + "      - run: make\n"
            + ("        if: false\n" if skip else "")
            + """      - run: cat first.txt
      - run: cat second.txt
"""
        )
        write(d / "scenario.json", scenario)
        (d / "input.yml").write_text(yaml)
        cases[key] = {
            "mode": mode,
            "expected": oracle(mode, untrusted, write_ok, absent, skip, disabled),
            "yaml": digest(d / "input.yml"),
            "scenario": digest(d / "scenario.json"),
        }
    write(root / "plan.json", cases)
    print(digest(root / "plan.json"))


def one(a, key, case):
    src = a.root / key
    dest = a.output / key
    dest.mkdir()
    require(
        digest(src / "input.yml") == case["yaml"]
        and digest(src / "scenario.json") == case["scenario"],
        key,
    )
    cmd = [
        a.binary.resolve(),
        "compile",
        "input.yml",
        "--scenario",
        "scenario.json",
        "--output",
        (dest / "base.smv").resolve(),
    ]
    if case["mode"] != "legacy":
        cmd += ["--opaque-flow", case["mode"]]
    with (dest / "compile.log").open("xb") as log:
        subprocess.run(cmd, cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
    m = json.loads((dest / "base.smv.map.json").read_bytes())
    study = m["received_reads"]
    require(not study["missing"], key)
    sites = {s["file"]: s["symbol"] for s in m["use_sites"] if s["kind"] == "file-read"}
    require(len(sites) == 2, key)
    first, second = [
        m["lineage"]["reads"][sites["/workspace/" + x + ".txt"]]
        for x in ("first", "second")
    ]
    masks = m["opaque_reads"]["path_choices"]
    require(len(masks) == 4, key)
    constraints = []
    for field, mask in masks.items():
        path = m["variables"][field]["source"]
        selected = path == "/workspace/store/item.txt"
        constraints.extend(
            [
                "TRANS " + ("" if selected else "!") + mask,
                "TRANS write_"
                + field
                + " = "
                + (
                    "create_file"
                    if path in ("/workspace/first.txt", "/workspace/second.txt")
                    else "keep_file"
                ),
            ]
        )
    raw = (dest / "base.smv").read_text().split("\nCTLSPEC ")[0]
    (dest / "model.smv").write_text(raw + "\n" + "\n".join(constraints) + "\n")
    selected = "received_opaque_member_read"
    terms = {
        "initial": "TRUE",
        "created": "(pc_j0 = done & outcome_j0_s1 = v73756363657373)",
        "selected": selected,
        "explicit": "received_explicit_member_read",
        "authorized": "received_explicit_member_privileged_untrusted_read",
        "without_selection": "(!received_opaque_member_read & received_explicit_member_read)",
    }
    for name, x, y in (
        ("first", "", "!"),
        ("second", "!", ""),
        ("neither", "!", "!"),
        ("both", "", ""),
    ):
        terms[name] = f"(pc_j0 = done & {selected} & {x}{first} & {y}{second})"
    require(set(terms) == case["expected"].keys(), key)
    result = {
        "key": key,
        "model": digest(dest / "base.smv"),
        "mapping": digest(dest / "base.smv.map.json"),
        "controlled": digest(dest / "model.smv"),
    }
    for method in ("sat", a.method):
        wd = dest / method
        wd.mkdir()
        info = solve(
            SimpleNamespace(method=method, bound=16, timeout=60), key, dest, wd, terms
        )
        result[method] = info["answers"]
    return result


def main(a):
    if not a.pin:
        return design(a.root)
    require(digest(a.root / "plan.json") == a.pin, "input drift")
    cases = json.loads((a.root / "plan.json").read_bytes())
    require(len(cases) == 128, "denominator")
    a.output.mkdir()
    keys = [k for k, v in cases.items() if not a.base or v["mode"] == "legacy"]
    with ThreadPoolExecutor(a.workers) as pool:
        rows = list(pool.map(lambda k: one(a, k, cases[k]), keys))
    write(a.output / "records.json", rows)
    diff = []
    totals = {}
    for r in rows:
        k = r["key"]
        for method in ("sat", a.method):
            for q, expected in cases[k]["expected"].items():
                if r[method][q] != expected:
                    diff.append([k, q, method, expected, r[method][q]])
        totals.setdefault(cases[k]["mode"], Counter()).update(
            q for q, v in r["sat"].items() if v == "reach"
        )
    report = {
        "pin": a.pin,
        "inputs": len(keys),
        "queries_per_solver": sum(len(r["sat"]) for r in rows),
        "methods": ["sat", a.method],
        "difference": diff,
        "reached": totals,
    }
    write(a.output / "summary.json", report)
    print(totals, len(diff), diff[:4])
    require(not diff, "mismatch")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--binary", type=Path)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--pin")
    p.add_argument("--method", choices=["bdd", "backward"], default="bdd")
    p.add_argument("--base", action="store_true")
    main(p.parse_args())
