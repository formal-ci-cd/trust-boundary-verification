"""Read only the pinned synthetic experiment; never execute a workflow."""

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design import sha, write

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v35"))
from measure import named, assess, recipes, read, require

PIN = "1b73d67d8a0031747397376afa8571828f97bcb13513c3dab4a26361659f3071"
# Flip each factor at least once and check asymmetric cases in both media.
SMALL = [
    "0111110100",
    "0111110000",
    "0111110001",
    "0111110110",
    "0111110111",
    "0111111110",
    "0111100100",
    "0111010100",
    "0110110001",
    "0101110010",
    "0011110110",
    "0000000000",
]


def binding(m, c):
    [e] = m["member_receipts"]
    [rd] = m["received_reads"]["explicit"]
    [site] = [v for v in m["use_sites"] if v["symbol"] == rd["site"]]
    [obj] = m["objects"]
    jobs = m["ir"]["jobs"]
    a, b = obj["job"], site["job"]
    require(
        jobs[a]["id"] == "produce"
        and jobs[b]["id"] == "consume"
        and e["job"] == b
        and a != b,
        "jobs",
    )
    require(
        obj["step"] == 1 and e["step"] == 0 and site["step"] == 2 + int(c["indirect"]),
        "steps",
    )
    require(
        obj["cache"] == c["cache"]
        and m["primary_property"] == "no_l2_target"
        and m["properties"]["no_l2_target"] == "AG !l2_target",
        "scope",
    )
    require(
        not m["l2_target"]["initial_inventory"] and m["lineage"]["require_untrusted"],
        "policy",
    )
    attempt = f"(outcome_j{b}_s0 = v73756363657373 | outcome_j{b}_s0 = v6661696c757265)"
    return {
        "initial": "TRUE",
        "prepared": f"pc_j{a} = s1",
        "saved": obj["id"],
        "attempted": attempt,
        "early": f"({attempt} & pc_j{a} = s1 & !object_0)",
        "receipt": e["received"],
        "untrusted": e["untrusted"],
        "privileged_receipt": e["scoped_write"]["contents"],
        "origin_use": rd["member_read"],
        "l2": "l2_target",
        "l2_done": f"(l2_target & pc_j{b} = done)",
        "l2_failed": f"(l2_target & pc_j{b} = failed)",
    }


def case(a, task):
    key, variant = task
    spec = a.plan[key]
    c = spec["case"]
    expected = spec["off" if variant == "off" else "free"]["answers"]
    d = a.out / variant / key
    src = a.src / key / (("base" if variant == "off" else variant) + ".yml")
    require(sha(src) == spec["hashes"][src.stem], "input")
    leaf = "shade.txt" if variant == "rename" else "color.txt"
    binary = a.binary.resolve()
    # The IR order need not be the YAML order. Locate the reader by its ID, not by the answer.
    if not a.audit:
        d.mkdir(parents=True)
        (d / "input.yml").write_bytes(src.read_bytes())
        args = [binary, "compile", "input.yml", "--output", "index.smv"]
        discovery = named.run_process(args, d, d / "index.log", None, 60)
        write(d / "index.json", discovery)
    if read(d / "index.json")["exit"]:
        return dict(status="no-index")
    jobs = read(d / "index.smv.map.json")["ir"]["jobs"]
    [consumer] = [j for j, job in enumerate(jobs) if job["id"] == "consume"]
    args = [
        "compile",
        "input.yml",
        "--output",
        "model.smv",
        "--assume-upload-input",
        "--operation-outcome",
        "true",
        "--trace-lineage",
        "object_0:" + leaf,
        "--lineage-receipt",
        f"{consumer}:0",
        "--l2-site",
        f"{consumer}:{2 + int(c['indirect'])}",
        "--trace-write-scope",
        "contents",
        "--opaque-flow",
        "per-output",
        "--run",
        "run0",
        "--fork",
        "false",
    ]
    if variant == "off":
        args += ["--no-opaque-reads"]
    if not a.audit:
        build = named.run_process([binary, *args], d, d / "compile.log", None, 60)
        write(d / "build.json", dict(build=build, flags=args))
    build = read(d / "build.json")
    require(
        build["flags"] == args
        and sha(d / "input.yml") == sha(src)
        and sha(d / "compile.log") == build["build"]["log"],
        "condition",
    )
    if build["build"]["exit"] or build["build"]["timeout"]:
        return dict(status="rejected")
    model = d / "model.smv"
    m = read(d / "model.smv.map.json")
    require(m["l2_target"]["opaque_reads_allowed"] == (variant != "off"), "mode")
    terms = binding(m, c)
    require(set(terms) == set(expected), "answers")
    ret = {
        "model": sha(model),
        "mapping": sha(d / "model.smv.map.json"),
        "site_count": len(m.get("use_sites", [])),
    }
    for method in ("sat", "backward"):
        t = d / method
        if not a.audit:
            t.mkdir()
            write(
                t / "row.json", named.check(t, model, terms, method, 24, a.limit, True)
            )
        recipes.parse(
            (t / "commands").read_text(),
            terms.keys(),
            24 if method == "sat" else 0,
            True,
        )
        ans = assess.verify_direct(t, model, terms, True)
        r = read(t / "row.json")
        ret[method] = {
            "answers": ans,
            "timeout": r["timeout"],
            "exit": r["exit"],
            "rss": r["rss_bytes"],
            "ms": r["elapsed_ms"],
        }
    ret["status"] = "answered"
    return ret


def main(a):
    require(sha(a.src / "plan.json") == PIN, "frozen reference")
    a.plan = read(a.src / "plan.json")
    keys = sorted(a.plan)
    if a.small:
        keys = SMALL + ["1" + k[1:] for k in SMALL]
    items = [(k, v) for k in keys for v in a.variants]
    if not a.audit:
        a.out.mkdir()
    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        for (key, v), row in zip(
            items, pool.map(lambda x: case(a, x), items), strict=True
        ):
            rows[v + "/" + key] = row
            if len(rows) % 128 == 0:
                print(len(rows), flush=True)
    report = {
        "plan": PIN,
        "binary": sha(a.binary),
        "count": len(rows),
        "limit": a.limit,
        "variants": {},
    }
    for v in a.variants:
        results = {}
        for method in ("sat", "backward"):
            bad = []
            counts = Counter()
            categories = {}
            for key in keys:
                r = rows[v + "/" + key]
                expected = a.plan[key]["off" if v == "off" else "free"]["answers"]
                for term, want in expected.items():
                    got = (
                        r.get(method, {}).get("answers", {}).get(term, "unexpressible")
                    )
                    counts[got] += 1
                    categories.setdefault(term, Counter())[got] += 1
                    if want != got:
                        bad.append([key, term, want, got])
            results[method] = {
                "counts": counts,
                "by_term": categories,
                "mismatches": bad,
            }
            print(v, method, dict(counts), len(bad), bad[:2], flush=True)
        report["variants"][v] = results
    for name, value in [("rows", rows), ("summary", report)]:
        path = a.out / (name + ".json")
        if not a.audit:
            write(path, value)
        require(read(path) == value, "audit " + name)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "src", "out"):
        p.add_argument(k, type=Path)
    p.add_argument(
        "--variants",
        nargs="+",
        choices=["base", "off", "reverse", "rename"],
        default=["base", "off", "reverse", "rename"],
    )
    p.add_argument("--audit", action="store_true")
    p.add_argument("--small", action="store_true")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--limit", type=int, default=120)
    main(p.parse_args())
