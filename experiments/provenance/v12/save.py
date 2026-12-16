"""Rerun the new save-only model in the v7 delta. Do not reuse the pre-change model."""

import json
import shutil
import sys
import tempfile
from pathlib import Path

from search import (
    answer,
    audit,
    check,
    choose,
    commands,
    convert,
    data,
    inventory,
    lines,
    prefix,
    read,
    reduce_model,
    replay_commands,
    sha,
    specialized,
)

# isort: split
from witnesses import validate, verify


def run(v6, v7, d, mode):
    inp = v7 / "rollout" / "bench" / "confirm"
    f = v7 / "split-delta" / "confirm" / "save" / "206.smv"
    old = lines(v6 / "bench/confirm/reports.jsonl")[206]
    row = lines(inp / "reports.jsonl")[206]
    check(
        "save" not in old["solver"]
        and row["input"] == old["input"]
        and row["solver"]["save"] == sha(f),
        "changed cohort",
    )
    binary = (v7 / "split-v7").resolve()
    check(sha(binary) == read(inp / "inputs.json")["compiler"], "binary")
    src = v6 / "holdout" / "files" / (row["input"] + ".yml")
    check(sha(src) == row["input"], "YAML")
    with tempfile.TemporaryDirectory() as td:
        wd = Path(td)
        shutil.copyfile(src, wd / "input.yml")
        r, m = convert(binary, wd, ["./input.yml"])
        check(r["sha"] == row["scan"]["sha"], "model")
    base = f.read_text()
    p = d / "delta"
    w = d / "delta-replay"
    if mode == "prepare":
        p.mkdir()
    if mode == "replay":
        w.mkdir()
    jobs = choose(m, base, "save")["schedules"]
    files = []
    info = []
    for rank in range(jobs):
        sel = choose(m, base, "save", rank)
        selected, exclude, stats = reduce_model(base, sel["order"])
        check(audit(specialized(base, sel["order"]), selected) == stats, "audit")
        info.append((sel, exclude))
        for ext, b in (("in", commands("save", sel["cost"])), ("smv", selected.encode())):
            path = p / f"{rank}.{ext}"
            if mode == "prepare":
                path.write_bytes(b)
            check(path.read_bytes() == b, "task")
            files.append(path)
    inventory(p, files, range(jobs), mode == "prepare")
    if mode == "prepare":
        print([s["cost"] for s, _ in info])
        return
    files = []
    results = []
    ids = []
    for rank, log, rec in data(p, range(jobs)):
        sel, exclude = info[rank]
        status, _ = validate(log, rec["exit"], sel["cost"], "save", p / f"{rank}.smv")
        item = {"status": status, "cost": sel["cost"], "raw": rec["raw"], "base": sha(f)}
        results.append(item)
        if status != "present":
            continue
        k = verify(log, sel["cost"], "save", sel["order"], exclude)
        item["status"] = "pending"
        item["depth"] = k
        xml, _ = prefix(base, log, k, "save")
        ids.append(rank)
        for ext, b in (
            ("xml", xml),
            ("smv", base.encode()),
            ("in", replay_commands(f"/input/{rank}.xml")),
        ):
            path = w / f"{rank}.{ext}"
            if mode == "replay":
                path.write_bytes(b)
            check(path.read_bytes() == b, "task")
            files.append(path)
    if ids:
        inventory(w, files, ids, mode == "replay")
    if mode == "finish":
        if ids:
            for i, log, rec in data(w, ids):
                results[i].update(
                    status=answer(log, rec["exit"], results[i]["depth"]), replay=rec["raw"]
                )
        (d / "delta.json").write_text(json.dumps(results, indent=2) + "\n")
    print([v["status"] for v in results])


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:4]), sys.argv[4])
