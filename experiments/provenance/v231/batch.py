"""Run grouped endpoint-reduced questions with paired unchanged controls."""

import resource
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v227"), str(V / "v222")]
from extended import read, record, registry, require, run, sha
from terminal import certify, selected

LIMIT = 18000


def prepare(src, d, audit):
    raw = registry(src)
    prev = read(V / "v213/rows.json")
    references = read(V / "v227/results.json")
    queue = {}
    for k, r in prev.items():
        if not k.startswith(("24-", "28-", "31-")):
            continue
        old = raw[k + "-coi"]
        _, labels = selected(src / k, r)
        gate, out = certify(d, k, src, r, audit)
        need = references[k]
        require(
            gate.get("proved")
            and "unknown" not in gate
            and gate["proof"] == need["guard"]["proof"],
            "gate",
        )
        changed = labels[:5] + [out[i][1] for i in range(5, 9)]
        head = out[5][0].partition("CTLSPEC FALSE;")[0]
        for i, (probe, name) in out.items():
            require(
                sha(probe.encode()) == need["answers"][str(i)]["probe"]
                and probe.partition("CTLSPEC FALSE;")[0] == head
                and changed[i] == name,
                "queries",
            )
        require(
            labels == old["tags"]
            and head.startswith(old["text"].partition("CTLSPEC FALSE;")[0]),
            "constraints",
        )
        body = head + "".join(f"CTLSPEC {s};\n" for s in changed)
        for solver in ["coi", "all"]:
            prior = raw[k + "-" + solver]
            require(
                prior["text"] == old["text"] and prior["tags"] == labels, "original"
            )
            for variant in ["original", "reduced"]:
                item = prior.copy()
                if variant == "reduced":
                    item.update(text=body, tags=changed, retry=False)
                queue[f"{k}-{solver}-{variant}"] = item
    require(len(queue) == 24, "settings")
    return queue


def main(src, d, end, audit, forward=False):

    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        d.mkdir()
    tasks = prepare(src, d, audit)
    limit = 10800 if forward else LIMIT
    if forward:
        tasks = {k: r for k, r in tasks.items() if r["mode"] == "coi"}
        require(len(tasks) == 12, "COI controls")
    record(
        d / "plan.json",
        {k: {**r, "text": sha(r["text"].encode())} for k, r in tasks.items()},
        audit,
    )
    if not audit:
        require(time.time() + limit + 60 < end, "time")
    rows = {}
    with ThreadPoolExecutor(len(tasks)) as pool:
        jobs = {
            pool.submit(run, d / k, r, audit, end, limit, forward): k
            for k, r in tasks.items()
        }
        for job in as_completed(jobs):
            name = jobs[job]
            v = job.result()
            rows[name] = v
            if not audit:
                print(
                    name,
                    v["status"],
                    v["ms"],
                    v["answers"] == v["expected"],
                    flush=True,
                )
    record(d / "results.json", rows, audit)
    print(
        len(rows),
        "matched",
        sum(x["answers"] == x["expected"] for x in rows.values()),
        "disagreement",
        [
            k
            for k, x in rows.items()
            if x["answers"] is not None and x["answers"] != x["expected"]
        ],
    )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        "--forward" in sys.argv,
    )
