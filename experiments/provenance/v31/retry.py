"""Longer solver budget for the five already fixed, artificial scale cases."""

import argparse
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

for ver in ("v19", "v18"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ver))
import assess
import grid
import named
import recipes
import scale
from cohort import digest, read, require, write

HERE = Path(__file__).parent


def targets():
    result = []
    for case in read(HERE.parent / "v19/scale.json"):
        if case["backward"]["timeout"]:
            result.append((case["mode"], case["inputs"]))
    require(len(result) == 5, "count")
    return result


def main(a):
    index = read(HERE / "models.json")
    if not a.audit:
        a.out.mkdir()
        grid.design(a.out / "control")
    plan = a.out / "control/plan.json"
    require(
        digest(plan)
        == "d6d6887833dc5a012334339dfd9f23b32a95fc1ebf5c7a74bdba62e245bc3f79",
        "source",
    )
    records = {}
    for mode, k in targets():
        key = f"{mode}-{k}"
        d = a.out / key
        if not a.audit:
            scale.one(
                SimpleNamespace(output=a.out, binary=a.binary),
                plan.parent / "legacy-11000",
                k,
                mode,
            )
        require(digest(d / "model.smv") == index[key]["base"], "base changed")
        row = read(d / "row.json")
        q = read(d / "sat/record.json")["terms"]
        result = {
            "bits": row["bits"],
            "files": k,
            "paths": row["paths"],
            "deps": row["dependency_inputs"],
            "model": digest(d / "model.smv"),
        }
        for method, folder in [
            ("sat", "sat"),
            ("backward", "backward"),
            ("backward", "extended"),
        ]:
            path = d / folder
            if folder == "extended" and not a.audit:
                path.mkdir()
                # Copy the pinned input and command files rather than reconstructing
                # the ordered sequence from a JSON mapping with sorted keys.
                for filename, label in [("q.smv", "query"), ("commands", "backward")]:
                    shutil.copyfile(d / "backward" / filename, path / filename)
                    require(
                        digest(path / filename) == index[key][label], "preflight drift"
                    )
                log = path / "result.log"
                outcome = named.run_process(
                    ["NuSMV", "-int"], path, log, path / "commands", 6240
                )
                answers = named.decode(
                    log.read_text(errors="replace"),
                    ["initial", "both", "single"],
                    outcome["exit"] or outcome["timeout"],
                )
                outcome.update(
                    terms=q,
                    answers=answers,
                    model=digest(path / "q.smv"),
                    commands=digest(path / "commands"),
                    base=digest(d / "model.smv"),
                )
                write(path / "record.json", outcome)
            info = read(path / "record.json")
            require(
                digest(path / "q.smv") == index[key]["query"]
                and digest(path / "commands") == index[key][method]
                and info["terms"] == q,
                "protocol drift",
            )
            recipes.parse(
                (path / "commands").read_text(),
                q.keys(),
                16 if method == "sat" else 0,
                False,
            )
            ans = assess.verify_direct(path, d / "model.smv", q, True, "record.json")
            result[folder] = {
                k: info[k]
                for k in [
                    "exit",
                    "timeout",
                    "elapsed_ms",
                    "cpu_ms",
                    "rss_bytes",
                    "answers",
                ]
            }
            print(key, folder, info["exit"], info["elapsed_ms"], ans, flush=True)
        records[key] = result
        if not a.audit:
            write(d / "observed.json", result)
        require(result == read(d / "observed.json"), "entry")
    result = {
        "binary": digest(a.binary),
        "solver": digest(Path(shutil.which("NuSMV"))),
        "extended_limit_s": 6240,
        "records": records,
    }
    if not a.audit:
        write(a.out / "results.json", result)
    require(result == read(a.out / "results.json"), "summary")
    print("verified", len(records))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
