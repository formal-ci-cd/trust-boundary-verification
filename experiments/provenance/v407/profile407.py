"""Measure cumulative process CPU consumption between explicit NuSMV commands."""

import re
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path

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

KEYS = [
    f"{n}-{name}-{kind}"
    for n, name, kind in product((10, 22, 31), ("chain", "wide"), "KR")
]
MODES = ("reachable", "total")
LIMIT = 1800
MARK = "TBV407_"


def commands(mode):
    order = MODES if mode == MODES[0] else MODES[::-1]
    phases = [
        ("start", []),
        ("build", ["read_model -i probe.smv", "go", "write_order -o actual.ord"]),
    ]
    for part in order:
        phases.append(
            (part, ["compute_reachable" if part == "reachable" else "check_fsm"])
        )
    phases.extend((f"q{i}", [f"check_ctlspec -n {i}"]) for i in range(30))
    script = []
    for n, items in phases:
        script.extend([*items, f"echo {MARK}{n}", "usage"])
    script.append("quit -x")
    return [n for n, _ in phases], ("\n".join(script) + "\n").encode()


def profile(log, labels, props, k):
    text = re.sub(r"^(?:NuSMV > )+", "", log, flags=re.MULTILINE)
    need = {"FALSE": "initial", **{v: n for n, v in props.items()}}
    answers, _ = parse(text, {"properties": props})
    require(answers == expectation(k), "all answers")
    matches = list(re.finditer(r"(?m)^TBV407_([a-z0-9]+)[ \t]*$", text))
    require([m[1] for m in matches] == labels, "markers")
    prev = 0
    cpu = {}
    for i, m in enumerate(matches):
        stats = text[
            m.end() : matches[i + 1].start() if i + 1 < len(matches) else len(text)
        ]
        [u] = re.findall(r"User time\s+([0-9.]+) seconds", stats)
        [s] = re.findall(r"System time\s+([0-9.]+) seconds", stats)
        now = round((float(u) + float(s)) * 1000)
        require(now >= prev, "monotone CPU")
        label = m[1]
        if label.startswith("q"):
            [expression] = re.findall(
                r"(?m)^-- specification (.*) is (?:true|false)\s*$",
                text[matches[i - 1].end() : m.start()],
            )
            label = need[expression.strip()]
        require(label not in cpu, "unique block")
        cpu[label] = now - prev
        prev = now
    require(
        cpu.keys()
        == set(answers) | {"start", "build", "reachable", "total", "initial"},
        "measurements",
    )
    return answers, cpu


def one(root, refs, models, k, mode, audit):
    old = source()["rows"][k]
    ref = refs / ("pilot" if k.startswith("10-") else "full") / k
    smv = (ref / "probe.smv").read_bytes()
    order = (ref / "byjob.ord").read_bytes()
    meta = (models / k / "pair.smv.map.json").read_bytes()
    require(
        (sha(smv), sha(order), sha(meta))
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
        smv.endswith(
            b"CTLSPEC FALSE;\n"
            + b"".join(f"CTLSPEC {v};\n".encode() for v in props.values())
        ),
        "questions",
    )
    labels, control = commands(mode)
    d = root / (k + "_" + mode)
    files = {"probe.smv": smv, "byjob.ord": order, "control.txt": control}
    args = ["NuSMV", "-dcx", "-mono", "-i", "byjob.ord", "-int"]
    log = d / "solver.log"
    if not audit:
        d.mkdir()
        for name, raw in files.items():
            (d / name).write_bytes(raw)
        dump(
            d / "call.json",
            {"args": args, **run_process(args, d, log, d / "control.txt", limit=LIMIT)},
        )
    record = read((d / "call.json").read_bytes())
    require(
        record["args"] == args
        and record["log"] == sha(log.read_bytes())
        and all((d / n).read_bytes() == v for n, v in files.items()),
        "files",
    )
    record.update(probe=sha(smv), order=sha(order), script=sha(control))
    if record["timeout"] or record["exit"]:
        record.update(unknown="timeout" if record["timeout"] else "exit")
    else:
        require((d / "actual.ord").read_bytes() == order, "order")
        record["answers"], record["stages"] = profile(log.read_text(), labels, props, k)
    return record


def check(data, group):
    keys = KEYS[:1] if group == "pilot" else KEYS[1:]
    rows = data["rows"]
    require(
        data["solver"] == source()["tools"][1]
        and data["source"] == BASE
        and data["limit"] == LIMIT,
        "scope",
    )
    require(rows.keys() == {k + "_" + m for k, m in product(keys, MODES)}, "settings")
    for key, row in rows.items():
        k, mode = key.split("_")
        prev = source()["rows"][k]
        require(
            row["script"] == sha(commands(mode)[1])
            and row["probe"] == prev["full"]["probe"]
            and row["order"] == prev["order"],
            "identity",
        )
        if "unknown" in row:
            require(
                group != "pilot"
                and (row["timeout"] or row["exit"])
                and "answers" not in row,
                "missing",
            )
            continue
        cpu = row["stages"]
        require(
            row["answers"] == expectation(k)
            and not row["timeout"]
            and row["exit"] == 0,
            "valid",
        )
        require(
            cpu.keys()
            == set(row["answers"]) | {"start", "build", "reachable", "total", "initial"}
            and all(type(v) is int and v >= 0 for v in cpu.values()),
            "CPU",
        )
        require(
            -3 <= row["cpu_ms"] - sum(cpu.values()) <= max(2000, row["cpu_ms"] * 0.05),
            "clock comparison",
        )
    print(group, len(rows), sum("answers" in r for r in rows.values()), flush=True)


def main(root, refs, models, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    path = Path(shutil.which("NuSMV"))
    stamp = sha(path.read_bytes())
    require(stamp == source()["tools"][1] and group in ("pilot", "main"), "version")
    if group == "main":
        check(read((root / "pilot/results.json").read_bytes()), "pilot")
    d = root / group
    if not audit:
        d.mkdir()
    out = {"source": BASE, "solver": stamp, "limit": LIMIT, "rows": {}}
    with ThreadPoolExecutor(4) as pool:
        tasks = {
            pool.submit(one, d, refs, models, k, m, audit): k + "_" + m
            for k, m in product(KEYS[:1] if group == "pilot" else KEYS[1:], MODES)
        }
        for t in as_completed(tasks):
            key = tasks[t]
            r = out["rows"][key] = t.result()
            print(key, r.get("unknown", "complete"), r["elapsed_ms"], flush=True)
    require(sha(path.read_bytes()) == stamp, "tools")
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "replay")
    check(out, group)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for group in ("pilot", "main"):
            check(read((D / (group + ".json")).read_bytes()), group)
    else:
        main(*map(Path, sys.argv[1:4]), sys.argv[4], "--audit" in sys.argv)
