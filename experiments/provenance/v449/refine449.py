"""Paired recheck on a common transition relation. Preserve the original job-level query."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v448"))
import failure448 as base
from failure448 import dump, parse, read, require, sha


def group(stage):
    ref = base.panel(stage)
    adjusted = {}
    for k, ((old, label, model, inputs, props), forecast) in ref.items():
        modes = k.split("-")[1]
        expressions = props.copy()
        for i, mode in enumerate(modes):
            pc = f"(pc_j{i} = failed)"
            for tag in ("loss", "keep"):
                name = f"no_j{i}_failure_{tag}"
                step = f"(outcome_j{i}_s1 = v6661696c757265)"
                expressions[name + "_step"] = props[name].replace(pc, pc + " & " + step)
            old_id = f"object_{1 - i}"
            expressions[f"no_j{i}_skip"] = (
                f"AG !((pc_j{i} = s1) & {old_id} & !object_{i} & EX ({pc} & (outcome_j{i}_s1 = v736b6970706564) & !object_{i} & {old_id}))"
            )
        require(
            len({parse(t) for t in expressions.values()}) == len(expressions) == 12, k
        )
        adjusted[k] = ((old, label, model, inputs, expressions), forecast)
    return adjusted


def check(stage, doc):
    ref = group(stage)
    prior = read(gzip.decompress((base.D / "pilot.json.gz").read_bytes()))["rows"]
    require(
        doc["rows"].keys() == ref.keys()
        and doc["solver"] == base.PINS[1]
        and doc["registration"] == base.PIN,
        stage,
    )
    counts = Counter()
    for k, row in doc["rows"].items():
        (_, _, model, inputs, questions), expected = ref[k]
        require(
            row["inputs"] == inputs
            and row["source"] == model
            and all(len(bytes.fromhex(row[n])) == 32 for n in ("probe", "log")),
            k,
        )
        require(
            {n: parse(e) for n, e in questions.items()}
            == {n: parse(e) for n, e in row["expressions"].items()},
            k,
        )
        got = row["answers"]
        require(
            got.keys() == questions.keys()
            and all(type(v) is bool for v in got.values()),
            k,
        )
        if stage == "pilot":
            require(
                all(got[n] == v for n, v in prior[k]["answers"].items()),
                "initial pilot",
            )
        original = {n: got[n] for n in expected["main"]}
        refined = {
            n: got[n + "_step"] if "_failure_" in n else got[n] for n in original
        }
        counts["settings"] += 1
        counts["original_changed_settings"] += original != expected["main"]
        counts["original_changed_cells"] += sum(
            v != original[n] for n, v in expected["main"].items()
        )
        for var, want in expected.items():
            counts[var + "_settings"] += refined != want
            counts[var + "_answers"] += sum(v != refined[n] for n, v in want.items())
        order, modes, bits, _, _ = k.split("-")
        for i, mode in enumerate(modes):
            label = f"no_j{i}_"
            start = got[label + "start"]
            skip = got[label + "skip"]
            require(
                skip == ((order == "free" or order[1] == "ab"[i]) and bits[-1] == "0"),
                (k, i, "skip"),
            )
            counts["skip"] += skip
            loss, keep = (
                got[label + "failure_" + t + "_step"] for t in ("loss", "keep")
            )
            require(
                loss == got[label + "failure_loss"]
                and got[label + "failure_keep"]
                == (keep or (skip and not (bits[0] == "1" and mode == "R"))),
                (k, i, "job-step decomposition"),
            )
            counts[
                mode
                + "_"
                + (
                    "both"
                    if loss and keep
                    else "loss"
                    if loss
                    else "keep"
                    if keep
                    else "no_failure"
                    if start
                    else "no_start"
                )
            ] += 1
    print(stage, dict(counts), flush=True)
    return counts


def run(work, previous, stage):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if stage == "rest":
        pilot = check("pilot", read((work / "pilot/results.json").read_bytes()))
        require(
            pilot["main_answers"] == 0 and pilot["original_changed_cells"] == 4, "pilot"
        )
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == base.PINS[1], "solver")
    d = work / stage
    d.mkdir()
    with ProcessPoolExecutor(8) as pool:
        rows = dict(
            pool.map(
                base.one,
                repeat(d),
                repeat(previous),
                (item for item, _ in group(stage).values()),
            )
        )
    doc = {"rows": rows, "registration": base.PIN, "solver": base.PINS[1]}
    dump(d / "results.json", doc)
    check(stage, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(
            sum(
                (
                    check(g, read(gzip.decompress((D / f"{g}.json.gz").read_bytes())))
                    for g in ("pilot", "rest")
                ),
                Counter(),
            )
        )
    else:
        run(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
