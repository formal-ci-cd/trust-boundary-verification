"""Known regression on inert generated Cache workflows; never execute actions or payloads."""

import argparse
from collections import Counter
from itertools import product
from pathlib import Path
import sys
import shutil

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v49"))
from run import read, require, sha, write, named, recipes, assess


def run(a, t):
    extra, control, narrow = t
    name = "/".join((extra, control, "filtered" if narrow else "wide"))
    d = a.out / name
    src = """on: pull_request
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: make
      - uses: actions/cache/save@v4
        with: {key: trial, path: item}
  read:
    needs: build
    permissions: {contents: write}
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {key: trial, path: item}
      - run: echo blue > pad
      - run: cat item
"""
    if control == "replace":
        src = src.replace("blue > pad", "blue > item")
    if control == "readonly":
        src = src.replace("contents: write", "contents: read")
    if control == "skip":
        src = src.replace("cache/save@v4", "cache/save@v4\n        if: false")
    if extra != "none":
        src += (
            "      - uses: actions/cache/restore@v4\n        with: {key: other, path: other, lookup-only: "
            + ("true" if extra == "lookup" else "false")
            + "}\n      - run: cat other/child\n"
        )
    flags = [
        "compile",
        "input.yml",
        "--branch-cache-kind",
        "--operation-outcome",
        "true",
        "--run",
        "run0",
        "--fork",
        "false",
    ]
    if narrow:
        flags.append("--match-cache-demands")
    target = d / "model.smv"

    def build(label, opts):
        args = flags + ["--output", label + ".smv"] + opts
        if not a.audit:
            r = named.run_process([a.binary, *args], d, d / (label + ".log"), None, 60)
            write(d / (label + ".json"), dict(args=args, proc=r))
        result = read(d / (label + ".json"))
        require(
            result["args"] == args
            and not result["proc"]["exit"]
            and result["proc"]["log"] == sha(d / (label + ".log")),
            "compile",
        )
        return read(d / (label + ".smv.map.json"))

    if not a.audit:
        d.mkdir(parents=True)
        (d / "input.yml").write_text(src)
    require((d / "input.yml").read_text() == src, "source")
    m = build("coverage", [])
    key = m["cache_kind_conditions"].get("object_0")
    want_key = narrow or extra == "none"
    expected = {
        "initial": True,
        "whole": control != "skip",
        "receipt": control != "skip",
        "l2": control == "basic",
        "without_kind": False,
    }
    if key:
        m = build(
            "model",
            [
                "--trace-lineage",
                "object_0:.",
                "--lineage-receipt",
                "1:0",
                "--l2-site",
                "1:2",
                "--trace-write-scope",
                "contents",
            ],
        )
        model = target
    else:
        model = d / "coverage.smv"
    [r] = [
        r
        for r in m["object_receipts"]
        if r["job"] == 1 and r["step"] == 0 and r["object"] == "object_0"
    ]
    terms = {"initial": "TRUE", "whole": r["received"]}
    if key:
        [f] = [
            f
            for f in m["member_receipts"]
            if f["job"] == 1
            and f["step"] == 0
            and f["object"] == "object_0"
            and f.get("root_file")
        ]
        require(
            f["cache_kind_condition"] == key and m["l2_target"]["read_step"] == 2,
            "binding",
        )
        terms.update(
            receipt=f["received"], l2="l2_target", without_kind=f"(l2_target & !{key})"
        )
    if not a.audit:
        write(d / "row.json", named.check(d, model, terms, "sat", 32, 60, True))
    recipes.parse((d / "commands").read_text(), terms.keys(), 32, True)
    answer = assess.verify_direct(d, model, terms, True)
    proc = read(d / "row.json")
    require(not proc["timeout"] and not proc["exit"], "verdict")
    wrong = [
        q for q, v in answer.items() if v != ("reach" if expected[q] else "unreachable")
    ]
    if bool(key) != want_key:
        wrong.append("coverage")
    return name, dict(
        source=sha(d / "input.yml"),
        model=sha(model),
        expected_member=want_key,
        member=bool(key),
        answers=answer,
        unexpected=wrong,
    )


def main(a):
    if not a.audit:
        a.out.mkdir()
    rows = dict(
        run(a, t)
        for t in product(
            ("none", "lookup", "other"),
            ("basic", "replace", "readonly", "skip"),
            (False, True),
        )
    )
    counts = Counter(
        k.split("/")[-1] + "/" + v["answers"].get("l2", "unexpressed")
        for k, v in rows.items()
    )
    total = dict(
        binary=sha(a.binary),
        solver=sha(Path(shutil.which("NuSMV"))),
        counts=counts,
        queries=sum(len(v["answers"]) for v in rows.values()),
        unexpected=[k for k, v in rows.items() if v["unexpected"]],
        rows=rows,
    )
    p = a.out / "summary.json"
    if not a.audit:
        write(p, total)
    require(read(p) == total, "audit")
    print(counts, total["unexpected"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    a.binary = a.binary.resolve()
    main(a)
