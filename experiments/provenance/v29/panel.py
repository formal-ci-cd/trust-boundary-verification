"""Offline retranslation and historical evidence alignment. No vulnerability queries."""

import argparse
import csv
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
REG = EXP / "public-cases/registry"
EV = REG / "evaluation"
TAN = EXP / "stage4/composite"
sys.path.insert(0, str(HERE.parent / "v18"))
from cohort import digest, read, require, write

TAGS = ("before", "after")


def archived_scans(a, key, files, reference):
    results = {}
    if reference:
        base = a.outputs / "composite-recheck-9f5fe5d/scanner"
        root = base / key
        z = base / (key + ".sarif")
    else:
        base = a.outputs / "registry-eval-f8bd432"
        root = base / "codeql" / key
        z = base / "zizmor" / (key + ".sarif")
        loc = base / "inputs" / key / ".github/workflows"
        require(
            {f.name: digest(f) for f in loc.iterdir() if f.is_file()} == files,
            "input bundle",
        )
        pairs = [
            line.split("  ", 1)
            for line in (root / "hashes.txt").read_text().splitlines()
        ]
        require({Path(p).name: h for h, p in pairs} == files, "scanner input")
        require(
            (root / "default.ok").is_file() and z.with_suffix(".ok").is_file(),
            "completion",
        )
    for tag, path in [("codeql", root / "default.sarif"), ("zizmor", z)]:
        [run] = read(path)["runs"]
        require(
            run["tool"]["driver"]["name"].lower() == tag
            and run["invocations"]
            and all(x["executionSuccessful"] for x in run["invocations"]),
            "scanner",
        )
        n = len(run["results"])
        if reference:
            scan = reference["scans"]["default" if tag == "codeql" else tag]
            require(n == scan["total"], "count")
        results[tag] = {"total": n, "sha256": digest(path)}
    return results


def selected(a):
    frozen = a.outputs / "provenance-v3/review"
    require(
        digest(frozen / "index.json")
        == "ff1120c0bf124de1a32d4703f2d99f325012cd225d231b2dcf6970e7c56d638e",
        "old index",
    )
    groups = defaultdict(list)
    for row in read(frozen / "index.json"):
        path = frozen / row["path"]
        require(
            path.is_relative_to(frozen) and digest(path) == row["sha256"], "input drift"
        )
        groups[row["case"] + "-" + row["version"]].append(path)
    with (EV / "boundary-results.csv").open() as f:
        prior = {r["id"]: r for r in csv.DictReader(f) if r["mode"] == "base"}
    require(len(prior) == len(groups) == 20 and prior.keys() == groups.keys(), "cohort")
    for key, files in sorted(groups.items()):
        opts = [
            "--repository-visibility",
            "public",
            "--send-write-tokens",
            "false",
            "--no-job-limit",
            "--trace-uses",
        ]
        if key.startswith("cilium-"):
            opts += ["--cache-policy", "github-historical-2025"]
        yield key, files, opts, prior[key]["model_sha256"], None
    tan = read(TAN / "comparison.json")
    for name in ("pre-incident", "mitigation"):
        base = a.outputs / "registry-eval-f8bd432/tan/inputs" / name
        ref = tan["current"][name]
        require(
            all(digest(base / p) == v for p, v in ref["files"].items()), "reference"
        )
        paths = [
            base / ".github/workflows" / file
            for file in ("bundle-size.yml", "release.yml")
        ]
        yield (
            name,
            paths,
            [
                "--scenario",
                TAN / (name + ".json"),
                "--trace-uses",
                "--composite-sources",
                TAN / "same-store.json",
            ],
            tan["models"][name + "-bound"]["model"],
            ref,
        )


def one(a, key, paths, opts, pin, ref):
    d = a.dest / key
    if not a.audit:
        d.mkdir()
        if not ref:
            for f in paths:
                dest = d / f.stem
                require(not dest.exists(), "duplicate")
                shutil.copyfile(f, dest)
        args = [
            a.binary.resolve(),
            "compile",
            *(paths if ref else [d / f.stem for f in paths]),
            *opts,
            "--output",
            d / "model.smv",
        ]
        with (d / "compile.log").open("xb") as out:
            rc = subprocess.run(
                args, cwd=EXP.parent if ref else d, stdout=out, stderr=out, check=False
            ).returncode
        require(not rc, "compile " + key)
    files = {p.stem: digest(p) for p in paths} if not ref else ref["files"]
    if not ref:
        require(all(digest(d / p) == v for p, v in files.items()), "changed")
    m = read(d / "model.smv.map.json")
    smv = digest(d / "model.smv")
    if not a.audit:
        from named import run_process

        (d / "load.in").write_text(
            "read_model -i model.smv\nflatten_hierarchy\nshow_vars -s\necho COMPLETE29\nquit -x\n"
        )
        result = run_process(["NuSMV", "-int"], d, d / "load.log", d / "load.in", 400)
        write(d / "load.json", result)
    result = read(d / "load.json")
    require(result["log"] == digest(d / "load.log"), "log")
    body = (d / "load.log").read_text(errors="replace")
    flat = (
        result["exit"] == 0
        and not result["timeout"]
        and "NuSMV > COMPLETE29" in body
        and "Number of bits:" in body
        and not any(t in body.upper() for t in ["ERROR", "UNDEFINED", "ABORTING"])
    )
    group = "reference" if ref else "pilot" if key.startswith("P") else "paired"
    row = {
        "group": group,
        "files": files,
        "model": smv,
        "matches_historical_model": smv == pin,
        "flattened": flat,
        "coverage": m["verdict"],
        "objects": len(m["objects"]),
        "jobs": len(m["ir"]["jobs"]),
        "exact_l2_adjudicated": False,
    }
    if group != "pilot":
        row["historical_signals"] = archived_scans(a, key, files, ref)
    return row


def main(a):
    a.outputs = a.outputs.resolve()
    a.dest = a.dest.resolve()
    if not a.audit:
        a.dest.mkdir()
    rows = {}
    for args in selected(a):
        key = args[0]
        rows[key] = one(a, *args)
        print(
            key,
            rows[key]["matches_historical_model"],
            rows[key]["flattened"],
            flush=True,
        )
    require(len(rows) == 22, "denominator")
    report = {
        "binary": digest(a.binary),
        "solver": digest(Path(shutil.which("NuSMV"))),
        "rows": rows,
    }
    totals = {}
    for kind in ["paired", "reference", "pilot"]:
        sub = [r for r in rows.values() if r["group"] == kind]
        totals[kind] = {
            "versions": len(sub),
            "flattened": sum(r["flattened"] for r in sub),
            "same": sum(r["matches_historical_model"] for r in sub),
            "coverage": Counter(r["coverage"] for r in sub),
        }
    report["counts"] = totals
    if not a.audit:
        write(a.dest / "results.json", report)
    require(read(a.dest / "results.json") == report, "evidence drift")
    print(totals)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "outputs", "dest"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
