"""Prove absence using a stronger invariant. No new hypothesis or TRANS rule."""

import argparse
from pathlib import Path

import named
from cohort import digest, read, require, write


def construct(m, case, goal="self-order"):
    candidates = named.questions(case, m)
    del candidates["initial"]
    obj = case["obj"]
    if goal == "absent":
        return {
            "initial": "TRUE",
            "earlier_or_observation": "("
            + " | ".join([obj, *candidates.values()])
            + ")",
        }, sorted(candidates)
    require(goal == "self-order", "unsupported proof")
    [source] = [o for o in m["objects"] if o["id"] == obj]
    matches = [
        r
        for r in m["member_receipts"]
        if r["object"] == obj and r["relative_path"] == case["member"]
    ]
    j = source["job"]
    s = source["step"]
    require(
        matches and all(r["job"] == j and r["step"] <= s for r in matches),
        "not a self-reference",
    )
    require(not source.get("initial") and not source["post"], "unexpected source")
    earlier = ", ".join(["waiting", *[f"s{n}" for n in range(s + 1)]])
    bad = f"({obj} & (pc_j{j} in {{" + earlier + "}))"
    terms = {
        "initial": "TRUE",
        "earlier_or_observation": "(" + " | ".join([bad, *candidates.values()]) + ")",
    }
    return terms, sorted(candidates)


def main(a):
    plan = read(a.root / "plan.json")
    a.output.mkdir()
    out = []
    for key in a.keys:
        src = a.root / key
        outdir = a.output / key
        outdir.mkdir()
        info = read(src / "row.json")
        require(
            info["case"] == plan[key]
            and digest(src / "model.smv") == info["base"]
            and digest(src / "model.smv.map.json") == info["mapping"],
            key,
        )
        m = read(src / "model.smv.map.json")
        terms, targets = construct(m, plan[key], a.goal)
        result = named.check(outdir, src / "model.smv", terms, "sat", 8, 120)
        write(outdir / "check.json", result)
        proven = result["answers"]["earlier_or_observation"] == "unreachable"
        row = {
            "key": key,
            "base": info["base"],
            "goal": a.goal,
            "proven": targets if proven else [],
        }
        print(key, proven, flush=True)
        write(outdir / "record.json", row)
        out.append(row)
    write(a.output / "records.json", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("keys", nargs="+")
    p.add_argument("--goal", choices=["self-order", "absent"], default="self-order")
    main(p.parse_args())
