"""Paired normal CTL checks with or without counterexamples on identical solver inputs."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v423"))
import cli423 as ctl
from cli423 import dump, read, require, sha

PINS = [(D / "compiler.sha256").read_text().strip(), ctl.TOOLS[1]]


def order(key):
    jobs, kind, variant = key.split("_")[0].split("-")
    odd = (
        (int(jobs) % 2) + (kind == "wide") + (variant == "R") + key.endswith("_all")
    ) % 2
    return ["answers", "trace"] if odd else ["trace", "answers"]


def reference(phase):
    prev = read((ctl.D / f"{phase}.json").read_bytes())
    ctl.check(prev, phase)
    return prev["rows"]


def pair(folder, name, models, binary, audit):
    k, tag = name.split("_")
    old = ctl.source()["rows"][k]
    if not audit:
        folder.mkdir()
    out = {}
    for mode in order(name):
        out[mode] = ctl.one(
            folder / mode,
            k,
            tag,
            old,
            models,
            binary,
            audit,
            answers_only=mode == "answers",
        )
        print(
            name,
            mode,
            out[mode].get("unknown", "ok"),
            out[mode]["elapsed_ms"],
            flush=True,
        )
    return {"order": order(name), **out}


def check(doc, phase):
    prior = reference(phase)
    rows = doc["rows"]
    require(doc["tools"] == PINS and rows.keys() == prior.keys(), "keys")
    totals = Counter()
    for k, prev in prior.items():
        require(rows[k]["order"] == order(k), "order")
        cell = rows[k]
        for mode in ("answers", "trace"):
            r = cell[mode]
            require(
                all(r[x] == prev[x] for x in ["probe", "model", "mapping"])
                and r["elapsed_ms"] > 0
                and r["rss_bytes"] > 0,
                "inputs",
            )
            require(
                all(len(bytes.fromhex(r[n])) == 32 for n in ("solver_log", "log")),
                "logs",
            )
            if "unknown" in r:
                require(
                    phase != "pilot"
                    and (r["timeout"] or r["exit"])
                    and "answers" not in r,
                    "unknown",
                )
                totals[mode + "_unknown"] += 1
                continue
            require(
                not r["timeout"]
                and r["exit"] == 0
                and r["order"] == prev["order"]
                and r["answers"] == prev["answers"]
                and all(type(v) is bool for v in r["answers"].values()),
                (k, mode, "answers"),
            )
            if mode == "answers":
                require(r["answers_only"] is True and not r["lengths"], "no trace")
            else:
                require(
                    "answers_only" not in r and r["lengths"] == prev["lengths"],
                    "witness lengths",
                )
                totals["paths"] += len(r["lengths"])
        if all("answers" in cell[m] for m in ("answers", "trace")):
            totals["pairs"] += 1
            totals["comparisons"] += len(prev["answers"])
    print(phase, totals, flush=True)
    return totals


def main(root, models, b, phase, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == PINS, "tools")
    for prior in ctl.LEVELS[: ctl.LEVELS.index(phase)]:
        check(read((root / prior / "results.json").read_bytes()), prior)
    d = root / phase
    if not audit:
        d.mkdir()
    rows = {}
    keys = sorted(
        reference(phase),
        key=lambda n: (
            not n.endswith("wide-K_all"),
            not n.endswith("wide-R_all"),
            -int(n.split("-")[0]),
            n,
        ),
    )
    with ThreadPoolExecutor(6) as pool:
        tasks = {pool.submit(pair, d / n, n, models, b, audit): n for n in keys}
        for t in as_completed(tasks):
            rows[tasks[t]] = t.result()
    doc = {"rows": rows, "tools": tools()}
    if not audit:
        dump(d / "results.json", doc)
    require(doc == read((d / "results.json").read_bytes()), "audit")
    check(doc, phase)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        root, models, b, phase, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        main(Path(root), Path(models), Path(b).resolve(), phase, bool(flags))
    else:
        print(
            sum(
                (check(read((D / f"{p}.json").read_bytes()), p) for p in ctl.LEVELS),
                Counter(),
            )
        )
