"""Recheck the six 14-producer state counts with a verified BDD order."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v238"), str(V / "v216")]
from order216 import rearrange
from product import (
    build,
    compare,
    design,
    inputs,
    parse,
    read,
    record,
    require,
    run_process,
    sha,
)

LIMIT = 10800


def invoke(d, stem, args, limit, audit, script=None):
    cmd = d / (stem + ".cmd")
    log = d / (stem + ".log")
    info = d / (stem + ".json")
    if not audit:
        if script:
            cmd.write_bytes(script)
        record(
            info,
            {
                "command": args,
                "limit": limit,
                **run_process(args, d, log, cmd if script else None, limit),
            },
            False,
        )
    r = read(info.read_bytes())
    require(
        args == r["command"]
        and limit == r["limit"]
        and sha(log.read_bytes()) == r["log"]
        and (not script or script == cmd.read_bytes()),
        "identity",
    )
    return r, log.read_text(errors="replace")


def stage(base, d, k, old, audit):
    y = (
        inputs(design()[k])
        if "-pairs-" in k
        else build(14, k.endswith("late"), "-chain-" in k)
    )
    require(all((base / n).read_bytes() == v for n, v in y.items()), "original")
    m = read((base / "pair.smv.map.json").read_bytes())
    core, sep, tail = (base / "pair.smv").read_bytes().partition(b"CTLSPEC NAME ")
    require(
        sep and all(line.startswith(sep) for line in (sep + tail).splitlines()), "tail"
    )
    raw = core + b"CTLSPEC FALSE;\n"
    if "-pairs-" in k:
        require(raw == (base / "count.smv").read_bytes(), "original count")
    else:
        raw = (old / (k + "-count") / "decision.smv").read_bytes()
        require(
            raw in (core + b"CTLSPEC FALSE;\n", core + b"\nCTLSPEC FALSE;\n"), "shape"
        )
    if not audit:
        d.mkdir()
        (d / "count.smv").write_bytes(raw)
    require(raw == (d / "count.smv").read_bytes(), "identity")

    def encode(tag, args):
        script = f"read_model -i count.smv\nflatten_hierarchy\nencode_variables\nwrite_order -o {tag}.ord\nquit -x\n".encode()
        r, t = invoke(
            d, tag, ["NuSMV", "-df", "-dcx", *args, "-int"], 60, audit, script
        )
        require(
            r["exit"] == 0
            and not r["timeout"]
            and not re.search(
                r"\b(error|fatal|aborting|unknown command|unknown variable)\b",
                t,
                re.IGNORECASE,
            ),
            "order",
        )
        return (d / (tag + ".ord")).read_text().splitlines()

    order = rearrange(encode("before", []), m)
    bits = ("\n".join(order) + "\n").encode()
    if not audit:
        (d / "group.ord").write_bytes(bits)
    require(
        (d / "group.ord").read_bytes() == bits
        and encode("after", ["-i", "group.ord"]) == order,
        "readback",
    )
    return {
        "model": sha(raw),
        "order": sha(bits),
        "variables": len(m["variables"]),
        "bits": len(order),
    }


def trial(d, mode, expect, audit):
    args = [
        "NuSMV",
        *([] if mode == "grouped" else ["-dynamic"]),
        *(["-i", "group.ord"] if mode != "default" else []),
        "-ctt",
        "-dcx",
        "-r",
        "count.smv",
    ]
    r, t = invoke(d, mode, args, LIMIT, audit)
    r.update(expected=expect, display=None)
    if r["exit"] == 0 and not r["timeout"]:
        try:
            diam, v = parse(t)
            r.update(display=v, diameter=diam, matched=compare(v, expect))
        except ValueError as e:
            r["unknown"] = str(e)
    return r


def main(src, old, extra, d, end, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        d.mkdir()
        require(time.time() + LIMIT + 100 < end, "time")
    solver = sha(Path(shutil.which("NuSMV")).read_bytes())
    require(solver == read((src / "meta.json").read_bytes())["solver"], "checker")
    out = {}
    for kind in ["wide", "chain", "pairs"]:
        for stamp, b in [("early", 45900), ("late", 13500)]:
            k = f"14-{kind}-{stamp}"
            base = (extra if kind == "pairs" else src) / k
            out[k] = stage(base, d / k, k, old, audit)
            out[k].update(
                expect=b * {"wide": 4**11, "chain": 34, "pairs": 7**5 * 4}[kind] + 1620,
                results={},
            )
    with ThreadPoolExecutor(14) as pool:
        tasks = {
            pool.submit(trial, d / k, mode, r["expect"], audit): (k, mode)
            for k, r in out.items()
            for mode in ["grouped", "dynamic", "default"]
            if mode != "default" or "-pairs-" in k
        }
        for task in as_completed(tasks):
            k, mode = tasks[task]
            v = out[k]["results"][mode] = task.result()
            if not audit:
                print(
                    k, mode, v["display"], v.get("matched"), v["elapsed_ms"], flush=True
                )
    record(d / "results.json", {"solver": solver, "rows": out}, audit)
    print(
        "trials",
        len(tasks),
        "matched",
        sum(
            bool(v.get("matched")) for r in out.values() for v in r["results"].values()
        ),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:5]), int(sys.argv[5]), "--audit" in sys.argv)
