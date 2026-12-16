"""Demand-driven membership checks on closed synthetic data."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from study import check, read, run_process, sha, solve

PIN = "1ed1d8de1285d6083d4f00887e8d394139ffca648e0397ea806b165a44b5cc85"


def one(binary, d, k, c):
    d.mkdir()
    text = c["yaml"]
    word, _ = k.split("-", 1)
    path = c["relative"]
    (d / "demo.yml").write_text(text)
    opts = {
        "runs": [{"run": "run0", "event": "push", "default_branch": "main", "base_branch": "main"}],
        "operation_outcome": True,
        "cache_inventory_complete": True,
    }
    (d / "opts.json").write_text(json.dumps(opts))
    rec = {"key": k, "input": sha(d / "demo.yml"), "status": "unexpressed"}

    def compile_model(label, trace):
        command = [
            binary,
            "compile",
            "demo.yml",
            "--scenario",
            "opts.json",
            "--trace-member-receipts",
            "--trace-object-receipts",
            "--trace-uses",
            "--output",
            label + ".smv",
            *trace,
        ]
        result = run_process(command, d, d / (label + ".log"))
        check(result["exit"] == 0, label)
        return read(d / (label + ".smv.map.json"))

    m = compile_model("base", [])
    rec["base"] = sha(d / "base.smv")
    jobs = {j["id"]: i for i, j in enumerate(m["ir"]["jobs"])}
    n = len(word)
    check(len(m["objects"]) == n and len(jobs) == n + 1, "incomplete chain")
    chain = []
    missing = []
    for i, x in enumerate(word):
        [o] = [
            o
            for o in m["objects"]
            if o["job"] == jobs[f"stage{i}"]
            and o["cache"] == (x == "C")
            and o["name"] == f"data-{i}"
        ]
        members = [f for f in m["members"] if f["object"] == o["id"] and f["relative_path"] == path]
        if not members:
            missing.append(i)
        else:
            check(len(members) == 1, "ambiguous")
        chain.append((o["id"], members))
    rec["missing"] = missing
    target = jobs["stage" + str(n)]
    file = f"file_j{target}_v" + ("/workspace/store/" + path).encode().hex()
    check(file in m["variables"], "unknown final read")
    # Ask a weaker independent question even if an origin cannot be instrumented.
    coarse = {
        "saved": chain[0][0],
        "source_step": f"pc_j{jobs['stage0']} = s1",
        "available": f"pc_j{target} = s1 & {file} & {file}_shared",
    }
    (d / "test.smv").write_text(
        (d / "base.smv").read_text()
        + "\nDEFINE\n"
        + "".join(f"  test_{key} := {s};\n" for key, s in coarse.items())
    )
    rec["coarse"] = solve(d, "bdd", list(coarse), 90)
    check(rec["coarse"].get("answers", {}).get("source_step"), "source not runnable")
    if missing:
        return rec
    m = compile_model("tagged", ["--trace-lineage", chain[0][0] + ":" + path])
    rec["tagged"] = sha(d / "tagged.smv")
    rs = []
    for i, (ident, _) in enumerate(chain):
        match = [
            z["received"]
            for z in m.get("member_receipts", [])
            if z["job"] == jobs[f"stage{i + 1}"]
            and z["step"] == 0
            and z["object"] == ident
            and z["destination"] == "/workspace/store/" + path
        ]
        if len(match) != 1:
            rec["no_receipt"] = i
            return rec
        rs.append(match[0])
    [site] = [
        s
        for s in m["use_sites"]
        if s["job"] == target
        and s["file"] == "/workspace/store/" + path
        and s["kind"] == "file-read"
    ]
    origin = m["lineage"]["reads"][site["symbol"]]
    q = {
        "first": chain[0][1][0]["presence"],
        "all_receipts": " & ".join(rs),
        "read_after_receipts": "test_all_receipts & " + site["content_flag"],
        "linked": "test_read_after_receipts & " + origin,
        "local": "test_read_after_receipts & !" + origin,
    }
    verify = d / "fine"
    verify.mkdir()
    (verify / "test.smv").write_text(
        (d / "tagged.smv").read_text()
        + "\nDEFINE\n"
        + "".join(f"  test_{name} := {s};\n" for name, s in q.items())
    )
    rec["fine"] = {method: solve(verify, method, list(q), 120) for method in ["bdd", "sat"]}
    a, b = [r.get("answers") for r in rec["fine"].values()]
    rec["status"] = (
        "unknown"
        if not a or not b
        else "disagree"
        if a != b
        else "match"
        if a == c["expect"]
        else "mismatch"
    )
    return rec


def main(binary, design, d):
    check(sha(design) == PIN, "design")
    inputs = read(design)
    d.mkdir()
    with ThreadPoolExecutor(4) as pool, (d / "results.jsonl").open("x") as log:
        for r in pool.map(lambda k: one(binary, d / k, k, inputs[k]), inputs):
            print(json.dumps(r), file=log, flush=True)
    result = [json.loads(x) for x in (d / "results.jsonl").read_text().splitlines()]
    print(
        Counter(x["status"] for x in result),
        Counter((len(x["key"].split("-")[0]), x["status"]) for x in result),
    )
    (d / "pins.json").write_text(
        json.dumps({"compiler": sha(binary), "design": PIN, "rows": sha(d / "results.jsonl")})
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), *map(Path, sys.argv[2:]))
