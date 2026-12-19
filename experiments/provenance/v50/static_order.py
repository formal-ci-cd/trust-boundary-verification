"""Omit the post-go sifting directive. No changes to the model, COI or checks."""

import argparse
import resource
import shutil
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from pathlib import Path

from study50 import digest, read, write, require, named, assess, recipes

ARGV = ["NuSMV", "-int"]
LINE = "dynamic_var_ordering -e sift\n"
MEM = 8 * 1024**3


def trial(a, label):
    src = a.out / "first" / label
    dest = a.out / "static" / label
    key, _, term = label.split("/")
    prior = read(src / "row.json")
    old = a.first["records"][label]
    base = a.out / "models" / key / "base.smv"
    require(
        digest(src / "q.smv") == old["model"]
        and digest(src / "commands") == old["commands"]
        and digest(base) == a.first["cases"][key]["model"],
        "input",
    )
    commands = (src / "commands").read_text()
    recipes.parse(commands, ["initial", term], 0, True)
    require(commands.count(LINE) == 1, "directive")
    cmd = commands.replace(LINE, "")
    if not a.audit:
        dest.mkdir(parents=True)
        shutil.copyfile(src / "q.smv", dest / "q.smv")
        (dest / "commands").write_text(cmd)
        raw = named.run_process(ARGV, dest, dest / "result.log", dest / "commands", 90)
        raw.update(
            argv=ARGV,
            limit=90,
            max_as=MEM,
            base=digest(base),
            model=digest(dest / "q.smv"),
            commands=digest(dest / "commands"),
            terms=prior["terms"],
            answers=named.decode(
                (dest / "result.log").read_text(errors="replace"),
                ["initial", term],
                raw["timeout"] or raw["exit"],
            ),
        )
        write(dest / "row.json", raw)
    r = read(dest / "row.json")
    require(
        r["argv"] == ARGV
        and r["max_as"] == MEM
        and r["limit"] == 90
        and r["terms"] == prior["terms"]
        and r["model"] == old["model"]
        and (dest / "commands").read_text() == cmd,
        "replay",
    )
    got = assess.verify_direct(dest, base, prior["terms"], True)
    status = (
        "timeout"
        if r["timeout"]
        else "error"
        if r["exit"]
        else "unknown"
        if "unknown" in got.values()
        else "match"
        if got == {"initial": "reach", term: old["expected"]}
        else "different"
    )
    if status == "timeout":
        require(r["elapsed_ms"] >= 89950, "timeout")
    if not a.audit:
        print(label, status, r["elapsed_ms"], flush=True)
    return {
        **{
            k: r[k]
            for k in (
                "elapsed_ms",
                "cpu_ms",
                "rss_bytes",
                "log",
                "exit",
                "model",
                "commands",
            )
        },
        "answer": got[term] if status in ("match", "different") else "unknown",
        "status": status,
        "expected": old["expected"],
    }


def main(a):
    a.first = read(a.out / "first.json")
    require(a.first["solver"] == digest(Path(shutil.which("NuSMV"))), "solver")
    select = sorted(k for k in a.first["records"] if "/backward/" in k)
    require(len(select) == 64, "grid")
    resource.setrlimit(resource.RLIMIT_AS, (MEM, MEM))
    with ThreadPoolExecutor(5) as pool:
        records = dict(
            zip(select, pool.map(lambda k: trial(a, k), select), strict=True)
        )
    out = dict(
        solver=a.first["solver"],
        binary=a.first["binary"],
        records=records,
        argv=ARGV,
        counts=Counter(r["status"] for r in records.values()),
    )
    p = a.out / "static.json"
    if not a.audit:
        write(p, out)
    require(read(p) == out, "audit")
    print(out["counts"], flush=True)
    require(not out["counts"].get("different"), "inspect")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
