"""Count states of closed job-chain controls. No workflow is executed."""

import re
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal
from math import prod
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v235"))
from run235 import build, read, record, require, run_process, sha


def design():
    rows = {}
    for late in [False, True]:
        b = 13500 if late else 45900
        for k in [0, 1, 3, 5, 7, 11]:
            shapes = {"wide": [1] * k}
            if k > 1:
                shapes.update(chain=[k], pairs=[2] * (k // 2) + [1])
            if k == 11:
                shapes = {"pairs": shapes["pairs"]}
            if k == 0:
                shapes["waiting"] = []
            for label, lengths in shapes.items():
                n = 3 + k
                name = f"{n:02}-{label}-" + ("late" if late else "early")
                mult = prod(3 * x + 1 for x in lengths)
                rows[name] = {
                    "predicted": b * mult + (0 if label == "waiting" else 1620),
                    "lengths": lengths,
                    "late": late,
                    "waiting": label == "waiting",
                }
    require(len(rows) == 26, "count")
    return rows


def inputs(r):
    y = build(3 + sum(r["lengths"]), r["late"], False)
    j = 3
    for length in r["lengths"]:
        for i in range(j + 1, j + length):
            match = f"  author{i}:\n".encode()
            require(y["source.yml"].count(match) == 1, "chain")
            y["source.yml"] = y["source.yml"].replace(
                match, match + f"    needs: author{i - 1}\n".encode()
            )
        j += length
    return y


def compare(value, expected):
    center = Decimal(value)
    if "e" in value.lower() or "." in value:
        return (
            abs(center - expected) <= Decimal(1).scaleb(center.as_tuple().exponent) / 2
        )
    return center == expected


def parse(t):
    require(
        "No deadlock state exists" in t
        and not re.search(r"\b(error|undefined|fatal|aborting)\b", t, re.IGNORECASE),
        "domain",
    )
    require(
        re.findall(r"^-- specification (.+?)\s+is (true|false)\s*$", t, re.MULTILINE)
        == [("FALSE", "false")],
        "nonempty",
    )
    [diameter] = re.findall(r"^system diameter:\s*(\d+)", t, re.MULTILINE)
    [states] = re.findall(r"^reachable states:\s*([0-9.eE+\-]+)\s", t, re.MULTILINE)
    return int(diameter), states


def one(d, b, r, audit):
    if not audit:
        d.mkdir()
    y = inputs(r)
    for n, v in y.items():
        if not audit:
            (d / n).write_bytes(v)
        require((d / n).read_bytes() == v, n)

    def call(name, args, limit):
        log = d / (name + ".log")
        info = d / (name + ".json")
        if not audit:
            record(
                info,
                {"cmd": args, "limit": limit, **run_process(args, d, log, limit=limit)},
                False,
            )
        res = read(info.read_bytes())
        require(
            res["cmd"] == args
            and res["limit"] == limit
            and res["log"] == sha(log.read_bytes()),
            "call",
        )
        return res

    c = call(
        "build",
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--trace-run-pair",
            "0:1",
            "--trace-pr-placement",
            "outcomes",
            "--disable-cancel-input",
            "--output",
            "pair.smv",
        ],
        60,
    )
    require(c["exit"] == 0 and not c["timeout"], "compiler")
    m = read((d / "pair.smv.map.json").read_bytes())
    require(
        m["require_artifact_selection"]
        and m["disable_cancel_input"]
        and [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "scope",
    )
    [j] = [
        i
        for i, job in enumerate(m["ir"]["jobs"])
        if job["run"] == 1 and job["id"] == "receive"
    ]
    require(j == 3 + sum(r["lengths"]), "receiver")
    core, sep, tail = (d / "pair.smv").read_bytes().partition(b"CTLSPEC NAME ")
    require(
        sep and all(l.startswith(sep) for l in (sep + tail).splitlines()), "queries"
    )
    if r["waiting"]:
        core += f"\nINVAR pc_j{j} = waiting\n".encode()
    probe = core + b"CTLSPEC FALSE;\n"
    path = d / "count.smv"
    if not audit:
        path.write_bytes(probe)
    require(path.read_bytes() == probe, "probe")
    out = call("count", ["NuSMV", "-dynamic", "-ctt", "-dcx", "-r", "count.smv"], 1800)
    out.update(probe=sha(probe), expected=r["predicted"], display=None)
    if out["exit"] == 0 and not out["timeout"]:
        try:
            diameter, value = parse((d / "count.log").read_text())
            out.update(
                display=value, diameter=diameter, matched=compare(value, r["predicted"])
            )
        except ValueError as err:
            out["unknown"] = str(err)
    record(d / "result.json", out, audit)
    return out


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        d.mkdir()
    plan = design()

    def tools():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    stamp = tools()
    rows = {}
    with ThreadPoolExecutor(4) as pool:
        pending = {
            pool.submit(one, d / k, b.resolve(), v, audit): k for k, v in plan.items()
        }
        for task in as_completed(pending):
            name = pending[task]
            row = rows[name] = task.result()
            if not audit:
                print(
                    name,
                    row["display"],
                    row["expected"],
                    row.get("matched"),
                    flush=True,
                )
    require(stamp == tools(), "tools")
    record(d / "results.json", {"tools": stamp, "rows": rows}, audit)
    print(
        len(rows),
        "completed",
        sum(r["display"] is not None for r in rows.values()),
        "matches",
        sum(bool(r.get("matched")) for r in rows.values()),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
