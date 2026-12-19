"""Paired positive/negative scaling on artificial cache snapshots and inert commands."""

import argparse
import json
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v45"))
from scale import PIN, assess, digest, grid, named, read, recipes, require, write


def seed(d):
    cfg = read(d / "scenario.json")
    yaml = (d / "input.yml").read_text()
    require(yaml.count("      - run: make\n") == 1, "seed step")
    return yaml, cfg


def specimen(a, key, n, g, replace):
    d = a.out / "models" / key
    src = a.out / "source" / "per-edge-11000"
    orig, config = seed(src)
    config["cache_inventory"][0]["members"].extend(
        {"relative_path": f"other_{i}.txt", "contents": ["example\n"]}
        for i in range(1, n)
    )
    target = "first" if replace else "pad"
    yaml = orig.replace(
        "      - run: make\n",
        f"      - run: echo blue > pad.txt\n      - run: make\n      - run: echo blue > {target}.txt\n",
    )
    args = [
        "compile",
        "input.yml",
        "--scenario",
        "scenario.json",
        "--output",
        "base.smv",
        "--opaque-flow",
        "per-edge",
        "--lineage-receipt",
        "0:0",
        "--trace-write-scope",
        "contents",
        "--l2-site",
        "0:4",
    ]
    if g:
        args += ["--group-opaque-edges"]
    if not a.audit:
        d.mkdir(parents=True)
        write(d / "scenario.json", config)
        (d / "input.yml").write_text(yaml)
        build = named.run_process(
            [a.binary.resolve(), *args], d, d / "compile.log", None, 180
        )
        write(d / "build.json", dict(flags=args, build=build))
    require(
        (d / "input.yml").read_text() == yaml and read(d / "scenario.json") == config,
        "yaml",
    )
    b = read(d / "build.json")
    require(
        b["flags"] == args
        and b["build"]["exit"] == 0
        and digest(d / "compile.log") == b["build"]["log"],
        key,
    )
    m = read(d / "base.smv.map.json")
    links = m["lineage"]["reads"]
    sites = {v["file"]: v["symbol"] for v in m["use_sites"] if v["kind"] == "file-read"}
    require(
        m["l2_target"]["initial_inventory"]
        and m["l2_target"]["site"] == sites["/workspace/first.txt"],
        "primary",
    )
    require(m["properties"]["no_l2_target"] == "AG !l2_target", "query")
    other = links[sites["/workspace/second.txt"]]
    terms = {
        "control": f"(pc_j0 = done & received_opaque_member_read & {other})",
        "target": "l2_target",
    }
    paths = len(m["opaque_reads"]["path_choices"])
    bits = sum(k.startswith("depends_") for k in m["variables"])
    require(bits == (5 if g else paths) * paths and paths == n + 4, "edge inputs")
    if not a.audit:
        req = d / "load.in"
        req.write_text(
            "read_model -i base.smv\nflatten_hierarchy\nshow_vars -s\necho LOAD_OK\nquit\n"
        )
        load = named.run_process(["NuSMV", "-int"], d, d / "load.log", req, 120)
        write(d / "load.json", load)
    load = read(d / "load.json")
    text = (d / "load.log").read_text()
    require(
        not load["exit"]
        and digest(d / "load.log") == load["log"]
        and "NuSMV > LOAD_OK" in text,
        "load",
    )
    [counts] = re.findall(
        r"Number of bits: (\d+) \((\d+) frozen, (\d+) input, (\d+) state\)", text
    )
    meta = {
        "model": digest(d / "base.smv"),
        "size": (d / "base.smv").stat().st_size,
        "mapping": digest(d / "base.smv.map.json"),
        "paths": paths,
        "edges": bits,
        "bits": list(map(int, counts)),
        "build_ms": b["build"]["elapsed_ms"],
        "yaml": digest(d / "input.yml"),
        "config": digest(d / "scenario.json"),
    }
    return terms, meta


