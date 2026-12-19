"""Compare per-edge encodings on fixed, inert examples only. No workflow execution."""

import argparse
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v35"))
from measure import assess, digest, named, read, recipes, require, write

sys.path.insert(0, str(V / "v19"))
import grid

PIN = "d6d6887833dc5a012334339dfd9f23b32a95fc1ebf5c7a74bdba62e245bc3f79"
PINS = read(V / "v38/results.json")["records"]


def prepare(a, d, n, group, plan):
    src = a.out / "source" / "per-edge-11000"
    sc = read(src / "scenario.json")
    sc["cache_inventory"][0]["members"].extend(
        {"relative_path": f"other_{i}.txt", "contents": ["example\n"]}
        for i in range(1, n)
    )
    if not a.audit:
        d.mkdir(parents=True)
        shutil.copyfile(src / "input.yml", d / "input.yml")
        write(d / "scenario.json", sc)
        cmd = [
            a.binary.resolve(),
            "compile",
            "input.yml",
            "--scenario",
            "scenario.json",
            "--output",
            "base.smv",
            "--opaque-flow",
            "per-edge",
        ]
        if group:
            cmd += ["--group-opaque-edges"]
        build = named.run_process(cmd, d, d / "build.log", None, 120)
        require(not build["exit"], "build")
        write(d / "build.json", build)
    require(
        digest(d / "input.yml") == plan["per-edge-11000"]["yaml"]
        and sc == read(d / "scenario.json"),
        "input",
    )
    m = read(d / "base.smv.map.json")
    masks = m["opaque_reads"]["path_choices"]
    count = sum(v.startswith("depends_") for v in m["variables"])
    require(
        m.get("group_opaque_edges", False) == group
        and len(masks) == n + 3
        and count == (5 if group else n + 3) * (n + 3),
        "dependencies",
    )
    left, right = [x["member_read"] for x in m["received_reads"]["explicit"]]
    terms = {
        "initial": "TRUE",
        "both": f"(pc_j0 = done & received_opaque_member_read & {left} & {right})",
        "single": f"(pc_j0 = done & received_opaque_member_read & {left} & !{right})",
    }
    raw = (d / "base.smv").read_text().split("\nCTLSPEC ")[0]
    if not a.audit:
        (d / "model.smv").write_text(raw)
    require((d / "model.smv").read_text() == raw, "transition")
    return terms, dict(
        bytes=len(raw.encode()),
        sha=digest(d / "model.smv"),
        dependencies=count,
        build=read(d / "build.json")["elapsed_ms"],
    )


def one(a, n, plan):
    result = {}
    for group in [True, False] if n in (2, 8, 32) else [False, True]:
        key = ("group" if group else "original") + "-" + str(n)
        d = a.out / key
        q, row = prepare(a, d, n, group, plan)
        for method in ("sat", "backward"):
            t = d / method
            if not a.audit:
                t.mkdir()
                info = named.check(t, d / "model.smv", q, method, 16, a.limit)
                write(t / "row.json", info)
            recipes.parse(
                (t / "commands").read_text(),
                q.keys(),
                16 if method == "sat" else 0,
                False,
            )
            got = assess.verify_direct(t, d / "model.smv", q, True)
            data = read(t / "row.json")
            if not group:
                require(
                    data["model"] == PINS[f"first/per-edge-{n}/free/{method}"]["model"],
                    "old model",
                )
            status = (
                "timeout"
                if data["timeout"]
                else "error"
                if data["exit"]
                else "unknown"
                if "unknown" in got.values()
                else "match"
                if set(got.values()) == {"reach"}
                else "different"
            )
            require(
                not data["timeout"]
                or (
                    data["elapsed_ms"] >= a.limit * 1000 - 50
                    and set(got.values()) == {"unknown"}
                ),
                "deadline",
            )
            row[method] = {
                k: data[k]
                for k in (
                    "elapsed_ms",
                    "rss_bytes",
                    "cpu_ms",
                    "log",
                    "commands",
                    "model",
                    "answers",
                )
            }
            row[method]["status"] = status
            print(key, method, status, data["elapsed_ms"], flush=True)
        result[key] = row
    return result


def main(a):
    if not a.audit:
        a.out.mkdir()
        grid.design(a.out / "source")
    require(digest(a.out / "source/plan.json") == PIN, "plan")
    plan = read(a.out / "source/plan.json")
    sizes = [1, 2] if a.mini else [1, 2, 4, 8, 16, 32]
    with ThreadPoolExecutor(len(sizes)) as pool:
        rows = {
            k: v
            for part in pool.map(lambda n: one(a, n, plan), sizes)
            for k, v in part.items()
        }
    report = dict(
        rows=rows,
        limit=a.limit,
        binary=digest(a.binary),
        solver=digest(Path(shutil.which("NuSMV"))),
    )
    if not a.audit:
        write(a.out / "summary.json", report)
    require(read(a.out / "summary.json") == report, "audit")
    require(
        all(
            r["sat"]["status"] == "match"
            and r["backward"]["status"] in ("match", "timeout")
            for r in rows.values()
        ),
        "results",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--mini", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--limit", type=int, default=120)
    main(p.parse_args())
