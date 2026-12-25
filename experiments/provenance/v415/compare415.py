"""Hold the questions, totality, non-vacuity probes, witnesses and layout fixed."""

import math
import re
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v410"))
from select410 import (
    NAMES,
    SOLVER,
    digest,
    dump,
    encode,
    read,
    receipt,
    require,
    run,
    setup,
)

PROPS = NAMES[:2]
METHODS = ("standard", "ag")


def pin():
    return [(D / "compiler.sha256").read_text().strip(), SOLVER]


def measure(d, b, k, case, i, audit):
    y, r, model, mapping = case
    if not audit:
        d.mkdir()
        for n, v in y.items():
            (d / n).write_bytes(v)

    def call(args, tag):
        cmd = [str(b), *args]
        p = d / (tag + ".json")
        if not audit:
            dump(p, run(cmd, d, tag))
        v = read(p.read_bytes())
        require(v["cmd"] == cmd and v["code"] == 0, (k, tag, v))

    call(
        [
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        "build",
    )
    m = read((d / "pair.smv.map.json").read_bytes())
    targets = {n: m["properties"][n] for n in PROPS}
    require(targets == {n: "AG !" + n.removeprefix("no_") for n in PROPS}, "guard")
    values = [not r["expected"][n] for n in PROPS]
    row = {"first": METHODS[i % 2]}
    for mode in METHODS[:: 1 if i % 2 == 0 else -1]:
        extra = [] if mode == "standard" else ["--ag-only"]
        flags = [v for n in PROPS for v in ("--property", n)]
        call(
            [
                "verify",
                "pair.smv",
                "--job-order",
                "--monolithic",
                "--timeout",
                "300",
                *flags,
                *extra,
                "--log",
                mode + ".out",
            ],
            mode,
        )
        log = (d / (mode + ".out")).read_bytes()
        output = read((d / (mode + ".log")).read_bytes())
        require(
            output["status"] == "completed-with-unknown-coverage"
            and output["selected_properties"] == targets
            and output["initial_states_nonempty"] is True
            and output["ctl_initial_states_nonempty"] is True,
            "domain",
        )
        require(
            (b" -AG " in log) == (mode == "ag")
            and b" -mono " in log
            and b" -ctt " in log
            and b"No deadlock state exists" in log,
            "flags",
        )
        [order] = re.findall(rb"(?m)^job_order_sha256: ([a-f0-9]{64})$", log)
        require(row.setdefault("order", order.decode()) == order.decode(), "order")
        props = output["properties"]
        truth = {p["expression"]: p["value"] for p in props}
        answers = [truth[targets[n]] for n in PROPS]
        require(len(props) == 2 and encode(answers) == encode(values), "answers")
        traces = output["witnesses"]
        require(len(traces) == answers.count(False), "coverage")
        paths = []
        for j, n in enumerate(PROPS):
            if answers[j]:
                continue
            [w] = [t for t in traces if t["property"] == targets[n]]
            xs = w["states"]
            paths.append([len(xs), *receipt(m, xs, j == 1)])
        row[mode] = {
            "log": digest(log),
            "seconds": output["seconds"],
            "paths": paths,
            "answers": answers,
        }
    require(
        all((d / n).read_bytes() == v for n, v in y.items())
        and digest((d / "pair.smv").read_bytes()) == model
        and digest((d / "pair.smv.map.json").read_bytes()) == mapping,
        "files",
    )
    return row


def check(doc, group):
    data, ids, _ = setup(group)
    require(
        group in ("pilot", "rest")
        and sorted(doc["rows"]) == ids
        and doc["tools"] == pin(),
        "inventory",
    )
    for i, k in enumerate(ids):
        row = doc["rows"][k]
        require(
            row["first"] == METHODS[i % 2] and len(bytes.fromhex(row["order"])) == 32,
            "order",
        )
        for tag in METHODS:
            v = row[tag]
            desired = [not data[k][1]["expected"][n] for n in PROPS]
            require(
                encode(v["answers"]) == encode(desired)
                and len(v["paths"]) == desired.count(False),
                "expected",
            )
            require(
                math.isfinite(v["seconds"])
                and v["seconds"] > 0
                and len(bytes.fromhex(v["log"])) == 32,
                "time",
            )
            for j, (length, obj, a, step, who, permission, save, take) in enumerate(
                v["paths"]
            ):
                require(
                    obj.startswith("object_")
                    and a != who
                    and step > 0
                    and (j == 0 or permission == "write")
                    and 0 < save < take < length,
                    "proof",
                )
    print(group, len(ids), flush=True)


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [digest(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == pin(), "versions")
    if group == "rest":
        check(read((root / "pilot/results.json").read_bytes()), "pilot")
    d = root / group
    if not audit:
        d.mkdir()
    data, ids, _ = setup(group)

    def work(job):
        i, k = job
        return k, measure(d / k, b, k, data[k], i, audit)

    with ThreadPoolExecutor(4) as pool:
        rows = dict(pool.map(work, enumerate(ids)))
    doc = {"tools": tools(), "rows": rows}
    if not audit:
        dump(d / "results.json", doc)
    require(read((d / "results.json").read_bytes()) == doc, "readback")
    check(doc, group)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        rows = {}
        for g in ("pilot", "rest"):
            doc = read((D / (g + ".json")).read_bytes())
            check(doc, g)
            rows.update(doc["rows"])
        require(len(rows) == 544, "size")
        pairs = [
            pair
            for v in rows.values()
            for pair in zip(v["standard"]["paths"], v["ag"]["paths"], strict=True)
        ]
        print(
            len(pairs),
            "changed length/object/receiver",
            [sum(a[j] != b[j] for a, b in pairs) for j in (0, 1, 4)],
        )
        for tag in ("all", "standard", "ag", "parallel", "separate"):
            group = [
                v
                for k, v in rows.items()
                if tag in ("all", v["first"], "parallel" if "-" in k else "separate")
            ]
            ratios = [v["standard"]["seconds"] / v["ag"]["seconds"] for v in group]
            print(
                tag,
                len(group),
                [round(median(v[m]["seconds"] for v in group), 4) for m in METHODS],
                round(median(ratios), 4),
                sum(x < 1 for x in ratios),
            )
