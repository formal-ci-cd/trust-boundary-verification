"""Use the v19 expected answers unchanged; vary the representation of dependency choices."""

import argparse
import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from scale import PIN, digest, grid, read, require, write


def one(a, key, original):
    answers = {}
    for mode in ("old", "new"):
        out = a.out / mode
        config = read(a.out / "fixtures" / key / "scenario.json")
        if mode == "new":
            config["group_opaque_edges"] = True
        src = out / "sources" / key
        if not a.audit:
            src.mkdir(parents=True)
            shutil.copyfile(a.out / "fixtures" / key / "input.yml", src / "input.yml")
            write(src / "scenario.json", config)
        require(read(src / "scenario.json") == config, "scenario")
        case = {**original, "scenario": digest(src / "scenario.json")}
        if not a.audit:
            row = grid.one(
                SimpleNamespace(
                    root=src.parent, output=out, binary=a.binary, method="backward"
                ),
                key,
                case,
            )
            write(out / key / "result.json", row)
        row = read(out / key / "result.json")
        m = read(out / key / "base.smv.map.json")
        require(m.get("group_opaque_edges", False) == (mode == "new"), "rule")
        require(
            row["model"] == digest(out / key / "base.smv")
            and row["mapping"] == digest(out / key / "base.smv.map.json"),
            "model",
        )
        require(row["sat"] == row["backward"] == original["expected"], key)
        answers[mode] = row["sat"]
    return answers["new"]


def run(a):
    if not a.audit:
        a.out.mkdir()
        grid.design(a.out / "fixtures")
    file = a.out / "fixtures/plan.json"
    require(digest(file) == PIN, "plan")
    rows = [(k, r) for k, r in read(file).items() if r["mode"] == "per-edge"]
    require(len(rows) == 32, "size")
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda pair: one(a, *pair), rows))
    counts = Counter(v for row in answers for v in row.values())
    result = dict(
        plan=PIN,
        inputs=len(answers),
        models=2 * len(answers),
        answers_per_encoding_per_solver=counts,
    )
    if not a.audit:
        write(a.out / "summary.json", result)
    require(read(a.out / "summary.json") == result, "summary")
    print(result)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--audit", action="store_true")
    run(p.parse_args())
