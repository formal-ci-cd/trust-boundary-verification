"""Exercise the shipping verifier with witnesses. Only fixed synthetic inputs from v408."""

import re
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v408", "v410")]
from primary408 import (
    LEVELS,
    PROPS,
    dump,
    frozen,
    read,
    registration,
    require,
    run,
    run_process,
    selected,
    sha,
)
from select410 import SOLVER, receipt

PINS = [(D.parent / "v415/compiler.sha256").read_text().strip(), SOLVER]


def measure(d, b, key, y, want, audit):
    if not audit:
        d.mkdir()
        for n, v in y.items():
            (d / n).write_bytes(v)
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--no-job-limit",
        "--output",
        "pair.smv",
    ]
    if not audit:
        dump(d / "build.json", run(cmd, d, "build"))
    build = read((d / "build.json").read_bytes())
    require(
        build["cmd"] == cmd
        and build["code"] == 0
        and all((d / n).read_bytes() == v for n, v in y.items()),
        "compile",
    )
    raw = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    m = read(meta)
    require(all(m["properties"][n] == v for n, v in PROPS.items()), "targets")
    jobs = m["ir"]["jobs"]
    require(
        len(jobs) == int(key.split("-")[0]) + 1
        and jobs[-1]["permissions"]["contents"] == key.split("-")[-1]
        and len(m["object_receipts"]) == 4
        and [t["code"] for t in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "scope",
    )
    check = [
        str(b),
        "verify",
        "pair.smv",
        "--log",
        "solver.log",
        "--job-order",
        "--monolithic",
        "--ag-only",
        "--timeout",
        "43200",
        *[x for n in PROPS for x in ("--property", n)],
    ]
    log = d / "call.log"
    rec = d / "call.json"
    if not audit:
        dump(rec, {"cmd": check, **run_process(check, d, log, limit=43320)})
    call = read(rec.read_bytes())
    require(call["cmd"] == check and call["log"] == sha(log.read_bytes()), "invocation")
    out = {
        "model": sha(raw),
        "map": sha(meta),
        "build_ms": build["ms"],
        "elapsed_ms": call["elapsed_ms"],
        "log": sha((d / "solver.log").read_bytes()),
        "result": call["log"],
    }
    if call["exit"] or call["timeout"]:
        out["unknown"] = (
            "timeout" if call["timeout"] or b"timeout" in log.read_bytes() else "exit"
        )
        return out
    r = read(log.read_bytes())
    txt = (d / "solver.log").read_bytes()
    require(
        r["status"] == "completed-with-unknown-coverage"
        and r["initial_states_nonempty"] is True
        and r["ctl_initial_states_nonempty"] is True
        and r["selected_properties"] == PROPS
        and b" -mono -AG -ctt " in txt
        and b"No deadlock state exists" in txt,
        "domain",
    )
    [order] = re.findall(rb"(?m)^job_order_sha256: ([a-f0-9]{64})$", txt)
    out["order"] = order.decode()
    answers = {p["expression"]: p["value"] for p in r["properties"]}
    require(
        len(r["properties"]) == len(answers) == 2
        and all(answers[expr] is (not want[n]) for n, expr in PROPS.items()),
        "answers",
    )
    out["answers"] = {n: not answers[expr] for n, expr in PROPS.items()}
    require(len(r["witnesses"]) == sum(want.values()), "witness count")
    paths = out["paths"] = {}
    for i, (n, expr) in enumerate(PROPS.items()):
        if not want[n]:
            continue
        [w] = [v for v in r["witnesses"] if v["property"] == expr]
        states = w["states"]
        paths[n] = [len(states), *receipt(m, states, i == 1, "sample")]
    return out


def check(doc, group):
    expected = {k: w for k, g, y, w in selected() if g == group}
    require(
        doc["tools"] == PINS
        and doc["registration"] == sha(frozen(registration()))
        and doc["rows"].keys() == expected.keys(),
        "scope",
    )
    for k, r in doc["rows"].items():
        require(
            all(
                len(bytes.fromhex(r[n])) == 32
                for n in ("model", "map", "log", "result")
            )
            and r["elapsed_ms"] > 0
            and r["build_ms"] > 0,
            "record",
        )
        if "unknown" in r:
            require(
                group != "pilot" and "answers" not in r and "paths" not in r, "unknown"
            )
            continue
        require(
            frozen(r["answers"]) == frozen(expected[k])
            and set(r["paths"]) == {n for n, v in expected[k].items() if v},
            "coverage",
        )
        for length, obj, a, step, who, perm, save, take in r["paths"].values():
            require(
                obj.startswith("object_")
                and a == 0
                and 4 <= step <= 7
                and who == int(k.split("-")[0])
                and perm == k.split("-")[-1]
                and 0 < save < take < length,
                "generation",
            )
    print(group, len(expected), flush=True)


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(
        tools() == PINS
        and read((D.parent / "v408/expected.json").read_bytes()) == registration(),
        "pin",
    )
    for prev in LEVELS[: LEVELS.index(group)]:
        check(read((root / prev / "results.json").read_bytes()), prev)
    d = root / group
    if not audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(6) as pool:
        tasks = {
            pool.submit(measure, d / k, b, k, y, w, audit): k
            for k, g, y, w in selected()
            if g == group
        }
        for task in as_completed(tasks):
            k = tasks[task]
            row = rows[k] = task.result()
            print(k, row.get("unknown", "ok"), row["elapsed_ms"], flush=True)
    out = {"tools": tools(), "rows": rows, "registration": sha(frozen(registration()))}
    if not audit:
        dump(d / "results.json", out)
    require(out == read((d / "results.json").read_bytes()), "readback")
    check(out, group)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        for group in LEVELS:
            check(read((D / (group + ".json")).read_bytes()), group)
