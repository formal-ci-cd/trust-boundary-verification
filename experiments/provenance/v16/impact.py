"""Re-evaluate the two-copy local-output experiment on the fixed v6 design."""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scan import digest, require, write

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from design import main as generate
from study import PIN, build, solve, together


def compile_pair(binary, d, key, row, strict):
    word, split, _, _ = key.split("-")
    d.mkdir()
    models = []
    for side, label in [("a", "left"), ("b", "right")]:
        files = row[side].copy()
        scope = json.loads(files["scenario.json"])
        scope["trace_upload_presence"] = True
        if strict:
            scope["assume_upload_input"] = True
        files["scenario.json"] = json.dumps(scope, sort_keys=True)
        model, _ = build(binary, d / side, files, word, int(split), label)
        models.append(model)
    smv, queries = together(*models, row["output"])
    require(len(queries) == 9 and len(set(queries)) == 9, "property set")
    (d / "test.smv").write_text(smv)
    result = solve(d, "bdd", queries, limit=120)
    write(d / "solver.json", result)
    require(
        result["exit"] == 0 and not result["timeout"] and result.get("answers"), key
    )
    return result["answers"]


def one(args, key, row):
    d = args.output / key
    d.mkdir()
    results = {
        name: compile_pair(args.binary.resolve(), d / name, key, row, name == "input")
        for name in ("watch", "input")
    }
    results["key"] = key
    write(d / "row.json", results)
    return results


def main(args):
    args.output.mkdir()
    generate(args.output / "design")
    design = args.output / "design/design.json"
    require(digest(design) == PIN, "input set drift")
    original = json.loads(design.read_bytes())
    require(len(original) == 288, "sample")
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda key: one(args, key, original[key]), original))
    write(args.output / "all.json", rows)
    fields = list(rows[0]["input"])
    summary = {"original_design": PIN, "pairs": len(rows), "properties": len(fields)}
    for mode in ("watch", "input"):
        summary[mode] = {k: sum(r[mode][k] for r in rows) for k in fields}
        summary[mode]["vacuous"] = sum(not r[mode]["complete"] for r in rows)
        summary[mode]["original_mismatch_including_vacuous"] = sum(
            r[mode] != original[r["key"]]["expect"] for r in rows
        )
    summary["changed_pairs"] = [r["key"] for r in rows if r["watch"] != r["input"]]
    summary["flips"] = {
        k: sum(r["watch"][k] != r["input"][k] for r in rows) for k in fields
    }
    write(args.output / "impact.json", summary)
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--workers", type=int, default=4)
    main(p.parse_args())
