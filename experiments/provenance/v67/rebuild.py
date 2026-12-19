"""Verify model identity with the final executable; do not substitute fresh solver times."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v50"))
from study50 import specimen, grid, PIN, read, digest, named, write, require

sys.path.insert(0, str(V / "v59"))
from distance import yaml


def rebuild(a):
    if not a.audit:
        a.out.mkdir()
        grid.design(a.out / "source")
    require(digest(a.out / "source/plan.json") == PIN, "V50 seed")
    results = {}
    cache = read(V / "v50/xeon-first.json")
    for k, r in cache["cases"].items():
        n, mode, replace = k.split("-")
        terms, meta = specimen(a, k, int(n), mode == "group", replace == "replace")
        require(
            {t: x for t, x in meta.items() if t != "build_ms"}
            == {t: x for t, x in r.items() if t != "build_ms"},
            "V50 rebuild " + k,
        )
        results[k] = dict(model=meta["model"], map=meta["mapping"])
    cache_sha = hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()
    long = read(V / "v60/xeon-first.json")
    results = {}
    for k, r in long["records"].items():
        n = r["n"]
        y = yaml(n, r["cache"], r["replace"])
        flags = [
            "compile",
            "input.yml",
            "--output",
            "model.smv",
            "--operation-outcome",
            "true",
            "--trace-lineage",
            "object_0:color.txt",
            "--lineage-receipt",
            "0:0",
            "--l2-site",
            f"0:{n + 2}",
            "--trace-write-scope",
            "contents",
            "--run",
            "run0",
            "--fork",
            "false",
            "--step-limit",
            "259",
        ]
        d = a.out / "steps" / k
        if not a.audit:
            d.mkdir(parents=True)
            (d / "input.yml").write_text(y)
            proc = named.run_process([a.binary, *flags], d, d / "compile.log")
            write(d / "build.json", dict(flags=flags, proc=proc))
        job = read(d / "build.json")
        require(
            job["flags"] == flags
            and job["proc"]["exit"] == 0
            and digest(d / "compile.log") == job["proc"]["log"],
            "build",
        )
        require(
            (d / "input.yml").read_text() == y
            and digest(d / "input.yml") == r["input"]
            and digest(d / "model.smv") == r["model"]
            and digest(d / "model.smv.map.json") == r["mapping"],
            "V60 rebuild " + k,
        )
        results[k] = dict(model=r["model"], map=r["mapping"])
    steps_sha = hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()
    require(len(cache["cases"]) == 32 and len(long["records"]) == 52, "volume")
    overall = dict(
        binary=digest(a.binary),
        cache_models=len(cache["cases"]),
        steps_models=len(long["records"]),
        cache_pairs_sha=cache_sha,
        steps_pairs_sha=steps_sha,
    )
    if not a.audit:
        write(a.out / "summary.json", overall)
    require(read(a.out / "summary.json") == overall, "summary")
    print(overall)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    a.binary = a.binary.resolve()
    rebuild(a)
