"""Two variable orders x two partitions, paired repeated 29-CTL solver trials."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path
from statistics import mean

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v387"))
from solver387 import (
    BASE,
    dump,
    expectation,
    parse,
    queries,
    read,
    require,
    run_process,
    sha,
    source,
)

KEYS = [f"{n}-{g}-{s}" for n, g, s in product((10, 22), ("chain", "wide"), "KR")]
CONFIGS = {
    "default": [],
    "mono": ["-mono"],
    "job": ["-i", "byjob.ord"],
    "both": ["-i", "byjob.ord", "-mono"],
}
LIMIT = 300


def suite(which):
    return KEYS[:1] if which == "pilot" else KEYS[1:]


def jobs(which):
    a = list(product(suite(which), CONFIGS))
    return [(k, t, i) for i, order in enumerate((a, a[::-1])) for k, t in order]


def measure(d, refs, models, key, tag, i, audit):
    old = source()["rows"][key]
    x = d / f"{key}_{tag}_{i}"
    folder = refs / ("pilot" if key.startswith("10-") else "full") / key
    model = (folder / "probe.smv").read_bytes()
    order = (folder / "byjob.ord").read_bytes()
    meta = (models / key / "pair.smv.map.json").read_bytes()
    require(
        (sha(model), sha(order), sha(meta))
        == (old["full"]["probe"], old["order"], old["map"]),
        "inputs",
    )
    m = read(meta)
    props = queries(m)
    for n in (
        "no_denied_artifact_available",
        "no_denied_artifact_restored_contents_write",
    ):
        props[n] = m["properties"][n]
    require(
        model.endswith(
            b"CTLSPEC FALSE;\n"
            + b"".join(f"CTLSPEC {v};\n".encode() for v in props.values())
        ),
        "properties",
    )
    args = ["NuSMV", "-ctt", "-dcx", *CONFIGS[tag], "probe.smv"]
    log = x / "nusmv.log"
    if not audit:
        x.mkdir()
        (x / "probe.smv").write_bytes(model)
        (x / "byjob.ord").write_bytes(order)
        dump(x / "call.json", {"args": args, **run_process(args, x, log, limit=LIMIT)})
    record = read((x / "call.json").read_bytes())
    require(
        record["args"] == args
        and record["log"] == sha(log.read_bytes())
        and (x / "probe.smv").read_bytes() == model
        and (x / "byjob.ord").read_bytes() == order,
        "identity",
    )
    record.update(probe=sha(model), order=sha(order) if "-i" in args else None)
    if record["timeout"] or record["exit"]:
        record["unknown"] = "timeout" if record["timeout"] else "exit"
    else:
        try:
            result, _ = parse(log.read_text(), {"properties": props})
        except (ValueError, KeyError):
            record["unknown"] = "response"
        else:
            require(result == expectation(key), "answers")
            record.update(answers=result)
    return record


def check(out, which):
    rows = out["rows"]
    require(
        out["baseline"] == BASE
        and out["solver"] == source()["tools"][1]
        and out["limit"] == LIMIT,
        "identity",
    )
    require(rows.keys() == {f"{k}_{t}_{i}" for k, t, i in jobs(which)}, "cohort")
    for row, r in rows.items():
        k, t, _ = row.split("_")
        old = source()["rows"][k]
        require(
            r["args"] == ["NuSMV", "-ctt", "-dcx", *CONFIGS[t], "probe.smv"]
            and r["order"] == (old["order"] if "-i" in r["args"] else None)
            and r["probe"] == old["full"]["probe"],
            "method",
        )
        require(
            r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0
            and len(bytes.fromhex(r["log"])) == 32,
            "observation",
        )
        if "unknown" in r:
            require(
                "answers" not in r
                and r["unknown"]
                == ("timeout" if r["timeout"] else "exit" if r["exit"] else "response"),
                "incomplete",
            )
        else:
            require(
                r["exit"] == 0
                and not r["timeout"]
                and r["answers"] == expectation(k)
                and all(type(v) is bool for v in r["answers"].values()),
                "result",
            )
    print(
        which,
        dict(Counter(r.get("unknown", "complete") for r in rows.values())),
        flush=True,
    )
    for k in suite(which):
        summary = {}
        for t in CONFIGS:
            reps = [rows[f"{k}_{t}_{i}"] for i in range(2)]
            summary[t] = [
                round(mean(x["elapsed_ms"] for x in reps) / 1000, 3)
                if all("answers" in x for x in reps)
                else None,
                round(max(x["rss_bytes"] for x in reps) / 2**20, 2),
            ]
        print(k, summary, flush=True)


def main(root, refs, models, which, audit):
    require(which in ("pilot", "main"), "group")
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    solver = Path(shutil.which("NuSMV"))
    stamp = sha(solver.read_bytes())
    require(stamp == source()["tools"][1], "NuSMV")
    if which == "main":
        check(read((root / "pilot/results.json").read_bytes()), "pilot")
    d = root / which
    if not audit:
        d.mkdir()
    rows = {}
    for rep in (0, 1):
        with ThreadPoolExecutor(4) as pool:
            tasks = {
                pool.submit(measure, d, refs, models, k, t, i, audit): f"{k}_{t}_{i}"
                for k, t, i in jobs(which)
                if i == rep
            }
            for task in as_completed(tasks):
                r = rows[tasks[task]] = task.result()
                print(tasks[task], r.get("unknown", "ok"), r["elapsed_ms"], flush=True)
    require(stamp == sha(solver.read_bytes()), "binary changed")
    out = {"rows": rows, "baseline": BASE, "limit": LIMIT, "solver": stamp}
    path = d / "results.json"
    if not audit:
        dump(path, out)
    require(read(path.read_bytes()) == out, "archive")
    check(out, which)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for group in ("pilot", "main"):
            check(read((D / (group + ".json")).read_bytes()), group)
    else:
        main(*map(Path, sys.argv[1:4]), sys.argv[4], "--audit" in sys.argv)
