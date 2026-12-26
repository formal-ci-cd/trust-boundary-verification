"""Measure the original partial SAT commands, retaining both original and repeated costs."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v525"))
from matched525 import (
    PINS,
    complete_log,
    encode,
    expand,
    fingerprint,
    frames,
    group,
    load,
    read,
    require,
    run_process,
    schedule,
    sha,
)

TAGS = [("001e-always", "base"), ("016b-free", "skip"), ("17be-always", "base")]


def run_one(task, orig, src, previous, args, audit):
    n, mode, i = args
    d = task / f"{n}-{mode}-{i}"
    prior = previous[n]["branches"][mode]
    if not audit:
        d.mkdir()
    before = orig / n / mode
    for path, key in [
        ("all.smv", "model"),
        ("route.xml", "seed"),
        ("schedule", "command"),
    ]:
        blob = (before / path).read_bytes()
        if not audit:
            (d / path).write_bytes(blob)
        require(sha((d / path).read_bytes()) == sha(blob) == prior[key], path)
    timer = d / "elapsed.json"
    log = d / "repeat.log"
    if not audit:
        t = run_process(["NuSMV", "-int"], d, log, d / "schedule", limit=600)
        timer.write_bytes(encode(t))
    r = read(timer.read_bytes())
    require(r["log"] == sha(log.read_bytes()), d)
    if r["timeout"] or r["exit"]:
        r["unknown"] = True
    else:
        k = src / (n + "-" + mode)
        m = read((k / "pair.smv.map.json").read_bytes())
        xs, us = frames((d / "route-full.xml").read_bytes(), m, True)
        complete_log(log.read_text(), len(xs))
        head, _, receipt = schedule(*group("rest")[n])
        require(
            us == head + receipt[: 2 if mode == "skip" else 3]
            and len(xs) == len(us) + 1,
            d,
        )
        if mode != "base":
            prefix = expand(previous[n]["states"])
            require(xs[: len(prefix)] == prefix, n)
        r["trace"] = fingerprint(xs, us)
    return r


def check(doc):
    records = load(V / "v525/rest.json.gz")["rows"]
    require(
        doc["plan"] == sha((D / "plan.md").read_bytes())
        and doc["solver"] == PINS[1]
        and doc["rows"].keys() == {n for n, _ in TAGS},
        "panel",
    )
    for n, mode in TAGS:
        base = records[n]["branches"][mode]
        t = doc["rows"][n]
        require(
            t["mode"] == mode
            and t["inputs"] == [base[k] for k in ("model", "seed", "command")]
            and t["previous"]["log"] == base["log"]
            and t["previous"]["elapsed_ms"] == base["elapsed_ms"]
            and len(t["runs"]) == 8,
            n,
        )
        runs = t["runs"]
        for x in runs:
            require(
                x["elapsed_ms"] > 0
                and x["cpu_ms"] >= 0
                and x["rss_bytes"] > 0
                and len(bytes.fromhex(x["log"])) == 32,
                n,
            )
            if x.get("unknown"):
                require((x["timeout"] or x["exit"]) and "trace" not in x, n)
            else:
                require(
                    not x["timeout"]
                    and not x["exit"]
                    and len(bytes.fromhex(x["trace"])) == 32,
                    n,
                )
        known = [x for x in runs if "trace" in x]
        times = [x["elapsed_ms"] for x in known]
        print(
            n,
            base["elapsed_ms"],
            "ms",
            len(known),
            "complete",
            sum(x["trace"] == base["cert"][0] for x in known),
            "same",
            (min(times), median(times), max(times)) if times else "-",
            flush=True,
        )


def run(root, orig, src, audit):
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == PINS[1], "solver")
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    prev = load(V / "v525/rest.json.gz")["rows"]
    rows = {
        n: {
            "mode": m,
            "inputs": [prev[n]["branches"][m][k] for k in ("model", "seed", "command")],
            "previous": read((orig / n / m / "completion.json").read_bytes()),
            "runs": [],
        }
        for n, m in TAGS
    }
    tasks = [(n, m, i) for i in range(8) for n, m in TAGS]
    with ThreadPoolExecutor(6) as pool:
        for (n, m, i), r in zip(
            tasks,
            pool.map(lambda a: run_one(root, orig, src, prev, a, audit), tasks),
            strict=True,
        ):
            rows[n]["runs"].append(r)
    doc = {"plan": sha((D / "plan.md").read_bytes()), "solver": PINS[1], "rows": rows}
    p = root / "results.json"
    if not audit:
        with p.open("xb") as f:
            f.write(encode(doc))
    require(read(p.read_bytes()) == doc, "audit")
    check(doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read((D / "results.json").read_bytes()))
    else:
        w, d, s, *opts = sys.argv[1:]
        require(opts in ([], ["--audit"]), "args")
        run(Path(w), Path(d), Path(s), bool(opts))