def verify(a, spec):
    key, meth, term = spec
    label = "/".join(spec)
    d = a.out / a.phase / label
    model = a.out / "models" / key / "base.smv"
    expr = a.cases[key][0][term]
    q = {"initial": "TRUE", term: expr}
    limit = {"first": 90, "sat-large": 1800, "dynamic": 90, "dynamic-long": 1800}.get(
        a.phase, 36000
    )
    if not a.audit:
        d.mkdir(parents=True)
        if a.phase == "first":
            raw = named.check(d, model, q, meth, 24, limit, True)
        else:
            old = a.out / "first" / label
            prior = read(old / "row.json")
            require(prior["timeout"], "retry")
            for name, field in (("commands", "commands"), ("q.smv", "model")):
                shutil.copyfile(old / name, d / name)
                require(digest(d / name) == prior[field], "retry pin")
            recipes.parse(
                (d / "commands").read_text(), q.keys(), 24 if meth == "sat" else 0, True
            )
            log = d / "result.log"
            raw = named.run_process(["NuSMV", "-int"], d, log, d / "commands", limit)
            raw.update(
                base=digest(model),
                terms=q,
                commands=digest(d / "commands"),
                model=digest(d / "q.smv"),
                answers=named.decode(
                    log.read_text(errors="replace"),
                    list(q),
                    raw["timeout"] or raw["exit"],
                ),
            )
        write(d / "row.json", raw)
    recipes.parse(
        (d / "commands").read_text(), q.keys(), 24 if meth == "sat" else 0, True
    )
    got = assess.verify_direct(d, model, q, True)
    r = read(d / "row.json")
    wanted = "unreachable" if term == "target" and key.endswith("replace") else "reach"
    status = (
        "timeout"
        if r["timeout"]
        else "error"
        if r["exit"]
        else "unknown"
        if "unknown" in got.values()
        else "match"
        if got == {"initial": "reach", term: wanted}
        else "different"
    )
    if r["timeout"]:
        require(r["elapsed_ms"] >= 1000 * limit - 50 and got[term] == "unknown", "cut")
    if not a.audit:
        print(label, status, r["elapsed_ms"], flush=True)
    return {
        **{
            k: r[k]
            for k in (
                "elapsed_ms",
                "cpu_ms",
                "rss_bytes",
                "model",
                "commands",
                "log",
                "exit",
            )
        },
        "status": status,
        "answer": got[term],
        "expected": wanted,
    }


def main(a):
    if a.phase == "first" and not a.audit:
        a.out.mkdir()
        grid.design(a.out / "source")
    require(digest(a.out / "source/plan.json") == PIN, "pin")
    if a.phase != "first":
        a.audit = True
    sizes = [1, 2] if a.small else [1, 2, 4, 8, 16, 32, 64, 128]
    a.cases = {}
    for n, g, replace in product(sizes, (False, True), (False, True)):
        key = (
            f"{n:03}-"
            + ("group" if g else "original")
            + "-"
            + ("replace" if replace else "keep")
        )
        a.cases[key] = specimen(a, key, n, g, replace)
    if a.phase != "first":
        a.audit = a.recheck
    work = list(product(a.cases, ("sat", "backward"), ("control", "target")))
    if a.phase != "first":
        old = read(a.out / "first.json")
        require(
            old["solver"] == digest(Path(shutil.which("NuSMV")))
            and old["binary"] == digest(a.binary),
            "identity",
        )
        work = [
            r
            for r in work
            if (
                (r[0].startswith("128-") and r[1] == "sat")
                if a.phase == "sat-large"
                else (
                    int(r[0][:3]) in (8, 16, 32)
                    and (r[2] == "target" or a.phase == "all")
                )
            )
            and old["records"]["/".join(r)]["status"] == "timeout"
        ]
        require((work or a.phase == "sat-large") and len(work) <= 24, "retry set")
    with ThreadPoolExecutor(
        a.workers if a.phase == "first" else max(1, len(work))
    ) as pool:
        records = dict(
            zip(
                ("/".join(r) for r in work),
                pool.map(lambda item: verify(a, item), work),
                strict=True,
            )
        )
    total = {
        m: Counter(r["status"] for k, r in records.items() if "/" + m + "/" in k)
        for m in ("sat", "backward")
    }
    result = dict(
        binary=digest(a.binary),
        solver=digest(Path(shutil.which("NuSMV"))),
        records=records,
        counts=total,
        cases={k: v[1] for k, v in a.cases.items()},
    )
    p = a.out / (a.phase + ".json")
    if not a.audit:
        write(p, result)
    require(read(p) == result, "audit")
    print(total)
    require(
        not any(r["status"] in ("different", "error") for r in records.values()),
        "inspect",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument(
        "--phase", choices=["first", "all", "target", "sat-large"], default="first"
    )
    p.add_argument("--small", action="store_true")
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    a.recheck = a.audit
    main(a)
