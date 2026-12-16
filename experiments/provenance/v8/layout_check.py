"""First check actual placement. Member provenance and overwrite are separate properties."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from verify import check, read, run_process, sha, solve

PIN = "6ac97d5a455e4983418654ff2fa6e703a7a9d8bea754b1cc9c1993da907f4e4e"


def assess(binary, root, key, meta):
    d = root / key
    d.mkdir()
    (d / "input.yml").write_text(meta["yaml"])
    (d / "opts.json").write_text(
        json.dumps(
            {
                "cache_inventory_complete": True,
                "operation_outcome": True,
                "runs": [
                    {
                        "run": "run0",
                        "event": "push",
                        "base_branch": "main",
                        "default_branch": "main",
                    }
                ],
            }
        )
    )

    def compile_here(name, extra):
        command = [
            binary,
            "compile",
            "input.yml",
            "--scenario",
            "opts.json",
            "--trace-uses",
            "--trace-member-receipts",
            "--output",
            name + ".smv",
            *extra,
        ]
        p = run_process(command, d, d / (name + ".log"))
        check(p["exit"] == 0, "compile")
        return read(d / (name + ".smv.map.json"))

    def probe(wd, model, q):
        text = (
            model.read_text()
            + "\nDEFINE\n"
            + "".join(f"  test_{k} := {s};\n" for k, s in q.items())
        )
        (wd / "test.smv").write_text(text)
        return {m: solve(wd, m, list(q)) for m in ["bdd", "sat"]}

    m = compile_here("base", [])
    jobs = {job["id"]: j for j, job in enumerate(m["ir"]["jobs"])}
    j = jobs["consumer"]
    path = "/workspace/" + meta["dest"]
    file = f"file_j{j}_v" + path.encode().hex()
    check(file in m["variables"], "sink not modeled")
    q = {"source": f"pc_j{jobs['origin']} = s1", "placed": f"pc_j{j} = s1 & {file} & {file}_shared"}
    base = probe(d, d / "base.smv", q)
    rec = {
        "key": key,
        "smv": sha(d / "base.smv"),
        "input": sha(d / "input.yml"),
        "base": base,
        "placement": "unknown",
        "origin": "unexpressed",
    }
    expected = {"source": True, "placed": meta["expect"]["placed"]}
    if all(x.get("answers") for x in base.values()):
        rec["placement"] = (
            "match" if all(x["answers"] == expected for x in base.values()) else "mismatch"
        )
    [orig] = [o["id"] for o in m["objects"] if o["job"] == jobs["origin"]]
    [bridge] = [o["id"] for o in m["objects"] if o["job"] == jobs["bridge"]]
    arms = []
    for source, dest, rel in [(orig, "bridge", "rel1"), (bridge, "consumer", "rel2")]:
        candidates = [
            r["received"]
            for r in m.get("member_receipts", [])
            if r["object"] == source and r["job"] == jobs[dest] and r["relative_path"] == meta[rel]
        ]
        if len(candidates) != 1:
            return rec
        arms.append(candidates[0])
    m = compile_here("tagged", ["--trace-lineage", orig + ":" + meta["rel1"]])
    [site] = [
        s
        for s in m["use_sites"]
        if s["kind"] == "file-read" and s["job"] == j and s["file"] == path
    ]
    gate = " & ".join([*arms, site["content_flag"]])
    tag = m["lineage"]["reads"][site["symbol"]]
    wd = d / "fine"
    wd.mkdir()
    rec["fine"] = probe(
        wd, d / "tagged.smv", {"linked": gate + " & " + tag, "overwritten": gate + " & !" + tag}
    )
    wanted = {k: v for k, v in meta["expect"].items() if k != "placed"}
    rec["origin"] = (
        "unknown"
        if any(not x.get("answers") for x in rec["fine"].values())
        else "match"
        if all(x["answers"] == wanted for x in rec["fine"].values())
        else "mismatch"
    )
    return rec


def run(binary, design, out):
    check(sha(design) == PIN, "design")
    cases = read(design)
    out.mkdir()
    with ThreadPoolExecutor(4) as pool, (out / "rows.jsonl").open("x") as f:
        for row in pool.map(lambda k: assess(binary, out, k, cases[k]), cases):
            print(json.dumps(row), file=f, flush=True)
            if row["placement"] != "match":
                print(row["key"], row["placement"], flush=True)
    print(
        Counter(
            (r["placement"], r["origin"])
            for r in map(json.loads, (out / "rows.jsonl").read_text().splitlines())
        )
    )
    (out / "pins.json").write_text(
        json.dumps({"input": PIN, "binary": sha(binary), "rows": sha(out / "rows.jsonl")})
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), *map(Path, sys.argv[2:]))
